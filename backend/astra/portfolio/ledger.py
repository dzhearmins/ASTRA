"""One append-only, manual SIM statement replay. No trading or account transport."""

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from astra.portfolio.math import fen, money, replay
from astra.scheduler import Conflict

type Record = dict[str, Any]
_BEIJING = timezone(timedelta(hours=8))
_DAYS = {"2024-03-05", "2024-04-03"}
_FILL = {"execution_id", "order_id", "price", "quantity", "fee", "fee_status"}
_BALANCE = {"cash", "frozen", "quantity", "sellable", "reference"}
_FIELDS = {
    "OPEN": _BALANCE | {"cost"},
    "BUY": _FILL,
    "SELL": _FILL,
    "DIVIDEND": {"amount", "reference"},
    "REVERSE": {"target_id", "reason"},
    "RECONCILE": _BALANCE | {"fees", "reason"},
}


def _json(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )


def _clock(value: str) -> tuple[str, str]:
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)",
        value,
    ):
        raise ValueError("invalid_time")
    try:
        at = datetime.fromisoformat(value).astimezone(UTC)
        day = at.astimezone(_BEIJING).date().isoformat()
    except OverflowError:
        raise ValueError("invalid_time") from None
    if day not in _DAYS:
        raise ValueError("unknown_session")
    return at.isoformat(timespec="microseconds").replace("+00:00", "Z"), day


def _normalize(payload: Record) -> tuple[Record, int]:
    kind = payload.get("kind")
    if (
        not isinstance(kind, str)
        or kind not in _FIELDS
        or payload.keys() != _FIELDS[kind] | {"at", "expected_version", "kind"}
    ):
        raise ValueError("invalid_fields")
    data = payload.copy()
    version = data.pop("expected_version")
    if type(version) is not int or not 0 <= version < 2**63:
        raise ValueError("invalid_version")
    data["at"], data["trade_date"] = _clock(data["at"])
    for name in {"reference", "order_id", "execution_id"} & data.keys():
        if not isinstance(data[name], str) or not re.fullmatch(r"SIM-[A-Z0-9-]{1,44}", data[name]):
            raise ValueError("sim_identifier_required")
    for name in {"cash", "frozen", "cost", "amount", "price", "fee", "fees"} & data.keys():
        data[name] = money(fen(data[name]))
    for name in {"quantity", "sellable"} & data.keys():
        if type(data[name]) is not int or not 0 <= data[name] <= 1_000_000:
            raise ValueError("invalid_units")
    if "reason" in data and (
        not isinstance(data["reason"], str)
        or not data["reason"].strip()
        or len(data["reason"]) > 200
    ):
        raise ValueError("invalid_reason")
    if kind == "REVERSE" and (
        not isinstance(data["target_id"], str)
        or not re.fullmatch(r"[a-f0-9]{32}", data["target_id"])
    ):
        raise ValueError("invalid_target")
    if kind in ("BUY", "SELL") and (
        data["fee_status"] not in ("CONFIRMED", "ESTIMATED")
        or not data["quantity"]
        or fen(data["price"]) == 0
    ):
        raise ValueError("invalid_fill")
    return data, version


def _view(db: sqlite3.Connection, version: int, as_of: str | None = None) -> Record:
    rows = db.execute(
        "SELECT version,record_id,payload FROM sim_ledger WHERE version<=? ORDER BY version",
        (version,),
    )
    records = [
        {**json.loads(row["payload"]), "version": row["version"], "record_id": row["record_id"]}
        for row in rows
    ]
    at, day = _clock(as_of) if as_of is not None else (None, None)
    state: Record = {
        "version": version,
        "as_of": at,
        "trade_date": day,
        "initialized": bool(records),
        "projection": None,
        "locked": True,
        "differences": [],
        "last_reconciled_at": None,
        "records": [],
    }
    if not records:
        return state
    last = records[-1]
    if at and at < last["at"]:
        raise ValueError("before_latest_record")
    day = day or last["trade_date"]
    undone = {item["target_id"] for item in records if item["kind"] == "REVERSE"}
    active = []
    reconciliation = None
    for item in records:
        item["reversed"] = item["record_id"] in undone
        if item["kind"] == "RECONCILE":
            reconciliation = item
        elif not item["reversed"] and item["kind"] != "REVERSE":
            active.append(item)
    projection = replay(active, day)
    differences = []
    if reconciliation:
        state["last_reconciled_at"] = reconciliation["at"]
        checked = db.execute(
            "SELECT differences FROM ledger_audit WHERE version=?", (reconciliation["version"],)
        ).fetchone()
        if checked:
            differences = json.loads(checked["differences"])
        elif reconciliation["version"] == version:
            differences = [
                field
                for field in ("cash", "frozen", "quantity", "sellable", "fees")
                if projection[field] != reconciliation[field]
            ]
        else:
            raise RuntimeError("missing reconciliation audit")
    matched = (
        last["kind"] == "RECONCILE"
        and day == last["trade_date"]
        and not differences
        and not projection["issues"]
    )
    state.update(
        as_of=at or last["at"],
        trade_date=day,
        projection=projection,
        locked=not matched,
        differences=differences,
        records=records[::-1],
    )
    return state


def snapshot(db: sqlite3.Connection, as_of: str | None = None) -> Record:
    version = db.execute("SELECT coalesce(max(version),0) FROM sim_ledger").fetchone()[0]
    return _view(db, version, as_of)


def apply(db: sqlite3.Connection, key: str, payload: Record, trace_id: str) -> Record:
    if not key.strip() or len(key) > 128:
        raise ValueError("invalid_command")
    data, expected = _normalize(payload)
    encoded = _json(data)
    fingerprint = hashlib.sha256(_json([expected, data]).encode()).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM ledger_commands WHERE command_key=?", (key,)).fetchone()
        if old:
            if old["fingerprint"] != fingerprint:
                raise Conflict("command_changed")
            return _view(db, old["version"])
        if "execution_id" in data:
            fill = db.execute(
                "SELECT payload,version FROM sim_ledger WHERE execution_id=?",
                (data["execution_id"],),
            ).fetchone()
            if fill:
                if fill["payload"] != encoded:
                    raise Conflict("execution_changed")
                db.execute(
                    "INSERT INTO ledger_commands VALUES(?,?,?)", (key, fingerprint, fill["version"])
                )
                return _view(db, fill["version"])
        last = db.execute(
            "SELECT version,at FROM sim_ledger ORDER BY version DESC LIMIT 1"
        ).fetchone()
        if expected != (last["version"] if last else 0) or (data["kind"] == "OPEN") != (
            last is None
        ):
            raise Conflict("ledger_version_or_opening")
        if last and data["at"] < last["at"]:
            raise Conflict("backdated_entry")
        if (
            "reference" in data
            and db.execute(
                "SELECT 1 FROM sim_ledger WHERE reference=?", (data["reference"],)
            ).fetchone()
        ):
            raise Conflict("duplicate_reference")
        if data["kind"] == "REVERSE":
            target = db.execute(
                "SELECT kind FROM sim_ledger WHERE record_id=?", (data["target_id"],)
            ).fetchone()
            if target is None:
                raise KeyError(data["target_id"])
            if (
                target["kind"] not in ("BUY", "SELL", "DIVIDEND")
                or db.execute(
                    "SELECT 1 FROM sim_ledger WHERE target_id=?", (data["target_id"],)
                ).fetchone()
            ):
                raise Conflict("invalid_reversal")
        version = expected + 1
        stamp = datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
        db.execute(
            "INSERT INTO sim_ledger VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                version,
                uuid4().hex,
                data["kind"],
                data["at"],
                data["trade_date"],
                encoded,
                data.get("execution_id"),
                data.get("reference"),
                data.get("target_id"),
                trace_id,
                stamp,
            ),
        )
        result = _view(db, version)
        event = db.execute(
            "INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id) VALUES ('ledger.recorded',?,'sim-ledger',?,'隔离回放记录更新',?)",
            (stamp, version, trace_id),
        )
        db.execute(
            "INSERT INTO ledger_audit VALUES(?,?,?,?,?)",
            (
                version,
                _json(result["projection"]),
                _json(result["differences"]),
                result["locked"],
                event.lastrowid,
            ),
        )
        db.execute("INSERT INTO ledger_commands VALUES(?,?,?)", (key, fingerprint, version))
        return result

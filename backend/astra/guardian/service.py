"""Bounded SIM risk lab. No live proposal state, order sender or broker connection."""

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from astra import scheduler
from astra.guardian.rules import assess
from astra.oracle.financials import utc
from astra.oracle.market import overview
from astra.portfolio import ledger
from astra.portfolio.math import money
from astra.scheduler import Conflict

type Data = dict[str, Any]
_EXPIRES = "2024-03-05T02:00:40.000000Z"
_LATER = "2024-03-05T02:01:01.000000Z"
_NAV = {"DROP8": "0.92", "DROP12": "0.88", "DROP15": "0.85", "RECOVER": "1.00"}
_GLOBAL = {"CHECK", "EXPIRE", "RESET", *_NAV}
_LOCAL = {"ACK", "REJECT", "RECORD", "CANCELLED", "REJECTED", "UNKNOWN"}
_READY = {"TEST_READY", "ACKNOWLEDGED"}


def _json(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def _parameters(state: Data, book: Data, market: Data, pending: bool) -> Data:
    security: Data = next((s for s in market["securities"] if s["security_id"] == "SIM-A-1"), {})
    p = book["projection"] or {}
    cash = p.get("cash", "0.00")
    # Money is already canonical signed two-place ledger text. Do not use float.
    gross = int(cash.replace(".", ""))
    stock = 1200 * p.get("quantity", 0)
    verified = book["last_reconciled_at"]
    fresh = bool(
        verified
        and book["as_of"] <= state["at"]
        and 0
        <= (datetime.fromisoformat(state["at"]) - datetime.fromisoformat(verified)).total_seconds()
        <= 1800
    )
    return {
        "mode": "OFFLINE",
        "paused": state["paused"],
        "maintenance": False,
        "risk_lock": state["lock"],
        "reconciled": not book["locked"],
        "account_fresh": fresh,
        "pending": pending,
        "rules_known": True,
        "fees_known": True,
        "quote_health": security.get("freshness")
        if security.get("price") == "12.00"
        else "UNAVAILABLE",
        "phase": market["phase"],
        "security_status": security.get("status"),
        "security_id": "SIM-A-1",
        "board": "MAIN",
        "instrument": "STOCK",
        "ordinary": True,
        "side": "BUY",
        "quantity": 100,
        "lot": 100,
        "sellable": p.get("sellable", 0),
        "price": "12.00",
        "tick": "0.01",
        "min_price": "11.00",
        "max_price": "13.00",
        "fee": "5.00",
        "available": p.get("available", "0.00"),
        "equity": money(gross + stock - 500),
        "stock": money(stock),
        "sector": money(stock),
        "etf_sector": "0.00",
        "risk": money(stock),
        "lookthrough": True,
        "nav": state["nav"],
        "peak": "1.00",
        "previous": "1.00",
    }


def _manual(row: sqlite3.Row, records: list[Data]) -> tuple[str | None, int]:
    if not row["order_id"]:
        return None, 0
    related = [r for r in records if r.get("order_id") == row["order_id"] and not r["reversed"]]
    filled = sum(r["quantity"] for r in related if r["kind"] == "BUY")
    # All sim-v1 cases originate at this one fixed replay instant. Earlier
    # executions remain ledger facts but cannot prove completion of this order.
    if filled > 100 or any(
        r["kind"] != "BUY" or r["at"] < "2024-03-05T02:00:00.000000Z" for r in related
    ):
        return "UNKNOWN", filled
    if row["manual"] == "REJECTED" and filled:
        return "UNKNOWN", filled
    if row["manual"] == "CANCELLED" and filled == 100:
        return "UNKNOWN", filled
    if filled == 100:
        return "FILLED", filled
    if row["manual"] == "SUBMITTED" and filled:
        return "PARTIAL", filled
    return row["manual"], filled


def _context(db: sqlite3.Connection) -> tuple[Data, Data, Data]:
    guard = db.execute("SELECT * FROM sim_guardian").fetchone()
    book = ledger.snapshot(db)
    control = scheduler.status(db)
    market = overview(db, guard["at"])
    state: Data = {
        "version": guard["version"],
        "at": guard["at"],
        "lock": guard["risk_lock"],
        "nav": guard["nav"],
        "paused": control["paused"] or "proposals" in control["scopes"],
        "control_version": control["version"],
        "ledger_version": book["version"],
        "ledger_locked": book["locked"],
        "cases": [],
        "last_check": json.loads(guard["last_check"]) if guard["last_check"] else None,
    }
    pending = False
    for row in db.execute("SELECT * FROM sim_cases ORDER BY version DESC"):
        manual, filled = _manual(row, book["records"])
        proposal = row["proposal"]
        if proposal in _READY and (
            guard["at"] >= row["expires_at"]
            or row["ledger_version"] != book["version"]
            or row["control_version"] != control["version"]
            or guard["risk_lock"] != "NONE"
            or control["paused"]
        ):
            proposal = "EXPIRED"
        if manual in ("UNKNOWN", "SUBMITTED", "PARTIAL"):
            pending = True
        state["cases"].append(
            {
                "case_id": row["case_id"],
                "proposal": proposal,
                "manual": manual,
                "quantity": 100,
                "filled": filled,
                "expires_at": row["expires_at"],
                "order_id": row["order_id"],
                "check": json.loads(row["assessment"]),
                "reason": row["reason"],
            }
        )
    inputs = _parameters(state, book, market, pending)
    if any(c["proposal"] in _READY for c in state["cases"]) and assess(inputs)["verdict"] != "PASS":
        for case in state["cases"]:
            if case["proposal"] in _READY:
                case["proposal"] = "EXPIRED"
    return state, book, inputs


def snapshot(db: sqlite3.Connection) -> Data:
    with db:
        db.execute("BEGIN")
        return _context(db)[0]


def _transition(db: sqlite3.Connection, cmd: Data, case: Data, book: Data) -> None:
    action = cmd["action"]
    case_id = case["case_id"]
    if action in ("ACK", "REJECT", "RECORD"):
        if case["proposal"] not in _READY or (action == "ACK" and case["proposal"] != "TEST_READY"):
            raise Conflict("inactive_case")
        if action == "RECORD":
            order = cmd["order_id"]
            if (
                case["proposal"] != "ACKNOWLEDGED"
                or any(r.get("order_id") == order for r in book["records"])
                or db.execute("SELECT 1 FROM sim_cases WHERE order_id=?", (order,)).fetchone()
            ):
                raise Conflict("invalid_link")
            db.execute(
                "UPDATE sim_cases SET proposal='LINKED_TO_ORDER',manual='SUBMITTED',order_id=? WHERE case_id=?",
                (order, case_id),
            )
        else:
            db.execute(
                "UPDATE sim_cases SET proposal=? WHERE case_id=?",
                ("ACKNOWLEDGED" if action == "ACK" else "REJECTED", case_id),
            )
    else:
        if (
            case["manual"] not in ("SUBMITTED", "PARTIAL", "UNKNOWN")
            or (action == "REJECTED" and case["filled"])
            or case["filled"] >= 100
            or (
                case["manual"] == "UNKNOWN"
                and db.execute(
                    "SELECT manual FROM sim_cases WHERE case_id=?", (case_id,)
                ).fetchone()[0]
                in ("CANCELLED", "REJECTED")
            )
        ):
            raise Conflict("invalid_manual_status")
        db.execute("UPDATE sim_cases SET manual=? WHERE case_id=?", (action, case_id))


def apply(db: sqlite3.Connection, key: str, cmd: Data, trace_id: str) -> Data:
    action = cmd.get("action")
    if not isinstance(action, str) or action not in _GLOBAL | _LOCAL or not key.strip():
        raise ValueError("invalid_action")
    fields = {"action", "expected_version", "expected_ledger_version", "reason"}
    if action in _LOCAL:
        fields.add("case_id")
    if action == "RECORD":
        fields.add("order_id")
        if not isinstance(cmd.get("order_id"), str) or not re.fullmatch(
            r"SIM-[A-Z0-9-]{1,44}", cmd["order_id"]
        ):
            raise ValueError("invalid_order")
    if (
        cmd.keys() != fields
        or not isinstance(cmd["reason"], str)
        or not cmd["reason"].strip()
        or len(cmd["reason"]) > 200
        or any(type(cmd[k]) is not int for k in ("expected_version", "expected_ledger_version"))
    ):
        raise ValueError("invalid_command")
    fingerprint = hashlib.sha256(_json(cmd).encode()).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        receipt = db.execute(
            "SELECT * FROM sim_guardian_audit WHERE command_key=?", (key,)
        ).fetchone()
        if receipt:
            if receipt["fingerprint"] != fingerprint:
                raise Conflict("changed_command")
            return dict(json.loads(receipt["receipt"]))
        state, book, inputs = _context(db)
        if (state["version"], book["version"]) != (
            cmd["expected_version"],
            cmd["expected_ledger_version"],
        ):
            raise Conflict("stale_snapshot")
        version = state["version"] + 1
        case_id = cmd.get("case_id")
        lock = state["lock"]
        if action == "EXPIRE":
            if state["at"] == _LATER:
                raise Conflict("already_expired")
            db.execute("UPDATE sim_guardian SET at=?", (_LATER,))
            state, book, inputs = _context(db)
        if action in _NAV:
            inputs["nav"] = _NAV[action]
        if action == "RESET":
            if state["paused"] or lock == "NONE" or state["nav"] != "1.00":
                raise Conflict("reset_not_allowed")
            inputs["risk_lock"] = "NONE"
        if action == "CHECK" and any(c["proposal"] in _READY for c in state["cases"]):
            inputs["pending"] = True
        check = assess(inputs)
        if action in _GLOBAL:
            lock = check["action"]
            if action == "CHECK":
                case_id = uuid4().hex
                proposal = (
                    "TEST_READY"
                    if check["verdict"] == "PASS" and state["at"] < _EXPIRES
                    else "BLOCKED"
                )
                db.execute(
                    """INSERT INTO sim_cases(case_id,version,ledger_version,control_version,proposal,expires_at,inputs,assessment,reason)
                            VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        case_id,
                        version,
                        book["version"],
                        state["control_version"],
                        proposal,
                        _EXPIRES,
                        _json(inputs),
                        _json(check),
                        cmd["reason"],
                    ),
                )
            if lock != "NONE" or action == "RESET":
                db.execute(
                    "UPDATE sim_cases SET proposal='EXPIRED' WHERE proposal IN ('TEST_READY','ACKNOWLEDGED')"
                )
        else:
            case = next((c for c in state["cases"] if c["case_id"] == case_id), None)
            if case is None:
                raise KeyError(case_id)
            _transition(db, cmd, case, book)
        db.execute(
            "UPDATE sim_guardian SET version=?,nav=?,risk_lock=?,last_check=?",
            (version, inputs["nav"], lock, _json(check)),
        )
        output = _context(db)[0]
        event = db.execute(
            "INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id) VALUES('guardian.checked',?,'sim-guardian',?,'离线风险演练更新',?)",
            (utc(datetime.now(UTC).isoformat()), version, trace_id),
        )
        db.execute(
            "INSERT INTO sim_guardian_audit VALUES(?,?,?,?,?,?,?,?,?)",
            (
                version,
                key,
                fingerprint,
                action,
                cmd["reason"],
                case_id,
                event.lastrowid,
                _json(
                    {
                        "inputs": inputs,
                        "rules": "sim-v1",
                        "ledger_version": book["version"],
                        "control_version": state["control_version"],
                    }
                ),
                _json(output),
            ),
        )
        return output

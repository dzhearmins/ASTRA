"""OFFLINE only: no SDK, credentials, external endpoint or network transport."""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from astra import scheduler
from astra.database import connect
from astra.integrations.feishu import answer, classify
from astra.notifications import conversation, outbox
from astra.oracle.financials import utc
from astra.scheduler import Conflict

type Data = dict[str, Any]
_LOCKS = {
    "/pause": ("research",),
    "/stop": ("emergency",),
    "/freeze": ("proposals",),
    "/pause_ai": ("gpt", "deepseek", "paid"),
}


def now() -> str:
    return utc(datetime.now(UTC).isoformat())


def fixture(key: str, text: str) -> Data:
    return {
        "app_id": "SIM-APP",
        "tenant_id": "SIM-TENANT",
        "sender_id": "SIM-OWNER",
        "chat_type": "p2p",
        "event_id": uuid5(NAMESPACE_URL, "astra:sim-feishu:" + key).hex,
        "text": text,
    }


def _hash(payload: Data) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def receive(db: sqlite3.Connection, event: Data, storage: Data | None = None) -> Data:
    parsed = classify(event)
    event_id = event["event_id"]
    fingerprint = _hash(event)
    with db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT * FROM sim_inbox WHERE event_id=?", (event_id,)).fetchone()
        if prior:
            if prior["fingerprint"] != fingerprint:
                raise Conflict("event changed")
            return dict(json.loads(prior["receipt"]))
        kind = parsed["kind"]
        command = parsed["command"]
        trace = uuid4().hex
        task_id = None
        link = "/astra/"
        if kind == "control":
            for scope in _LOCKS[command]:
                scheduler.pause_in_transaction(db, scope, trace)
            summary = f"本地模拟控制已记录：{command}。恢复仅限 Web。"
        elif kind == "read":
            summary = answer(db, command, storage)
        elif kind == "research":
            msg = conversation.insert_message(
                db, "sim-feishu:" + uuid4().hex, parsed["text"], None, trace, origin="feishu"
            )
            task_id = msg["task_id"]
            link = "/astra/research/" + task_id
            summary = "离线委托已入队，尚未完成。"
        else:
            summary = "此操作请前往 Web 查看，未执行任何控制或账务变更。"
        receipt = {"kind": kind, "summary": summary, "task_id": task_id}
        db.execute(
            "INSERT INTO sim_inbox VALUES(?,?,?,?,?)",
            (event_id, fingerprint, json.dumps(receipt), task_id, now()),
        )
        outbox.enqueue(db, "receipt:" + event_id, "receipt", summary, link, None)
        return receipt


def _valid(db: sqlite3.Connection, delivery_id: str) -> bool:
    return bool(
        db.execute(
            """SELECT 1 FROM sim_pending_cards p JOIN sim_cases c ON p.resource_id=c.case_id
        CROSS JOIN sim_guardian g CROSS JOIN queue_control q
        WHERE p.delivery_id=? AND p.kind='proposal' AND c.proposal='TEST_READY' AND c.expires_at>g.at
        AND g.risk_lock='NONE' AND c.control_version=q.version AND c.ledger_version=(SELECT max(version) FROM sim_ledger)
        AND NOT (q.emergency OR q.research OR q.maintenance OR q.gpt OR q.proposals)""",
            (delivery_id,),
        ).fetchone()
    )


def _stage(db: sqlite3.Connection) -> None:
    if not db.execute(
        "SELECT 1 FROM sim_pending_cards WHERE delivery_id IS NULL LIMIT 1"
    ).fetchone():
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        for row in db.execute(
            "SELECT * FROM sim_pending_cards WHERE delivery_id IS NULL ORDER BY seq LIMIT 8"
        ).fetchall():
            kind, key = row["kind"], row["resource_id"]
            expires = None
            if kind == "result":
                reply = db.execute(
                    "SELECT text FROM conversation_messages WHERE task_id=? AND channel='astra'",
                    (key,),
                ).fetchone()
                text = reply[0][:280]
                link = "/astra/research/" + key
            elif kind == "proposal":
                expires = utc(
                    (datetime.fromisoformat(row["created_at"]) + timedelta(seconds=40)).isoformat()
                )
                text = f"不可执行的模拟试件 #{key[:8]}，仅供查看最新演练状态。"
                link = "/astra/trades"
            else:
                text = "模拟持仓重大公告已登记，请查看市场回放。非真实持仓。"
                link = "/astra/"
            delivery = outbox.enqueue(db, kind + ":" + key, kind, text, link, expires)
            db.execute(
                "UPDATE sim_pending_cards SET delivery_id=? WHERE seq=?", (delivery, row["seq"])
            )


def dispatch(path: Path, batch: int = 8) -> None:
    with closing(connect(path)) as db:
        _stage(db)

        def connected() -> bool:
            return bool(db.execute("SELECT transport FROM sim_transport").fetchone()[0] == "online")

        for _ in range(batch):
            if not outbox.pump(db, now(), connected=connected, valid=lambda key: _valid(db, key)):
                break


def snapshot(db: sqlite3.Connection) -> Data:
    state = dict(db.execute("SELECT transport,version FROM sim_transport").fetchone())
    items = outbox.listing(db)
    at = now()
    for item in items:
        if item["kind"] == "proposal" and (
            item["expires_at"] <= at or not _valid(db, item["delivery_id"])
        ):
            item["status"] = "expired"
    state["deliveries"] = items
    return state


def change(db: sqlite3.Connection, key: str, operation: str, payload: Data) -> Data:
    fingerprint = _hash(payload)
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT * FROM sim_bridge_commands WHERE operation=? AND command_key=?",
            (operation, key),
        ).fetchone()
        if old:
            if fingerprint != old["fingerprint"]:
                raise Conflict("command changed")
            return dict(json.loads(old["receipt"]))
        version = payload["expected_version"]
        if operation == "transport" and payload.get("transport") in ("online", "offline"):
            if not db.execute(
                "UPDATE sim_transport SET version=version+1,transport=? WHERE version=?",
                (payload["transport"], version),
            ).rowcount:
                raise Conflict("transport changed")
        elif operation == "ack":
            delivery = payload["delivery_id"]
            row = db.execute(
                "SELECT kind FROM notification_outbox WHERE delivery_id=?", (delivery,)
            ).fetchone()
            if not row:
                raise KeyError(delivery)
            if row[0] == "proposal" and not _valid(db, delivery):
                raise Conflict("expired case")
            outbox.ack(db, delivery, version, now())
        else:
            raise ValueError("invalid command")
        result = snapshot(db)
        db.execute(
            "INSERT INTO sim_bridge_commands VALUES(?,?,?,?)",
            (operation, key, fingerprint, json.dumps(result)),
        )
        return result

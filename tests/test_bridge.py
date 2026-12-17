import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from astra import database, scheduler, worker
from astra.api import BASE
from astra.guardian import service
from astra.notifications import bridge, conversation
from astra.portfolio import ledger
from astra.settings import Settings
from astra.web import create_app


def test_identity_and_control(tmp_path: Path) -> None:
    path = tmp_path / "local.db"
    database.initialize(path)
    with closing(database.connect(path)) as db:
        event = bridge.fixture("a", "/pause_ai")
        for field in ["app_id", "tenant_id", "sender_id", "chat_type"]:
            with pytest.raises(PermissionError):
                bridge.receive(db, {**event, field: "other"})
        assert not db.execute("SELECT 1 FROM sim_inbox").fetchall()
        assert bridge.receive(db, bridge.fixture("fake", " /stop"))["kind"] == "redirect"
        assert not scheduler.status(db)["paused"]
        db.execute(
            "CREATE TEMP TRIGGER fault BEFORE INSERT ON notification_outbox BEGIN SELECT RAISE(ABORT,'fail'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            bridge.receive(db, event)
        assert not scheduler.status(db)["paused"]
        db.execute("DROP TRIGGER temp.fault")
        assert bridge.receive(db, event) == bridge.receive(db, event)
        with pytest.raises(scheduler.Conflict):
            bridge.receive(db, {**event, "text": "/stop"})
        assert scheduler.status(db)["scopes"] == ["gpt", "deepseek", "paid"]
        assert bridge.receive(db, bridge.fixture("b", "/status"))["kind"] == "read"
        assert bridge.receive(db, bridge.fixture("c", "/resume"))["kind"] == "redirect"
        assert scheduler.status(db)["version"] == 3
        assert not conversation.listing(db)
        with pytest.raises(scheduler.Conflict):
            bridge.receive(db, bridge.fixture("d", "测试研究"))
        assert not db.execute("SELECT 1 FROM tasks").fetchall()


def test_delivery_replay(tmp_path: Path) -> None:
    path = tmp_path / "local.db"
    database.initialize(path)
    event = bridge.fixture("incoming", "/research 模拟甲")

    def deliver(_: int) -> dict[str, Any]:
        with closing(database.connect(path)) as db:
            return bridge.receive(db, event)

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(deliver, [1, 2])
    assert a == b
    with closing(database.connect(path)) as db:
        bridge.change(db, "off", "transport", {"transport": "offline", "expected_version": 0})
        assert worker.tick(path)
        bridge.dispatch(path)
        assert [m["channel"] for m in conversation.listing(db)] == ["feishu", "astra"]
        assert [d["attempts"] for d in bridge.snapshot(db)["deliveries"]] == [0, 0]
    database.initialize(path)
    with closing(database.connect(path)) as db:
        bridge.change(db, "on", "transport", {"transport": "online", "expected_version": 1})
        bridge.dispatch(path)
        bridge.dispatch(path)
        result, received = bridge.snapshot(db)["deliveries"]
        assert result["link"] == BASE.removesuffix("/api/v1") + "/research/" + a["task_id"]
        assert result["status"] == received["status"] == "sent"
        assert result["attempts"] == received["attempts"] == 1
        ack = {"delivery_id": result["delivery_id"], "expected_version": result["version"]}
        assert bridge.change(db, "ack", "ack", ack) == bridge.change(db, "ack", "ack", ack)
        with pytest.raises(scheduler.Conflict):
            bridge.change(db, "new", "ack", ack)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_expired_case_without_replay(tmp_path: Path) -> None:
    path = tmp_path / "local.db"
    database.initialize(path)
    with closing(database.connect(path)) as db:
        base = {
            "cash": "20000",
            "frozen": "0",
            "quantity": 0,
            "sellable": 0,
            "at": "2024-03-05T10:00+08:00",
        }
        ledger.apply(
            db,
            "o",
            {**base, "kind": "OPEN", "reference": "SIM-OPEN", "cost": "0", "expected_version": 0},
            "t",
        )
        ledger.apply(
            db,
            "c",
            {
                **base,
                "kind": "RECONCILE",
                "reference": "SIM-OK",
                "fees": "0",
                "reason": "已核",
                "expected_version": 1,
            },
            "t",
        )
        command = {"reason": "试件", "expected_ledger_version": 2}
        service.apply(db, "test", {**command, "action": "CHECK", "expected_version": 0}, "t")
        bridge.dispatch(path)
        card = bridge.snapshot(db)["deliveries"][0]
        assert card["kind"] == "proposal" and card["status"] == "sent"
        service.apply(db, "expire", {**command, "action": "EXPIRE", "expected_version": 1}, "t")
        with pytest.raises(scheduler.Conflict):
            bridge.change(
                db,
                "ack",
                "ack",
                {"delivery_id": card["delivery_id"], "expected_version": card["version"]},
            )
        assert bridge.snapshot(db)["deliveries"][0]["status"] == "expired"
        assert ledger.snapshot(db)["version"] == 2


def test_simulation_not_webhook(tmp_path: Path) -> None:
    cfg = Settings(data_root=tmp_path)
    secret = secrets.token_hex(16)
    cfg.provision(secret)
    with TestClient(create_app(cfg), base_url="http://127.0.0.1") as c:
        url = BASE + "/sim-feishu/events"
        c.headers["Idempotency-Key"] = uuid4().hex
        assert c.post(url, json={"text": "/stop"}).status_code == 401
        csrf = c.post(BASE + "/auth/login", json={"password": secret}).json()["data"]["csrf"]
        assert c.post(url, json={"text": "/stop"}).status_code == 403
        c.headers["X-CSRF-Token"] = csrf
        assert c.post(url, json={"text": "/stop", "sender_id": "SIM-OWNER"}).status_code == 422
        assert c.post(url, json={"text": "/stop "}).json()["data"]["kind"] == "redirect"
        assert not c.get(BASE + "/system/status").json()["data"]["paused"]
        c.headers["Idempotency-Key"] = uuid4().hex
        assert c.post(url, json={"text": "/stop"}).json()["data"]["kind"] == "control"
        assert c.get(BASE + "/system/status").json()["data"]["scopes"] == ["emergency"]

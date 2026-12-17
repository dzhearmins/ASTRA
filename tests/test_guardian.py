import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from astra import database, scheduler
from astra.api import BASE
from astra.guardian import service
from astra.portfolio import ledger
from astra.settings import Settings
from astra.web import create_app

type Data = dict[str, Any]
AT = "2024-03-05T10:00+08:00"


def record(db: sqlite3.Connection, kind: str, **values: Any) -> Data:
    payload = {"kind": kind, "at": AT, "expected_version": ledger.snapshot(db)["version"], **values}
    return ledger.apply(db, uuid4().hex, payload, "trace")


def prepare(db: sqlite3.Connection) -> None:
    balance = {"cash": "20000", "frozen": "0", "quantity": 0, "sellable": 0}
    record(db, "OPEN", reference="SIM-START", cost="0", **balance)
    record(db, "RECONCILE", reference="SIM-CHECK", fees="0", reason="核对", **balance)


def command(db: sqlite3.Connection, action: str, **extra: Any) -> Data:
    state = service.snapshot(db)
    payload = {
        "action": action,
        "expected_version": state["version"],
        "expected_ledger_version": state["ledger_version"],
        "reason": "隔离验证",
        **extra,
    }
    return service.apply(db, uuid4().hex, payload, "trace")


def test_persistent_risk_lock(tmp_path: Path) -> None:
    path = tmp_path / "risk.db"
    database.initialize(path)
    with closing(database.connect(path)) as db:
        assert command(db, "CHECK")["cases"][0]["proposal"] == "BLOCKED"
        prepare(db)
        assert command(db, "CHECK")["cases"][0]["proposal"] == "TEST_READY"
        for action, expected in [
            ("DROP8", "TIGHTEN"),
            ("DROP12", "FREEZE"),
            ("DROP15", "HALT"),
            ("DROP8", "HALT"),
            ("RECOVER", "HALT"),
        ]:
            assert command(db, action)["lock"] == expected
        assert service.snapshot(db)["cases"][0]["proposal"] == "EXPIRED"
    database.initialize(path)
    with closing(database.connect(path)) as db:
        assert command(db, "CHECK")["last_check"]["verdict"] == "BLOCK"
        assert service.snapshot(db)["lock"] == "HALT"
        scheduler.control(db, "pause", "pause", "emergency", "test", 0, "t")
        with pytest.raises(scheduler.Conflict):
            command(db, "RESET")
        scheduler.control(db, "resume", "resume", "emergency", "test", 1, "t")
        assert command(db, "RESET")["lock"] == "NONE"
        assert command(db, "CHECK")["last_check"]["verdict"] == "PASS"
        assert command(db, "EXPIRE")["cases"][0]["proposal"] == "EXPIRED"
        assert command(db, "CHECK")["last_check"]["verdict"] == "BLOCK"


def test_manual_independent(tmp_path: Path) -> None:
    path = tmp_path / "manual.db"
    database.initialize(path)
    with closing(database.connect(path)) as db:
        prepare(db)
        case = command(db, "CHECK")["cases"][0]["case_id"]
        assert command(db, "CHECK")["cases"][0]["proposal"] == "BLOCKED"
        assert command(db, "ACK", case_id=case)["cases"][1]["manual"] is None
        command(db, "RECORD", case_id=case, order_id="SIM-O")
        assert ledger.snapshot(db)["version"] == 2
        assert command(db, "CHECK")["last_check"]["verdict"] == "BLOCK"
        scheduler.control(db, "pause", "pause", "emergency", "test", 0, "t")
        assert command(db, "EXPIRE")["cases"][2]["manual"] == "SUBMITTED"
        record(
            db,
            "BUY",
            execution_id="SIM-F",
            order_id="SIM-O",
            quantity=40,
            price="12",
            fee="5",
            fee_status="CONFIRMED",
        )
        assert service.snapshot(db)["cases"][2]["manual"] == "PARTIAL"
        with pytest.raises(scheduler.Conflict):
            command(db, "REJECTED", case_id=case)
        cancelled = command(db, "CANCELLED", case_id=case)["cases"][2]
        assert cancelled["manual"] == "CANCELLED" and cancelled["filled"] == 40
        assert ledger.snapshot(db)["projection"]["cash"] == "19515.00"
        assert scheduler.status(db)["paused"]


def test_source_change_never_revives_case(tmp_path: Path) -> None:
    path = tmp_path / "source.db"
    database.initialize(path)
    with closing(database.connect(path)) as db:
        prepare(db)
        row = command(db, "CHECK")["cases"][0]
        for time, health in [("51", "CONFLICT"), ("52", "HEALTHY")]:
            db.execute(
                "INSERT INTO sim_source_status VALUES('SIM-QUOTES',?,?,?)",
                (f"2024-03-05T01:59:{time}.000000Z", health, "测试"),
            )
            assert service.snapshot(db)["cases"][0]["proposal"] == "EXPIRED"
        with pytest.raises(scheduler.Conflict):
            command(db, "ACK", case_id=row["case_id"])
        assert command(db, "CHECK")["cases"][0]["proposal"] == "TEST_READY"


def test_risk_api(tmp_path: Path) -> None:
    cfg = Settings(data_root=tmp_path)
    password = secrets.token_hex(16)
    cfg.provision(password)
    route = BASE + "/risk-lab"
    with (
        TestClient(create_app(cfg), base_url="http://127.0.0.1") as c,
        closing(database.connect(cfg.path)) as db,
    ):
        assert c.get(route).status_code == 401
        prepare(db)
        c.headers["Idempotency-Key"] = "login"
        c.headers["X-CSRF-Token"] = c.post(
            BASE + "/auth/login", json={"password": password}
        ).json()["data"]["csrf"]
        body = {
            "action": "CHECK",
            "expected_version": 0,
            "expected_ledger_version": 2,
            "reason": "核验",
            "password": password,
        }
        c.headers["Idempotency-Key"] = "check"
        assert c.post(route, json={**body, "password": "invalid"}).status_code == 401
        invalid: list[Data] = [
            {"mode": "LIVE_PROPOSALS"},
            {"nav": "1"},
            {"action": "BUY"},
            {"expected_version": True},
        ]
        for extra in invalid:
            assert c.post(route, json={**body, **extra}).status_code == 422
        state = c.post(route, json=body).json()["data"]
        assert state["version"] == 1 and state["last_check"]["verdict"] == "PASS"
        assert c.post(route, json=body).json()["data"] == state
        assert c.post(route, json={**body, "reason": "修改"}).status_code == 409
        record(db, "DIVIDEND", amount="1", reference="SIM-D")
        assert c.get(route).json()["data"]["cases"][0]["proposal"] == "EXPIRED"
        c.headers["Idempotency-Key"] = "ack"
        stale = {
            **body,
            "expected_version": 1,
            "action": "ACK",
            "case_id": state["cases"][0]["case_id"],
        }
        assert c.post(route, json=stale).status_code == 409
        assert c.post(route, json={**stale, "expected_ledger_version": 3}).status_code == 409
        assert password not in "".join(db.iterdump())
        assert db.execute("SELECT count(*) FROM sim_guardian_audit").fetchone()[0] == 1
        assert not db.execute("PRAGMA foreign_key_check").fetchall()

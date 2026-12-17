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
from astra.portfolio import ledger
from astra.settings import Settings
from astra.web import create_app

OPEN: dict[str, Any] = {
    "kind": "OPEN",
    "at": "2024-03-05T09:30+08:00",
    "cash": "20000",
    "frozen": "0",
    "quantity": 0,
    "sellable": 0,
    "cost": "0",
    "reference": "SIM-START",
    "expected_version": 0,
}
BUY: dict[str, Any] = {
    "kind": "BUY",
    "at": "2024-03-05T10:00+08:00",
    "price": "18.72",
    "fee": "5",
    "fee_status": "CONFIRMED",
    "quantity": 100,
    "order_id": "SIM-ORDER",
    "execution_id": "SIM-A1",
    "expected_version": 1,
}


def test_http_ledger(tmp_path: Path) -> None:
    cfg = Settings(data_root=tmp_path)
    pw = secrets.token_hex(18)
    cfg.provision(pw)
    route = BASE + "/portfolio"
    with (
        TestClient(create_app(cfg), base_url="http://127.0.0.1") as c,
        closing(database.connect(cfg.path)) as db,
    ):

        def submit(data: dict[str, Any], key: str = "") -> Any:
            return c.post(
                route + "/records",
                json={"password": pw, **data},
                headers={"Idempotency-Key": key or uuid4().hex},
            )

        assert c.get(route).status_code == 401
        assert submit(OPEN).status_code == 401
        csrf = c.post(
            BASE + "/auth/login", json={"password": pw}, headers={"Idempotency-Key": "login"}
        ).json()["data"]["csrf"]
        assert submit(OPEN).status_code == 403
        c.headers["X-CSRF-Token"] = csrf
        assert not c.get(route).json()["data"]["initialized"]
        assert submit({**OPEN, "password": "wrong"}).status_code == 401
        assert submit({**OPEN, "cash": 20000}).status_code == 422
        assert submit({**OPEN, "account": "REAL"}).status_code == 422
        assert submit({**OPEN, "reference": "NOT-SIM"}).status_code == 422
        assert submit(OPEN).status_code == 200
        scheduler.control(db, "pause", "pause", "emergency", "隔离演练", 0, "pause")
        assert submit({**BUY, "quantity": True}).status_code == 422
        assert submit({**BUY, "execution_id": None}).status_code == 422
        assert submit({**BUY, "price": "0"}).status_code == 422
        first = submit(BUY, "fill").json()["data"]
        assert first["projection"]["cash"] == "18123.00" and first["locked"]
        assert submit(BUY, "fill").json()["data"] == first
        assert submit({**BUY, "fee": "5.00", "at": "2024-03-05T02:00Z"}).json()["data"] == first
        assert submit({**BUY, "fee": "6"}).status_code == 409
        assert c.get(route, params={"as_of": "2024-03-05T00:00Z"}).status_code == 422
        assert (
            c.get(route, params={"as_of": "2024-04-03T10:00+08:00"}).json()["data"]["projection"][
                "sellable"
            ]
            == 100
        )
        check = {
            "kind": "RECONCILE",
            "cash": "18123",
            "frozen": "0",
            "quantity": 100,
            "sellable": 0,
            "fees": "5",
            "reference": "SIM-OK",
            "at": BUY["at"],
            "expected_version": 2,
            "reason": "逐项核对",
        }
        assert not submit(check).json()["data"]["locked"]
        assert scheduler.status(db)["paused"]
        assert pw not in "".join(db.iterdump())
        events = scheduler.events(db, 0, 50)
        updates = [e for e in events if e["resource_id"] == "sim-ledger"]
        assert len(updates) == 3 and "18123" not in str(updates) and "SIM-OK" not in str(updates)
        assert db.execute("SELECT count(*) FROM ledger_audit").fetchone()[0] == 3
    database.initialize(cfg.path)
    with closing(database.connect(cfg.path)) as db:
        assert ledger.snapshot(db)["projection"] == first["projection"]
        assert not ledger.snapshot(db)["locked"]


def test_failure_atomicity(tmp_path: Path) -> None:
    path = tmp_path / "isolated.db"
    database.initialize(path)
    with closing(database.connect(path)) as db:
        prior = ledger.apply(db, "open", OPEN, "trace")
        db.execute(
            "CREATE TEMP TRIGGER stop BEFORE INSERT ON ledger_audit BEGIN SELECT RAISE(ABORT,'fault'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            ledger.apply(db, "buy", BUY, "trace")
        assert ledger.snapshot(db) == prior and len(scheduler.events(db, 0, 50)) == 1
        db.execute("DROP TRIGGER temp.stop")
        assert ledger.apply(db, "buy", BUY, "trace")["version"] == 2
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE sim_ledger SET payload='{}'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM ledger_audit")
        assert not db.execute("PRAGMA foreign_key_check").fetchall()

import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from astra import database, scheduler, worker
from astra.api import BASE
from astra.maintenance import pressure
from astra.settings import Settings
from astra.web import create_app


def test_pressure_and_control(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = Settings(data_root=tmp_path)
    secret = secrets.token_hex(12)
    cfg.provision(secret)
    with (
        TestClient(create_app(cfg), base_url="http://127.0.0.1") as c,
        closing(database.connect(cfg.path)) as db,
    ):
        c.headers["Idempotency-Key"] = "login"
        c.headers["X-CSRF-Token"] = c.post(BASE + "/auth/login", json={"password": secret}).json()[
            "data"
        ]["csrf"]
        task = scheduler.enqueue(db, "key", {"question": "模拟压力"}, "trace")
        monkeypatch.setattr(pressure, "sample", lambda: pressure.policy(2 * 1024**3, 150 * 1024**2))
        assert not worker.tick(cfg.path)
        assert scheduler.get_task(db, task)["status"] == "ready"
        assert (
            c.get(BASE + "/system/overview").json()["data"]["memory_pressure"]["level"] == "protect"
        )
        c.headers["Idempotency-Key"] = "pause"
        assert c.post(
            BASE + "/system/pause",
            json={"scope": "emergency", "expected_version": 0, "reason": "压力演练"},
        ).json()["data"]["paused"]
        monkeypatch.setattr(pressure, "sample", lambda: pressure.policy(2 * 1024**3, 1024**3))
        assert not worker.tick(cfg.path)
        assert scheduler.status(db)["paused"]
        db.execute("UPDATE sessions SET expires=0")
        assert c.get(BASE + "/stream").status_code == 401
        assert c.get(BASE + "/system/overview").status_code == 401
    with closing(database.connect(cfg.path)) as db:
        db.execute("UPDATE queue_control SET emergency=0")
    with pytest.raises(ValueError, match="control replay mismatch"):
        create_app(cfg)


def test_write_contention(tmp_path: Path) -> None:
    path = tmp_path / "lock.db"
    database.initialize(path)
    with closing(database.connect(path)) as one, closing(database.connect(path)) as two:
        one.execute("BEGIN IMMEDIATE")
        two.execute("PRAGMA busy_timeout=10")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            scheduler.enqueue(two, "same", {"question": "锁竞争"}, "trace")
        one.rollback()
        task = scheduler.enqueue(two, "same", {"question": "锁竞争"}, "trace")
        assert scheduler.enqueue(one, "same", {"question": "锁竞争"}, "trace") == task
        assert len(scheduler.events(two, 0, 20)) == 1

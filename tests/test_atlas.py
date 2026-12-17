import secrets
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from astra import database, scheduler, worker
from astra.agent import model
from astra.api import BASE
from astra.atlas.memory import active, recall
from astra.settings import Settings
from astra.web import create_app


def test_cross_day_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "research.db"
    database.initialize(path)
    yesterday = datetime.now(UTC) - timedelta(days=1)
    with closing(database.connect(path)) as db, monkeypatch.context() as m:
        m.setattr(scheduler, "_now", lambda: yesterday)
        key = scheduler.enqueue(db, "old", {"question": "昨天的研究"}, "t")
        assert worker.tick(path)
        other = scheduler.enqueue(db, "pending", {"question": "未完成"}, "p")
        scheduler.claim(db, "frozen")
        scheduler.save_checkpoint(db, "frozen", other, {"stage": "tool_result"})
        scheduler.control(db, "pause", "pause", "research", "过夜", 0, "pause")
    database.initialize(path)
    with closing(database.connect(path)) as db:
        assert not recall(db, (yesterday - timedelta(seconds=1)).isoformat())["memories"]
        for days, layer in [(1, "SHORT"), (8, "MEDIUM"), (91, "LONG")]:
            cutoff = (yesterday + timedelta(days=days)).isoformat()
            state = recall(db, cutoff)
            assert state["memories"][0]["layer"] == layer
            assert state["intentions"][0]["task_id"] == key
            assert state["pending"] == [
                {"task_id": other, "status": "paused", "stage": "tool_result"}
            ]
        pointer = active(db, cutoff, 60)
        assert pointer == [{"task_id": key}]
        report = scheduler.get_task(db, pointer[0]["task_id"])["result"]
        assert state["memories"][0]["refs"] == report["source_ids"]
        assert report["evidence"][0]["source_id"] == "SIM-A-v2"
        assert not active(db, "2024-04-03T01:00Z")
        assert scheduler.status(db)["paused"]


def test_context_rebuilt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "memory.db"
    database.initialize(path)
    original = model.simulate
    inputs = []

    def capture(config, request):
        inputs.append(request["INTENTIONS"]["prior_research"])
        return original(config, request)

    monkeypatch.setattr(model, "simulate", capture)
    with closing(database.connect(path)) as db:
        first = scheduler.enqueue(db, "1", {"question": "无需携带原问题"}, "1")
        assert worker.tick(path)
        assert not any(inputs)
        inputs.clear()
        scheduler.enqueue(db, "2", {"question": "重建上下文"}, "2")
        assert worker.tick(path)
        assert inputs[0][0]["task_id"] == first and "无需携带原问题" not in str(inputs)
        inputs.clear()
        scheduler.enqueue(db, "3", {"question": "历史回放", "as_of": "2024-03-05T02:00Z"}, "3")
        assert worker.tick(path)
        assert not any(inputs)


def test_legacy_backfill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "legacy.db"
    with monkeypatch.context() as m:
        m.setattr(database, "MIGRATIONS", database.MIGRATIONS[:7])
        database.initialize(path)
        with closing(database.connect(path)) as db:
            key = scheduler.enqueue(db, "legacy", {"question": "旧报告"}, "trace")
            # The pre-0008 worker did not load ATLAS; run the old queue/agent contract.
            from astra.agent import run
            from astra.oracle.financials import evidence

            task = scheduler.claim(db, "legacy-owner")
            assert task
            result = run(
                key,
                task["question"],
                task["as_of"],
                None,
                lambda data: scheduler.save_checkpoint(db, "legacy-owner", key, data),
                lambda: scheduler.heartbeat(db, "legacy-owner", key),
                snapshot=lambda cutoff: evidence(db, cutoff),
            )
            assert scheduler.finish(db, "legacy-owner", key, result, None)
    with monkeypatch.context() as m:
        m.setattr(database, "capacity", lambda *args: False)
        with pytest.raises(RuntimeError, match="backup capacity"):
            database.initialize(path)
        with closing(database.connect(path)) as db:
            assert db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 7
    database.initialize(path)
    database.initialize(path)
    with closing(database.connect(path)) as db:
        assert [row[0] for row in db.execute("SELECT task_id FROM atlas_memories")] == [key]
        assert [row[0] for row in db.execute("SELECT task_id FROM atlas_intentions")] == [key]


def test_archive_rollback(tmp_path: Path) -> None:
    path = tmp_path / "failure.db"
    database.initialize(path)
    with closing(database.connect(path)) as db:
        key = scheduler.enqueue(db, "1", {"question": "回滚"}, "trace")
        scheduler.claim(db, "owner")
        db.execute(
            "CREATE TEMP TRIGGER failure BEFORE INSERT ON atlas_intentions BEGIN SELECT RAISE(ABORT,'failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="failure"):
            scheduler.finish(
                db,
                "owner",
                key,
                {"summary": "测试", "mode": "OFFLINE", "source_ids": [], "next_step": "待验证"},
                None,
            )
        assert scheduler.get_task(db, key)["status"] == "running"
        assert not db.execute("SELECT 1 FROM atlas_memories").fetchall()
        assert not db.execute(
            "SELECT 1 FROM runtime_events WHERE type='research.completed'"
        ).fetchall()


def test_frozen_research_and_capacity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = Settings(data_root=tmp_path)
    pw = secrets.token_hex(16)
    config.provision(pw)
    with TestClient(create_app(config), base_url="http://127.0.0.1") as c:
        assert c.get(BASE + "/memory").status_code == 401
        token = c.post(
            BASE + "/auth/login", headers={"Idempotency-Key": uuid4().hex}, json={"password": pw}
        ).json()["data"]["csrf"]
        c.headers["X-CSRF-Token"] = token
        c.headers["Idempotency-Key"] = "prior"
        assert c.get(BASE + "/system/resources").json()["data"]["limit_bytes"] == 5_000_000_000
        assert c.get(BASE + "/memory?as_of=2099-01-01T00:00Z").status_code == 422
        assert c.get(BASE + "/companies/SIM-A/profile?level=4").status_code == 422
        assert c.get(BASE + "/companies/SIM-Z/profile").status_code == 404
        body = {"question": "受配额控制"}
        url = c.post(BASE + "/research", json=body).json()["data"]["url"]
        blocked = {
            "used_bytes": 4_600_000_000,
            "free_bytes": 900_000_000,
            "complete": True,
            "limit_bytes": 5_000_000_000,
            "level": "ESSENTIAL",
        }
        monkeypatch.setattr(database, "resources", lambda path: blocked)
        assert c.post(BASE + "/research", json=body).json()["data"]["url"] == url
        c.headers["Idempotency-Key"] = "new"
        assert c.post(BASE + "/research", json=body).status_code == 503
        assert not worker.tick(config.path)
        assert c.get(url).json()["data"]["status"] == "ready"
        assert (
            c.post(
                BASE + "/system/pause",
                json={"scope": "emergency", "reason": "测试", "expected_version": 0},
            ).status_code
            == 200
        )

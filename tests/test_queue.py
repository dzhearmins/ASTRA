import multiprocessing as mp
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from astra import scheduler as q
from astra.database import connect, initialize


@pytest.fixture
def path(tmp_path: Path) -> Path:
    target = tmp_path / "offline.db"
    initialize(target)
    return target


def test_duplicate_and_competing_workers(path: Path) -> None:
    gate = Barrier(2)
    payload: q.Record = {
        "question": "测试问题",
        "as_of": None,
        "related_ids": [],
        "conversation_id": None,
    }

    def compete(owner: str) -> tuple[str, q.Record | None]:
        with closing(connect(path)) as db:
            gate.wait(timeout=10)
            task = q.enqueue(db, "same", payload, uuid4().hex)
            gate.wait(timeout=10)
            return task, q.claim(db, owner)

    with ThreadPoolExecutor(2) as pool:
        (a, first), (b, second) = pool.map(compete, [uuid4().hex, uuid4().hex])
    assert a == b and (first is None) != (second is None)
    with closing(connect(path)) as db:
        assert q.get_task(db, a)["as_of"].endswith("Z")
        with pytest.raises(q.Conflict):
            q.enqueue(db, "same", {**payload, "related_ids": ["other"]}, "new")
        assert [e["type"] for e in q.events(db, 0, 5)] == ["research.ready", "research.running"]


def test_paused_restart_layered_resume_and_late_reply(path: Path) -> None:
    with closing(connect(path)) as db:
        task = q.enqueue(db, "a", {"question": "private"}, "request")
        assert q.claim(db, "old")
        assert q.save_checkpoint(db, "old", task, {"stage": "evidence"})
        paused = q.control(db, "b", "pause", "research", "private", 0, "trace")
        assert q.get_task(db, task)["status"] == "paused"
        assert not q.finish(db, "old", task, {}, None)
    initialize(path)
    with closing(connect(path)) as db:
        assert q.status(db) == paused and paused["paused"]
        assert q.claim(db, "worker") is None
        assert q.enqueue(db, "a", {"question": "private"}, "retry") == task
        with pytest.raises(q.Conflict):
            q.enqueue(db, "new", {"question": "new"}, "trace")
        with pytest.raises(q.Conflict):
            q.control(db, "b", "pause", "research", "different", 0, "trace")
        with pytest.raises(q.Conflict):
            q.control(db, "c", "resume", "research", "stale", 0, "trace")
        q.control(db, "d", "pause", "emergency", "private", 1, "trace")
        assert q.control(db, "b", "pause", "research", "private", 0, "retry") == paused
        assert q.control(db, "e", "resume", "research", "ok", 2, "trace")["scopes"] == ["emergency"]
        assert q.claim(db, "another") is None
        assert not q.control(db, "f", "resume", "emergency", "ok", 3, "trace")["paused"]
        resumed = q.claim(db, "new")
        assert resumed and resumed["checkpoint"] == {"stage": "evidence"}
        cursor = q.status(db)["event_cursor"]
        assert not q.heartbeat(db, "old", task)
        assert not q.save_checkpoint(db, "old", task, {"stage": "late"})
        assert not q.finish(db, "old", task, {}, None)
        assert q.events(db, cursor, 10) == []
        assert q.finish(db, "new", task, {"summary": "private"}, None)
        assert not q.finish(db, "new", task, None, "late")
        assert q.get_task(db, task)["result"] == {"summary": "private"}
        assert "private" not in str(q.events(db, 0, 100))
        assert db.execute("SELECT count(*) FROM queue_control_audit").fetchone()[0] == 4


def _crash(path: Path) -> None:
    db = connect(path)
    assert q.claim(db, "lost", 10)
    db.execute("BEGIN IMMEDIATE")
    db.execute("UPDATE tasks SET checkpoint='{}'")
    os._exit(17)


def test_worker_exit_and_expired_lease(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with closing(connect(path)) as db:
        task = q.enqueue(db, "a", {"question": "test"}, "trace")
    child = mp.get_context("spawn").Process(target=_crash, args=(path,))
    child.start()
    child.join(20)
    if child.is_alive():
        child.kill()
        child.join()
    assert child.exitcode == 17
    with closing(connect(path)) as db:
        assert q.get_task(db, task)["checkpoint"] is None
        now = datetime.now(UTC) + timedelta(seconds=20)
        monkeypatch.setattr(q, "_now", lambda: now)
        assert q.claim(db, "next") is None
        assert q.get_task(db, task)["status"] == "review_required"
        assert not q.finish(db, "lost", task, {}, None)
        q.control(db, "b", "pause", "emergency", "stop", 0, "trace")
        q.control(db, "c", "resume", "emergency", "ok", 1, "trace")
        assert q.claim(db, "next") is None


def test_heartbeat_and_expiry_during_pause(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    monkeypatch.setattr(q, "_now", lambda: now)
    with closing(connect(path)) as db:
        task = q.enqueue(db, "a", {"question": "test"}, "trace")
        assert q.claim(db, "owner", 10)
        now += timedelta(seconds=8)
        assert q.heartbeat(db, "owner", task)
        now += timedelta(seconds=8)
        assert q.save_checkpoint(db, "owner", task, {"stage": "test"})
        now += timedelta(seconds=2)
        q.control(db, "b", "pause", "research", "stop", 0, "trace")
        assert q.get_task(db, task)["status"] == "review_required"
        assert not q.heartbeat(db, "owner", task)


def test_outbox_failure_rolls_back_domain_and_idempotency(path: Path) -> None:
    with closing(connect(path)) as db:
        db.execute(
            "CREATE TEMP TRIGGER fail BEFORE INSERT ON runtime_events BEGIN SELECT RAISE(ABORT,'stop'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            q.enqueue(db, "a", {"question": "test"}, "trace")
        assert not db.in_transaction
        assert q.list_tasks(db, 10, None) == []
        db.execute("DROP TRIGGER temp.fail")
        assert q.enqueue(db, "a", {"question": "changed"}, "trace")


def test_cursor_replay_pagination_and_failure(path: Path) -> None:
    with closing(connect(path)) as db:
        body = {"question": "test", "as_of": "2026-01-01T08:00:00+08:00"}
        a, b, c = [q.enqueue(db, key, body, "trace") for key in "abc"]
        assert q.get_task(db, a)["as_of"] == "2026-01-01T00:00:00.000000Z"
        assert [t["task_id"] for t in q.list_tasks(db, 2, None)] == [c, b]
        assert q.list_tasks(db, 2, b) == [q.get_task(db, a)]
        with pytest.raises(KeyError):
            q.list_tasks(db, 1, "unknown")
        assert q.claim(db, "one") == q.get_task(db, a)
        assert q.finish(db, "one", a, None, "invalid")
        assert q.get_task(db, a)["status"] == "failed"
        page = q.events(db, 0, 2)
    with closing(connect(path)) as db:
        all_events = page + q.events(db, page[-1]["id"], 10)
        assert all_events == q.events(db, 0, 10)
        assert [e["id"] for e in all_events] == list(range(1, 6))
        assert q.events(db, 100, 1)[0]["type"] == "resync"

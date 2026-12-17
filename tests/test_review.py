import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest

from astra import scheduler as q
from astra.database import connect, initialize


@pytest.fixture
def expired(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str, int]:
    path = tmp_path / "offline.db"
    initialize(path)
    now = datetime.now(UTC)
    monkeypatch.setattr(q, "_now", lambda: now)
    with closing(connect(path)) as db:
        task = q.enqueue(db, "request", {"question": "离线测试"}, "enqueue")
        assert q.claim(db, "lost", 1)
        assert q.save_checkpoint(db, "lost", task, {"stage": "evidence"})
        now += timedelta(seconds=2)
        assert q.claim(db, "next") is None
        record = q.get_task(db, task)
        assert record["status"] == "review_required"
        return path, task, record["version"]


def test_review_restart_and_replay(expired: tuple[Path, str, int]) -> None:
    path, task, version = expired
    with closing(connect(path)) as db:
        cursor = q.status(db)["event_cursor"]
        response = q.review(db, "key", task, "private", version, "review")
        assert response == {"task_id": task, "status": "ready", "version": version + 1}
        (event,) = q.events(db, cursor, 10)
        assert event["type"] == "research.ready" and event["trace_id"] == "review"
        assert event["resource_id"] == task and event["version"] == version + 1
        assert "private" not in str(event)
    initialize(path)
    with closing(connect(path)) as db:
        resumed = q.claim(db, "fresh")
        assert resumed and resumed["checkpoint"] == {"stage": "evidence"}
        assert not q.finish(db, "lost", task, {}, None)
        assert q.finish(db, "fresh", task, {}, None)
        assert q.review(db, "key", task, "private", version, "retry") == response
        assert q.get_task(db, task)["status"] == "completed"
        for other_task, reason in [(task, "other"), ("other", "private")]:
            with pytest.raises(q.Conflict):
                q.review(db, "key", other_task, reason, version, "retry")
        with pytest.raises(q.Conflict):
            q.review(db, "new", task, "private", q.get_task(db, task)["version"], "trace")
        (audit,) = db.execute("SELECT * FROM queue_review_audit")
        assert dict(audit) == {
            "task_id": task,
            "version": version + 1,
            "reason": "private",
            "command_key": "key",
        }


def test_review_rejects_invalid_or_locked(expired: tuple[Path, str, int]) -> None:
    path, task, version = expired
    with closing(connect(path)) as db:
        with pytest.raises(KeyError):
            q.review(db, "key", "missing", "verified", version, "trace")
        with pytest.raises(ValueError, match="reason"):
            q.review(db, "key", task, "  ", version, "trace")
        with pytest.raises(q.Conflict):
            q.review(db, "key", task, "verified", version - 1, "trace")
        for i, scope in enumerate(("research", "emergency")):
            q.control(db, scope, "pause", scope, "stop", i * 2, "trace")
            with pytest.raises(q.Conflict):
                q.review(db, "key", task, "verified", version, "trace")
            q.control(db, scope, "resume", scope, "ok", i * 2 + 1, "trace")
        assert q.get_task(db, task)["status"] == "review_required"
        assert not db.execute("SELECT 1 FROM queue_review_audit").fetchone()
        assert q.review(db, "key", task, "verified", version, "trace")["status"] == "ready"


def test_review_audit_rollback(expired: tuple[Path, str, int]) -> None:
    path, task, version = expired
    with closing(connect(path)) as db:
        cursor = q.status(db)["event_cursor"]
        db.execute(
            "CREATE TEMP TRIGGER fail BEFORE INSERT ON queue_review_audit BEGIN SELECT RAISE(ABORT,'stop'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            q.review(db, "key", task, "verified", version, "trace")
        assert q.events(db, cursor, 10) == []
        assert q.get_task(db, task)["status"] == "review_required"
        db.execute("DROP TRIGGER temp.fail")
        assert q.review(db, "key", task, "again", version, "trace")["status"] == "ready"


def test_competing_reviews(expired: tuple[Path, str, int]) -> None:
    path, task, version = expired
    gate = Barrier(2)

    def attempt(key: str) -> bool:
        with closing(connect(path)) as db:
            gate.wait(10)
            try:
                q.review(db, key, task, "verified", version, "trace")
            except q.Conflict:
                return False
            return True

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, ["first", "second"])) == 1
    with closing(connect(path)) as db:
        assert db.execute("SELECT count(*) FROM queue_review_audit").fetchone()[0] == 1
        assert q.get_task(db, task)["version"] == version + 1

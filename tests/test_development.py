import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

from astra import scheduler as q
from astra.database import ROOT, connect
from astra.research import development as dev

PRIVATE = "private <script>alert(1)</script> [link](https://invalid.test)"


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    # This feature depends only on tasks and runtime_events, never the projects schema.
    with closing(connect(tmp_path / "offline.db")) as conn:
        for name in ("0001_queue.sql", "0010_development.sql"):
            conn.executescript((ROOT / "migrations" / name).read_text(encoding="utf-8"))
        yield conn


def completed(db: sqlite3.Connection) -> str:
    owner = uuid4().hex
    task = q.enqueue(db, owner, {"question": PRIVATE}, owner)
    assert q.claim(db, owner)
    assert q.finish(db, owner, task, {"summary": PRIVATE}, None)
    return task


def propose(db: sqlite3.Connection, task: str) -> str:
    db.execute("BEGIN IMMEDIATE")
    with db:
        return dev.propose(db, task)


def test_caller_transaction_and_dedup(db: sqlite3.Connection) -> None:
    task = completed(db)
    cursor = q.status(db)["event_cursor"]
    with pytest.raises(RuntimeError):
        dev.propose(db, task)
    db.execute("BEGIN IMMEDIATE")
    first = dev.propose(db, task)
    assert dev.propose(db, task) == first
    assert db.in_transaction
    db.rollback()
    assert dev.listing(db) == [] and q.events(db, cursor, 10) == []
    rid = propose(db, task)
    assert propose(db, task) == rid
    other = completed(db)
    assert propose(db, other) == rid
    (item,) = dev.listing(db)
    assert item["task_ids"] == [task, other] and item["count"] == item["version"] == 2
    assert item["status"] == "pending" and "现金流" in item["title"]
    assert all(item[k] for k in ("description", "value", "acceptance"))
    events = [e for e in q.events(db, cursor, 20) if e["resource_id"] == rid]
    assert [e["version"] for e in events] == [1, 2]
    assert all(e["type"] == "development.proposed" for e in events)


@pytest.mark.parametrize(("action", "status"), [("accept", "accepted"), ("reject", "rejected")])
def test_review_idempotent_and_safe_export(
    db: sqlite3.Connection, action: str, status: str
) -> None:
    task = completed(db)
    rid = propose(db, task)
    with pytest.raises(q.Conflict):
        dev.review(db, "key", rid, action, PRIVATE, 0, "trace")
    response = dev.review(db, "key", rid, action, PRIVATE, 1, "trace")
    assert response["version"] == 2 and response["status"] == status
    other = completed(db)
    assert propose(db, other) == rid
    assert dev.review(db, "key", rid, action, PRIVATE, 1, "retry") == response
    for k, reason, version in [("key", "other", 1), ("key", PRIVATE, 3), ("new", PRIVATE, 3)]:
        with pytest.raises(q.Conflict):
            dev.review(db, k, rid, action, reason, version, "trace")
    (item,) = dev.listing(db)
    assert item["version"] == 3 and item["status"] == status
    assert db.execute("SELECT reason FROM development_reviews").fetchone()[0] == PRIVATE
    events = q.events(db, 0, 50)
    assert sum(e["type"] == "development." + status for e in events) == 1
    markdown = dev.markdown(db, rid)
    assert all(
        value in markdown for value in (task, other, rid, "2 次", "现金流", "验收", "OFFLINE")
    )
    assert "private" not in markdown + str(events) + str(item)
    assert "<script>" not in markdown and "https:" not in markdown


def test_errors_and_atomic_audit(db: sqlite3.Connection) -> None:
    with pytest.raises(KeyError):
        dev.markdown(db, "unknown")
    with pytest.raises(KeyError):
        dev.review(db, "key", "unknown", "accept", "ok", 1, "trace")
    with pytest.raises(KeyError):
        propose(db, "unknown")
    task = q.enqueue(db, "new", {"question": "test"}, "trace")
    with pytest.raises(q.Conflict):
        propose(db, task)
    assert q.claim(db, "owner") and q.finish(db, "owner", task, {}, None)
    rid = propose(db, task)
    for action, reason in [("run", "ok"), ("accept", "   ")]:
        with pytest.raises(ValueError):
            dev.review(db, "key", rid, action, reason, 1, "trace")
    cursor = q.status(db)["event_cursor"]
    db.execute(
        "CREATE TEMP TRIGGER fail BEFORE INSERT ON development_reviews BEGIN SELECT RAISE(ABORT,'failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        dev.review(db, "key", rid, "accept", "ok", 1, "trace")
    assert not db.in_transaction and q.events(db, cursor, 5) == []
    assert dev.listing(db)[0]["status"] == "pending"
    db.execute("DROP TRIGGER temp.fail")
    assert dev.review(db, "key", rid, "reject", "new", 1, "trace")["status"] == "rejected"

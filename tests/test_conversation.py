import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest

from astra import scheduler as q
from astra.database import connect, initialize
from astra.notifications import conversation as chat


@pytest.fixture
def path(tmp_path: Path) -> Path:
    target = tmp_path / "offline.db"
    initialize(target)
    return target


def test_duplicate_race_and_response(path: Path) -> None:
    gate = Barrier(2)

    def attempt(trace: str) -> dict[str, str]:
        with closing(connect(path)) as db:
            gate.wait(timeout=10)
            return chat.send(db, "same", "/pause", None, trace)

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(attempt, ["one", "two"])
    assert first == second
    task = first["task_id"]
    with closing(connect(path)) as db:
        assert not q.status(db)["paused"]
        assert len(q.list_tasks(db, 10, None)) == 1
        (human,) = chat.listing(db)
        assert human["status"] == "ready" and human["message_id"] == first["message_id"]
        assert human["channel"] == "web" and human["text"] == "/pause"
        assert human["reply_to"] is None and human["conversation_id"] == chat.MAIN
        assert q.claim(db, "runner") and chat.listing(db)[0]["status"] == "running"
        assert q.finish(db, "runner", task, {"summary": "公开" * 200, "reasoning": "hidden"}, None)
        assert not q.finish(db, "runner", task, {}, None)
    with closing(connect(path)) as db:
        original, answer = chat.listing(db)
        assert original["status"] == answer["status"] == "completed"
        assert answer["channel"] == "astra" and answer["reply_to"] == original["message_id"]
        assert answer["task_id"] == task and answer["conversation_id"] == chat.MAIN
        assert "公开" in answer["text"] and len(answer["text"]) < 320
        assert "hidden" not in str(answer) and "/pause" not in str(q.events(db, 0, 10))
        follow = chat.send(db, "follow", "继续", answer["message_id"], "trace")
        assert chat.listing(db)[-1]["reply_to"] == answer["message_id"]
        row = db.execute(
            "SELECT related_ids FROM tasks WHERE task_id=?", (follow["task_id"],)
        ).fetchone()
        assert json.loads(row[0]) == [task]
        with pytest.raises(q.Conflict):
            chat.send(db, "follow", "继续", None, "trace")
        with pytest.raises(q.Conflict):
            chat.send(db, "same", "changed", None, "trace")


def test_validation_and_pause(path: Path) -> None:
    with closing(connect(path)) as db:
        for text in ("", "  ", "a" * 501, "a\x00b"):
            with pytest.raises(ValueError):
                chat.send(db, "key", text, None, "trace")
        with pytest.raises(KeyError):
            chat.send(db, "key", "message", "missing", "trace")
        with pytest.raises(RuntimeError):
            chat.insert_message(db, "key", "message", None, "trace")
        assert not chat.listing(db) and not q.events(db, 0, 10)
        first = chat.send(db, "key", "message", None, "trace")
        assert q.claim(db, "worker")
        q.control(db, "pause", "pause", "research", "stop", 0, "trace")
        assert chat.send(db, "key", "message", None, "other") == first
        with pytest.raises(q.Conflict):
            chat.send(db, "new", "new", None, "trace")
        assert not q.finish(db, "worker", first["task_id"], {}, None)
        assert len(chat.listing(db)) == 1 and chat.listing(db)[0]["status"] == "paused"


def test_failure_and_non_chat_task(path: Path) -> None:
    with closing(connect(path)) as db:
        other = q.enqueue(db, "other", {"question": "plain", "conversation_id": chat.MAIN}, "trace")
        assert q.claim(db, "first") and q.finish(db, "first", other, {}, None)
        assert chat.listing(db) == []
        sent = chat.send(db, "send", "question", None, "trace")
        assert q.claim(db, "second") and q.finish(
            db, "second", sent["task_id"], None, "private failure"
        )
        human, answer = chat.listing(db)
        assert human["status"] == answer["status"] == "failed"
        assert "private" not in answer["text"] and "未完成" in answer["text"]


def test_atomic_failures(path: Path) -> None:
    with closing(connect(path)) as db:
        db.execute(
            "CREATE TEMP TRIGGER fail BEFORE INSERT ON conversation_messages BEGIN SELECT RAISE(ABORT,'stop'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            chat.send(db, "key", "message", None, "trace")
        assert not db.in_transaction and not q.list_tasks(db, 10, None) and not q.events(db, 0, 10)
        db.execute("DROP TRIGGER temp.fail")
        sent = chat.send(db, "key", "message", None, "trace")
        assert q.claim(db, "runner")
        cursor = q.status(db)["event_cursor"]
        db.execute(
            "CREATE TEMP TRIGGER fail BEFORE INSERT ON conversation_messages BEGIN SELECT RAISE(ABORT,'stop'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            q.finish(db, "runner", sent["task_id"], {}, None)
        assert q.events(db, cursor, 10) == [] and chat.listing(db)[0]["status"] == "running"
        db.execute("DROP TRIGGER temp.fail")
        assert q.finish(db, "runner", sent["task_id"], {}, None)
        assert len(chat.listing(db)) == 2


def test_last_fifty_in_order(path: Path) -> None:
    with closing(connect(path)) as db:
        for i in range(55):
            chat.send(db, str(i), str(i), None, "trace")
        assert [row["text"] for row in chat.listing(db)] == [str(i) for i in range(5, 55)]

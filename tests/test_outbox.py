import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Barrier

import pytest

from astra.database import ROOT, connect
from astra.notifications import outbox as box
from astra.scheduler import Conflict

NOW = "2024-03-05T02:00:00.000000Z"
ONE = "2024-03-05T02:00:01.000000Z"
TWO = "2024-03-05T02:00:02.000000Z"
THREE = "2024-03-05T02:00:03.000000Z"


@pytest.fixture
def path(tmp_path: Path) -> Path:
    target = tmp_path / "offline.db"
    with closing(connect(target)) as db:
        db.executescript((ROOT / "migrations/0016_outbox.sql").read_text(encoding="utf-8"))
    return target


@contextmanager
def write(db: sqlite3.Connection) -> Iterator[None]:
    db.execute("BEGIN IMMEDIATE")
    with db:
        yield


def test_idempotency_reconnect_and_ack(path: Path) -> None:
    with closing(connect(path)) as db:
        with write(db):
            delivery = box.enqueue(db, "key", "receipt", "已接收", "/astra/", None)
            assert delivery == box.enqueue(db, "key", "receipt", "已接收", "/astra/", None)
            with pytest.raises(Conflict):
                box.enqueue(db, "key", "receipt", "已完成", "/astra/", None)
            with pytest.raises(Conflict):
                box.ack(db, delivery, 1, NOW)
        assert not box.pump(db, NOW, "offline")
        assert box.listing(db)[0]["attempts"] == 0
    with closing(connect(path)) as db:
        assert box.pump(db, ONE)
        assert not box.pump(db, TWO)
        (sent,) = box.listing(db)
        assert sent["status"] == "sent" and sent["attempts"] == 1 and sent["version"] == 2
        with write(db):
            with pytest.raises(Conflict):
                box.ack(db, delivery, 1, TWO)
            with pytest.raises(KeyError):
                box.ack(db, "unknown", 2, TWO)
            box.ack(db, delivery, 2, TWO)
            with pytest.raises(Conflict):
                box.ack(db, delivery, 3, TWO)
            assert box.enqueue(db, "key", "receipt", "已接收", "/astra/", None) == delivery
        assert box.listing(db)[0]["status"] == "acknowledged"


def test_retry_unknown_and_fairness(path: Path) -> None:
    with closing(connect(path)) as db:
        with write(db):
            box.enqueue(db, "retry", "notice", "测试", "/astra/trades", None)
            unknown = box.enqueue(
                db, "other", "result", "测试", "/astra/research/" + "a" * 32, None
            )
        assert box.pump(db, NOW, "error")
        assert box.pump(db, NOW, "unknown")
        assert not box.pump(db, NOW)
        assert box.pump(db, ONE, "error")
        assert not box.pump(db, TWO)
    with closing(connect(path)) as db:
        assert box.pump(db, THREE, "error")
        assert not box.pump(db, THREE)
        uncertain, exhausted = box.listing(db)
        assert uncertain["status"] == "unknown" and uncertain["attempts"] == 1
        assert exhausted["status"] == "failed" and exhausted["attempts"] == 3
        with write(db), pytest.raises(Conflict):
            box.ack(db, unknown, 2, THREE)


def test_proposal_expiry_and_same_transaction_guard(path: Path) -> None:
    with closing(connect(path)) as db:
        with write(db):
            for key in ("guarded", "sent", "retry", "disconnected"):
                box.enqueue(db, key, "proposal", "仅模拟", "/astra/trades", TWO)
        _, _, sent, guarded = box.listing(db)

        def valid(delivery_id: str) -> bool:
            assert db.in_transaction
            return delivery_id != str(guarded["delivery_id"])

        assert box.pump(db, NOW, valid=valid)
        assert box.listing(db)[-1]["status"] == "expired"
        assert box.pump(db, NOW, valid=valid)
        assert box.pump(db, ONE, "error", valid=valid)
        with write(db), pytest.raises(Conflict):
            box.ack(db, sent["delivery_id"], 2, TWO)
        for _ in range(3):
            assert box.pump(db, TWO, "offline")
        assert not box.pump(db, THREE)
        assert [r["attempts"] for r in box.listing(db)] == [0, 1, 1, 0]
        assert all(r["status"] == "expired" for r in box.listing(db))


def test_caller_rollback_and_guard_error(path: Path) -> None:
    with closing(connect(path)) as db:
        with pytest.raises(RuntimeError):
            box.enqueue(db, "key", "notice", "msg", "/astra/", None)
        with pytest.raises(RuntimeError):
            box.ack(db, "id", 1, NOW)
        with pytest.raises(RuntimeError), write(db):
            box.enqueue(db, "key", "notice", "msg", "/astra/", None)
            raise RuntimeError
        assert box.listing(db) == []
        with write(db):
            delivery = box.enqueue(db, "key", "proposal", "msg", "/astra/", TWO)

        def fail(_: str) -> bool:
            raise RuntimeError

        with pytest.raises(RuntimeError):
            box.pump(db, NOW, valid=fail)
        assert not db.in_transaction and box.listing(db)[0]["attempts"] == 0
        assert box.pump(db, NOW, valid=lambda _: True)
        with pytest.raises(RuntimeError), write(db):
            box.ack(db, delivery, 2, ONE)
            raise RuntimeError
        assert box.listing(db)[0]["status"] == "sent"


def test_link_and_clock_validation(path: Path) -> None:
    with closing(connect(path)) as db:
        with write(db):
            for link in (
                "https://invalid.test/",
                "//astra/",
                "/astra/trades?x",
                "/astra/../",
                "/astra/research/" + "F" * 32,
                "/astra/\n",
            ):
                with pytest.raises(ValueError):
                    box.enqueue(db, "key", "receipt", "msg", link, None)
            for kind, expiry in (
                ("action", None),
                ("proposal", None),
                ("proposal", "2024-03-05"),
                ("proposal", "2024-03-05T02:00:00Z"),
            ):
                with pytest.raises(ValueError):
                    box.enqueue(db, "key", kind, "msg", "/astra/", expiry)
            for i in range(51):
                box.enqueue(db, str(i), "notice", str(i), "/astra/", None)
        assert [row["text"] for row in box.listing(db)] == [str(i) for i in range(50, 0, -1)]
        with pytest.raises(ValueError):
            box.pump(db, NOW, "other")


def test_two_workers_only_one_attempt(path: Path) -> None:
    gate = Barrier(2)
    with closing(connect(path)) as db, write(db):
        box.enqueue(db, "key", "receipt", "msg", "/astra/", None)

    def attempt(_: int) -> bool:
        with closing(connect(path)) as db:
            gate.wait(timeout=10)
            return box.pump(db, NOW)

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, range(2))) == 1
    with closing(connect(path)) as db:
        assert box.listing(db)[0]["attempts"] == 1

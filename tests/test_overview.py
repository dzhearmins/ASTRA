import json
import sqlite3
import sys
import time
from collections.abc import Iterator
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from astra import database
from astra.agent.assignments import configure
from astra.monitoring import overview
from astra.portfolio import ledger


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    monkeypatch.setattr(database, "MIGRATIONS", database.MIGRATIONS[:13])
    path = tmp_path / "test.sqlite"
    database.initialize(path)
    with closing(database.connect(path)) as connection:
        yield connection


def test_read_only_empty_and_current_process(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA query_only=ON")
    data = overview.build(db)
    assert data["worker_at"] is None and data["queue"] == {}
    assert data["risk_lock"] == "NONE" and not data["activity"]
    assert data["account"]["locked"] and not data["account"]["initialized"]
    assert data["account"]["cash"] is None and data["account"]["equity"] is None
    assert data["cost"] == {
        "estimated": None,
        "unknown": 0,
        "calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
    }
    assert Decimal(data["process"]["cpu_seconds"]) >= 0
    if sys.platform in ("win32", "linux"):
        assert data["process"]["rss_bytes"] > 0
    assert all(s["status"] != "HEALTHY" for s in data["sources"])


def test_unavailable_gauges(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> int:
        raise OSError

    monkeypatch.setattr(overview, "_rss", unavailable)
    monkeypatch.setattr(time, "process_time_ns", unavailable)
    assert overview._process() == {"cpu_seconds": None, "rss_bytes": None}


def test_heartbeat_activity_models_and_redaction(db: sqlite3.Connection) -> None:
    db.execute("INSERT INTO worker_health VALUES(1,1704067200.25)")
    db.execute("UPDATE sim_guardian SET risk_lock='FREEZE'")
    for version in range(1, 24):
        configure(
            db,
            str(version),
            "offline-research-v1",
            "1.2",
            "private reason",
            version,
            "private trace",
        )
    data = overview.build(db)
    assert data["worker_at"] == "2024-01-01T00:00:00.250000Z"
    assert data["risk_lock"] == "FREEZE"
    assert [m["version"] for m in data["models"]] == list(range(24, 14, -1))
    assert [e["id"] for e in data["activity"]] == list(range(23, 3, -1))
    assert "private" not in str(data)


def task(db: sqlite3.Connection, key: str, cost: dict[str, Any], completed: bool) -> None:
    body = json.dumps({"cost": cost, "records": ["private document"]})
    db.execute(
        """INSERT INTO tasks(task_id,created_at,trace_id,question,as_of,related_ids,status,checkpoint,result)
                VALUES(?,'2024-03-01','private trace','private question','2024-03-01','[]',?,?,?)""",
        (key, "completed" if completed else "paused", body, body if completed else None),
    )


def test_count_only_latest_checkpoint_and_known_cost(db: sqlite3.Connection) -> None:
    call = {"input_tokens": 101, "output_tokens": 11}
    task(db, "a", {"status": "estimated", "amount": "0.000000000001", "calls": [call, call]}, True)
    task(db, "b", {"status": "estimated", "amount": "0.23", "calls": [call]}, False)
    task(
        db,
        "c",
        {
            "status": "unknown",
            "amount": None,
            "calls": [{"input_tokens": 5, "output_tokens": None}],
        },
        False,
    )
    task(db, "d", {"status": "unknown", "calls": []}, False)
    data = overview.build(db)
    assert data["cost"] == {
        "calls": 4,
        "estimated": "0.230000000001",
        "unknown": 1,
        "input_tokens": 308,
        "output_tokens": 33,
    }
    assert data["queue"] == {"completed": 1, "paused": 3}
    assert "private" not in str(data)
    assert overview.build(db)["cost"] == data["cost"]


def test_bad_checkpoint_not_free(db: sqlite3.Connection) -> None:
    task(
        db,
        "a",
        {
            "status": "estimated",
            "amount": "NaN",
            "calls": [{"input_tokens": 1, "output_tokens": 1}],
        },
        True,
    )
    task(db, "b", {}, False)
    db.execute("UPDATE tasks SET checkpoint='invalid' WHERE task_id='b'")
    cost = overview.build(db)["cost"]
    assert cost["estimated"] is None and cost["unknown"] == 2


@pytest.mark.parametrize(
    ("at", "quantity", "market_value", "equity"),
    [
        ("2024-03-05T02:00Z", 100, "1200.00", "2200.01"),
        ("2024-04-03T02:00Z", 100, "1275.00", "2275.01"),
        ("2024-03-05T02:01Z", 100, None, None),
        ("2024-03-05T01:59Z", 100, None, None),
        ("2024-03-05T01:59Z", 0, "0.00", "1000.01"),
    ],
)
def test_account_at_ledger_time(
    db: sqlite3.Connection, at: str, quantity: int, market_value: str | None, equity: str | None
) -> None:
    ledger.apply(
        db,
        "open",
        {
            "kind": "OPEN",
            "at": at,
            "expected_version": 0,
            "cash": "1000.01",
            "frozen": "100",
            "quantity": quantity,
            "sellable": quantity,
            "cost": "0",
            "reference": "SIM-PRIVATE",
        },
        "private trace",
    )
    data = overview.build(db)
    account = data["account"]
    assert account["locked"] and account["valuation_reason"]
    assert account["cash"] == "1000.01" and account["quantity"] == quantity
    assert account["market_value"] == market_value and account["equity"] == equity
    assert "SIM-PRIVATE" not in str(data) and "private trace" not in str(data)

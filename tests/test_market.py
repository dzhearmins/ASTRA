import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from astra.database import connect, initialize
from astra.oracle.market import overview


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    path = tmp_path / "sim.sqlite"
    initialize(path)
    with closing(connect(path)) as connection:
        yield connection


def test_historical_universe(db: sqlite3.Connection) -> None:
    assert overview(db, "2023-12-01T02:00Z")["securities"] == []
    march = overview(db, "2024-03-05T10:00+08:00")
    assert march["as_of"] == "2024-03-05T02:00:00.000000Z"
    assert march["phase"] == "OPEN"
    a, b, c = march["securities"]
    assert (a["name"], a["price"], a["unit"]) == ("模拟甲", "12.00", "元/股")
    assert b["status"] == "SUSPENDED" and b["price"] is None and b["freshness"] == "UNAVAILABLE"
    assert c["price"] == "8.05" and c["status"] == "ACTIVE"
    assert overview(db, "2024-04-02T01:30:59Z")["securities"][0]["name"] == "模拟甲"
    later = overview(db, "2024-04-03T02:00Z")["securities"]
    assert [s["security_id"] for s in later] == ["SIM-A-1", "SIM-B-1", "SIM-C-1"]
    assert [s["company_id"] for s in later] == ["SIM-A", "SIM-B", "SIM-C"]
    assert later[0]["name"] != a["name"] and later[0]["price"] == "12.75"
    assert later[1]["status"] == "ACTIVE" and later[1]["price"] == "9.00"
    assert later[2]["status"] == "DELISTED" and later[2]["price"] is None


@pytest.mark.parametrize(
    ("local", "phase"),
    [
        ("04-03T09:29:59", "CLOSED"),
        ("04-03T09:30", "OPEN"),
        ("04-03T11:30", "LUNCH"),
        ("03-05T12:00", "LUNCH"),
        ("04-03T13:00", "OPEN"),
        ("04-03T15:00", "CLOSED"),
        ("04-04T00:01", "HOLIDAY"),
        ("04-04T10:00", "HOLIDAY"),
        ("04-08T10:00", "UNKNOWN"),
    ],
)
def test_calendar_never_infers_open(db: sqlite3.Connection, local: str, phase: str) -> None:
    data = overview(db, f"2024-{local}+08:00")
    assert data["trade_date"] == f"2024-{local[:5]}" and data["phase"] == phase
    assert all(s["price"] is None and s["freshness"] != "HEALTHY" for s in data["securities"])
    assert all(s["status"] != "HEALTHY" for s in data["sources"])


def test_quote_revision_age_and_late_fetch(db: sqlite3.Connection) -> None:
    before = overview(db, "2024-04-03T01:59:49Z")
    assert all(s["observed_at"] is None for s in before["securities"])
    assert overview(db, "2024-04-03T02:00:09Z")["securities"][1]["price"] == "9.00"
    assert overview(db, "2024-04-03T02:00:10Z")["securities"][1]["price"] == "9.01"
    stale = overview(db, "2024-04-03T02:00:41Z")
    assert stale["securities"][1]["freshness"] == "STALE"
    assert stale["securities"][1]["price"] is None
    assert {s["source_id"]: s["status"] for s in stale["sources"]} == {
        "SIM-QUOTES": "STALE",
        "SIM-EMPTY": "UNAVAILABLE",
        "SIM-EXTERNAL": "DISABLED",
        "SIM-CONFLICT": "CONFLICT",
    }
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE sim_sources SET enabled=1 WHERE external=1")


def test_source_failure_invalidates_quote(db: sqlite3.Connection) -> None:
    db.execute(
        "INSERT INTO sim_source_status VALUES ('SIM-QUOTES','2024-04-03T02:00:01.000000Z','CONFLICT','模拟冲突')"
    )
    assert overview(db, "2024-04-03T02:00Z")["securities"][0]["price"] == "12.75"
    after = overview(db, "2024-04-03T02:00:01Z")["securities"][0]
    assert after["freshness"] == "CONFLICT" and after["price"] is None


def test_daily_units_and_constraints(db: sqlite3.Connection) -> None:
    row = db.execute(
        "SELECT close_fen,volume_shares,turnover_fen FROM sim_daily_unadjusted WHERE trade_date='2024-03-05'"
    ).fetchone()
    assert tuple(row) == (1210, 20000, 24000000)
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE sim_daily_unadjusted SET volume_shares=1.5")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE sim_quotes SET available_at=observed_at")


@pytest.mark.parametrize("invalid", ["2024-04-03T10:00", "2999-04-03T10:00Z"])
def test_invalid_cutoff(db: sqlite3.Connection, invalid: str) -> None:
    with pytest.raises(ValueError):
        overview(db, invalid)

"""G16: isolated SIM fault injection and cross-module replay invariants."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from astra import database, scheduler
from astra.guardian import service
from astra.maintenance import recovery
from astra.portfolio import ledger

Data = dict[str, Any]
OPEN: Data = {
    "kind": "OPEN",
    "at": "2024-03-05T01:45Z",
    "expected_version": 0,
    "cash": "20000",
    "frozen": "0",
    "quantity": 0,
    "sellable": 0,
    "reference": "SIM-OPEN",
    "cost": "0",
}


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "sim.sqlite"
    database.initialize(path)
    return path


@pytest.fixture
def db(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(database.connect(path)) as conn:
        ledger.apply(conn, "open", OPEN, "trace")
        ledger.apply(
            conn,
            "verify",
            {
                "at": OPEN["at"],
                "kind": "RECONCILE",
                "expected_version": 1,
                "reference": "SIM-FIRST",
                "cash": "20000",
                "frozen": "0",
                "fees": "0",
                "quantity": 0,
                "sellable": 0,
                "reason": "模拟核对",
            },
            "trace",
        )
        yield conn


def risk(db: sqlite3.Connection, action: str, version: int, **more: Any) -> Data:
    cmd = {
        "action": action,
        "expected_version": version,
        "expected_ledger_version": 2,
        "reason": "模拟试件",
        **more,
    }
    return service.apply(db, f"guard-{version}", cmd, uuid4().hex)


def control(db: sqlite3.Connection, action: str, scope: str, version: int) -> Data:
    return scheduler.control(db, f"ctl-{version}", action, scope, "模拟维护", version, uuid4().hex)


def test_maintenance_restore_preserves_independent_locks_and_receipts(
    db: sqlite3.Connection, path: Path, tmp_path: Path
) -> None:
    ready = risk(db, "CHECK", 0)
    assert ready["cases"][0]["proposal"] == "TEST_READY"
    risk(db, "DROP15", 1)
    assert risk(db, "RECOVER", 2)["lock"] == "HALT"
    first = control(db, "pause", "proposals", 0)
    control(db, "pause", "emergency", 1)
    control(db, "pause", "maintenance", 2)
    dest = tmp_path / "isolated"
    recovery.restore(recovery.backup(path), dest)
    with closing(database.connect(dest / "offline/astra.sqlite3")) as restored:
        book = ledger.snapshot(restored)
        assert book == ledger.snapshot(db) and not book["locked"]
        assert ledger.apply(restored, "open", OPEN, "retry")["version"] == 1
        with pytest.raises(scheduler.Conflict):
            ledger.apply(restored, "open", dict(OPEN, cash="20001"), "retry")
        assert risk(restored, "CHECK", 0) == ready
        with pytest.raises(scheduler.Conflict):
            risk(restored, "RESET", 0)
        assert control(restored, "pause", "proposals", 0) == first
        assert scheduler.status(restored)["version"] == 3
        assert service.snapshot(restored)["lock"] == "HALT"
        assert ledger.snapshot(restored) == book
        control(restored, "resume", "maintenance", 3)
        assert scheduler.status(restored)["paused"]
        control(restored, "resume", "emergency", 4)
        assert not scheduler.status(restored)["paused"] and service.snapshot(restored)["paused"]
        with pytest.raises(scheduler.Conflict):
            risk(restored, "RESET", 3)
        control(restored, "resume", "proposals", 5)
        reset = risk(restored, "RESET", 3)
        assert reset["lock"] == "NONE" and reset["cases"][0]["proposal"] == "EXPIRED"
        assert scheduler.status(db)["version"] == 3 and service.snapshot(db)["lock"] == "HALT"


def test_interrupted_reset_preserves_lock_and_allows_exact_retry(db: sqlite3.Connection) -> None:
    risk(db, "DROP15", 0)
    before = risk(db, "RECOVER", 1)
    assert before["lock"] == "HALT"
    events = db.execute("SELECT count(*) FROM runtime_events").fetchone()[0]
    db.execute(
        "CREATE TEMP TRIGGER reject_receipt BEFORE INSERT ON sim_guardian_audit "
        "BEGIN SELECT RAISE(ABORT, 'simulated audit failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="simulated audit failure"):
        risk(db, "RESET", 2)
    assert not db.in_transaction and service.snapshot(db) == before
    assert db.execute("SELECT count(*) FROM runtime_events").fetchone()[0] == events
    db.execute("DROP TRIGGER temp.reject_receipt")
    reset = risk(db, "RESET", 2)
    assert reset["lock"] == "NONE" and reset["version"] == 3
    assert risk(db, "RESET", 2) == reset
    assert db.execute("SELECT count(*) FROM runtime_events").fetchone()[0] == events + 1


def test_control_projection_must_match_paused_scopes(db: sqlite3.Connection, path: Path) -> None:
    control(db, "pause", "emergency", 0)
    control(db, "pause", "maintenance", 1)
    db.execute("UPDATE queue_control SET emergency=0")
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with pytest.raises(ValueError, match="control replay mismatch"):
        recovery.backup(path)


def test_logically_inconsistent_lock_is_not_a_valid_backup(
    db: sqlite3.Connection, path: Path
) -> None:
    risk(db, "DROP15", 0)
    assert risk(db, "RECOVER", 1)["lock"] == "HALT"
    control(db, "pause", "maintenance", 0)
    # Inject drift only in this disposable projection. The frozen audit still says HALT.
    db.execute("UPDATE sim_guardian SET risk_lock='NONE'")
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with pytest.raises(ValueError, match="guardian replay mismatch"):
        recovery.backup(path)


@pytest.mark.parametrize(
    "fill_time,manual,proposal",
    [
        ("2024-03-05T01:59:59Z", "UNKNOWN", "BLOCKED"),
        ("2024-03-05T09:59:59.999999+08:00", "UNKNOWN", "BLOCKED"),
        ("2024-03-05T10:00:00+08:00", "FILLED", "TEST_READY"),
    ],
)
def test_fill_before_case_cannot_release_pending_lock(
    db: sqlite3.Connection, fill_time: str, manual: str, proposal: str
) -> None:
    case = risk(db, "CHECK", 0)["cases"][0]
    risk(db, "ACK", 1, case_id=case["case_id"])
    risk(db, "RECORD", 2, case_id=case["case_id"], order_id="SIM-LINK")
    # The ledger allows all three times; the case cannot consume a pre-existing fill.
    ledger.apply(
        db,
        "prior",
        {
            "kind": "BUY",
            "at": fill_time,
            "expected_version": 2,
            "quantity": 100,
            "price": "12",
            "fee": "5",
            "fee_status": "CONFIRMED",
            "execution_id": "SIM-PRIOR",
            "order_id": "SIM-LINK",
        },
        "sim",
    )
    ledger.apply(
        db,
        "again",
        {
            "kind": "RECONCILE",
            "at": "2024-03-05T02:00Z",
            "expected_version": 3,
            "reference": "SIM-SECOND",
            "cash": "18795",
            "frozen": "0",
            "fees": "5",
            "quantity": 100,
            "sellable": 0,
            "reason": "核对模拟现金",
        },
        "sim",
    )
    result = risk(db, "CHECK", 3, expected_ledger_version=4)
    assert not result["ledger_locked"]
    assert result["cases"][0]["proposal"] == proposal, result["cases"]
    assert result["cases"][1]["manual"] == manual

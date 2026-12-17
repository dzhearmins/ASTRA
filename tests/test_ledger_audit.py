"""G11: independent settlement examples against an isolated on-disk SIM ledger."""

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from typing import Any
from uuid import uuid4

import pytest

from astra.database import connect, initialize
from astra.portfolio.ledger import apply, snapshot
from astra.scheduler import Conflict

Record = dict[str, Any]
DAY = "2024-03-05T09:30:00+08:00"
NEXT = "2024-04-03T09:30:00+08:00"
OPEN: Record = {
    "kind": "OPEN",
    "cash": "20000",
    "frozen": "0",
    "quantity": 0,
    "sellable": 0,
    "cost": "0",
    "reference": "SIM-START",
}
BUY: Record = {
    "kind": "BUY",
    "price": "18.72",
    "quantity": 100,
    "fee": "5",
    "fee_status": "CONFIRMED",
    "execution_id": "SIM-FILL",
    "order_id": "SIM-ORDER",
}
CHECK: Record = {
    "kind": "RECONCILE",
    "cash": "18123",
    "frozen": "0",
    "quantity": 100,
    "sellable": 0,
    "fees": "5",
    "reference": "SIM-CHECK",
    "reason": "模拟交割核验",
}
DIV: Record = {"kind": "DIVIDEND", "amount": "0.01", "reference": "SIM-DIV"}


@pytest.fixture
def path(tmp_path: Path) -> Path:
    target = tmp_path / "sim-audit.sqlite"
    initialize(target)
    return target


@pytest.fixture
def db(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(connect(path)) as conn:
        yield conn


def post(db: sqlite3.Connection, version: int, data: Record, key: str | None = None) -> Record:
    payload = {"expected_version": version, "at": DAY, **data}
    return apply(db, key or uuid4().hex, payload, uuid4().hex)


def undo(record: Record) -> Record:
    return {"kind": "REVERSE", "target_id": record["record_id"], "reason": "模拟凭据更正"}


@pytest.mark.parametrize("duplicate", [False, True])
def test_two_tabs_one_commit(path: Path, db: sqlite3.Connection, duplicate: bool) -> None:
    state = snapshot(db)
    assert not state["initialized"] and state["locked"] and state["projection"] is None
    post(db, 0, OPEN)
    gate = Barrier(2, timeout=10)

    def submit(fill: Record) -> Record | None:
        with closing(connect(path)) as other:
            gate.wait()
            try:
                return post(other, 1, fill)
            except Conflict:
                return None

    with ThreadPoolExecutor(max_workers=2) as threads:
        results = list(
            threads.map(submit, [BUY, BUY if duplicate else dict(BUY, execution_id="SIM-B")])
        )
    actual = snapshot(db)
    assert results.count(None) == (0 if duplicate else 1)
    assert all(result == actual for result in results if result is not None)
    assert actual["version"] == len(actual["records"]) == 2
    assert actual["projection"]["cash"] == "18123.00"


def test_execution_identity_survives_reversal_and_restart(
    path: Path, db: sqlite3.Connection
) -> None:
    post(db, 0, OPEN)
    key = uuid4().hex
    receipt = post(db, 1, BUY, key)
    assert post(db, 1, BUY, key) == receipt
    with pytest.raises(Conflict):
        post(db, 2, DIV, key)
    reversed_state = post(db, 2, undo(receipt["records"][0]))
    assert reversed_state["records"][1]["reversed"] is True
    assert reversed_state["projection"]["cash"] == "20000.00"
    with closing(connect(path)) as fresh:
        assert post(fresh, 3, BUY) == receipt
        with pytest.raises(Conflict):
            post(fresh, 3, dict(BUY, fee="5.01"))
        for target in reversed_state["records"]:  # reversal, already reversed, opening
            with pytest.raises((ValueError, Conflict)):
                post(fresh, 3, undo(target))
        assert snapshot(fresh) == reversed_state
        corrected = post(fresh, 3, dict(BUY, execution_id="SIM-C", fee="5.01"))
        assert corrected["projection"]["cash"] == "18122.99"
        assert corrected["projection"]["fees"] == "5.01"


def test_split_half_cent_commission_and_full_exit(db: sqlite3.Connection) -> None:
    post(db, 0, dict(OPEN, frozen="10.01"))
    fill = dict(BUY, quantity=1, price="5005", fee="0.01")
    post(db, 1, fill)
    state = post(db, 2, dict(fill, execution_id="SIM-SECOND"))
    p = state["projection"]
    assert p["commissions"] == [{"order_id": "SIM-ORDER", "amount": "10010.00", "estimate": "5.01"}]
    assert (p["cash"], p["available"], p["cost"]) == ("9989.98", "9979.97", "10010.02")
    assert p["sellable"] == 0 and snapshot(db, NEXT)["projection"]["sellable"] == 2
    assert snapshot(db) == state  # querying the future must not advance the ledger
    sale = dict(
        fill, kind="SELL", at=NEXT, order_id="SIM-SALE", execution_id="SIM-S1", price="5006"
    )
    partial = post(db, 3, sale)["projection"]
    assert (partial["cost"], partial["realized"], partial["sellable"]) == ("5005.01", "0.98", 1)
    final = post(db, 4, dict(sale, execution_id="SIM-S2"))["projection"]
    assert (final["cost"], final["realized"], final["fees"]) == ("0.00", "1.96", "0.04")
    assert final["cash"] == "20001.96" and not final["issues"]


def test_reversing_purchase_invalidates_later_sale(db: sqlite3.Connection) -> None:
    post(db, 0, OPEN)
    original = post(db, 1, BUY)["records"][0]
    sale = dict(BUY, kind="SELL", execution_id="SIM-EXIT", order_id="SIM-EXIT-O", at=NEXT)
    post(db, 2, sale)
    state = post(db, 3, dict(undo(original), at=NEXT))
    p = state["projection"]
    assert state["locked"] and p["issues"] and p["cost"] is None and p["realized"] is None
    assert p["cash"] == "21867.00" and p["sellable"] == 0
    assert state["records"][1]["execution_id"] == "SIM-EXIT"


@pytest.mark.parametrize(
    "field,wrong",
    [("cash", "18123.01"), ("frozen", "0.01"), ("quantity", 99), ("sellable", 1), ("fees", "4.99")],
)
def test_each_difference_survives_restart(
    path: Path, db: sqlite3.Connection, field: str, wrong: object
) -> None:
    post(db, 0, OPEN)
    post(db, 1, BUY)
    bad = post(db, 2, {**CHECK, field: wrong})
    assert bad["locked"] and bad["differences"]
    with closing(connect(path)) as fresh:
        assert snapshot(fresh) == bad
        with pytest.raises((Conflict, ValueError)):
            post(fresh, 3, undo(bad["records"][0]))
        with pytest.raises(ValueError):
            post(fresh, 3, dict(CHECK, reference="SIM-OK", reason="  "))
        good = post(fresh, 3, dict(CHECK, reference="SIM-OK"))
        assert not good["locked"] and not good["differences"]
        dividend = post(fresh, 4, DIV)
        assert dividend["locked"] and dividend["projection"]["cash"] == "18123.01"
        assert dividend["differences"] == []
        with pytest.raises((Conflict, ValueError)):
            post(fresh, 5, DIV)
        restored = post(fresh, 5, undo(dividend["records"][0]))
        assert restored["locked"] and restored["projection"] == good["projection"]


@pytest.mark.parametrize("estimated", [True, False])
def test_matching_totals_cannot_clear_issue(db: sqlite3.Connection, estimated: bool) -> None:
    post(db, 0, OPEN if estimated else dict(OPEN, frozen="18123.01"))
    post(db, 1, dict(BUY, fee_status="ESTIMATED") if estimated else BUY)
    if not estimated:
        # A later dividend repairs the balance, not the historical negative availability.
        post(db, 2, DIV)
    state = post(
        db,
        2 if estimated else 3,
        CHECK if estimated else dict(CHECK, cash="18123.01", frozen="18123.01"),
    )
    assert state["locked"] and state["projection"]["issues"]


def test_timezone_and_invalid_input_do_not_consume_version(db: sqlite3.Connection) -> None:
    start = post(db, 0, dict(OPEN, at="2024-03-04T16:01:00Z"))
    assert start["trade_date"] == "2024-03-05"
    for patch in (
        [{"price": x} for x in (1.0, "1e1", "01", "+1", "1.001", "10000000000", "１")]
        + [{"quantity": x} for x in (True, 0, 1.0, 1000001)]
        + [
            {"at": "2024-03-05T09:30:00"},
            {"at": "2024-03-05T00:00:59+08:00"},
            {"at": "2024-03-06T09:30:00+08:00"},
            {"execution_id": ""},
            {"order_id": "SIM-a"},
            {"amount": "1"},
            {"fee_status": "UNKNOWN"},
            {"fee": "-0.01"},
        ]
    ):
        with pytest.raises((ValueError, Conflict)):
            post(db, 1, {**BUY, **patch})
        assert snapshot(db) == start
    with pytest.raises(ValueError):
        snapshot(db, "2024-03-05T00:00:59+08:00")
    assert post(db, 1, BUY)["version"] == 2


def test_extreme_fill_retains_single_cent_above_float_precision(db: sqlite3.Connection) -> None:
    post(db, 0, dict(OPEN, cash="0"))
    state = post(db, 1, dict(BUY, quantity=1_000_000, price="9999999999.99", fee="0.01"))
    p = state["projection"]
    assert p["cost"] == "9999999999990000.01"
    assert p["cash"] == "-9999999999990000.01"
    assert p["issues"] and state["locked"]


def test_later_cash_match_is_not_an_acknowledgement(db: sqlite3.Connection) -> None:
    post(db, 0, OPEN)
    post(db, 1, BUY)
    failed = post(db, 2, dict(CHECK, cash="18123.01"))
    assert failed["differences"] == ["cash"]
    after = post(db, 3, DIV)
    assert after["locked"] and after["projection"]["cash"] == "18123.01"
    audit = db.execute("SELECT differences, locked FROM ledger_audit WHERE version=3").fetchone()
    assert tuple(audit) == ('["cash"]', 1)
    assert after["differences"] == ["cash"]
    future = snapshot(db, NEXT)
    assert future["locked"] and future["differences"] == ["cash"]
    confirmed = post(db, 4, dict(CHECK, cash="18123.01", reference="SIM-NEW"))
    assert not confirmed["locked"] and not confirmed["differences"]


def test_same_day_sale_issue_persists_after_rollover(db: sqlite3.Connection) -> None:
    post(db, 0, OPEN)
    post(db, 1, BUY)
    post(db, 2, dict(BUY, kind="SELL", execution_id="SIM-S", order_id="SIM-SALE"))
    checked = post(db, 3, dict(CHECK, at=NEXT, quantity=0, cash="19990", fees="10"))
    assert checked["locked"] and checked["projection"]["issues"]
    assert checked["projection"]["cash"] == "19990.00"


def test_event_failure_rolls_back_even_idempotency(db: sqlite3.Connection) -> None:
    start = post(db, 0, OPEN)
    key = uuid4().hex
    db.execute(
        "CREATE TEMP TRIGGER sim_fail BEFORE INSERT ON runtime_events "
        "BEGIN SELECT RAISE(ABORT, 'simulated event failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="simulated event failure"):
        post(db, 1, BUY, key)
    assert not db.in_transaction and snapshot(db) == start
    assert db.execute("SELECT count(*) FROM ledger_commands").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM ledger_audit").fetchone()[0] == 1
    db.execute("DROP TRIGGER temp.sim_fail")
    assert post(db, 1, BUY, key) == snapshot(db)
    assert snapshot(db)["projection"]["cash"] == "18123.00"

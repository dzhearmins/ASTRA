"""G12 independent acceptance: only synthetic 009 snapshots, no account transport."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from astra import scheduler
from astra.database import connect, initialize
from astra.guardian import service
from astra.guardian.rules import assess
from astra.portfolio import ledger

Snapshot = dict[str, Any]
BASE: Snapshot = {
    "mode": "OFFLINE",
    "paused": False,
    "maintenance": False,
    "risk_lock": "NONE",
    "reconciled": True,
    "account_fresh": True,
    "pending": False,
    "rules_known": True,
    "fees_known": True,
    "quote_health": "HEALTHY",
    "phase": "OPEN",
    "security_status": "ACTIVE",
    "security_id": "SIM-A-1",
    "board": "MAIN",
    "instrument": "STOCK",
    "ordinary": True,
    "side": "BUY",
    "quantity": 100,
    "lot": 100,
    "sellable": 0,
    "price": "12.00",
    "tick": "0.01",
    "min_price": "11.00",
    "max_price": "13.00",
    "fee": "5.00",
    "available": "20000.00",
    "equity": "20000.00",
    "stock": "0.00",
    "sector": "0.00",
    "etf_sector": "0.00",
    "risk": "0.00",
    "lookthrough": True,
    "nav": "1.000000",
    "peak": "1.000000",
    "previous": "1.000000",
}
SALE: Snapshot = {
    "side": "SELL",
    "sellable": 100,
    "stock": "1200",
    "sector": "1200",
    "risk": "1200",
    "available": "18800",
}


def check(verdict: str, **changes: Any) -> Snapshot:
    original = {**BASE, **changes}
    data = deepcopy(original)
    result = assess(data)
    assert data == original
    assert result == assess(deepcopy(original))
    assert result["verdict"] == verdict, (changes, result)
    assert {"drawdown", "daily_loss", "action", "reasons"} <= result.keys()
    if verdict != "PASS":
        assert result["reasons"] and all(
            isinstance(r, str) and r.strip() for r in result["reasons"]
        )
    return result


def test_complete_inputs_are_required() -> None:
    assert check("PASS")["action"] == "NONE"
    check("BLOCK", override=True)
    malformed: tuple[object, ...] = (None, [], {}, "", 0.0)
    for field in BASE:
        incomplete = BASE.copy()
        del incomplete[field]
        assert assess(incomplete)["verdict"] == "BLOCK", field
        for invalid in malformed:
            check("BLOCK", **{field: invalid})


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "LIVE_PROPOSALS"},
        {"mode": "RESEARCH"},
        {"paused": 0},
        {"pending": 0},
        {"reconciled": 1},
        {"account_fresh": "true"},
        {"risk_lock": "PASS"},
        {"quantity": True},
        {"quantity": 100.0},
        {"sellable": False},
        {"lot": 0},
        {"quantity": 101},
        {"quantity": 0},
        {"price": "12.001"},
        {"price": "12e0"},
        {"price": "１２.００"},
        {"price": "12.00\n"},
        {"price": "012.00"},
        {"fee": "-0"},
        {"fee": 5},
        {"equity": "0"},
        {"tick": "0"},
        {"price": "12.01", "tick": "0.05"},
        {"price": "10.99"},
        {"price": "13.01"},
        {"min_price": "13", "max_price": "11"},
        {"nav": "1.0000000"},
        {"peak": "0.999999"},
        {"previous": "1.000001"},
        {"previous": "0"},
        {"side": "HOLD"},
        {"board": "STAR"},
        {"board": "GEM"},
        {"board": "BSE"},
        {"instrument": "ETF"},
        {"security_id": "SIM-A-2"},
        {"ordinary": False},
        {"security_status": "ST"},
        {"security_status": "SUSPENDED"},
        {"phase": "BREAK"},
        {"quote_health": "STALE"},
        {"lookthrough": False},
        {"stock": "0.01", "risk": "1"},
        {"sector": "0.01"},
        {"etf_sector": "0.01"},
        {"sellable": 1, "stock": "11.99", "sector": "12", "risk": "12", "available": "19000"},
        {"lot": 1},
        {"risk": "5.01"},
        {**SALE, "risk": "20000.01", "available": "0"},
        {"sector": "100", "etf_sector": "100", "risk": "199.99", "available": "19000"},
    ],
)
def test_fail_closed(change: Snapshot) -> None:
    check("BLOCK", **change)


@pytest.mark.parametrize(
    "nav,action,verdict",
    [
        ("0.950001", "NONE", "PASS"),
        ("0.950000", "REVIEW", "WARN"),
        ("0.920001", "REVIEW", "WARN"),
        ("0.920000", "TIGHTEN", "BLOCK"),
        ("0.880001", "TIGHTEN", "BLOCK"),
        ("0.880000", "FREEZE", "BLOCK"),
        ("0.850001", "FREEZE", "BLOCK"),
        ("0.850000", "HALT", "BLOCK"),
    ],
)
def test_drawdown_not_rounded_before_comparison(nav: str, action: str, verdict: str) -> None:
    assert check(verdict, nav=nav, previous=nav)["action"] == action


def test_daily_loss_is_not_high_water_action() -> None:
    assert check("PASS", peak="3", previous="3", nav="2.940001")["action"] == "NONE"
    assert check("WARN", peak="3", previous="3", nav="2.94")["action"] == "NONE"
    assert check("PASS", nav="2.94", peak="3", previous="2.90")["action"] == "NONE"
    unknown = check("BLOCK", nav=None, risk_lock="FREEZE")
    assert unknown["drawdown"] is None and unknown["action"] == "FREEZE"
    assert check("BLOCK", nav=None)["action"] == "NONE"


@pytest.mark.parametrize("lock", ["TIGHTEN", "FREEZE"])
def test_recovery_cannot_clear_lock_and_sale_cannot_bypass_global_blocks(lock: str) -> None:
    assert check("BLOCK", risk_lock=lock)["action"] == lock
    sale = {**BASE, **SALE, "risk_lock": lock}
    assert assess(sale)["verdict"] in {"PASS", "WARN"}
    for field, value in [
        ("paused", True),
        ("maintenance", True),
        ("pending", True),
        ("reconciled", False),
        ("account_fresh", False),
        ("fees_known", False),
        ("rules_known", False),
        ("quote_health", "UNKNOWN"),
        ("sellable", 99),
        ("risk_lock", "HALT"),
        ("nav", "0.85"),
    ]:
        check("BLOCK", **{**sale, field: value})
    assert check("BLOCK", risk_lock=lock, nav="0.84", paused=True)["action"] == "HALT"


@pytest.mark.parametrize(
    "field,limit,over",
    [
        ("stock", "1800.00", "1800.01"),
        ("etf_sector", "3800.00", "3800.01"),
        ("risk", "12800.00", "12800.01"),
    ],
)
def test_post_trade_exposure_one_cent(field: str, limit: str, over: str) -> None:
    # Gross purchase 1200.00; fees affect available cash, not the exposure numerator.
    setup = {"available": "5000", "risk": "10000", "sector": "2000" if field == "stock" else "1000"}
    check("PASS", **{**setup, field: limit})
    check("BLOCK", **{**setup, field: over})


def test_fee_reservation_and_inclusive_price_band() -> None:
    check("PASS", risk="5.00")
    check("PASS", available="1205.00")
    check("BLOCK", available="1204.99")
    check("PASS", price="11.00")
    check("PASS", price="13.00")


def test_missing_previous_cannot_hide_known_halt() -> None:
    result = check("BLOCK", nav="0.84", previous=None)
    assert result["action"] == "HALT" and result["drawdown"] is not None
    assert result["daily_loss"] is None


def record(db: sqlite3.Connection, kind: str, **data: Any) -> None:
    payload = {
        "kind": kind,
        "at": "2024-03-05T02:00:00Z",
        **data,
        "expected_version": ledger.snapshot(db)["version"],
    }
    ledger.apply(db, uuid4().hex, payload, uuid4().hex)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    path = tmp_path / "sim-risk.sqlite"
    initialize(path)
    with closing(connect(path)) as conn:
        balance = {
            "cash": "20000",
            "frozen": "0",
            "quantity": 0,
            "sellable": 0,
            "at": "2024-03-05T01:45:00Z",
        }
        record(conn, "OPEN", cost="0", reference="SIM-OPEN", **balance)
        record(conn, "RECONCILE", fees="0", reference="SIM-FIRST", reason="模拟核对", **balance)
        yield conn


def act(db: sqlite3.Connection, action: str, **data: Any) -> Snapshot:
    current = service.snapshot(db)
    command = {
        "action": action,
        "reason": "离线风控验收",
        "expected_version": current["version"],
        "expected_ledger_version": current["ledger_version"],
        **data,
    }
    return service.apply(db, uuid4().hex, command, uuid4().hex)


def linked(db: sqlite3.Connection) -> str:
    case = act(db, "CHECK")["cases"][0]
    assert case["proposal"] == "TEST_READY"
    case_id = str(case["case_id"])
    act(db, "ACK", case_id=case_id)
    act(db, "RECORD", case_id=case_id, order_id="SIM-LINK")
    return case_id


def fill(db: sqlite3.Connection, quantity: int) -> None:
    record(
        db,
        "BUY",
        quantity=quantity,
        execution_id="SIM-FILL",
        order_id="SIM-LINK",
        fee_status="CONFIRMED",
        price="12",
        fee="5",
    )


def test_recovery_pause_reset_never_revive_old_case(db: sqlite3.Connection, tmp_path: Path) -> None:
    case = act(db, "CHECK")["cases"][0]
    assert case["proposal"] == "TEST_READY"
    for action, lock in [("DROP8", "TIGHTEN"), ("DROP15", "HALT"), ("DROP12", "HALT")]:
        assert act(db, action)["lock"] == lock
    with pytest.raises(scheduler.Conflict):
        act(db, "RESET")
    assert act(db, "RECOVER")["lock"] == "HALT"
    with closing(connect(tmp_path / "sim-risk.sqlite")) as fresh:
        assert service.snapshot(fresh)["lock"] == "HALT"
        scheduler.control(fresh, uuid4().hex, "pause", "emergency", "模拟暂停", 0, uuid4().hex)
        with pytest.raises(scheduler.Conflict):
            act(fresh, "RESET")
        scheduler.control(fresh, uuid4().hex, "resume", "emergency", "模拟恢复", 1, uuid4().hex)
        record(fresh, "DIVIDEND", reference="SIM-DIV", amount="0.01")
        reset = act(fresh, "RESET")
        assert reset["lock"] == "NONE" and reset["ledger_locked"]
        assert reset["cases"][0]["proposal"] == "EXPIRED"
        with pytest.raises(scheduler.Conflict):
            act(fresh, "ACK", case_id=case["case_id"])
        assert act(fresh, "CHECK")["cases"][0]["proposal"] == "BLOCKED"


def test_partial_survives_expiry_and_manual_cancel(db: sqlite3.Connection) -> None:
    case_id = linked(db)
    assert act(db, "CHECK")["cases"][0]["proposal"] == "BLOCKED"
    fill(db, 37)
    expired = act(db, "EXPIRE")["cases"][-1]
    assert (expired["proposal"], expired["manual"], expired["filled"]) == (
        "LINKED_TO_ORDER",
        "PARTIAL",
        37,
    )
    with pytest.raises(scheduler.Conflict):
        act(db, "REJECTED", case_id=case_id)
    cancelled = act(db, "CANCELLED", case_id=case_id)["cases"][-1]
    assert (cancelled["manual"], cancelled["filled"]) == ("CANCELLED", 37)
    assert ledger.snapshot(db)["projection"]["cash"] == "19551.00"


def test_book_change_invalidates_ack_even_with_refreshed_versions(db: sqlite3.Connection) -> None:
    case_id = act(db, "CHECK")["cases"][0]["case_id"]
    act(db, "ACK", case_id=case_id)
    record(db, "DIVIDEND", reference="SIM-DIV", amount="0.01")
    for version in (2, 3):
        with pytest.raises(scheduler.Conflict):
            act(db, "RECORD", case_id=case_id, order_id="SIM-LINK", expected_ledger_version=version)
    assert service.snapshot(db)["cases"][0]["proposal"] == "EXPIRED"


def test_cancelled_then_fully_filled_stays_pending_after_reconcile(db: sqlite3.Connection) -> None:
    case_id = linked(db)
    act(db, "CANCELLED", case_id=case_id)
    fill(db, 100)
    record(
        db,
        "RECONCILE",
        cash="18795",
        frozen="0",
        fees="5",
        quantity=100,
        sellable=0,
        reference="SIM-FINAL",
        reason="模拟核对",
    )
    state = act(db, "CHECK")
    assert not state["ledger_locked"]
    assert state["cases"][-1]["manual"] == "UNKNOWN"
    assert state["cases"][0]["proposal"] == "BLOCKED"


def test_reversal_reopens_pending_order(db: sqlite3.Connection) -> None:
    linked(db)
    fill(db, 100)
    assert service.snapshot(db)["cases"][0]["manual"] == "FILLED"
    execution = ledger.snapshot(db)["records"][0]
    record(db, "REVERSE", target_id=execution["record_id"], reason="模拟冲正")
    record(
        db,
        "RECONCILE",
        cash="20000",
        frozen="0",
        fees="0",
        quantity=0,
        sellable=0,
        reference="SIM-FINAL",
        reason="模拟核对",
    )
    state = act(db, "CHECK")
    assert not state["ledger_locked"]
    old = state["cases"][-1]
    assert (old["filled"], old["manual"]) == (0, "SUBMITTED")
    assert state["cases"][0]["proposal"] == "BLOCKED"


@pytest.mark.parametrize("quantity", [37, 100, 101])
def test_rejected_then_filled_is_contradictory(db: sqlite3.Connection, quantity: int) -> None:
    case_id = linked(db)
    act(db, "REJECTED", case_id=case_id)
    fill(db, quantity)
    case = service.snapshot(db)["cases"][0]
    assert case["manual"] == "UNKNOWN" and case["filled"] == quantity

from copy import deepcopy
from decimal import Decimal, localcontext
from typing import Any

import pytest

from astra.guardian.rules import assess

BASE: dict[str, Any] = {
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
SELL = {
    **BASE,
    "side": "SELL",
    "sellable": 100,
    "stock": "1200",
    "sector": "1200",
    "risk": "1200",
    "available": "18800",
}


def test_sim_only_pure() -> None:
    sample = deepcopy(BASE)
    result = assess(sample)
    assert result == {
        "verdict": "PASS",
        "action": "NONE",
        "drawdown": "0",
        "daily_loss": "0",
        "reasons": [],
    }
    assert sample == BASE
    assert assess({**sample, "override": True})["verdict"] == "BLOCK"
    assert assess({**sample, "mode": "LIVE_PROPOSALS"})["verdict"] == "BLOCK"


@pytest.mark.parametrize("key", list(BASE))
def test_entire_schema_required_and_wrong_types_rejected(key: str) -> None:
    incomplete = BASE.copy()
    del incomplete[key]
    assert assess(incomplete)["verdict"] == "BLOCK"
    invalid: list[object] = [None, [], {}, False if type(BASE[key]) is not bool else int(BASE[key])]
    for value in invalid:
        assert assess({**BASE, key: value})["verdict"] == "BLOCK"


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("paused", True),
        ("maintenance", True),
        ("risk_lock", "UNKNOWN"),
        ("pending", True),
        ("reconciled", False),
        ("account_fresh", False),
        ("rules_known", False),
        ("fees_known", False),
        ("quote_health", "STALE"),
        ("phase", "LUNCH"),
        ("security_status", "SUSPENDED"),
        ("security_id", "SIM-B-1"),
        ("board", "STAR"),
        ("board", "BSE"),
        ("board", "CHINEXT"),
        ("instrument", "ETF"),
        ("ordinary", False),
        ("side", "SHORT"),
        ("quantity", 0),
        ("quantity", 99),
        ("lot", 1),
        ("sellable", 1),
        ("price", "13.01"),
        ("price", "10.99"),
        ("price", "12.000"),
        ("price", 12),
        ("tick", "0"),
        ("tick", "0.07"),
        ("min_price", "0"),
        ("max_price", "10"),
        ("fee", "-1"),
        ("fee", "1e1"),
        ("available", "020000"),
        ("equity", "0"),
        ("risk", "20001"),
        ("stock", "1"),
        ("sector", "1"),
        ("etf_sector", "1"),
        ("lookthrough", False),
        ("peak", "0.99"),
        ("previous", "1.000001"),
        ("nav", "NaN"),
        ("nav", "0"),
        ("nav", "1.0000000"),
    ],
)
def test_invalid_state_or_unverified_product(key: str, bad: Any) -> None:
    result = assess({**BASE, key: bad})
    assert result["verdict"] == "BLOCK" and result["reasons"]


@pytest.mark.parametrize(
    ("stock", "sector", "etf", "risk"),
    [
        ("1800", "1800", "0", "1800"),
        ("0", "3000", "1800", "4800"),
        ("0", "0", "0", "12800"),
    ],
)
def test_exposure_exact_then_one_fen_over(stock: str, sector: str, etf: str, risk: str) -> None:
    data = {
        **BASE,
        "stock": stock,
        "sector": sector,
        "etf_sector": etf,
        "risk": risk,
        "available": "5000",
    }
    assert assess(data)["verdict"] == "PASS"
    for k in ("stock", "sector", "risk"):
        if data[k] != "0":
            data[k] += ".01"
    assert assess(data)["verdict"] == "BLOCK"


def test_cash_fees_and_consistency() -> None:
    assert assess({**BASE, "available": "1205"})["verdict"] == "PASS"
    assert assess({**BASE, "available": "1204.99"})["verdict"] == "BLOCK"
    assert assess({**BASE, "equity": "19995"})["verdict"] == "PASS"
    assert assess({**BASE, "equity": "19994.99"})["verdict"] == "BLOCK"
    assert assess({**SELL, "available": "0", "fee": "1200.01"})["verdict"] == "BLOCK"
    assert assess({**SELL, "sellable": 99})["verdict"] == "BLOCK"
    assert assess({**SELL, "stock": "1199.99"})["verdict"] == "BLOCK"


@pytest.mark.parametrize(
    ("nav", "action", "verdict"),
    [
        ("0.950001", "NONE", "PASS"),
        ("0.95", "REVIEW", "WARN"),
        ("0.920001", "REVIEW", "WARN"),
        ("0.92", "TIGHTEN", "BLOCK"),
        ("0.880001", "TIGHTEN", "BLOCK"),
        ("0.88", "FREEZE", "BLOCK"),
        ("0.850001", "FREEZE", "BLOCK"),
        ("0.85", "HALT", "BLOCK"),
        ("0.5", "HALT", "BLOCK"),
    ],
)
def test_thresholds_under_low_ambient_precision(nav: str, action: str, verdict: str) -> None:
    with localcontext(prec=2):
        result = assess({**BASE, "nav": nav, "previous": nav})
    assert (result["action"], result["verdict"]) == (action, verdict)
    assert Decimal(result["drawdown"]) == 1 - Decimal(nav)


def test_daily_loss_and_historical_lock_not_conflated() -> None:
    result = assess({**BASE, "nav": "0.98"})
    assert (result["verdict"], result["action"], result["daily_loss"]) == ("WARN", "NONE", "0.02")
    assert assess({**BASE, "nav": "0.980001"})["verdict"] == "PASS"
    assert assess({**BASE, "previous": "0.9"})["daily_loss"] == "0"
    assert assess({**BASE, "risk_lock": "FREEZE", "nav": "0.91"})["action"] == "FREEZE"
    assert assess({**BASE, "risk_lock": "REVIEW", "nav": "0.8"})["action"] == "HALT"
    missing = assess({**BASE, "risk_lock": "TIGHTEN", "nav": None})
    assert (missing["action"], missing["drawdown"], missing["verdict"]) == (
        "TIGHTEN",
        None,
        "BLOCK",
    )
    assert assess({**BASE, "nav": None})["action"] == "NONE"


@pytest.mark.parametrize("previous", [None, "0", "bad", "-1", False])
def test_missing_previous_never_masks_halt(previous: object) -> None:
    data = assess({**BASE, "nav": "0.84", "peak": "1", "previous": previous})
    assert (data["verdict"], data["action"]) == ("BLOCK", "HALT")
    assert data["drawdown"] == "0.16" and data["daily_loss"] is None


def test_invalid_peak_retains_daily_loss_and_existing_lock() -> None:
    data = assess({**BASE, "nav": "0.97", "peak": None, "risk_lock": "FREEZE"})
    assert (data["verdict"], data["action"]) == ("BLOCK", "FREEZE")
    assert data["daily_loss"] == "0.03" and data["drawdown"] is None
    assert assess({"risk_lock": "HALT"})["action"] == "HALT"


@pytest.mark.parametrize("lock", ["TIGHTEN", "FREEZE"])
def test_reduction_only_under_lock(lock: str) -> None:
    assert assess({**BASE, "risk_lock": lock})["verdict"] == "BLOCK"
    assert assess({**SELL, "risk_lock": lock})["verdict"] == "WARN"
    assert assess({**SELL, "risk_lock": lock, "pending": True})["verdict"] == "BLOCK"
    assert assess({**SELL, "risk_lock": "HALT"})["verdict"] == "BLOCK"
    assert assess({**SELL, "nav": "0.85"})["verdict"] == "BLOCK"

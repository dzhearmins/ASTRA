from dataclasses import replace
from decimal import localcontext
from typing import Any

import pytest

from astra.quant.experiment import Costs, Point, calculate

A = "2024-03-01T10:00+08:00"
B = "2024-03-02T02:00Z"
C = "2024-03-03T02:00Z"
ZERO = Costs("0", "0", "0", "0", "0")
SAMPLE = (
    Point(A, "10000", benchmark="100"),
    Point(B, "11000", "1000", "110"),
    Point(C, "11400", benchmark="104"),
)


def test_document_19_and_server_alternatives() -> None:
    fees = Costs(
        model="0.000000000001",
        data="10",
        server_allocated="30",
        server_incremental="2",
        other="0.01",
    )
    with localcontext(prec=3):
        result = calculate(SAMPLE, fees)
    assert result == {
        "trading_pnl": "400",
        "ending_assets": "11400",
        "net_flow": "1000",
        "twr": "0.045",
        "max_drawdown": "0.05",
        "benchmark_return": "0.04",
        "excess_pp": "0.5",
        "full_cost": "40.010000000001",
        "full_pnl": "359.989999999999",
        "incremental_cost": "12.010000000001",
        "incremental_pnl": "387.989999999999",
        "provisional": False,
        "missing": [],
    }
    assert calculate(SAMPLE, ZERO)["trading_pnl"] == "400"


def test_unknown_costs_never_become_zero() -> None:
    result = calculate(SAMPLE, replace(ZERO, server_incremental=None))
    assert result["full_pnl"] == "400" and result["incremental_pnl"] is None
    assert result["missing"] == ["cost.server_incremental"]
    result = calculate(SAMPLE, Costs())
    assert result["trading_pnl"] == "400"
    assert (
        result["full_cost"]
        is result["incremental_cost"]
        is result["full_pnl"]
        is result["incremental_pnl"]
        is None
    )
    assert len(result["missing"]) == 5


def test_flows_not_performance_or_drawdown() -> None:
    result = calculate([Point(A, "100"), Point(B, "100", "-90"), Point(C, "10", "25")], ZERO)
    assert result["net_flow"] == "-65" and result["ending_assets"] == "35"
    assert result["trading_pnl"] == result["twr"] == result["max_drawdown"] == "0"
    assert result["excess_pp"] is None


def test_pure_cash_addition_cannot_hide_real_loss() -> None:
    result = calculate([Point(A, "100"), Point(B, "80", "920"), Point(C, "900")], ZERO)
    assert result["trading_pnl"] == "-120" and result["twr"] == "-0.28"
    assert result["max_drawdown"] == "0.28"


def test_complete_loss_and_zero_denominators_are_distinct() -> None:
    lost = calculate([Point(A, "100"), Point(B, "0")], ZERO)
    assert lost["twr"] == "-1" and lost["max_drawdown"] == "1"
    for points in (
        [Point(A, "0"), Point(B, "50")],
        [Point(A, "100"), Point(B, "100", "-100"), Point(C, "0")],
        [Point(A, "100"), Point(B, "0", "100"), Point(C, "110")],
    ):
        result = calculate(points, ZERO)
        assert result["twr"] is result["max_drawdown"] is result["excess_pp"] is None
        assert result["provisional"] and any(m.startswith("zero_") for m in result["missing"])


@pytest.mark.parametrize("gap", [0, 1, 2])
@pytest.mark.parametrize("value", [None, "0"])
def test_benchmark_never_filled_or_spliced(gap: int, value: str | None) -> None:
    points = list(SAMPLE)
    points[gap] = replace(points[gap], benchmark=value)
    result = calculate(points, ZERO)
    assert result["twr"] == "0.045"
    assert result["benchmark_return"] is result["excess_pp"] is None
    assert f"benchmark[{gap}]" in result["missing"]


def test_missing_valuation_and_unreconciled_marks() -> None:
    start, mid, end = SAMPLE
    gap = calculate([start, replace(mid, assets_before=None), end], ZERO)
    assert gap["trading_pnl"] == "400" and gap["provisional"]
    assert gap["twr"] is gap["max_drawdown"] is gap["excess_pp"] is None
    assert calculate([start, replace(end, assets_before=None)], ZERO)["trading_pnl"] is None
    provisional = calculate([start, replace(mid, reconciled=False), end], ZERO)
    assert provisional["provisional"] and provisional["twr"] == "0.045"
    short = calculate([start], ZERO)
    assert short["trading_pnl"] is short["twr"] is None and short["provisional"]


@pytest.mark.parametrize(
    "value", [1.5, True, "NaN", "Infinity", "0.0000000000001", "1e6", "-1", "01", "1 ", "+2"]
)
def test_strict_amounts(value: Any) -> None:
    with pytest.raises(ValueError):
        calculate([Point(A, value), Point(B, "2")], ZERO)
    with pytest.raises(ValueError):
        calculate(SAMPLE, replace(ZERO, data=value))


@pytest.mark.parametrize(
    "points",
    [
        [],
        [Point(A, "100", "20")],
        [Point(A, "100"), Point(B, "20", "-21")],
        [Point(B, "20"), Point(A, "100")],
        [Point(A, "100"), Point("2024-03-01T02:00Z", "101")],
        [Point("2024-03-01T02:00", "10")],
    ],
)
def test_no_implicit_opening_or_time_order(points: list[Point]) -> None:
    with pytest.raises(ValueError):
        calculate(points, ZERO)

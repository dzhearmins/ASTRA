"""Pure offline measurement, not an account, valuation feed or trade simulator.

The caller supplies aligned CNY valuations after broker charges and dividends,
plus a frozen total-return benchmark on the same calendar. Each dated flow must
have its own pre-flow valuation. Unavailable observations must be explicit None.
"""

import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from typing import Any

_NUMBER = re.compile(r"(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,12})?")


@dataclass(frozen=True)
class Point:
    """At this instant measure assets, then apply the signed external flow."""

    at: str
    assets_before: str | None
    flow: str = "0"
    benchmark: str | None = None
    reconciled: bool = True


@dataclass(frozen=True)
class Costs:
    """Actual non-broker CNY costs. The two server figures are alternatives."""

    model: str | None = None
    data: str | None = None
    server_allocated: str | None = None
    server_incremental: str | None = None
    other: str | None = None


def _number(value: str, *, signed: bool = False) -> Fraction:
    if not isinstance(value, str) or not _NUMBER.fullmatch(
        value.removeprefix("-") if signed else value
    ):
        raise ValueError("invalid_decimal")
    return Fraction(value)


def _instant(value: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("invalid_time")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("timezone_required")
    return parsed.astimezone(UTC)


def _text(value: Fraction | None) -> str | None:
    if value is None:
        return None
    with localcontext(Context(prec=40)):
        return format((Decimal(value.numerator) / value.denominator).normalize(), "f")


def _costs(costs: Costs, pnl: Fraction | None, missing: list[str]) -> dict[str, str | None]:
    known: dict[str, Fraction] = {}
    for key, value in asdict(costs).items():
        if value is None:
            missing.append(f"cost.{key}")
        else:
            known[key] = _number(value)
    result = {}
    for label, server in (("full", "server_allocated"), ("incremental", "server_incremental")):
        keys = ("model", "data", "other", server)
        total = sum((known[k] for k in keys), Fraction()) if all(k in known for k in keys) else None
        result[f"{label}_cost"] = _text(total)
        result[f"{label}_pnl"] = _text(
            pnl - total if pnl is not None and total is not None else None
        )
    return result


def calculate(points: Sequence[Point], costs: Costs) -> dict[str, Any]:
    """Return exact-linked TWR and peak drawdown as ratios; excess is in percentage points.

    The opening balance is already funded. At least two observations are needed.
    A missing intermediate mark or zero segment denominator invalidates the whole
    linked path, but never discards independently measurable endpoint P&L.
    """
    if not points:
        raise ValueError("missing_opening")
    missing: list[str] = []
    last_at = None
    opening = after = None
    flows = Fraction()
    nav = peak = Fraction(1)
    max_drawdown = Fraction()
    linked = comparable = len(points) >= 2
    if not linked:
        missing.append("insufficient_points")
    first_index = index = None
    for i, point in enumerate(points):
        at = _instant(point.at)
        if last_at is not None and at <= last_at:
            raise ValueError("unordered_points")
        last_at = at
        if type(point.reconciled) is not bool:
            raise ValueError("invalid_reconciliation")
        before = _number(point.assets_before) if point.assets_before is not None else None
        flow = _number(point.flow, signed=True)
        if i == 0:
            if flow:
                raise ValueError("opening_already_funded")
            opening = before
        if before is None:
            missing.append(f"assets_before[{i}]")
            linked = False
        if i and after == 0:
            missing.append(f"zero_denominator[{i}]")
            linked = False
        if i and linked and before is not None and after:
            nav *= before / after
            peak = max(peak, nav)
            max_drawdown = max(max_drawdown, 1 - nav / peak)
        flows += flow
        after = before + flow if before is not None else None
        if after is not None and after < 0:
            raise ValueError("withdrawal_exceeds_assets")
        if before == 0 and flow > 0:
            # A recapitalization at zero NAV has no defined existing unit price.
            missing.append(f"zero_unit_price[{i}]")
            linked = False
        index = _number(point.benchmark) if point.benchmark is not None else None
        if not index:
            comparable = False
            missing.append(f"benchmark[{i}]")
        if i == 0:
            first_index = index

    pnl = (
        after - opening - flows
        if opening is not None and after is not None and len(points) > 1
        else None
    )
    twr = nav - 1 if linked else None
    reference = index / first_index - 1 if comparable and first_index and index else None
    excess = 100 * (twr - reference) if twr is not None and reference is not None else None
    return {
        "net_flow": _text(flows),
        "ending_assets": _text(after),
        "trading_pnl": _text(pnl),
        **_costs(costs, pnl, missing),
        "twr": _text(twr),
        "max_drawdown": _text(max_drawdown if linked else None),
        "benchmark_return": _text(reference),
        "excess_pp": _text(excess),
        "provisional": not linked or any(not point.reconciled for point in points),
        "missing": missing,
    }

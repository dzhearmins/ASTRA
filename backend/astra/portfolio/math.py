"""Integer-fen projection of effective, ordered SIM settlement records only."""

import re
from typing import Any

_AMOUNT = re.compile(r"(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,2})?")
_DAYS = ("2024-03-05", "2024-04-03")


def fen(value: str) -> int:
    if not isinstance(value, str) or not _AMOUNT.fullmatch(value):
        raise ValueError("invalid_amount")
    whole, _, fraction = value.partition(".")
    return int(whole) * 100 + int(fraction.ljust(2, "0"))


def money(value: int) -> str:
    if type(value) is not int:
        raise ValueError("invalid_fen")
    whole, fraction = divmod(abs(value), 100)
    return f"{'-' if value < 0 else ''}{whole}.{fraction:02d}"


def _half_up(numerator: int, denominator: int) -> int:
    # All allocations and estimates are nonnegative, even on losing sales.
    return (2 * numerator + denominator) // (2 * denominator)


def _estimate(amount: int) -> str:
    return money(max(500, _half_up(amount, 2000)))


def commission(amount: str) -> str:
    """Illustrative one-sided commission, never applied to settled cash."""
    return _estimate(fen(amount))


def _shares(value: object, minimum: int = 0) -> int:
    if type(value) is not int or not minimum <= value <= 1_000_000:
        raise ValueError("invalid_quantity")
    return value


def replay(records: list[dict[str, Any]], trade_date: str) -> dict[str, Any]:
    """Caller resolves reversals, identity, duplicate executions and intraday order."""
    if trade_date not in _DAYS or not records or records[0].get("kind") != "OPEN":
        raise ValueError("invalid_replay")
    opening = records[0]
    day = opening.get("trade_date")
    if day not in _DAYS or day > trade_date:
        raise ValueError("invalid_trade_date")
    cash = fen(opening.get("cash", ""))
    frozen = fen(opening.get("frozen", ""))
    cost: int | None = fen(opening.get("cost", ""))
    quantity = _shares(opening.get("quantity"))
    sellable = _shares(opening.get("sellable"))
    if frozen > cash or sellable > quantity or (quantity == 0 and cost != 0):
        raise ValueError("invalid_opening")

    fees = dividends = 0
    realized: int | None = 0
    issues: dict[str, None] = {}
    orders: dict[tuple[str, str], int] = {}
    for record in records[1:]:
        current = record.get("trade_date")
        if current not in _DAYS or not day <= current <= trade_date:
            raise ValueError("invalid_trade_date")
        if current != day:
            day = current
            sellable = quantity if cost is not None else 0
        kind = record.get("kind")
        if kind == "DIVIDEND":
            amount = fen(record.get("amount", ""))
            if not amount:
                raise ValueError("invalid_dividend")
            cash += amount
            dividends += amount
            continue
        if kind not in ("BUY", "SELL"):
            raise ValueError("invalid_record_kind")
        shares = _shares(record.get("quantity"), 1)
        price = fen(record.get("price", ""))
        fee = fen(record.get("fee", ""))
        order = record.get("order_id")
        if (
            not price
            or not isinstance(order, str)
            or not re.fullmatch(r"SIM-[A-Z0-9-]{1,44}", order)
        ):
            raise ValueError("invalid_fill")
        if record.get("fee_status") == "ESTIMATED":
            issues["存在未确认费用"] = None
        elif record.get("fee_status") != "CONFIRMED":
            raise ValueError("invalid_fee_status")
        fees += fee
        gross = price * shares
        opposite = "BUY" if kind == "SELL" else "SELL"
        if (order, opposite) in orders:
            issues["同一委托号出现相反方向"] = None
        orders[order, kind] = orders.get((order, kind), 0) + gross
        if kind == "BUY":
            cash -= gross + fee
            quantity += shares
            if cost is not None:
                cost += gross + fee
        else:
            cash += gross - fee
            if shares > sellable:
                issues["卖出超过当日可卖数量"] = None
            if shares > quantity:
                # Keep the reported flow and signed balance. No synthetic inventory
                # or profit can be reconstructed until the offending fill is corrected.
                issues["卖出超过持有数量，成本及已实现损益未知"] = None
                cost = realized = None
            elif cost is not None and realized is not None:
                allocated = _half_up(cost * shares, quantity)
                cost -= allocated
                realized += gross - fee - allocated
            quantity -= shares
            sellable = max(0, sellable - shares)
        if cash < frozen:
            issues["可用现金不足"] = None
        if cash < 0:
            issues["现金余额为负"] = None

    if day != trade_date:
        sellable = quantity if cost is not None else 0
    return {
        "cash": money(cash),
        "frozen": money(frozen),
        "available": money(cash - frozen),
        "quantity": quantity,
        "sellable": sellable,
        "cost": money(cost) if cost is not None else None,
        "fees": money(fees),
        "realized": money(realized) if realized is not None else None,
        "dividends": money(dividends),
        "issues": list(issues),
        "commissions": [
            {"order_id": order, "amount": money(amount), "estimate": _estimate(amount)}
            for (order, _), amount in orders.items()
        ],
    }

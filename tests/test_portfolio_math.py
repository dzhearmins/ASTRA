from copy import deepcopy
from typing import Any

import pytest

from astra.portfolio.math import commission, fen, money, replay

FIRST = "2024-03-05"
NEXT = "2024-04-03"
type Row = dict[str, Any]


def opening(**changes: object) -> Row:
    return {
        "kind": "OPEN",
        "trade_date": FIRST,
        "quantity": 0,
        "sellable": 0,
        "cost": "0",
        "cash": "20000",
        "frozen": "0",
        **changes,
    }


def fill(**changes: object) -> Row:
    return {
        "kind": "BUY",
        "trade_date": FIRST,
        "price": "18.72",
        "fee": "5",
        "quantity": 100,
        "fee_status": "CONFIRMED",
        "order_id": "SIM-O1",
        **changes,
    }


def test_amount_precision() -> None:
    assert fen("9999999999.99") == 999999999999
    assert fen("0") == 0 and fen("0.1") == 10 and fen("0.01") == 1
    assert money(-1) == "-0.01" and money(-109) == "-1.09" and money(0) == "0.00"
    with pytest.raises(ValueError):
        money(True)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "00",
        "01.1",
        "10000000000",
        "0.001",
        "1.",
        ".5",
        "1e1",
        "-1",
        "+1",
        " 1",
        "1\n",
        "１２",
        "NaN",
        "Infinity",
        1.0,
        None,
        True,
    ],
)
def test_invalid_amount(value: Any) -> None:
    with pytest.raises(ValueError):
        fen(value)


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("1872", "5.00"),
        ("10000", "5.00"),
        ("20000", "10.00"),
        ("10009.99", "5.00"),
        ("10010.00", "5.01"),
    ],
)
def test_commission(amount: str, expected: str) -> None:
    assert commission(amount) == expected


def test_split_fill_no_double_fee_or_mutation() -> None:
    records = [opening(frozen="200"), fill(quantity=41, fee="0"), fill(quantity=59)]
    saved = deepcopy(records)
    projection = replay(records, FIRST)
    assert projection == {
        "cash": "18123.00",
        "frozen": "200.00",
        "available": "17923.00",
        "cost": "1877.00",
        "quantity": 100,
        "sellable": 0,
        "fees": "5.00",
        "realized": "0.00",
        "dividends": "0.00",
        "issues": [],
        "commissions": [{"order_id": "SIM-O1", "amount": "1872.00", "estimate": "5.00"}],
    }
    assert replay(records, NEXT)["sellable"] == 100
    assert records == saved
    assert replay([opening(frozen="200"), fill()], FIRST) == projection


def test_weighted_cost_half_up_and_last_share() -> None:
    records = [
        opening(quantity=1, sellable=1, cost="1"),
        fill(quantity=1, price="2", fee="0.01"),
        fill(kind="SELL", quantity=1, price="1", fee="0.01", order_id="SIM-S"),
    ]
    partial = replay(records, FIRST)
    assert (partial["cost"], partial["realized"], partial["sellable"]) == ("1.50", "-0.52", 0)
    records.append(
        fill(kind="SELL", trade_date=NEXT, quantity=1, price="3", fee="0.02", order_id="SIM-S2")
    )
    records.append({"kind": "DIVIDEND", "trade_date": NEXT, "amount": "0.25"})
    sold = replay(records, NEXT)
    assert sold["quantity"] == sold["sellable"] == 0 and sold["cost"] == "0.00"
    assert (sold["realized"], sold["dividends"], sold["cash"], sold["fees"]) == (
        "0.96",
        "0.25",
        "20002.21",
        "0.04",
    )
    assert not sold["issues"]


def test_reversed_buy_preserves_oversell_and_unknown_cost() -> None:
    original = opening()
    sale = fill(kind="SELL", trade_date=NEXT, order_id="SIM-S")
    assert not replay([original, fill(), sale], NEXT)["issues"]
    # The ledger removes the reversed buy, never the surviving sale.
    result = replay([original, sale], NEXT)
    assert result["cash"] == "21867.00" and result["quantity"] == -100
    assert result["issues"] and result["sellable"] == 0
    assert result["cost"] is None and result["realized"] is None
    later = replay([original, sale, fill(trade_date=NEXT, quantity=200)], NEXT)
    assert later["quantity"] == 100 and later["sellable"] == 0
    assert later["issues"] and later["cost"] is None and later["realized"] is None


def test_same_day_sale_and_estimated_fee_do_not_disappear() -> None:
    sale = fill(kind="SELL", quantity=20, order_id="SIM-S")
    blocked = replay([opening(), fill(), sale], FIRST)
    assert blocked["issues"] and blocked["quantity"] == 80 and blocked["sellable"] == 0
    estimated = replay([opening(), fill(fee="2.34", fee_status="ESTIMATED")], NEXT)
    assert estimated["issues"] and estimated["fees"] == "2.34" and estimated["cash"] == "18125.66"
    assert replay([opening(), fill(), fill(kind="SELL", trade_date=NEXT)], NEXT)["issues"]


def test_cash_shortfall_survives_subsequent_credits() -> None:
    records = [opening(cash="1900", frozen="100"), fill()]
    below = replay(records, FIRST)
    assert below["available"] == "-77.00" and below["issues"]
    records.append(fill())
    assert replay(records, FIRST)["cash"] == "-1854.00"
    records.append({"kind": "DIVIDEND", "trade_date": FIRST, "amount": "2000"})
    restored = replay(records, FIRST)
    assert restored["available"] == "46.00" and restored["issues"]


@pytest.mark.parametrize(
    "records",
    [
        [],
        [fill()],
        [opening(), opening()],
        [opening(cost="1")],
        [opening(sellable=1)],
        [opening(frozen="20001")],
        [opening(), fill(quantity=True)],
        [opening(), fill(quantity=0)],
        [opening(), fill(quantity=1000001)],
        [opening(), fill(price="0")],
        [opening(), fill(fee_status="OTHER")],
        [opening(), fill(trade_date=NEXT)],
        [opening(), {"kind": "DIVIDEND", "trade_date": FIRST, "amount": "0"}],
        [opening(), fill(kind="REVERSE")],
    ],
)
def test_reject_invalid_math_inputs(records: list[Row]) -> None:
    with pytest.raises(ValueError):
        replay(records, FIRST)


def test_no_implicit_calendar_or_reordering() -> None:
    with pytest.raises(ValueError):
        replay([opening()], "2024-03-06")
    with pytest.raises(ValueError):
        replay([opening(), fill(trade_date=NEXT), fill()], NEXT)

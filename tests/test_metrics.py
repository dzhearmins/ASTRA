from decimal import Decimal, localcontext
from typing import Any

import pytest

from astra.predictions.metrics import calculate


def row(
    key: str, p: str, y: int | None, q: str | None = "0.5", status: str = "verified"
) -> dict[str, Any]:
    return {"event_key": key, "p": p, "q": q, "y": y, "status": status}


def test_frozen_example_and_wilson() -> None:
    rows = [row("A", "0.9", 1), row("B", "0.6", 0)]
    with localcontext(prec=3):
        data = calculate(rows)
    assert data == calculate(rows[::-1])
    assert data["registered"] == data["verified"] == data["comparable"] == 2
    assert (data["bs"], data["bs_ref"], data["bss"]) == ("0.185", "0.25", "0.26")
    assert data["accuracy"] == "0.5"
    assert Decimal(data["accuracy_low"]).quantize(Decimal("0.000001")) == Decimal("0.094531")
    assert Decimal(data["accuracy_high"]).quantize(Decimal("0.000001")) == Decimal("0.905469")
    revised = calculate([row("A", "0.8", 1)])
    assert revised["registered"] == 1 and revised["bs"] == "0.04"
    assert calculate(rows) == data


def test_unresolved_not_scored() -> None:
    unresolved = [row(s, "0.8", None, None, s) for s in ("pending", "unverifiable", "abstained")]
    for rows in ([], unresolved):
        data = calculate(rows)
        assert data["registered"] == len(rows) and data["verified"] == 0
        for metric in (
            "bs",
            "bs_ref",
            "bs_comparable",
            "bss",
            "accuracy",
            "accuracy_low",
            "accuracy_high",
        ):
            assert data[metric] is None
        assert len(data["bins"]) == 10
        assert all(
            b["count"] == 0 and b["mean_p"] is None and b["observed"] is None for b in data["bins"]
        )
    mixed = calculate([*unresolved, row("verified", "0.60", 0)])
    assert mixed["registered"] == 4
    assert mixed["pending"] == mixed["abstained"] == mixed["unverifiable"] == mixed["verified"] == 1
    assert (mixed["bs"], mixed["bss"], mixed["accuracy_low"]) == ("0.36", "-0.44", "0")


def test_comparable_subset_and_zero_denominator() -> None:
    unknown = row("unknown", "1", 0, None)
    data = calculate([unknown])
    assert data["bs"] == "1" and data["bs_ref"] is None and data["bss"] is None
    paired = calculate([unknown, row("known", "0.75", 1)])
    assert paired["comparable"] == 1 and paired["verified"] == 2
    assert paired["bs"] == "0.53125" and paired["bs_comparable"] == "0.0625"
    assert paired["bs_ref"] == "0.25" and paired["bss"] == "0.75"
    perfect = calculate([row("a", "0.6", 1, "1")])
    assert perfect["bs_ref"] == "0" and perfect["bss"] is None
    tiny = calculate([row("tiny", "0.000002", 0, "0.000001")])
    assert tiny["bs_ref"] == "0.000000000001" and tiny["bss"] == "-3"


def test_bins_tie_and_last_endpoint() -> None:
    rows = [row(str(i), f"0.{i}", int(i >= 5)) for i in range(10)]
    data = calculate([*rows, row("one", "1.000000", 1), row("below", "0.499999", 0)])
    assert data["accuracy"] == data["accuracy_high"] == "1"
    assert [b["count"] for b in data["bins"]] == [1, 1, 1, 1, 2, 1, 1, 1, 1, 2]
    assert data["bins"][4]["mean_p"] == "0.4499995"
    assert data["bins"][5]["lower"] == "0.5"
    assert data["bins"][9] == {
        "lower": "0.9",
        "upper": "1",
        "mean_p": "0.95",
        "observed": "1",
        "count": 2,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"event_key": ""},
        {"event_key": "  "},
        {"event_key": 1},
        {"p": 0.5},
        {"p": None},
        {"p": "NaN"},
        {"p": "1.000001"},
        {"p": "-0.1"},
        {"p": "0.1234567"},
        {"q": "Infinity"},
        {"q": " 0"},
        {"q": True},
        {"status": "pending"},
        {"status": "unverifiable"},
        {"status": "abstained"},
        {"status": "other"},
        {"y": True},
        {"y": 1.0},
        {"y": 2},
        {"y": None},
        {"y": "1"},
    ],
)
def test_invalid_rows(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        calculate([{**row("A", "0.5", 1), **changes}])


def test_duplicate_and_missing_field() -> None:
    with pytest.raises(ValueError):
        calculate([row("same", "0.6", 1), row("same", "0.8", None, status="pending")])
    with pytest.raises(ValueError):
        calculate([{}])

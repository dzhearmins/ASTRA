"""Calibration for one frozen prediction per event; revisions use a separate call."""

import re
from decimal import Context, Decimal, localcontext
from typing import Any

_PROBABILITY = re.compile(r"(?:0(?:\.[0-9]{1,6})?|1(?:\.0{1,6})?)")
_Z = Decimal("1.959963984540054")  # Two-sided Wilson 95% normal quantile.


def _probability(value: object) -> Decimal:
    if not isinstance(value, str) or not _PROBABILITY.fullmatch(value):
        raise ValueError("invalid_probability")
    return Decimal(value)


def _text(value: Decimal) -> str:
    return format(value.normalize(), "f") if value else "0"


def _mean(total: Decimal, count: int) -> str | None:
    return _text(total / count) if count else None


def _wilson(hits: int, n: int) -> tuple[str | None, str | None]:
    if not n:
        return None, None
    z2 = _Z**2
    center = hits + z2 / 2
    radius = _Z * (Decimal(hits * (n - hits)) / n + z2 / 4).sqrt()
    # Exact endpoints avoid a rounding residue at zero or one.
    low = _text((center - radius) / (n + z2)) if hits else "0"
    high = _text((center + radius) / (n + z2)) if hits < n else "1"
    return low, high


def calculate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Score verified rows only. Compare AI and baseline on identical observations."""
    with localcontext(Context(prec=36)):
        return _calculate(rows)


def _calculate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts = dict.fromkeys(("verified", "pending", "unverifiable", "abstained"), 0)
    keys: set[str] = set()
    hits = comparable = 0
    loss = paired_loss = reference = Decimal(0)
    sizes = [0] * 10
    predicted = [Decimal(0)] * 10
    observed = [Decimal(0)] * 10
    for row in rows:
        if not isinstance(row, dict) or not {"event_key", "p", "q", "y", "status"} <= row.keys():
            raise ValueError("invalid_prediction")
        key, status, y = row["event_key"], row["status"], row["y"]
        if not isinstance(key, str) or not key or key.strip() != key or key in keys:
            raise ValueError("invalid_or_duplicate_event")
        keys.add(key)
        if not isinstance(status, str) or status not in counts:
            raise ValueError("invalid_status")
        counts[status] += 1
        p = _probability(row["p"])
        q = _probability(row["q"]) if row["q"] is not None else None
        if status != "verified":
            if y is not None:
                raise ValueError("unexpected_outcome")
            continue
        if type(y) is not int or y not in (0, 1):
            raise ValueError("invalid_outcome")
        hits += int((p >= Decimal("0.5")) == bool(y))
        squared = (p - y) ** 2
        loss += squared
        if q is not None:
            comparable += 1
            paired_loss += squared
            reference += (q - y) ** 2
        index = min(int(10 * p), 9)
        sizes[index] += 1
        predicted[index] += p
        observed[index] += y

    n = counts["verified"]
    low, high = _wilson(hits, n)
    return {
        "registered": len(keys),
        **counts,
        "comparable": comparable,
        "bs": _mean(loss, n),
        "bs_comparable": _mean(paired_loss, comparable),
        "bs_ref": _mean(reference, comparable),
        "bss": _text(1 - paired_loss / reference) if reference else None,
        "accuracy": _mean(Decimal(hits), n),
        "accuracy_low": low,
        "accuracy_high": high,
        "bins": [
            {
                "lower": _text(Decimal(i) / 10),
                "upper": _text(Decimal(i + 1) / 10),
                "count": count,
                "mean_p": _mean(predicted[i], count),
                "observed": _mean(observed[i], count),
            }
            for i, count in enumerate(sizes)
        ],
    }

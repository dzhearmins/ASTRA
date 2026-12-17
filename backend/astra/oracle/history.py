"""Raw, never adjusted SIM daily observations, paged newest first."""

import sqlite3
from decimal import Decimal
from typing import Any

from astra.oracle.financials import utc


def history(
    db: sqlite3.Connection, security_id: str, as_of: str, limit: int, before: str | None
) -> list[dict[str, Any]]:
    cutoff = utc(as_of)
    if not db.execute(
        "SELECT 1 FROM sim_security_history WHERE security_id=? AND effective_at<=? AND available_at<=?",
        (security_id, cutoff, cutoff),
    ).fetchone():
        raise KeyError(security_id)
    rows = db.execute(
        """WITH visible AS (
        SELECT *, row_number() OVER (PARTITION BY trade_date ORDER BY revision DESC) AS rank
        FROM sim_daily_unadjusted WHERE security_id=? AND source_id='SIM-QUOTES' AND available_at<=?
        AND (? IS NULL OR trade_date<?)) SELECT * FROM visible WHERE rank=1 ORDER BY trade_date DESC LIMIT ?""",
        (security_id, cutoff, before, before, limit),
    )
    result = []
    for row in rows:
        item = {
            k: row[k]
            for k in (
                "security_id",
                "source_id",
                "trade_date",
                "observed_at",
                "published_at",
                "fetched_at",
                "available_at",
                "revision",
                "status",
                "action_version",
                "volume_shares",
            )
        }
        for field in ("open", "high", "low", "close", "previous_close", "turnover"):
            item[field] = format(Decimal(row[field + "_fen"]).scaleb(-2), ".2f")
        item["turnover_rate"] = format(Decimal(row["turnover_rate_ppm"]).scaleb(-6), "f")
        item["adjustment"] = "RAW"
        item["units"] = {"price": "CNY/share", "volume": "share", "turnover": "CNY"}
        result.append(item)
    return result

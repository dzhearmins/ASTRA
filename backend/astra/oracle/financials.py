"""Point-in-time cash-flow disclosures. Unknown publication time is never visible."""

import sqlite3
from datetime import UTC, datetime
from typing import Any


def utc(value: str) -> str:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("timezone_required")
    return parsed.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def disclosures(
    db: sqlite3.Connection, as_of: str, company_id: str | None = None
) -> list[dict[str, Any]]:
    rows = db.execute(
        """WITH visible AS (
          SELECT *, row_number() OVER (
              PARTITION BY company_id,report_period,basis ORDER BY revision DESC
          ) AS rank FROM sim_disclosures
          WHERE available_at<=? AND (? IS NULL OR company_id=?)
        ) SELECT company_id,source_id,report_period,basis,revision,published_at,fetched_at,
                 available_at,cash_flow,reason,summary,'CNY' AS unit
          FROM visible WHERE rank=1 ORDER BY company_id, report_period DESC, basis""",
        (utc(as_of), company_id, company_id),
    )
    return [dict(row) for row in rows]


def evidence(db: sqlite3.Connection, as_of: str) -> list[dict[str, str]]:
    # Keep the original sim-v1 shape: pre-upgrade checkpoint hashes stay valid.
    return [
        {key: row[key] for key in ("source_id", "available_at", "summary")}
        for row in disclosures(db, as_of)
    ]

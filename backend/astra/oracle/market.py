"""Read-only point-in-time overview of the SIM fixture, never an external feed."""

import sqlite3
from datetime import UTC, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

_BEIJING = timezone(timedelta(hours=8))  # Fixed offset for the 2024 fixture only.
_MAX_AGE = timedelta(seconds=60)


def _phase(db: sqlite3.Connection, local: datetime, cutoff: str) -> str:
    day = db.execute(
        """SELECT is_open FROM sim_calendar WHERE trade_date=? AND available_at<=?
           ORDER BY available_at DESC LIMIT 1""",
        (local.date().isoformat(), cutoff),
    ).fetchone()
    if day is None:
        return "UNKNOWN"
    if not day[0]:
        return "HOLIDAY"
    clock = local.time()
    if time(11, 30) <= clock < time(13):
        return "LUNCH"
    if time(9, 30) <= clock < time(15):
        return "OPEN"
    return "CLOSED"


def _sources(
    db: sqlite3.Connection, cutoff: str, now: datetime, phase: str
) -> list[dict[str, str]]:
    rows = db.execute(
        """SELECT s.source_id, s.enabled, h.available_at, h.status, h.reason
           FROM sim_sources s LEFT JOIN sim_source_status h ON h.source_id=s.source_id
           AND h.available_at=(SELECT MAX(available_at) FROM sim_source_status
                               WHERE source_id=s.source_id AND available_at<=?)
           ORDER BY s.source_id""",
        (cutoff,),
    )
    result = []
    for source_id, enabled, available, status, reason in rows:
        if not enabled:
            status, reason = "DISABLED", "离线模式，未授权外联"
        elif not available:
            status, reason = "UNAVAILABLE", "该时点无模拟采集记录"
        elif status == "HEALTHY":
            if phase != "OPEN":
                status, reason = "STALE", "非已知交易时段，不视为实时更新"
            elif now - datetime.fromisoformat(available) > _MAX_AGE:
                status, reason = "STALE", "模拟采集记录超过 60 秒"
        result.append({"source_id": source_id, "status": status, "reason": reason})
    return result


_SECURITIES = """
WITH visible AS (
    SELECT security_id,name,status,
           ROW_NUMBER() OVER (PARTITION BY security_id ORDER BY effective_at DESC,available_at DESC) AS pos
    FROM sim_security_history WHERE effective_at<=:at AND available_at<=:at
), quotes AS (
    SELECT security_id,price_fen,observed_at,
           ROW_NUMBER() OVER (PARTITION BY security_id ORDER BY observed_at DESC,revision DESC) AS pos
    FROM sim_quotes WHERE source_id='SIM-QUOTES' AND available_at<=:at AND trade_date=:day
)
SELECT s.security_id,s.company_id,v.name,v.status,q.price_fen,q.observed_at
FROM sim_securities s JOIN visible v ON s.security_id=v.security_id AND v.pos=1
LEFT JOIN quotes q ON s.security_id=q.security_id AND q.pos=1
ORDER BY s.security_id
"""


def overview(db: sqlite3.Connection, as_of: str) -> dict[str, Any]:
    instant = datetime.fromisoformat(as_of)
    if instant.tzinfo is None or instant > datetime.now(UTC):
        raise ValueError("invalid_as_of")
    local = instant.astimezone(_BEIJING)
    day = local.date().isoformat()
    cutoff = instant.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    phase = _phase(db, local, cutoff)
    sources = _sources(db, cutoff, instant, phase)
    feed = next((s["status"] for s in sources if s["source_id"] == "SIM-QUOTES"), "UNAVAILABLE")
    securities = []
    for security, company, name, status, fen, observed in db.execute(
        _SECURITIES, {"at": cutoff, "day": day}
    ):
        freshness = feed
        if status != "ACTIVE" or observed is None:
            freshness = "UNAVAILABLE"
        elif feed == "HEALTHY" and instant - datetime.fromisoformat(observed) > _MAX_AGE:
            freshness = "STALE"
        # Keep the observation time for diagnosis, never show stale prices as current.
        price = format(Decimal(fen).scaleb(-2), ".2f") if freshness == "HEALTHY" else None
        securities.append(
            {
                "security_id": security,
                "company_id": company,
                "name": name,
                "status": status,
                "price": price,
                "unit": "元/股",
                "observed_at": observed,
                "freshness": freshness,
            }
        )
    active = [s["freshness"] for s in securities if s["status"] == "ACTIVE"]
    if feed == "HEALTHY" and (not active or any(f != "HEALTHY" for f in active)):
        source = next(s for s in sources if s["source_id"] == "SIM-QUOTES")
        if "HEALTHY" in active:
            source.update(status="PARTIAL", reason="部分模拟报价缺失或过期")
        elif "STALE" in active:
            source.update(status="STALE", reason="模拟行情观测超过 60 秒")
        else:
            source.update(status="UNAVAILABLE", reason="无有效模拟报价")
    return {
        "as_of": cutoff,
        "trade_date": day,
        "phase": phase,
        "securities": securities,
        "sources": sources,
    }

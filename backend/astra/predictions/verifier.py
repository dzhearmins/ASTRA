"""Read-only, deterministic adjudication for the two-clock OFFLINE experiment only."""

import re
import sqlite3
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from astra.oracle.financials import utc

_START = "2024-03-05T02:00:00.000000Z"
_DUE = "2024-04-03T02:00:00.000000Z"
_AMOUNT = r"-?(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,2})?"


def _event_id(step: int) -> str:
    return uuid5(NAMESPACE_URL, f"astra:hermes:SIM-A:FY2023:{step}").hex


def _rule() -> dict[str, Any]:
    # Closed schema and fixed baseline for this single seeded experiment; no later
    # evidence is needed to identify a changed rule or reconstruct its references.
    return {
        "rule_id": "offline.sim-a.fy2023.cash-flow.v1",
        "question": "模拟甲 2023 年累计经营现金流第二版是否不低于首版？",
        "company_id": "SIM-A",
        "report_period": "2023-12-31",
        "basis": "CUMULATIVE",
        "unit": "CNY",
        "initial_value": "100",
        "as_of": _START,
        "due_at": _DUE,
        "refs": ["SIM-A-v1", _event_id(1)],
        "source": "ORACLE 模拟财报与 HERMES 的 SIM-ISSUER / A-2023 / FY2023 公告链",
        "comparison": "仅比较第二版与首版的人民币金额，第二版大于或等于首版记 1，否则记 0。",
        "clock": "使用固定模拟时点，不按交易日顺延；财务金额不复权。",
        "support": "首版披露经营现金流 100 元，作为比较基准。",
        "counterexample": "后续修订可能下调经营现金流。",
        "invalid_if": "截止时任一版本无可见正式来源、事件失链、口径不符、金额缺失或冲突，均无法验证。",
    }


def _amount(db: sqlite3.Connection, revision: int) -> Decimal | None:
    """Read the exact revision, not the latest available revision or an Agent judgment."""
    cutoff = _START if revision == 1 else _DUE
    row = db.execute(
        """SELECT d.cash_flow, d.published_at, d.fetched_at, d.available_at,
                  e.fact, e.available_at AS event_at, s.published_at AS issued_at,
                  s.fetched_at AS received_at, s.available_at AS source_at
           FROM sim_disclosures d JOIN hermes_events e ON e.company_id=d.company_id
           JOIN hermes_sources s ON s.event_id=e.event_id AND s.revision=d.revision
           WHERE d.company_id='SIM-A' AND d.report_period='2023-12-31'
             AND d.basis='CUMULATIVE' AND d.revision=:rev AND d.source_id=:source
             AND d.available_at<=:cutoff AND d.reason IS NULL
             AND e.chain_id='FY2023' AND e.step=:rev AND e.category='业绩公告'
             AND e.event_id=:event AND e.previous_id IS :previous AND e.available_at<=:cutoff
             AND s.source_id='SIM-ISSUER' AND s.document_id='A-2023' AND s.available_at<=:cutoff""",
        {
            "rev": revision,
            "source": f"SIM-A-v{revision}",
            "event": _event_id(revision),
            "previous": None if revision == 1 else _event_id(1),
            "cutoff": cutoff,
        },
    ).fetchone()
    if row is None:
        return None
    for key in (
        "published_at",
        "fetched_at",
        "available_at",
        "event_at",
        "issued_at",
        "received_at",
        "source_at",
    ):
        stamp = row[key]
        try:
            if not isinstance(stamp, str) or utc(stamp) != stamp or stamp > cutoff:
                return None
        except (ValueError, OverflowError):
            return None
    if row["event_at"] > row["source_at"]:
        return None
    if revision == 2 and min(row["available_at"], row["event_at"], row["source_at"]) <= _START:
        return None
    # The two fixture facts have a strict grammar. Never extract a number from
    # free text, a user prompt, the model's answer or a third-party reprint.
    prefix = "模拟甲披露经营现金流" if revision == 1 else "模拟甲将经营现金流修订为"
    fact = re.fullmatch(rf"{prefix} ({_AMOUNT}) 元。", row["fact"])
    cash = row["cash_flow"]
    if not fact or not isinstance(cash, str) or not re.fullmatch(_AMOUNT, cash):
        return None
    amount = Decimal(cash)
    return amount if amount == Decimal(fact[1]) else None


def freeze(db: sqlite3.Connection, as_of: str) -> dict[str, Any]:
    if utc(as_of) != _START:
        raise ValueError("invalid registration clock")
    rule = _rule()
    known_revision = db.execute(
        """SELECT 1 FROM sim_disclosures WHERE company_id='SIM-A' AND report_period='2023-12-31'
             AND basis='CUMULATIVE' AND revision>1 AND available_at<=?
           UNION ALL SELECT 1 FROM hermes_events WHERE company_id='SIM-A' AND chain_id='FY2023'
             AND step>1 AND available_at<=? LIMIT 1""",
        (_START, _START),
    ).fetchone()
    if known_revision or _amount(db, 1) != Decimal(rule["initial_value"]):
        raise ValueError("initial evidence missing or inconsistent")
    return rule


def verify(db: sqlite3.Connection, rule: dict[str, Any], as_of: str) -> dict[str, Any]:
    if rule != _rule():
        raise ValueError("unknown or modified rule")
    cutoff = utc(as_of)
    if cutoff < _START:
        raise ValueError("before registration")
    refs = list(rule["refs"])
    if cutoff < _DUE:
        return {"status": "pending", "y": None, "reason": "尚未到达冻结验证时点。", "refs": refs}
    initial = _amount(db, 1)
    revised = _amount(db, 2)
    if initial is None or initial != Decimal(rule["initial_value"]) or revised is None:
        return {"status": "unverifiable", "y": None, "reason": rule["invalid_if"], "refs": refs}
    return {
        "status": "verified",
        "y": int(revised >= initial),
        "reason": f"模拟财报与发行方公告一致：首版 {initial} 元，第二版 {revised} 元。",
        "refs": [*refs, "SIM-A-v2", _event_id(2)],
    }

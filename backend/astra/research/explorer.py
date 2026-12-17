"""One bounded, offline revision experiment. Never interpret questions as authority."""

import re
from decimal import Decimal
from typing import Any

from astra.oracle.financials import utc

type Row = dict[str, Any]
_START = "2024-03-05T02:00:00.000000Z"
_REVIEW = "2024-04-03T02:00:00.000000Z"
_SCOPE = {
    "company_id": "SIM-A",
    "report_period": "2023-12-31",
    "basis": "CUMULATIVE",
    "unit": "CNY",
}


def _time(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("missing_time")
    return utc(value)


def _visible(row: Row, cutoff: str) -> bool:
    available = _time(row.get("available_at"))
    if available < max(_time(row.get("published_at")), _time(row.get("fetched_at"))):
        raise ValueError("inconsistent_time")
    return available <= cutoff


def _sample(financials: list[Row], events: list[Row], cutoff: str) -> tuple[Row, Row]:
    revision = 1 if cutoff == _START else 2
    reports = [
        r
        for r in financials
        if all(r.get(k) == v for k, v in _SCOPE.items()) and _visible(r, cutoff)
    ]
    if len(reports) != 1:
        raise ValueError("missing_or_ambiguous_disclosure")
    row = reports[0]
    value = row.get("cash_flow")
    if (
        type(row.get("revision")) is not int
        or row["revision"] != revision
        or row.get("source_id") != f"SIM-A-v{revision}"
        or not isinstance(value, str)
        or not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value)
        or not isinstance(row.get("summary"), str)
        or row.get("reason") is not None
    ):
        raise ValueError("invalid_disclosure")
    candidates = [
        e
        for e in events
        if e.get("company_id") == "SIM-A"
        and e.get("chain_id") == "FY2023"
        and e.get("step") == revision
        and _time(e.get("available_at")) <= cutoff
    ]
    if len(candidates) != 1:
        raise ValueError("missing_or_ambiguous_event")
    event = candidates[0]
    # This fixture has exactly one CNY amount in each source. Conflicts cannot settle a hypothesis.
    for text in (row["summary"], event.get("fact")):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("missing_amount")
        amounts = re.findall(r"(?<![0-9.,+-])(-?[0-9]+(?:\.[0-9]+)?)\s*元", text)
        if len(amounts) != 1 or Decimal(amounts[0]) != Decimal(value):
            raise ValueError("conflicting_amount")
    sources = event.get("sources")
    if (
        not isinstance(event.get("event_id"), str)
        or not event["event_id"]
        or not isinstance(sources, list)
        or not any(
            isinstance(s, dict)
            and s.get("source_id") == "SIM-ISSUER"
            and s.get("document_id") == "A-2023"
            and s.get("revision") == revision
            and _visible(s, cutoff)
            for s in sources
        )
    ):
        raise ValueError("invalid_event_source")
    if revision == 1 and event.get("previous_id") is not None:
        raise ValueError("invalid_origin")
    if revision == 2 and min(_time(event["available_at"]), _time(row["available_at"])) <= _START:
        raise ValueError("not_new_evidence")
    return row, event


def _register(source: str, question: str | None, value: str, event_id: str) -> dict[str, str]:
    if source == "CURIOSITY":
        question = f"模拟甲 2023 年经营现金流首报 {value} 元，后续修订会低于该值吗？"
    elif (
        source != "HUMAN"
        or not isinstance(question, str)
        or not question.strip()
        or len(question) > 300
    ):
        raise ValueError("invalid_question")
    return {
        **_SCOPE,
        "source": source,
        "question": question,
        "as_of": _START,
        "chain_id": "FY2023",
        "event_id": event_id,
        "source_id": "SIM-A-v1",
        "revision": "1",
        "initial_value": value,
        "hypothesis": "模拟甲 2023 年累计经营现金流后续修订不低于首版。",
        "method": "等待同一公告链的后续披露，按相同报告期、累计口径和人民币单位比较首版与修订值。",
        "invalid_if": f"修订值低于首版 {value} 元。",
        "counterexample": "若重分类调减经营现金流，修订值可能低于首版。",
    }


def plan(
    source: str, question: str | None, as_of: str, financials: list[Row], events: list[Row]
) -> dict[str, str]:
    if _time(as_of) != _START:
        raise ValueError("invalid_start")
    row, event = _sample(financials, events, _START)
    return _register(source, question, row["cash_flow"], event["event_id"])


def _verify(report: Row, row: Row, cutoff: str) -> None:
    evidence = report.get("evidence")
    if (
        report.get("mode") != "OFFLINE"
        or report.get("decision") != "NO_ACTION"
        or _time(report.get("as_of")) != cutoff
        or not isinstance(evidence, list)
        or not all(
            isinstance(e, dict)
            and isinstance(e.get("source_id"), str)
            and _time(e.get("available_at")) <= cutoff
            for e in evidence
        )
    ):
        raise ValueError("invalid_report")
    ids = [e["source_id"] for e in evidence]
    matches = [e for e in evidence if e["source_id"].startswith("SIM-A-")]
    expected = {k: row[k] for k in ("source_id", "available_at", "summary")}
    if report.get("source_ids") != ids or matches != [expected]:
        raise ValueError("evidence_mismatch")


def evaluate(
    plan: dict[str, str], as_of: str, financials: list[Row], events: list[Row], report: Row
) -> Row:
    cutoff = _time(as_of)
    if cutoff not in (_START, _REVIEW):
        raise ValueError("invalid_clock")
    row, event = _sample(financials, events, cutoff)
    _verify(report, row, cutoff)
    initial = plan.get("initial_value", "")
    if not isinstance(initial, str) or not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", initial):
        raise ValueError("invalid_baseline")
    original = _register(
        plan.get("source", ""), plan.get("question"), initial, plan.get("event_id", "")
    )
    if not original["event_id"] or plan != original:
        raise ValueError("invalid_plan")
    refs = [plan["source_id"], plan["event_id"]]
    value = row["cash_flow"]
    if cutoff == _START:
        if event["event_id"] != plan["event_id"] or value != initial:
            raise ValueError("baseline_mismatch")
        return {
            "status": "waiting",
            "conclusion": "inconclusive",
            "decision": "NO_ACTION",
            "counterexample": plan["counterexample"],
            "refs": refs,
            "summary": f"离线模拟：首版经营现金流 {initial} 元，尚无修订可验证假设；缺少连续期间数据。",
            "next_step": "等待同链公告与同口径财报修订，不据单期样本行动。",
        }
    if event.get("previous_id") != plan["event_id"] or event["event_id"] == plan["event_id"]:
        raise ValueError("unrelated_event")
    lower = Decimal(value) < Decimal(initial)
    relation = "低于" if lower else "不低于"
    return {
        "status": "rejected" if lower else "completed",
        "conclusion": "rejected" if lower else "supported",
        "decision": "NO_ACTION",
        "refs": [*refs, row["source_id"], event["event_id"]],
        "counterexample": "本次下修即为反例。" if lower else plan["counterexample"],
        "summary": f"离线模拟：修订值 {value} 元{relation}首版 {initial} 元。仅检验本次修订，不推断长期趋势。",
        "next_step": "归档首版与修订证据，不再重复唤醒。",
    }

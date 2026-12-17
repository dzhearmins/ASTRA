"""Read-only SIM company views reconstructed from stable, time-visible references."""

import json
import sqlite3
from typing import Any

from astra.oracle.market import overview

# Maximum entries per section family. L0 is a card; L3 includes superseded versions.
_LIMITS = (1, 1, 5, 20)
_DISCLOSURES = """
    WITH history AS (
        SELECT *,row_number() OVER (
            PARTITION BY report_period,basis ORDER BY revision DESC
        ) AS position
        FROM sim_disclosures WHERE company_id=:company AND available_at<=:at
    )
    SELECT * FROM history WHERE position=1 OR :level=3
    ORDER BY report_period DESC,basis,revision DESC LIMIT :cap
"""
_EVENTS = """
    SELECT * FROM hermes_events WHERE company_id=:company AND available_at<=:at
    ORDER BY available_at DESC,step DESC,event_id LIMIT :cap
"""
# A replay can use an old cutoff but only becomes knowledge at completion.
# Link to the actual disclosure used then, not the current revision or question text.
_RESEARCH = """
    WITH completed AS (
        SELECT t.task_id,t.as_of,e.at,CASE WHEN json_valid(t.result) THEN t.result END AS report
        FROM tasks t JOIN runtime_events e ON e.resource_id=t.task_id
        WHERE t.status='completed' AND e.type='research.completed' AND e.at<=:at AND t.as_of<=:at
    )
    SELECT c.task_id,c.as_of,c.at,substr(json_extract(c.report,'$.summary'),1,300) AS summary,
           json_group_array(DISTINCT d.source_id) AS refs
    FROM completed c JOIN json_each(c.report,'$.evidence') item
    JOIN sim_disclosures d ON d.source_id=CASE WHEN item.type='object'
        THEN json_extract(item.value,'$.source_id') END
    WHERE d.company_id=:company AND d.available_at<=c.as_of
      AND json_type(c.report,'$.evidence')='array' AND json_type(c.report,'$.summary')='text'
    GROUP BY c.task_id
    ORDER BY c.at DESC,c.task_id LIMIT :cap
"""


def build(db: sqlite3.Connection, company_id: str, as_of: str, level: int) -> dict[str, Any]:
    if type(level) is not int or not 0 <= level <= 3:
        raise ValueError("invalid_level")
    market = overview(db, as_of)
    identities = [s for s in market["securities"] if s["company_id"] == company_id]
    if not identities:
        raise KeyError(company_id)
    cutoff = market["as_of"]
    params = {"company": company_id, "at": cutoff, "level": level, "cap": _LIMITS[level]}
    sections: list[dict[str, Any]] = []
    missing: list[str] = []

    def add(title: str, text: str, *refs: str) -> None:
        sections.append({"title": title, "text": text, "refs": list(refs)})

    for s in identities[: _LIMITS[level]]:
        status = {"ACTIVE": "上市", "SUSPENDED": "停牌", "DELISTED": "退市"}[s["status"]]
        text = f"{s['name']} · {status}"
        if s["price"] is not None:
            text += f" · 模拟报价 {s['price']} {s['unit']}（{s['observed_at']}）"
        else:
            missing.append(f"{s['security_id']} 无有效报价（{s['freshness']}）")
        add("证券身份", text, company_id, s["security_id"])

    reports = db.execute(_DISCLOSURES, params).fetchall()
    if not reports:
        missing.append("该时点无可见财务披露")
    for row in reports:
        basis = "累计" if row["basis"] == "CUMULATIVE" else "单季"
        title = "财务披露" if row["position"] == 1 else "历史披露（已修订）"
        text = f"{row['report_period']} {basis} · {row['summary']}"
        if level >= 2:
            text += f" 版本 {row['revision']}，可见于 {row['available_at']}。"
        if row["cash_flow"] is None:
            missing.append(f"{row['report_period']} 经营现金流：{row['reason']}")
        add(title, text, row["source_id"])

    if level >= 1:
        events = db.execute(_EVENTS, params).fetchall()
        if not events:
            missing.append("该时点无可见事件")
        for event in events:
            text = f"{event['title']} · 事实：{event['fact']}"
            refs = [event["event_id"]]
            if level >= 2:
                text += f" 推论：{event['inference']} 不确定性：{event['uncertainty']}"
                sources = db.execute(
                    """SELECT source_id,document_id,revision FROM hermes_sources
                       WHERE event_id=? AND available_at<=?
                       ORDER BY available_at,source_id,document_id,revision LIMIT ?""",
                    (event["event_id"], cutoff, _LIMITS[level]),
                )
                refs.extend(f"{source}:{doc}:v{revision}" for source, doc, revision in sources)
            if level == 3 and event["previous_id"]:
                refs.append(event["previous_id"])
            add(f"事件 · {event['available_at']}", text, *refs)

        research = db.execute(_RESEARCH, params).fetchall()
        if not research:
            missing.append("该时点无引用本公司披露的已完成研究")
        for study in research:
            text = f"资料截至 {study['as_of']}，研究完成于 {study['at']}。{study['summary']}"
            add(
                "历史研究",
                text,
                study["task_id"],
                *sorted(json.loads(study["refs"]))[: _LIMITS[level]],
            )

    return {
        "company_id": company_id,
        "name": identities[0]["name"],
        "as_of": cutoff,
        "level": level,
        "sections": sections,
        "missing": missing,
    }

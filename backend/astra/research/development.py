"""OFFLINE development suggestions. Acceptance only records a human decision."""

import json
import re
import sqlite3
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from astra.scheduler import Conflict

type Record = dict[str, Any]
_TOPIC = "cash_flow_comparison_v1"
_COPY = {
    "title": "补充连续期间现金流对比工具",
    "description": "离线样本仅提供单个年度的经营现金流及其修订，不能据此判断跨期趋势。",
    "value": "区分同一期财报的修订和不同期间的变化，减少把修订误判为趋势的风险。",
    "acceptance": "按研究时点提取同一企业连续两期同口径经营现金流，标注期间、单位和来源。"
    "缺期或口径不一致时明确提示不可比，不补零，不引用未来修订。",
}
_DECISIONS = {"accept": "accepted", "reject": "rejected"}
_LABELS = {"pending": "待审核", "accepted": "已接受", "rejected": "已拒绝"}


def _event(db: sqlite3.Connection, request_id: str, version: int, kind: str, trace_id: str) -> None:
    at = datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    db.execute(
        "INSERT INTO runtime_events(type,at,resource_id,version,summary,trace_id) VALUES (?,?,?,?,?,?)",
        ("development." + kind, at, request_id, version, kind, trace_id),
    )


def propose(db: sqlite3.Connection, task_id: str) -> str:
    """Called only by the first-round completion handler inside its write transaction."""
    if not db.in_transaction:
        raise RuntimeError("proposal requires the completion transaction")
    task = db.execute(
        "SELECT t.status,t.trace_id,o.request_id FROM tasks t LEFT JOIN development_occurrences o "
        "ON o.task_id=t.task_id WHERE t.task_id=?",
        (task_id,),
    ).fetchone()
    if task is None:
        raise KeyError(task_id)
    if task["status"] != "completed":
        raise Conflict("task not completed")
    if task["request_id"] is not None:
        return str(task["request_id"])
    row = db.execute(
        """INSERT INTO development_requests(request_id,topic,title,description,value,acceptance,version)
           VALUES (:id,:topic,:title,:description,:value,:acceptance,1)
           ON CONFLICT(topic) DO UPDATE SET version=version+1 RETURNING request_id,version""",
        {"id": uuid4().hex, "topic": _TOPIC, **_COPY},
    ).fetchone()
    request_id = str(row["request_id"])
    _event(db, request_id, row["version"], "proposed", task["trace_id"])
    db.execute(
        "INSERT INTO development_occurrences(task_id,request_id,version) VALUES (?,?,?)",
        (task_id, request_id, row["version"]),
    )
    return request_id


def listing(db: sqlite3.Connection) -> list[Record]:
    # One statement keeps the returned version and occurrence list on the same snapshot.
    rows = db.execute(
        """SELECT r.request_id,r.title,r.description,r.value,r.acceptance,r.status,r.version,o.task_id
           FROM development_requests r JOIN development_occurrences o USING (request_id)
           ORDER BY r.request_id,o.version"""
    )
    items: dict[str, Record] = {}
    for row in rows:
        rid = row["request_id"]
        if rid not in items:
            items[rid] = dict(row)
            del items[rid]["task_id"]
            items[rid].update(task_ids=[], count=0)
        items[rid]["task_ids"].append(row["task_id"])
        items[rid]["count"] += 1
    return list(items.values())


def _get(db: sqlite3.Connection, request_id: str) -> Record:
    for item in listing(db):
        if item["request_id"] == request_id:
            return item
    raise KeyError(request_id)


def review(
    db: sqlite3.Connection,
    key: str,
    request_id: str,
    action: str,
    reason: str,
    expected_version: int,
    trace_id: str,
) -> Record:
    if (
        not key.strip()
        or action not in _DECISIONS
        or not reason.strip()
        or type(expected_version) is not int
    ):
        raise ValueError("invalid development review")
    db.execute("BEGIN IMMEDIATE")
    with db:
        prior = db.execute(
            "SELECT * FROM development_reviews WHERE command_key=?", (key,)
        ).fetchone()
        if prior is not None:
            if (prior["request_id"], prior["action"], prior["reason"], prior["version"]) != (
                request_id,
                action,
                reason,
                expected_version + 1,
            ):
                raise Conflict("review key reused with different parameters")
            response: Record = json.loads(prior["response"])
            return response
        item = _get(db, request_id)
        if item["status"] != "pending" or item["version"] != expected_version:
            raise Conflict("request already reviewed or stale version")
        status = _DECISIONS[action]
        version = expected_version + 1
        db.execute(
            "UPDATE development_requests SET status=?,version=? WHERE request_id=?",
            (status, version, request_id),
        )
        _event(db, request_id, version, status, trace_id)
        item.update(status=status, version=version)
        db.execute(
            "INSERT INTO development_reviews(command_key,request_id,action,reason,version,response) VALUES (?,?,?,?,?,?)",
            (key, request_id, action, reason, version, json.dumps(item, ensure_ascii=False)),
        )
        return item


def markdown(db: sqlite3.Connection, request_id: str) -> str:
    """Render only the fixed template, internal hex identifiers, counts and status labels."""
    item = _get(db, request_id)
    if not all(re.fullmatch(r"[0-9a-f]{32}", value) for value in [request_id, *item["task_ids"]]):
        raise ValueError("invalid internal identifier")
    refs = "\n".join(f"- `{task_id}`" for task_id in item["task_ids"])
    return (
        f"# {_COPY['title']}\n\n"
        f"OFFLINE 模拟研究 · `{request_id}` · {_LABELS[item['status']]}\n\n"
        f"## 现象\n\n{_COPY['description']}\n\n"
        f"## 价值\n\n{_COPY['value']}\n\n"
        f"## 验收建议\n\n{_COPY['acceptance']}\n\n"
        f"## 关联任务（{item['count']} 次）\n\n{refs}\n"
    )

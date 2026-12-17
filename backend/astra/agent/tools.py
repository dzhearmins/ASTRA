"""The complete OFFLINE tool surface. No external source or account access."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from astra.oracle.financials import utc

type Snapshot = Callable[[str], list[dict[str, str]]]


@dataclass(frozen=True)
class Tool:
    name: str = "stock_financials"
    version: str = "sim-v1"
    group: str = "financials"
    description: str = "分页读取虚构企业经营现金流，按可见版本取值"
    input_schema: str = "{cursor: nonnegative integer}"
    output_schema: str = "financial_page/v1"
    scope: str = "research.read"
    side_effects: bool = False
    max_rows: int = 2
    max_bytes: int = 2048
    timeout_ms: int = 1000
    cache: bool = False
    audit: str = "references"
    requires_idempotency_key: bool = False


FINANCIALS = Tool()
REGISTRY = {FINANCIALS.name: FINANCIALS}


def authorize(name: str, arguments: object, scope: str) -> int:
    tool = REGISTRY.get(name)
    if tool is None:
        raise ValueError("unknown_tool")
    if scope != tool.scope or tool.side_effects:
        raise ValueError("forbidden_tool")
    if type(arguments) is not dict or arguments.keys() != {"cursor"}:
        raise ValueError("invalid_arguments")
    cursor = arguments["cursor"]
    if type(cursor) is not int or not 0 <= cursor <= 1000:
        raise ValueError("invalid_cursor")
    return cursor


def execute(
    run_id: str, turn: int, as_of: str, scope: str, name: str, arguments: object, snapshot: Snapshot
) -> dict[str, Any]:
    cursor = authorize(name, arguments, scope)
    tool = REGISTRY[name]
    rows = snapshot(as_of)
    if cursor and cursor >= len(rows):
        raise ValueError("invalid_cursor")
    page = rows[cursor : cursor + tool.max_rows]
    end = cursor + len(page)
    result = {
        "run_id": run_id,
        "call_id": uuid5(NAMESPACE_URL, f"astra:{run_id}:{turn}:{name}").hex,
        "scope": scope,
        "status": "ok" if page else "missing",
        "as_of": utc(as_of),
        "freshness": "offline_fixture",
        "source_ids": [row["source_id"] for row in page],
        "units": {"cash_flow": "CNY"},
        "summary": f"模拟资料 {len(page)} 条",
        "records": page,
        "next_cursor": end if end < len(rows) else None,
        "warnings": ["仅离线夹具，不代表真实行情"],
        "error": None,
    }
    if len(json.dumps(result, ensure_ascii=False).encode()) > tool.max_bytes:
        raise ValueError("result_too_large")
    return result

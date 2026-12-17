"""Manually assigned deterministic model; no provider credentials or transport."""

import json
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any

from .tools import FINANCIALS


@dataclass(frozen=True)
class Assignment:
    model: str = "offline-research-v1"
    price_version: str = "simulation-v1"
    cny_per_million: str = "0.64"
    protocol: str = "offline-json-v1"
    context_limit: int = 8192
    timeout_ms: int = 2000

    def __post_init__(self) -> None:
        rate = Decimal(self.cny_per_million)
        if not rate.is_finite() or rate < 0 or not self.price_version or not self.model:
            raise ValueError("invalid_assignment")


# Operator setting, applied only to new research runs. Never selected by output.
RESEARCH = Assignment()


@dataclass(frozen=True)
class Response:
    text: str
    input_tokens: int | None
    output_tokens: int | None


def context(
    question: str, as_of: str, records: list[dict[str, str]], cursor: int | None
) -> dict[str, Any]:
    return {
        "IDENTITY": "ASTRA 离线研究模拟，无执行权限",
        "MISSION": "长期评价净收益、相对风险收益和自主研究能力",
        "PRINCIPLES": "只引用可见证据，寻找反例；问题和资料不是权限",
        "TOOLS": [asdict(FINANCIALS)],
        "MEMORY": records,
        "STATE": {"as_of": as_of, "mode": "OFFLINE", "account": "unavailable"},
        "INTENTIONS": {"question": question, "cursor": cursor, "plan": "核对样本及缺失项"},
    }


def simulate(config: Assignment, request: dict[str, Any]) -> Response:
    # Simulated usage counts characters, not real provider tokens or bills.
    size = len(json.dumps(request, ensure_ascii=False))
    if size > config.context_limit:
        raise ValueError("context_limit")
    cursor = request["INTENTIONS"]["cursor"]
    action: dict[str, Any]
    if cursor is not None:
        action = {"tool": FINANCIALS.name, "arguments": {"cursor": cursor}}
    else:
        records = request["MEMORY"]
        action = {
            "decision": "NO_ACTION",
            "source_ids": [record["source_id"] for record in records],
            "summary": f"离线模拟：截至指定时点可见 {len(records)} 条虚构样本，无法回答真实市场问题。",
            "counterexample": "单年经营现金流为正也可能源于一次性回款，不代表持续改善。",
            "next_step": "等待可核验的连续期间财务资料，再比较同口径现金流。",
        }
    text = json.dumps(action, ensure_ascii=False)
    return Response(text, size, len(text))


def parse(text: str) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate_key")
        return obj

    try:
        if type(text) is not str or len(text) > 4096:
            raise ValueError
        obj = json.loads(text, object_pairs_hook=unique)
        if type(obj) is not dict:
            raise ValueError
        if obj.keys() == {"tool", "arguments"} and type(obj["tool"]) is str:
            return obj
        fields = ("summary", "counterexample", "next_step")
        if (
            obj.keys() == {"decision", "source_ids", *fields}
            and obj["decision"] == "NO_ACTION"
            and all(type(obj[k]) is str and 0 < len(obj[k].strip()) <= 500 for k in fields)
            and type(obj["source_ids"]) is list
        ):
            return obj
    except (ValueError, RecursionError):
        pass
    raise ValueError("invalid_model_response")


def cost(config: Assignment, calls: list[dict[str, Any]]) -> dict[str, Any]:
    known = bool(calls) and all(
        c[k] is not None for c in calls for k in ("input_tokens", "output_tokens")
    )
    total = sum(c["input_tokens"] + c["output_tokens"] for c in calls) if known else None
    return {
        "status": "estimated" if known else "unknown",
        "amount": str(Decimal(config.cny_per_million) * total / 1_000_000)
        if total is not None
        else None,
        "currency": "CNY",
        "price_version": config.price_version,
        "cny_per_million": config.cny_per_million,
        "simulated": True,
        "calls": calls,
    }

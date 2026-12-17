"""Offline-only private-message grammar. No SDK, transport, model or control writes."""

import re
import sqlite3
import unicodedata
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from astra import scheduler
from astra.monitoring import overview

_IDENTITY = {
    "app_id": "SIM-APP",
    "tenant_id": "SIM-TENANT",
    "sender_id": "SIM-OWNER",
    "chat_type": "p2p",
}
_CONTROL = ("/pause", "/pause_ai", "/freeze", "/stop")
_READ = (
    "/status",
    "/account",
    "/positions",
    "/pending",
    "/cost",
    "/tasks",
    "/server",
    "/storage",
    "/models",
    "/context",
    "/today",
    "/help",
    "/panel",
)
_RESEARCH = (
    "/research",
    "/stock",
    "/market",
    "/compare",
    "/review",
    "/explain",
    "/memory",
    "/prediction",
)
_REDIRECT = "请到 Web 工作台核实并操作；此消息未执行任何控制或账务变更。"
_UNSUPPORTED = re.compile(
    r"(?:[a-z][a-z0-9+.-]*://|//|www\.|(?:https?|mailto|file|data|javascript|ftp|lark|feishu):"
    r"|[a-z0-9-]+\.[a-z]{2,}|(?:[0-9]{1,3}\.){3}[0-9]{1,3}|\]\(|<a\s|<img\s"
    r"|^(?:转发|合并转发|附件|forwarded|attachment|>|(?:文件|图片|语音|视频)[:：\s])"
    r"|\[(?:转发|合并转发|附件|文件|图片|语音|视频)\])",
    re.IGNORECASE,
)
_WEB_ONLY = re.compile(
    r"恢复|解除暂停|解锁|重启|成交(?!量|额)|对账|改账|入账|记账|改余额|修改余额|下单|撤单|买入|卖出|转账|改密|口令|密钥|修改配置|修改风控|暂停|紧急停止|冻结|\b(?:resume|unlock|restart|reconcile|password)\b",
    re.IGNORECASE,
)


def classify(event: dict[str, Any]) -> dict[str, str]:
    """Only literal commands from the fixed owner have control semantics."""
    if not isinstance(event, dict) or event.keys() != _IDENTITY.keys() | {"event_id", "text"}:
        raise ValueError("invalid_event")
    if any(type(event[k]) is not str or event[k] != value for k, value in _IDENTITY.items()):
        raise PermissionError("unauthorized_event")
    key, text = event["event_id"], event["text"]
    if type(key) is not str or not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ValueError("invalid_event_id")
    if (
        type(text) is not str
        or not 1 <= len(text) <= 500
        or not text.strip()
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in text)
    ):
        raise ValueError("invalid_text")
    # Normalization is used only to reject or redirect, never to grant authority.
    normalized = unicodedata.normalize("NFKC", text).strip()
    if _UNSUPPORTED.search(normalized):
        raise ValueError("unsupported_content")
    if text in _CONTROL:
        return {"kind": "control", "command": text, "text": text}
    if text in _READ:
        return {"kind": "read", "command": text, "text": text}
    command = text.partition(" ")[0]
    if command in _RESEARCH and "/" not in normalized[1:] and not _WEB_ONLY.search(normalized):
        return {"kind": "research", "command": command, "text": text}
    if (
        re.search(r"/(?:[a-z_]|$)", normalized, re.IGNORECASE)
        or normalized.startswith("/")
        or _WEB_ONLY.search(normalized)
    ):
        return {"kind": "redirect", "command": "", "text": _REDIRECT}
    return {"kind": "research", "command": "", "text": text}


def _storage(storage: dict[str, Any] | None) -> str:
    if storage is None or storage.get("complete") is not True:
        return "存储盘点不可用或不完整，请在 Web 核实。"
    used, limit = storage.get("used_bytes"), storage.get("limit_bytes")
    if (
        type(used) is not int
        or type(limit) is not int
        or not 0 <= used < 2**63
        or limit != 5_000_000_000
    ):
        return "存储数据不可用，请在 Web 核实。"
    return f"项目已用 {used} 字节，配额 {limit} 字节。"


def _read(db: sqlite3.Connection, command: str, storage: dict[str, Any] | None) -> str:
    if command == "/help":
        return f"只读：{' '.join(_READ)}；研究：{' '.join(_RESEARCH)}；暂停：{' '.join(_CONTROL)}。恢复与交割操作请到 Web。"
    if command == "/panel":
        return "请登录 Web 工作台 /astra/ 查看详情；消息不能代替人工确认。"
    if command == "/storage":
        return _storage(storage)
    if command == "/status":
        status = scheduler.status(db)
        scopes = "、".join(status["scopes"]) or "无"
        return f"研究{'已暂停' if status['paused'] else '未暂停'}；控制锁：{scopes}。"
    if command == "/today":
        now = datetime.now(UTC).astimezone(timezone(timedelta(hours=8)))
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        bounds = tuple(
            t.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
            for t in (start, now)
        )
        count = db.execute(
            "SELECT count(*) FROM runtime_events WHERE type='research.completed' AND at BETWEEN ? AND ?",
            bounds,
        ).fetchone()[0]
        return f"北京时间 {now:%Y-%m-%d %H:%M}，今日已完成研究 {count} 项。"
    if command == "/context":
        memories, open_items = db.execute(
            "SELECT (SELECT count(*) FROM atlas_memories),(SELECT count(*) FROM atlas_intentions WHERE closed_at IS NULL)"
        ).fetchone()
        return f"已归档研究 {memories} 项，未关闭意图 {open_items} 项。正文仅在 Web 查看。"
    if command in ("/tasks", "/pending"):
        counts = dict(db.execute("SELECT status,count(*) FROM tasks GROUP BY status"))
        waiting = sum(counts.get(s, 0) for s in ("ready", "running", "paused", "review_required"))
        if command == "/pending":
            return (
                f"未完成研究 {waiting} 项，其中待人工复核 {counts.get('review_required', 0)} 项。"
            )
        return f"研究任务 {sum(counts.values())} 项，已完成 {counts.get('completed', 0)} 项，失败 {counts.get('failed', 0)} 项，未完成 {waiting} 项。"
    if command == "/models":
        version, model = db.execute(
            "SELECT version,model FROM research_models ORDER BY version DESC LIMIT 1"
        ).fetchone()
        return f"手配研究模型 {model}，配置版本 {version}。无真实调用。"
    data = overview.build(db)
    if command == "/server":
        process = data["process"]
        rss = process["rss_bytes"]
        memory = f"{rss} 字节" if rss is not None else "未知"
        return f"当前进程 RSS {memory}；最近 Worker 心跳：{data['worker_at'] or '未知'}。"
    if command == "/cost":
        cost = data["cost"]
        estimate = cost["estimated"]
        label = f"已知估算 {estimate} 元" if estimate is not None else "估算未知"
        return f"模拟调用 {cost['calls']} 次，{label}，未知费用 {cost['unknown']} 项。非真实账单。"
    account = data["account"]
    if not account["initialized"]:
        return "尚未录入模拟交割期初，暂无账户或持仓资料。"
    state = "锁定，待核对" if account["locked"] else "核对一致"
    if command == "/positions":
        state += (
            "；持仓异常"
            if account["quantity"] < 0
            else ("；有模拟持仓" if account["quantity"] else "；无模拟持仓")
        )
    return f"交割回放截至 {account['as_of']}：{state}。金额与股数已隐藏。"


def answer(db: sqlite3.Connection, command: str, storage: dict[str, Any] | None = None) -> str:
    if command not in _READ:
        raise ValueError("not_read_command")
    return ("【离线模拟】" + _read(db, command, storage))[:300]

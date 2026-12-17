"""Read-only COMMAND snapshot. Process gauges refer only to the serving process."""

import ctypes
import json
import os
import sqlite3
import sys
import time
from datetime import UTC, datetime
from decimal import Context, Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any

from astra.oracle import market
from astra.oracle.financials import utc
from astra.portfolio import ledger
from astra.portfolio.math import fen, money


def _rss() -> int | None:
    # ru_maxrss is a high-water mark, not the requested current working set.
    if sys.platform == "win32":

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_uint32),
                ("PageFaultCount", ctypes.c_uint32),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("remaining", ctypes.c_size_t * 6),
            ]

        current = ctypes.WinDLL("kernel32").GetCurrentProcess
        current.restype = ctypes.c_void_p
        info = ctypes.WinDLL("psapi").GetProcessMemoryInfo
        info.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_uint32]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if info(current(), ctypes.byref(counters), counters.cb):
            return int(counters.WorkingSetSize)
    elif sys.platform == "linux":
        pages = int(Path("/proc/self/statm").read_text(encoding="ascii").split()[1])
        return pages * int(os.sysconf("SC_PAGE_SIZE"))
    return None


def _process() -> dict[str, int | str | None]:
    try:
        rss = _rss()
    except (OSError, AttributeError, IndexError, ValueError):
        rss = None
    try:
        seconds, nanos = divmod(time.process_time_ns(), 1_000_000_000)
        cpu = f"{seconds}.{nanos:09d}"
    except (OSError, AttributeError, NotImplementedError):
        cpu = None
    return {"rss_bytes": rss, "cpu_seconds": cpu}


def _cost(db: sqlite3.Connection) -> dict[str, Any]:
    # Checkpoints carry cumulative task totals. The completed report is a second
    # copy and runtime events are transitions, not separately billable calls.
    incoming = outgoing = calls = unknown = 0
    total: Decimal | None = None
    for (raw,) in db.execute(
        """SELECT CASE WHEN json_valid(checkpoint) THEN json_extract(checkpoint,'$.cost') END
           FROM tasks WHERE checkpoint IS NOT NULL"""
    ):
        try:
            cost = json.loads(raw) if isinstance(raw, str) else None
            if not isinstance(cost, dict) or not isinstance(cost.get("calls"), list):
                unknown += 1
                continue
            entries = cost["calls"]
            if not entries:
                continue  # ready checkpoint before the first model turn
            calls += len(entries)
            complete = True
            for entry in entries:
                if not isinstance(entry, dict):
                    complete = False
                    continue
                inp, out = entry.get("input_tokens"), entry.get("output_tokens")
                if type(inp) is int and inp >= 0:
                    incoming += inp
                else:
                    complete = False
                if type(out) is int and out >= 0:
                    outgoing += out
                else:
                    complete = False
            amount = cost.get("amount")
            if not complete or cost.get("status") != "estimated" or not isinstance(amount, str):
                raise ValueError
            value = Decimal(amount)
            if (
                not value.is_finite()
                or not 0 <= value <= 1_000_000
                or int(value.as_tuple().exponent) < -12
            ):
                raise ValueError
            total = value if total is None else total + value
        except (ValueError, InvalidOperation, RecursionError):
            unknown += 1
    return {
        "estimated": format(total, "f") if total is not None else None,
        "unknown": unknown,
        "calls": calls,
        "input_tokens": incoming,
        "output_tokens": outgoing,
    }


def _account(db: sqlite3.Connection) -> dict[str, Any]:
    state = ledger.snapshot(db)
    account = {k: state[k] for k in ("initialized", "locked", "as_of")}
    account.update(cash=None, quantity=None, market_value=None, equity=None, valuation_reason=None)
    projection = state["projection"]
    if projection is None:
        account["valuation_reason"] = "尚未录入模拟期初"
        return account
    cash, quantity = projection["cash"], projection["quantity"]
    account.update(cash=cash, quantity=quantity)
    if quantity < 0 or projection["cost"] is None:
        account["valuation_reason"] = "持仓重放异常，无法估值"
        return account
    value = 0
    if quantity:
        sample = market.overview(db, state["as_of"])
        quote = next((s for s in sample["securities"] if s["security_id"] == "SIM-A-1"), None)
        if not quote or sample["trade_date"] != state["trade_date"] or quote["price"] is None:
            account["valuation_reason"] = "交割时点无有效模拟报价"
            return account
        value = quantity * fen(quote["price"])
    account.update(
        market_value=money(value), equity=format(Decimal(cash) + Decimal(value) / 100, ".2f")
    )
    if state["locked"]:
        account["valuation_reason"] = "交割尚未核对一致，仅为估算"
    return account


def build(db: sqlite3.Connection) -> dict[str, Any]:
    """Only project public fields. Caller may wrap reads in a shared transaction."""
    now = utc(datetime.now(UTC).isoformat())
    worker = db.execute("SELECT seen FROM worker_health WHERE singleton=1").fetchone()
    worker_at = utc(datetime.fromtimestamp(worker[0], UTC).isoformat()) if worker else None
    with localcontext(Context(prec=40)):
        cost = _cost(db)
        account = _account(db)
    return {
        "as_of": now,
        "worker_at": worker_at,
        "queue": dict(db.execute("SELECT status,count(*) FROM tasks GROUP BY status")),
        "cost": cost,
        "process": _process(),
        "activity": [
            dict(row)
            for row in db.execute(
                "SELECT id,type,at,summary FROM runtime_events ORDER BY id DESC LIMIT 20"
            )
        ],
        "models": [
            dict(row)
            for row in db.execute(
                "SELECT version,model,cny_per_million,effective_at FROM research_models ORDER BY version DESC LIMIT 10"
            )
        ],
        "sources": market.overview(db, now)["sources"],
        "account": account,
        "risk_lock": db.execute("SELECT risk_lock FROM sim_guardian WHERE singleton=1").fetchone()[
            0
        ],
    }

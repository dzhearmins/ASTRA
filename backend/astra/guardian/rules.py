"""Pure, fail-closed checks for the SIM-A-1 fixture. No execution authority."""

import re
from decimal import Context, Decimal, localcontext
from typing import Any

_ACTIONS = ("NONE", "REVIEW", "TIGHTEN", "FREEZE", "HALT")
_NAV = re.compile(r"(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,6})?")
_CNY = re.compile(r"(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,2})?")
_AMOUNTS = (
    "price",
    "tick",
    "min_price",
    "max_price",
    "fee",
    "available",
    "equity",
    "stock",
    "sector",
    "etf_sector",
    "risk",
)
_FLAGS = {
    "mode": ("OFFLINE", "仅限离线演练"),
    "paused": (False, "系统已暂停或暂停状态未知"),
    "maintenance": (False, "维护状态未解除"),
    "reconciled": (True, "交割回放未核对一致"),
    "account_fresh": (True, "账户快照失效"),
    "pending": (False, "未排除未决委托或重复占用"),
    "rules_known": (True, "交易规则未确认"),
    "fees_known": (True, "费用未确认"),
    "quote_health": ("HEALTHY", "报价不可用或已过期"),
    "phase": ("OPEN", "不在已知模拟交易时段"),
    "security_status": ("ACTIVE", "证券状态无效"),
    "security_id": ("SIM-A-1", "仅限模拟甲"),
    "board": ("MAIN", "非已许可主板"),
    "instrument": ("STOCK", "品种未许可"),
    "ordinary": (True, "非普通股票"),
    "lookthrough": (True, "行业穿透不完整"),
    "lot": (100, "整手单位与模拟规则不符"),
}
_FIELDS = set(_FLAGS).union(
    _AMOUNTS, ("nav", "peak", "previous", "risk_lock", "side", "quantity", "sellable")
)


def _scaled(value: object, pattern: re.Pattern[str], digits: int) -> int:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError("invalid_decimal")
    whole, _, fraction = value.partition(".")
    return int(whole + fraction.ljust(digits, "0"))


def _ratio(numerator: int, denominator: int) -> str:
    # Presentation only. Decisions below use exact integer cross-products.
    with localcontext(Context(prec=32)):
        return format(Decimal(numerator) / denominator, "f")


def _levels(
    snapshot: dict[str, Any], blocks: list[str], warnings: list[str]
) -> tuple[str, str | None, str | None]:
    lock = snapshot.get("risk_lock")
    if lock not in _ACTIONS:
        blocks.append("risk_lock：历史回撤锁未知")
        lock = "NONE"
    level = _ACTIONS.index(lock)
    drawdown = daily_loss = None
    # The two measures share NAV, but neither missing denominator may mask
    # a warning or high-water lock supported by the other one.
    values: dict[str, int] = {}
    for key in ("nav", "peak", "previous"):
        try:
            value = _scaled(snapshot.get(key), _NAV, 6)
            if not value:
                raise ValueError("zero_nav")
            values[key] = value
        except ValueError:
            blocks.append(f"{key}：单位净值缺失或无效")
    nav, peak, previous = (values.get(k) for k in ("nav", "peak", "previous"))
    if peak is not None and previous is not None and previous > peak:
        blocks.append("peak：历史高点低于前收")
    if nav is not None and peak is not None:
        if nav > peak:
            blocks.append("peak：历史高点低于当前净值")
        else:
            drawdown = _ratio(peak - nav, peak)
            for rank, threshold in enumerate((5, 8, 12, 15), 1):
                if 100 * (peak - nav) >= threshold * peak:
                    level = max(level, rank)
    if nav is not None and previous is not None:
        loss = max(0, previous - nav)
        daily_loss = _ratio(loss, previous)
        if 100 * loss >= 2 * previous:
            warnings.append("daily_loss：单日亏损达到 2%，需复核")
    if level == 4:
        blocks.append("HALT：15% 回撤锁，暂停全部试件")
    elif level in (2, 3):
        reason = "TIGHTEN：8% 收紧，禁止新增风险" if level == 2 else "FREEZE：12% 冻结新增风险"
        (warnings if snapshot.get("side") == "SELL" else blocks).append(reason)
    elif level == 1:
        warnings.append("REVIEW：5% 回撤，需专项复核")
    return _ACTIONS[level], drawdown, daily_loss


def _exposure(snapshot: dict[str, Any], blocks: list[str], warnings: list[str]) -> None:
    try:
        amounts = {k: _scaled(snapshot.get(k), _CNY, 2) for k in _AMOUNTS}
    except ValueError:
        blocks.append("amount：金额缺失、超精度或格式无效")
        return
    side, quantity, sellable = (snapshot.get(k) for k in ("side", "quantity", "sellable"))
    if (
        side not in ("BUY", "SELL")
        or type(quantity) is not int
        or not 1 <= quantity <= 1_000_000
        or quantity % 100
        or type(sellable) is not int
        or not 0 <= sellable <= 1_000_000
    ):
        blocks.append("quantity：方向、整手数量或可卖数量无效")
        return
    price, tick, minimum, maximum = (
        amounts[k] for k in ("price", "tick", "min_price", "max_price")
    )
    if (
        not tick
        or not 0 < minimum <= price <= maximum
        or any(v % tick for v in (minimum, price, maximum))
    ):
        blocks.append("price：价格超限或不符合最小价变单位")
    fee, available, equity = (amounts[k] for k in ("fee", "available", "equity"))
    stock, sector, etf, risk = (amounts[k] for k in ("stock", "sector", "etf_sector", "risk"))
    if (
        not equity
        or stock > sector
        or sector + etf > risk
        or risk > equity
        or available + risk > equity + fee
        or sellable * price > stock
    ):
        blocks.append("exposure：净值、现金、持股或行业敞口不一致")
    gross = price * quantity
    buying = side == "BUY"
    if not buying and (quantity > sellable or gross > stock):
        blocks.append("sellable：超过持仓或 T+1 可卖数量")
    if available < (gross + fee if buying else fee - gross):
        blocks.append("available：可用现金不足以覆盖价款及费用")
    # Sector look-through belongs to total risk already; never add it twice.
    for label, current, limit in (
        ("单股", stock, 15),
        ("行业含穿透", sector + etf, 30),
        ("总风险资产", risk, 70),
    ):
        if (current + (gross if buying else 0)) * 100 > limit * equity:
            (blocks if buying else warnings).append(f"{label}敞口超过 {limit}%")


def assess(snapshot: dict[str, Any]) -> dict[str, Any]:
    """A PASS means only that this complete offline test snapshot passed."""
    if not isinstance(snapshot, dict):
        snapshot = {}
    blocks: list[str] = []
    warnings: list[str] = []
    if snapshot.keys() != _FIELDS:
        blocks.append("schema：缺失或未知字段")
    for name, (expected, reason) in _FLAGS.items():
        value = snapshot.get(name)
        if type(value) is not type(expected) or value != expected:
            blocks.append(f"{name}：{reason}")
    action, drawdown, daily_loss = _levels(snapshot, blocks, warnings)
    _exposure(snapshot, blocks, warnings)
    return {
        "verdict": "BLOCK" if blocks else "WARN" if warnings else "PASS",
        "action": action,
        "drawdown": drawdown,
        "daily_loss": daily_loss,
        "reasons": blocks + warnings,
    }

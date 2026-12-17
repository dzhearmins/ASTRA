# 2026-12-16 · 0.1.0 增量 008 · G11 VERIFIED_OFFLINE

Windows 开发机，无 Git。brain：整数分重放和佣金；desk：交割界面；audit：独立对抗用例；lead：记录、审计、复验、接口、迁移与浏览器集成。[口径 008](../decisions/008-ledger.md)。

- `.venv313\Scripts\python -m pytest -q --tb=short` 271 passed 93.53s，`.venv\Scripts\python -m pytest -q --tb=short` 同组 271 passed 75.54s；均一条 TestClient/httpx 弃用警告。`.venv313\Scripts\mypy backend tests/test_ledger.py tests/test_ledger_audit.py` 30 文件通过；`.venv\Scripts\ruff check backend tests scripts` 通过。
- [数学](../../tests/test_portfolio_math.py) 44 项；佣金边界 1872/10000/20000 对应 5/5/10。隔离期初 20000，买入 100×18.72，实际费用 5，现金 18123，成本 1877，分笔按委托合并预估。 [HTTP 与原子性](../../tests/test_ledger.py) 复验密码、CSRF、非法字段、重复成交、审计失败整笔回滚、重启和暂停不阻止人工事实。
- [独立审查](../../tests/test_ledger_audit.py) 17 项：并发重传、超卖锁、超浮点范围分值、估费、跨日、冲正与重复成交。发现并修复对账差异漂移：相差一分后分红一分不能清除上次差异；现在取持久审计差异，仅后续明确核对一致且无异常才解除对应锁。
- `pnpm.cmd --dir frontend test` 34 passed；`pnpm.cmd --dir frontend build` TS 和 Vite 通过，首屏 gzip 81.02 kB，交割页另 4.79 kB。`python scripts/browser_smoke.py` 真实 Edge 360px 紧急停止下录入期初与成交、次日可卖 100、核对一致、冲正后余额回到 20000 且重新锁定通过，旧流程回归通过。
- 开发机 VAULT 去重 394,474,163 B，未验目标机。仅 SIM-A-1 两日回放，无真实资金、凭证、订单或真实行情。未核实税费、ETF、真实券商分组、流水导入、公司行动及多证券生产投影不可用于实盘。无新依赖；0012 仅新增隔离表，升级前一致备份，隔离恢复使用对应旧版，不能覆盖新增流水。

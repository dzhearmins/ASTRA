# 2026-12-16 · 0.1.0 增量 003 · G06 离线验收

Windows 开发机，无 Git。brain 实现 0005 证券、日历、报价及来源，ui 市场时点页，lead 0006 财报、API、历史日线、研究工具、验收。见 [契约](../decisions/003-oracle.md)。

- `.venv313\Scripts\python -m pytest -q --tb=short` 53 passed 25.25s；`.venv\Scripts\python -m pytest -q --tb=short` 同组 53 passed 16.25s，仍有 httpx/TestClient 弃用警告。测试库均为临时目录。
- [市场测试](../../tests/test_market.py)：3 月停牌、4 月更名退市、午休、节假日、未知日历、报价晚抓取、9.00→9.01 修订、来源禁用/空响应/冲突与过期隐藏报价。60 秒仅样本阈值。
- [集成测试](../../tests/test_integration.py)：核对 2 月无披露、3 月 100 元、4 月抓取更正前仍为 100 元、抓取后 80 元，API 与研究工具引用一致；未知公开时间不可见；插入新版本后 Worker 可读且旧报告不变。0004 库用旧形状证据生成中断检查点，升级保留暂停与证据；日线截止及游标分页、元/股、股数、换手率实测。
- `pnpm.cmd --dir frontend test` 13/13；`pnpm.cmd --dir frontend build` TS strict 和 Vite 通过，gzip 首屏 80.65 kB、懒加载市场 3.22 kB。`python scripts/browser_smoke.py` Edge 1366/360px 无横向溢出，360px 刷新市场深链、4 月更正值、空白时点禁委托、3 月委托仅引用旧版、紧急暂停刷新均通过。
- `.venv313\Scripts\mypy backend` 13 文件通过；`.venv\Scripts\ruff check backend tests scripts` 通过；最终 3.14 回归 53 passed 15.73s。工作区文件长度粗计 585,392,824 B。
- 没有新依赖或外联，三家公司、三天日历、两条原始日线、一项财务指标，非市场覆盖率或真实授权。未测 ECS 资源峰值，未实现全量历史 Parquet/真实适配器。仅使用隔离目录一致备份与相应旧代码回退，不能覆盖升级后新增研究。

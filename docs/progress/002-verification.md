# 2026-12-16 · 0.1.0 增量 002 · 离线验收

Windows 开发机，无 Git；queue 交付复核与迁移 0003，ui 交付两项管理操作，lead 集成 API、模型映射、Worker、迁移 0004 与验收。应用范围见 [API](../16_API.md)。

- `.venv313\Scripts\python -m pytest -q`：3.13.18，35 passed 19.73s；`.venv\Scripts\python -m pytest -q --tb=short`：3.14.7 同一组 35 passed 12.59s。各一条 TestClient/httpx 弃用警告。
- [集成用例](../../tests/test_integration.py)：Worker 子进程在首次工具结果落库后注入退出码 71，模拟时钟前移 40 秒触发真实租约判断，重启不续跑，错误密码拒绝，正确复核只入队一次，保留首个调用和工具页。模型设置先入队再改价，重启核对前后两项任务分别冻结 0.64、2.50，非法价格、外部模型、过期版本和异参复用均拒绝。检查数据库转储不含测试密码。
- [并发测试](../../tests/test_review.py)：双复核仅一方成功，锁定、审计故障、旧租约均不能越权或部分提交。G03、G04 最低门 VERIFIED_OFFLINE，仅限已实现的本地研究，不允许照搬为未知付费副作用重放。
- `.venv313\Scripts\mypy backend` 10 文件通过，`.venv\Scripts\ruff check backend scripts tests` 通过。`pnpm.cmd --dir frontend test` 9 passed，`pnpm.cmd --dir frontend build` TS strict 通过，gzip 共 79.62 kB。
- `python scripts/browser_smoke.py`：真实 Edge、本机临时库，先入队再切模型，队列夹具制造失租，网页复核后原报告仍用 v1，第二项显示 compact；1366/360px 无横向溢出，紧急锁刷新保持。并非真实远端模型、账单或生产负载验证。
- 无新增依赖与对外服务；旧库升级前一致备份，迁移将旧任务绑定原始 v1。回滚仅在隔离目录用匹配旧代码与备份演练，不能丢弃升级后的新任务。未测试 ECS 资源峰值、任意模型协议或外部授权。

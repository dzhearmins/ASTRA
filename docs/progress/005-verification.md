# 2026-12-16 · 0.1.0 增量 005 · ATLAS

Windows 开发机，无 Git。queue 实现 VAULT；brain 实现画像；ui 完成记忆页；lead 集成归档和上下文、配额检查与端到端。[005 接口](../decisions/005-atlas.md)。

- [归档与恢复](../../tests/test_atlas.py)：SQLite 完成事件同事务登记记忆和 DATA 意图，模拟次日重开保留暂停任务和意图，按 7/90 天分层，压缩到任务引用后可查回完整证据。新模型请求能读取已形成的先前研究指针，不携带旧问题；历史回放不读取后来形成的记忆。归档失败整体回滚；0007→0008 测试先模拟备份不足拒绝升级，再升级两次只回填一次。
- [时点画像](../../tests/test_profile.py)：证券历史、财报、公告、同主体历史研究，L0–3 四档条目限制，缺项显式返回。没有产业链、交易或持仓时不虚构这些资料。
- [容量](../../tests/test_vault.py)：分级前后、链接去重、WAL、同盘保留、未知状态拒绝。开发机单次只读盘点 390,993,292 B / 308ms，区别于未去重的目录逻辑长度，非目标机峰值。API 入队和 Worker 领新研究按 2 MB 预估检查；重复提交仍返回原收据。启动迁移备份计已有备份，400 MB 上限。不自动删除，未实现跨进程空间预留锁、生产路径全覆盖、缓存治理或关键写入全局拦截。实盘不可据此放行。
- `.venv313\Scripts\mypy backend` 19 文件与 `.venv\Scripts\ruff check backend tests scripts` 通过；`pnpm.cmd --dir frontend test` 21 passed；`pnpm.cmd --dir frontend build` TS strict 与 Vite 通过，首页 gzip 80.79 kB，记忆页额外 3.60 kB。`python scripts/browser_smoke.py` 真实 Edge 测得两个研究归档与两条等待意图、按需盘点、历史时点无未来研究、画像旧修订、报告深链和 360px 布局通过。
- 最终 `.venv313\Scripts\python -m pytest -q --tb=short` 117 passed 42.38s，`.venv\Scripts\python -m pytest -q --tb=short` 同组 117 passed 25.37s，均仅 TestClient/httpx 弃用警告 1 条。G08 VERIFIED_OFFLINE。
- 初验修复：Web 强制退出后连接池复用失效，仅在启动 GET 探针重试；旧库样本改按 0007 契约生成，禁止新版 Worker 绕开迁移。未启用外联，未新增依赖。恢复仅在隔离根中使用匹配备份与程序，不得覆盖新报告。

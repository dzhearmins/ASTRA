# 0.1.0 离线验收 · 2026-12-16 · lead

Windows 开发机，隔离临时库，无版本库、无提交。启动步骤见 [README](../../README.md)。外部业务验证、生产和实验授权均无。以下是执行摘要，不保存登录口令、运行库或原始日志。

|命令（根目录 PowerShell）|输入 / 实际结果|
|---|---|
|`.tools\bin\uv.exe sync --python 3.14`；另设 `UV_PROJECT_ENVIRONMENT=.venv313` 和工作区内 `UV_PYTHON_INSTALL_DIR` 后 `uv sync --locked --python 3.13`|两个新环境各安装 31 包，3.14.7 和 3.13.18|
|`.venv313\Scripts\python -m pytest -q`|29 passed，16.23s；Starlette TestClient 对 httpx 的弃用警告 1 条|
|`.venv\Scripts\python -m pytest -q`|同一组 29 passed，9.27s，同一警告；非另 29 个用例|
|`.venv313\Scripts\mypy backend`；`.venv\Scripts\ruff check backend tests scripts`|9 个后端源文件 strict 通过；静态检查通过|
|`pnpm.cmd --dir frontend install --offline --frozen-lockfile --ignore-scripts`；`pnpm.cmd --dir frontend test`；`pnpm.cmd --dir frontend build`|缓存锁定复核，6/6 Vitest，tsc + Vite 通过，gzip HTML/CSS/JS 0.32/2.62/75.09 kB，非线上带宽或时延|
|`python scripts/browser_smoke.py`|Playwright 1.66.0 + 本机 Edge：登录→Worker 未启动时提交排队→启动 Worker→自动出现报告及 SIM-A-v2→紧急停止→刷新深链仍锁定。1366 与 360 宽度 scrollWidth − innerWidth 均 0，无页面脚本异常|

- [集成测试](../../tests/test_integration.py)：G00 文档完整、相对链接；G01/02 空库、旧库复跑、升级前备份可读、未知版本拒写、鉴权/撤销/CSRF、版本冲突；G03 两真实子进程 202→Worker→SSE Last-Event-ID 补取→重启报告一致，工具后暂停且重启不续，显式再认证恢复。未模拟真实网络长时间断线。
- [队列](../../tests/test_queue.py)：双连接竞争、子进程异常退出、回滚、失租需复核、迟到结果拒绝。未提供复核后恢复入口。 [模型](../../tests/test_agent.py)：G04–05 未知工具、权限、时点修订、分页、超时、未知费用、非法响应、重复保护。手配仅源码冻结常量，尚无后台版本管理。模拟模型不做真实语义研究。
- 本机目录文件长度粗计 584,941,496 B，含双环境、工具、前端开发依赖，不含机外缓存，不是目标部署峰值。2 GiB 共存、RSS 峰值、5GB 限额保护、Linux、TLS、生产备份恢复均未验。
- 依赖：FastAPI/Pydantic/React/Vite/Vitest（MIT）、Uvicorn（BSD-3-Clause）、TypeScript（Apache-2.0）、uv（MIT/Apache-2.0）；测试与前端工具不常驻，浏览器静态资源本地提供。短 SQLite 同步事务在 FastAPI 线程或 asyncio.to_thread 中执行，未引入异步数据库连接池。开发包及解释器安装使用包源，无产品侧网络调用。

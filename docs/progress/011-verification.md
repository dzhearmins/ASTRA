# 2026-12-16 · 0.1.0 增量 011 · G14 VERIFIED_OFFLINE

Windows 开发机，无 Git。brain 校验、queue outbox、desk 演练面板、lead 会话与控制事务及验收。[011 契约](../decisions/011-feishu.md)。

- `.venv313\Scripts\python -m pytest -q --tb=short` 540 passed 75.69s；`.venv\Scripts\python -m pytest -q --tb=short` 同组 540 passed 43.42s；均一条 TestClient/httpx 弃用警告。`.venv313\Scripts\mypy backend tests/test_bridge.py` 36 文件通过；`.venv\Scripts\ruff check backend tests scripts` 通过。
- [身份与命令](../../tests/test_feishu.py)：应用/租户/用户/私聊和封闭字段，拒绝附件或链接，13 只读命令不依赖模型，4 个精确控制命令，8 个研究命令仅走同一个受限模拟模型。Web 自然语言不会成为控制指令。
- [投递](../../tests/test_outbox.py) 与 [集成](../../tests/test_bridge.py)：并发重复事件只登记一次；控制、回执与去重同事务，注入回执失败整体回滚。断线不累计尝试，失败 1s/2s 退避、共三次，unknown 不盲发。试件卡 40 秒窗口及演练时钟/锁/账本版本同时复查，失效不可确认。投递不等于已读。模拟断线仅作用于本地出站。
- `pnpm.cmd --dir frontend test` 51 passed；`pnpm.cmd --dir frontend build` TS strict 与 Vite 通过，首页及共享模块 gzip 共 89.57 kB。`python scripts/browser_smoke.py` Edge 实测模拟私聊、断线积压、重连、确认回执、站内报告深链及十页回归通过；本机登录到总览约 249 ms，初始静态资源 275,142 B，非生产带宽。
- 0016/0017 增量迁移，保留既有 Web 消息；升级前一致备份，回退只用隔离副本与对应版本。未增加依赖，未使用飞书 SDK、真实身份或外部发送。真实长连接、定时通知、免打扰和真实外部授权仍待验证，不承诺远程恰好一次。

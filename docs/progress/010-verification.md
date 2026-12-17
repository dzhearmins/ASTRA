# 2026-12-16 · 0.1.0 增量 010 · G13 VERIFIED_OFFLINE

Windows 开发机，无 Git。desk：十页导航；queue：Web 共享会话；brain：监控；lead：四页视图、控制、集成与验收。[契约](../decisions/010-command.md)。

- `.venv313\Scripts\python -m pytest -q --tb=short` 469 passed 88.95s；`.venv\Scripts\python -m pytest -q --tb=short` 同组 469 passed 65.41s。各 1 条 TestClient/httpx 弃用警告。`.venv313\Scripts\mypy backend tests/test_command.py` 33 文件通过。最终 SQLite 控制字段查找改用 dict 后 `.venv\Scripts\ruff check backend tests scripts`、`.venv313\Scripts\mypy backend` 通过；控制、会话、队列、升级与文档 15 项复测通过。VAULT 去重 395,497,238 B，NORMAL。
- `pnpm.cmd --dir frontend test` 46 passed；`pnpm.cmd --dir frontend build` TS strict 和 Vite 通过，首页 HTML、主 JS/CSS、COMMAND JS/CSS gzip 合计 87.50 kB。`python scripts/browser_smoke.py` 本机 Edge 实测首批 /astra/assets/ 的 encodedBodySize 268,995 B（本地未压缩，不含 HTML/API），点击登录到总览估值卡可见约 309 ms，单次无网络限速，非 ECS 首屏承诺。
- 浏览器验证十个路由可达、桌面侧栏折叠、手机底栏更多、Worker 未启动时进入维护刷新保留、再认证退出、研究深链与中断复核、模拟异步对话刷新、风险演练。1366/360px 测点横向溢出为零。未作所有设备全组合覆盖。
- [控制与对话](../../tests/test_command.py)：未授权拒绝，普通文本不触发管理操作，叠加锁独立恢复。模拟调用成本只按最后检查点累计，不重复计完成报告。暂无连续净值、基准或真实行情时不补造图表。监控仅 Web 进程实时采样，不是整机或云机压力报告。
- 0014 会话与任务关联，0015 扩展控制位，保留原锁。先一致备份，仅在隔离目录匹配旧程序回退。未引入新依赖。未启用外联、真实模型或飞书。M14 假传输及更丰富对话仍待实施，PWA、隐私增强、完整资金曲线等仍未验。

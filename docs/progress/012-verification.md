# 2026-12-16 · 0.1.0 增量 012 · G15 VERIFIED_OFFLINE

Windows 开发机，无 Git。brain：规范 ZIP；queue：Linux 文本模板；lead：恢复、日志和真实发行演练。无生产部署或真实业务访问。

- `pnpm.cmd --dir frontend build` 通过；`.venv\Scripts\python scripts/package_release.py --output release/astra-offline.zip` 和 `--verify release/astra-offline.zip` 得 695,759 字节，SHA256 `abd8c69bc943eee7b6be4193f4077420aca65fae2b882aaab0efe4ad3a7e7769`。固定排序、时间和 SHA256SUMS；摘要非数字签名。打包脚本不覆盖已有包。
- `.venv\Scripts\python scripts/release_smoke.py release/astra-offline.zip --uv "$pwd\.tools\bin\uv.exe"` 逐字节复现成功；解压到全新临时目录，缓存内 CPython 3.13.18 和 uv --offline --locked --no-dev 安装 16 包，真实启动 Web 与 Worker，登录、提交、验证 SIM-A-v2 报告与维护锁通过。首个候选包漏掉 safe_log.py，因文件名被日志排除规则过滤；修复精确白名单后废弃失败包并从头重验。依赖缓存和解释器不在 ZIP 内。
- [恢复测试](../../tests/test_recovery.py) 覆盖 WAL 一致备份、维护锁、模拟账本及旧会话、摘要篡改拒绝、0015→0017 独立预演、另建目录还原 0015 保留原库、旧会话撤销。不能信任陌生备份，禁止覆盖活动库。详见 [运维手册](../../deploy/RUNBOOK.md)。
- [隔离伪站点](../../tests/test_release.py) 检查加入 /astra/ 前后根路径及兄弟路径状态与内容不变、跨源写拒绝、深链和错误 API。`python scripts/browser_smoke.py` Edge 十页与原全链路通过。未运行真实站点、Nginx 或 systemd；本机没有 nginx 或 systemd-analyze，只执行模板静态测试。不授权云机、同源、TLS 或公网发布。
- `.venv313\Scripts\python -m pytest -q --tb=short` 577 passed 80.18s，`.venv\Scripts\python -m pytest -q --tb=short` 同组 577 passed 49.34s，均有 TestClient/httpx 弃用警告。`.venv313\Scripts\mypy backend` 37 文件通过；`.venv\Scripts\ruff check backend tests scripts` 通过。VAULT 去重 397,037,487 B，NORMAL。未测实际 ECS 峰值，未新增依赖。

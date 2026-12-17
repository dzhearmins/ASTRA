# ASTRA 0.1.0 OFFLINE RC2 · G16 隔离验收 · 2026-12-17

Windows，未使用原站或云机，目录无 Git 提交。lead 集成和采样，audit 独立复核，queue 内存策略，brain 评价数学。**仅适用于离线模拟能力**，不代表上线或实盘批准。已知首个候选包有下述缺陷，不能再作为当前验收包。

## 发行与回归证据

- `pnpm.cmd --dir frontend test` 51 passed；`pnpm.cmd --dir frontend build` 严格 TS 与 Vite 通过。`python scripts/browser_smoke.py` Edge 桌面/360px 跑通十页、SSE、人工复核、模型切换、校准、交割、风险锁和模拟私聊重连；登录至总览单次约 181 ms，静态 275142 B。
- `.venv313\Scripts\python -m pytest -q --tb=short` 627 passed 81.20s；`.venv\Scripts\python -m pytest -q --tb=short` 同组 627 passed 50.42s；各一条 Starlette TestClient 对 httpx 的弃用警告。`.venv313\Scripts\mypy backend` 39 文件通过，`.venv\Scripts\ruff check backend tests scripts` 通过。
- `.venv\Scripts\python scripts/package_release.py --output release/astra-offline-rc2.zip`；`.venv\Scripts\python scripts/release_smoke.py release/astra-offline-rc2.zip --uv "$pwd\.tools\bin\uv.exe"` 重建完全一致，新解压目录、缓存离线安装 16 个依赖、Web 与 Worker 真实子进程、研究结果与维护锁通过。708597 B，SHA-256 `98819e9b11f70d5c238123436b3b36d45bff65a6db7766215fa9c8f76cdd1b03`。解释器、uv 与缓存不在包中。无新运行依赖，数据库仍 0017。运维与回退见 [手册](../../deploy/RUNBOOK.md)。

## 故障矩阵

|场景|实测与证据|
|---|---|
|独立交叉审查|[7 项](../../tests/test_system_audit.py)：修复前 3 项失败；仅改锁投影而 SQLite 仍完整时原备份会错误成功，现交叉核对控制事件历史与最后风险收据，Web/Worker 启动、备份、恢复均检查。已登记试件收到早一秒或一微秒的同号成交，现保留账务事实但置 UNKNOWN 并阻断；同刻正例通过。复位审计失败全部回滚，恢复后多重锁和命令去重保持。|
|数据库竞争与压力|[系统测试](../../tests/test_system.py)：真实落盘 BEGIN IMMEDIATE 冲突，释放后幂等仅发一条事件；模拟 2 GiB 主机余量 150 MiB，阻断新认领、保留队列和紧急控制，恢复后历史锁不消失；失效会话读 SSE 拒绝。|
|任务、回复与模型|[集成](../../tests/test_integration.py)、[队列](../../tests/test_queue.py)、[运行时](../../tests/test_agent.py)：事务中断、双认领、迟到返回、未知计费、重复空转、失租复核、进程重启与版本冻结。|
|时点、事件与历史|[市场](003-verification.md)、[事件](004-verification.md)、[记忆](005-verification.md)、[研究](006-verification.md)：历史修订隔离、同名不合并、断点及证据引用、原假设不覆盖；原文清理只针对结构化模拟输入。|
|数学与资金|[预测](007-verification.md)、[账本](008-verification.md)、[风控](009-verification.md)、[实验](../../tests/test_experiment.py)：重复冲正、对账、敞口边界、过期及部分成交、BS/BSS、无效分母；19 号样本净损益 400 元、TWR 4.5%、最大回撤 5%，非真实收益。|
|存储和恢复|[VAULT](../../tests/test_vault.py)、[恢复](../../tests/test_recovery.py)、[运维](012-verification.md)：模拟 5GB、同盘不足、WAL 增长、摘要损坏、备份不足拒绝升级、另目录恢复。日志仅最小 stderr；未测试真实系统日志轮转。|
|内存与通信|[压力策略](../../tests/test_pressure.py)、[浏览器](010-verification.md)、[投递](011-verification.md)：60/75/85/90% 分级与余量保护，按级减少投递批次，严重时不认领研究。假传输未知结果不重发、卡片过期及错误权限阻断。|

## 资源样本与范围

`python scripts/system_probe.py` 使用开发机已安装 psutil 7.2.2 和 requests，启动 .venv313 的两个独立进程；加 `--output` 指定不存在的 JSON 路径保留结果。[本次匿名数据](013-probe.json) 采样阶段 3.04s，47 点，Web/Worker 含子进程采样峰值 80,805,888 / 48,762,880 B，同时合计最高 126,709,760 B，CPU 累计约 2.20 / 1.19 秒。临时数据目录最高 1,017,984 B，整个开发目录去重约 398 MB。3 个并发客户端 9 次写请求含一次重复，8 个不同任务全部完成，8 份归档，数据库完整性和外键通过。成功在 Worker 离线时暂停，启动后保持，再按游标补取恢复事件。

HTTP 耗时中位数 / P95 196.75 / 236.76 ms；数据库入队到认领 942.20 / 1194.84 ms，入队至完成 953.88 / 1205.63 ms。小样本 nearest-rank P95 等于本组最大值。非长期压测，采样可能遗漏瞬时峰值，共享内存可能重复计算；不是目标机 2 GiB、原站、带宽、云机 CPU 或外部服务表现。

## 未验证及停止边界

没有外部授权、真实模型/账单、金融数据、真实飞书、目标站和券商验证。企业、交易日、费用和风险演练样本有限；本机日志轮转、全局重任务槽、长期数据留存、真实 PDF、全市场历史、目标组合优化、连续收益曲线和 365 天稳定性不能由本轮证明。任一后续关键异常需重开对应验收门。G17 仅交 [未批准登记草案](../experiment/REGISTRATION.md)，不发起实验或部署。

# 2026-12-16 · 0.1.0 增量 009 · G12 VERIFIED_OFFLINE

Windows 开发机，无 Git。brain 实现确定性规则，desk 负责页面，audit 独立验收，lead 负责状态与集成。[演练契约](../decisions/009-guardian.md)。

- `.venv313\Scripts\python -m pytest -q --tb=short` 452 passed 115.17s，`.venv\Scripts\python -m pytest -q --tb=short` 同组 452 passed 82.47s；均有一条 TestClient/httpx 弃用警告。`.venv313\Scripts\mypy backend tests/test_guardian.py tests/test_guardian_audit.py` 32 文件、`.venv\Scripts\ruff check backend tests scripts` 通过。
- [规则](../../tests/test_rules.py) 102 项：[独立复核](../../tests/test_guardian_audit.py) 75 项；现金含费用、价格区间、交易单位、证券/品种/权限、T+1、行业含 ETF 穿透、单股/行业/总风险 15/30/70% 分界前后一分，单日 2% 与高水位 5/8/12/15% 独立计算，未知或不一致输入阻断。[集成](../../tests/test_guardian.py) 4 项：版本、复验、锁、过期、报价源改变、未决和暂停。无实盘执行路径。
- 审查修复：前收缺失不能隐藏已知 16% 回撤；拒单或取消后满额成交转 UNKNOWN 并保守阻断；修正审计参数数量。模拟回升不解锁，人工复位不改变其他锁。旧试件随账本、控制版本、来源、模拟时钟变化失效；部分成交撤余保留 37 股。仅 SIM 状态演练，撤余是人工已确认事实，不执行撤单。
- `pnpm.cmd --dir frontend test` 40 passed；`pnpm.cmd --dir frontend build` 通过，首屏 gzip 81.15 kB，演练页另 4.00 kB。`python scripts/browser_smoke.py` Edge 360px 注入回撤、回升与刷新保持、复位、创建、已读、人工登记、交割关联、到期及记录取消余单通过；首次运行结束有 Windows asyncio 10054 连接复位回调异常，退出码 0，非业务断言失败。再次完整运行通过，未复现该回调异常。VAULT 开发机去重盘点 395,042,917 B，NORMAL。
- 仅固定模拟时钟、单证券、单位净值场景注入、5 元样本费用、账户 30 分钟/报价 60 秒样本阈值，非真实风险参数或有效提案。无新增依赖，未测云机和实盘。0013 新增演练状态、快照及审计和失效触发器；一致备份后升级，仅在隔离根用匹配版本恢复，不覆盖新记录。生产多资产规则、真实行情与清算、压力测试未验。

# 2026-12-16 · 0.1.0 增量 007 · G10 VERIFIED_OFFLINE

Windows 开发机，无 Git。brain 负责指标，queue 负责独立判定；ui 中断未交付，lead 接管页面、集成、迁移和测试。[契约](../decisions/007-calibration.md)。

- `.venv313\Scripts\python -m pytest -q --tb=short` 208 passed 79.87s；`.venv\Scripts\python -m pytest -q --tb=short` 同组 208 passed 66.02s。各有 1 条 TestClient/httpx 弃用警告。`.venv313\Scripts\mypy backend tests/test_predictions.py` 26 文件通过；`.venv\Scripts\ruff check backend tests scripts` 通过。
- [统计测试](../../tests/test_metrics.py) 10 号样例 BS=0.185，参考=0.25，BSS=0.26；同一可比子集、分母为零、待定、无效、十箱边界和 Wilson 区间。0.5 判正，少于 30 条验证提示小样本，不代表功效门槛。
- [判定器](../../tests/test_verifier.py) 只读已冻结期间 ORACLE 与 HERMES 发行方证据，不读取模型或项目结论。未知规则拒绝。 [集成](../../tests/test_predictions.py) 原版不可改，重复回放仅一次计分；并发修订只有一方成功，模拟到期锁定。缺失证据不计分，补入符合原窗口的资料后追加第二次判定并保留首次不可验证记录。
- `pnpm.cmd --dir frontend test` 28 passed；`pnpm.cmd --dir frontend build` TS strict 和 Vite 通过，首页 gzip 80.91 kB，含校准的记忆页另 5.52 kB。`python scripts/browser_smoke.py` 验证 360px 追加修订、到期禁止编辑、首版 0.60 在 y=0 时 BS 0.36，修订 0.20 独立 BS 0.04，展开分箱与历史样本隐藏校准通过。
- 仅单个已知离线样本和固定概率，不是真实前向预测。多类别分组、真实基准、跨市场有效性和目标机器资源峰值未验证。未引入依赖或外联。0011 为新增表，旧实验不补造预测；升级前一致备份，回退只在新隔离目录使用匹配的旧程序与备份。

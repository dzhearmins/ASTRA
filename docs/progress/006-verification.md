# 2026-12-16 · 0.1.0 增量 006 · 研究实验

Windows，无 Git。brain：模拟探索/裁定；queue：建议归并、审核与导出；ui：实验页；lead：项目生命周期、调度与集成验收。见 [006 契约](../decisions/006-research.md)。

- [项目集成](../../tests/test_projects.py)：HUMAN 和 CURIOSITY 都产生计划、首轮工具报告、反例与等待意图。锁定时不可推进，同键同参数重投返回原收据；重复规划并发只入队一次。推进模拟时钟后只有转载不唤醒，真实插入同链模拟事件并重开库后唤醒一次。首版 100 元、修订 80 元，假设被否定，原记录不覆盖，决策均 NO_ACTION。两轮共两个任务，无自循环。
- [探索反例](../../tests/test_explorer.py)：无效来源、晚抓取、金额及口径冲突、篡改计划、证据和越权决策拒绝；等值、上修、微小下修按 Decimal 判定。不声称任意新闻理解或真实预测能力。
- [建议](../../tests/test_development.py)：按任务去重，项目首轮发现缺跨期可比数据，建议归并计次；审核幂等，导出不含用户文本，接受不会创建代码、部署或改变风控。
- `pnpm.cmd --dir frontend test` 25 passed；`pnpm.cmd --dir frontend build` TS strict 与 Vite 通过，首屏 gzip 80.91 kB，实验页另 3.96 kB。`python scripts/browser_smoke.py` Edge 360px 通过自主探索、推进、否定、人工接受和实际 Markdown 下载内容检查，旧流程回归通过。
- `.venv313\Scripts\python -m pytest -q --tb=short` 156 passed 61.54s，`.venv\Scripts\python -m pytest -q --tb=short` 同组 156 passed 54.28s，均一条 TestClient/httpx 弃用警告。`.venv313\Scripts\mypy backend` 22 文件通过。开发机去重 391,735,964 B，NORMAL。最终金额字段空白校验调整后 `.venv\Scripts\ruff check backend tests scripts` 通过，`.venv\Scripts\python -m pytest tests/test_projects.py tests/test_explorer.py tests/test_integration.py::test_docs -q --tb=short` 36 passed。
- 首次全量回归发现测试用固定未来版本 9 与新迁移相撞，改成实际清单长度 + 1，仍验证拒绝未知版本。0009 替换等待意图触发器以区分首轮 EVENT 与普通 DATA，0010 存储建议审核。升级前一致备份，回退只可用隔离目录和对应旧程序，不覆盖新增结果。
- 仅隔离的年度现金流双时点实验；问题和判断由模拟规则生成。人工选择启用与推进模拟时钟，非连续实时自主研究；没有真实交易、付费、外部数据或通信。无新增依赖，未测 ECS 峰值。

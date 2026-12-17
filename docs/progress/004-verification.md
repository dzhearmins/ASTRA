# 2026-12-16 · 0.1.0 增量 004 · G07 VERIFIED_OFFLINE

Windows 开发机，无 Git。brain：限长提取；ui：事件与提醒；lead：事件链、来源游标、迁移 0007、Worker 回放及 API 集成。[契约](../decisions/004-hermes.md)。

|命令|结果|
|---|---|
|`.venv313\Scripts\python -m pytest -q --tb=short`|92 passed 26.20s，TestClient/httpx 弃用警告 1 条|
|`.venv\Scripts\python -m pytest -q --tb=short`|同组 92 passed 16.59s，同一警告|
|`.venv313\Scripts\mypy backend`、`.venv\Scripts\ruff check backend tests scripts`|16 后端文件严格类型通过，静态检查通过|
|`pnpm.cmd --dir frontend test`、`pnpm.cmd --dir frontend build`|17 passed、TS strict + Vite 通过；gzip 首页 80.65 kB，市场页另 4.61 kB|
|`python scripts/browser_smoke.py`|真实 Edge 回环，360px 展开 2 来源不溢出，4 月 2 事件与 1 提醒，空白时点无事件，3 月无后续进展，来源无可点击外链；研究、控制回归通过|

- [提取测试](../../tests/test_extract.py) 用 16KiB 限制、五字段严格结构，验证非法数据、异常中断，以及子进程读取临时文件后 os._exit(37) 不留残件。不是 PDF 解析验收。
- [事件测试](../../tests/test_events.py) 并发回放无重复，事实相同保留转载来源，更新追加不覆盖旧判断，拒绝跨公司链及冲突。同源缺序、解析失败、游标落盘失败不丢已生成的独立提醒，重试后只产生一次。紧急锁阻断回放。模拟持仓仅公司 ID，不创建模拟账户。
- [集成](../../tests/test_integration.py) 真 Worker 启动后三份虚构公告对应四条独立提醒/事件 SSE，Web 在历史时点按来源可获得时间过滤。未使用模型打分或二审。来源指纹与事件链使用可信 SIM 元数据和规范化事实，不能推断任意新闻语义；逆序早到资料冲突隔离，不将已有推断回填历史。
- 新增纯增量迁移，旧库初始化做一致备份；隔离恢复需匹配旧程序，不允许原地降级丢弃新记录。没有新增依赖或外联。真实授权、PDF 和新闻适配、真实持仓联动、飞书推送、ECS 资源实测未验。

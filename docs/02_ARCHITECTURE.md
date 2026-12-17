# 02 · 工程架构

## 拓扑
模块化单体、同仓库；现有反向代理只新增 `/astra/` 静态入口和 `/astra/api/v1/` 转发。浏览器经认证访问。常驻两个 Python 进程，共用本机 SQLite，历史行情分区 Parquet。禁止依赖 Worker 正常运行才能暂停。若整个 ECS 离线只能靠独立外部监控和券商客户端。

|所有者|职责与依赖|
|---|---|
|WEB / COMMAND|单 Uvicorn、FastAPI、鉴权、配置、人工录入、受控查询、任务入队、状态与 SSE。不得同步等待长研究。|
|WORKER|asyncio 持久化调度、飞书连接、模型调用、采集、研究、统计、归档。CPU/大文件按需隔离为短命受限子进程。|
|ORACLE / HERMES|来源适配、清洗、增量游标 → 结构化事实/金融情报。|
|ATLAS|仓储、按时点查询、活跃记忆、检查点、配额维护。|
|ASTRA|原生 Agent、工具注册、研究、预测、对话、人工请求。不能直接写账户和系统控制表。|
|QUANT / PORTFOLIO / GUARDIAN|确定性计算、账本、假设组合和风控独立服务。API、Worker 经相同领域服务，不复制规则。|

## 工程布局约定
`backend/astra/{core,api,database,oracle,hermes,atlas,agent,research,quant,portfolio,guardian,predictions,scheduler,notifications,integrations,monitoring,maintenance}`；入口 web.py、worker.py。`frontend/src` 放页面、组件、API 客户端。根目录 `config/`、`prompts/`、`migrations/`、`scripts/`、`deploy/`、`tests/`、`docs/`；`runtime/` 只放运行文件。按功能逐步建立。

## 选型与替代规则
- Python 3.13 目标，uv/pyproject 锁定；Pydantic v2 + settings，HTTPX、aiosqlite、版本 SQL 迁移、pytest。先验证 Windows/Linux 兼容。DuckDB 按需读 Parquet，NumPy 数学，Polars 非必需。轻量网页/PDF 提取器按授权、许可证、占用选定。
- 原生模型适配器与工具循环、飞书官方 SDK；SSE + REST；React/TS strict、Vite、pnpm、TanStack Query、Tailwind/shadcn、少量本地状态、ECharts、K 线组件按许可加载。Vitest、浏览器验收。生产不运行 Node 构建进程。
- 首版无 Redis、Celery、Kafka、容器集群、独立向量库、常驻浏览器、LangChain 等大型依赖。若确需偏离，记录可复现依据和资源影响，先获批准再改变硬边界。

## 可靠通信
领域更新与必要 outbox 事件同事务；每个事件有 event_id、type、occurred_at、aggregate_id、version、correlation_id、payload_ref。至少一次投递＋消费去重，不承诺网络端恰好一次。服务间通过数据库事件游标交流，非跨进程内存队列。高频行情仅更新最新状态，SSE 更新可合并；交易及控制事件不可丢。

典型事件：document.discovered → event.created → company.updated → research.triggered → research.completed → prediction.due / proposal.created；另有 proposal.expired、execution.recorded、account.reconciled、risk.triggered、human.message、system.paused。恢复时重复投递不重复记账。

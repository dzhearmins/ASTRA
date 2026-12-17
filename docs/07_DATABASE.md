# 07 · 数据库逻辑模型

SQLite 为事实与控制记录主库，本地 WAL、外键、短事务、有限 busy 等待、逻辑串行写；Web 和 Worker 不在事务中等待网络或模型。大批历史行情用按年等分区 Parquet、DuckDB 只读分析；替换分区先写临时件、校验行数/哈希，发布新清单后才归档旧版。断电后能重新定位完整版本。

## 实体组（可合并等价表，禁止丢语义）
|域|主实体与关系|
|---|---|
|系统|experiments、system_settings、system_state、config_versions、audit_logs、schema_migrations、service_health；实验 ID 串联版本。|
|模型|model_providers、model_configs、model_assignments、model_prices、model_calls、prompt_versions、agent_sessions、agent_runs、tool_calls、checkpoints。配置只含密钥引用。|
|调度|tasks、task_dependencies、task_events、schedules、triggers、intentions、runtime_events、notification_outbox；运行和触发器多对一绑定任务。|
|市场|companies、securities、security_names、security_rules、trading_calendar、quotes_latest、market_snapshots、corporate_actions、financial_statements、macro_series、macro_observations、data_sources、source_status。|
|事件|documents、events、event_sources、event_entities、event_updates、company_profiles、profile_changes、industries、products、entity_relations、relation_evidence。文档/事件/主体均可多对多。|
|研究|research_ideas、research_projects、research_entities、research_reports、hypotheses、hypothesis_versions、evidence、watchlists、opportunities、opportunity_outcomes。一个项目可有多个假设或机会。|
|预测|predictions、prediction_revisions、prediction_results、calibration_metrics。原版和更正保留多版本。|
|资产|accounts、cash_ledger、positions、position_lots、trade_proposals、proposal_versions、manual_orders、executions、transaction_fees、account_snapshots、reconciliations、manual_interventions、risk_rules、risk_checks、risk_events、benchmarks。|
|记忆和沟通|memories、memory_references、journals、conversations、messages、human_requests、notifications、development_requests。|

## 强制不变量
- 实际实验仅一真实账户，夹具使用隔离根目录与数据库；自然键只用于去重，不用股票简称作主键。证券与公司分开，支持历史更名、上市、退市和同公司多证券。
- 所有实体稳定 ID，带时区时间统一 UTC 存储、交易日单列。来源记录区分 observed/report_period、published、fetched、available、revision。历史视图根据当时可用版本查询，未知时间不得擅设更早时间。导入的历史数据用披露时点做反事实回放，不能冒充当时系统实际掌握信息。
- 资金与股价指定整数尺度或精确十进制，API 金额传十进制字符串；持仓数量明确股/份，来源手数需换算。来源缺值用 null + reason。状态字段枚举，重要变更乐观版本检查。
- 关键唯一项：来源+文档号+版本、证券+行情周期+时刻+版本、触发器+时间窗口、渠道+外部消息 ID、任务+副作用幂等键、账户+券商成交唯一标识、预测+判定版本。无可靠成交 ID 的导入只标疑似重复，人工确认，不能误合并合法相同成交。
- 成交、现金账、持仓投影、关联提案状态、审计/outbox 原子提交。更正用冲正或追加版本。读取支持按实体/时间/状态索引，列表游标分页；控制全文索引范围，验证中文分词效果。
- 迁移按单调编号、校验和和状态登记，单一迁移执行者；遇未知新版禁止写入，升级前一致备份及恢复演练。旧数据库样本必须通过升级测试；不依赖复制活跃的单个 SQLite 文件备份 WAL 数据库。

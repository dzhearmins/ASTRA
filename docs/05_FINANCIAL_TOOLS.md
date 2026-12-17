# 05 · 金融工具注册与边界

## 统一契约
工具名、版本、组、描述、输入/输出 schema、权限白名单、是否有副作用、超时、条数/字节限额、缓存与审计级别、幂等键要求。请求绑定 run_id / call_id / 数据截至时刻 as_of / 作用域，由程序生成身份。结果包含 status、as_of、freshness、source_ids、units、summary、records、next_cursor、warnings、error。缺失、过期、不完整、冲突、无权限、过期任务、重复请求分别标注，不以零代空。

模型按任务加载组，允许列出和申请已批准研究组，不扩权。初期完成最小闭环，再扩展下表，名称可统一但需维护能力对照。绝不能公布未实现工具为可用。

|组|目标能力/建议工具|
|---|---|
|system|时间、交易日历、运行状态只读；不含管理操作或人类在线状态。|
|market / macro|market_overview、market_breadth、sector_ranking、market_anomalies、index_history、macro_indicators、global_market。|
|stocks / financials|search_stock、stock_profile、stock_history、stock_financials、stock_valuation、stock_compare、stock_risks。|
|screening|screen_stocks、rank_stocks、find_similar_companies、find_financial_changes、find_event_clusters、find_valuation_extremes。|
|industry / news|stock_supply_chain、stock_competitors、search_news、search_events、event_timeline、read_announcement、read_financial_report、search_policy、related_companies。|
|quant|calculate_returns、calculate_volatility、calculate_drawdown、calculate_correlation、factor_analysis、event_study、historical_backtest、statistical_test、scenario_analysis。|
|memory|search_memory、recall_decision、recall_mistake、recall_similar_events、recall_research、save_observation。|
|research|create_idea、list_ideas、start_research、create_hypothesis、find_counterexamples、compare_hypotheses、request_deepseek_research、related_research、reject_hypothesis、close_research、archive_idea。|
|schedule|schedule_review、schedule_observation、watch_entity、等待事件。|
|prediction|登记、追加版本、检索、校准查询；结果仅由独立验证器或明确人工裁定写入。|
|portfolio|查询已核对组合/现金/持仓/历史、费用试算、敞口、相关性、组合压力、假设调整、实际与目标差异、待确认委托。|
|decision|compare_opportunities、record_opportunity、record_no_action、propose_trade、propose_rebalance、withdraw_proposal、request_reconciliation；只改未执行的提案记录。|
|human / development|notify_user、ask_user、request_approval、创建开发建议，收件人固定授权用户。|

## 自然语言 Market Query
模型将问题转为指标 ID、样本范围、比较期间、过滤、分组、排序、分页的受限结构。数学服务处理时点、缺失和可比口径；拒绝自由 SQL、表达式执行以及过大结果。历史样本默认包含当时已上市且其后退市证券。原文仅通过资料 ID 和批准来源适配器按需读取。缓存键包含 as_of、来源版本和作用域。

## 验收示例
委托“比较近三个季度经营现金流改善的制造企业”：先澄清单季/累计，按公告可得时间筛样本，返回覆盖率、缺失名单、单位及可追溯企业 ID，再由 GPT 查看少量画像。工具失败终止或给出明确缺失，不补造结论。任何提案请求只生成草案并转入 12/13 的独立审核。

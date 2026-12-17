# 003 · 离线 ORACLE v1

时点 UTC 固定微秒 Z，API 查询必须带时区、不允许未来。所有数据均明确 SIM 夹具，不能启用外部适配器。总工负责 API、财报、Worker、Agent 接入，market 模块负责 0005 和证券行情来源，ui 仅 frontend/src。

GET /astra/api/v1/market/overview?as_of=... 返回标准信封 data 为：
```
{as_of:string,trade_date:string,phase:string,securities:[{security_id:string,company_id:string,name:string,status:string,price:string|null,unit:string,observed_at:string|null,freshness:string}],sources:[{source_id:string,status:string,reason:string}],financials:[{company_id:string,source_id:string,report_period:string,revision:number,published_at:string,fetched_at:string,available_at:string,cash_flow:string|null,reason:string|null,summary:string,unit:string}]}
```
`astra.oracle.market.overview(db:sqlite3.Connection,as_of:str)->dict[str,Any]` 负责上述除 financials 之外字段。公司表 `sim_companies(company_id TEXT PRIMARY KEY,...)`，必须含 SIM-A/B/C，证券 ID SIM-A-1/B-1/C-1（均带 SIM- 前缀），名称模拟甲/乙/丙，可改名。status ACTIVE/SUSPENDED/DELISTED，phase OPEN/LUNCH/CLOSED/HOLIDAY/UNKNOWN，freshness 和来源状态按 06。至少覆盖 2024-03-05 和 2024-04-03 北京 10:00 开盘时段、当日午休、假日、停牌、历史更名退市；无日历不得推定开市。来源含禁用外联、空响应/冲突/过期测试。价格字符串元/股，量为股；保存未复权日线和来源可见时间。脚本 0005 每个语句以分号结束，勿留尾注释。总工在迁移 0006 按 SIM 公司 ID 外键建财务披露与修订，2024-03-05 甲 100 元，2024-04-03 甲 80 元。

UI：在现有工作台新增 /astra/market（lead 提供直达），可往返研究，默认样本 2024-04-03 北京时间 10:00，可浏览上月旧版和无数据态，保留紧急停止、退出、离线标识。市场页可委托该时点的现金流研究，POST /research {question,as_of} 后进详情。价格与金额缺失不得填零。首次样本仅三家公司，无外部 API，非行情实测。

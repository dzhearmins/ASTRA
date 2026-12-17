# 004 · HERMES 离线通路

开发库仅 SIM；虚构资料由本地生成，不读外部文件和网址。不使用真实人或账户，持仓重大公告测试仅用不可交易的公司 ID 集合，无资金、数量、虚拟账户。

提取器 `astra.hermes.extract.extract(raw:bytes)->dict[str,str]` 只接收 UTF-8 JSON 对象，字段恰为 title、fact、inference、uncertainty、priority，分别非空且 ≤100/200/200/120/1 字，priority=S/A/B/C/D。拒绝重复键、额外字段、控制字符、错误类型、空白、非 JSON 或超限（16KiB），以 ValueError 短码失败，不在错误、日志里传回原文。用标准库 TemporaryFile 匿名/关闭删除临时文件处理，验证成功、异常、进程硬退出均不残留；不要实现任何外部调用或引入 PDF 依赖。分类结果不决定提醒。无需负责 ORM、API。

lead 提供 Worker 启动回放、迁移 0007、GET `/events?as_of=...`，按 003 UTC 微秒 Z。data={as_of:string,events:[{event_id:string,company_id:string,chain_id:string,previous_id:string|null,title:string,category:string,fact:string,inference:string,uncertainty:string,priority:string,available_at:string,sources:[{source_id:string,document_id:string,url:string,published_at:string,fetched_at:string,available_at:string,sha256:string}]}],alerts:[{alert_id:string,company_id:string,document_id:string,available_at:string,summary:string}]}。最新在前，来源 URL 仅 `https://fixture.invalid/` 下标识文本，前端不可点击，不发出请求。3 月样本有 SIM-A 低优先级事件及 2 个来源、1 个独立模拟持仓提醒；4 月追加一条同链进展，不覆盖旧判断；空白时点无事件。仅 Worker 运行过才有事件，Web 离线可查已入库数据。

ui 在 `/astra/market` 嵌入事件与独立模拟提醒，基于实际已查询时点，切换或错误不得展示错时点数据；异常不阻断证券信息，时点校验包括每个来源和提醒。标明本地虚构、非真实持仓，避免误导。保持窄屏和现有浏览器流程。

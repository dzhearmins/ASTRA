# 16 · HTTP / SSE 契约基线

浏览器同源 `/astra/api/v1`；OpenAPI 由后端生成，契约负责人冻结字段及示例，前端类型由同一份契约生成或校验。以下为目标能力，可增补有版本接口并记录；不得为尚未实现能力返回伪成功。

## 增量 011 · 飞书演练
- 登录后 GET `/sim-feishu` 最新 50 项模拟投递；POST `/sim-feishu/events` `{text}` 由后端合成固定模拟身份，拒绝额外身份字段。POST `/sim-feishu/transport` 和 `/sim-feishu/ack` 使用版本校验、幂等和 CSRF，见 [011](decisions/011-feishu.md)。只切换本地出站连接，入站仍可注入隔离事件。所有路由均非真实回调端点。
- `/pause_ai` 同事务暂停 gpt、deepseek、paid；`/pause`、`/freeze`、`/stop` 各锁研究、新试件及紧急范围。文本精确匹配，不接受消息恢复。回执 200 不等于研究完成，sent 不等于已读，确认不构成交易授权。

## 增量 010 · 十页工作台
- GET `/system/overview`：已脱敏活动、模拟用量、账户样本及进程采样。GET `/conversations/main`：最近 50 条消息。POST `/messages` `{text,reply_to?}`：会话写入和研究入队同事务，202 仅代表接收。Web 对话不解析管理命令。详见 [010](decisions/010-command.md)。
- 暂停范围 gpt、research、maintenance、emergency 阻断模拟研究；paid、deepseek、proposals 只锁各自范围。恢复须版本、原因与重新认证。未接真实供应商或飞书。

## 增量 009 · GUARDIAN 隔离演练
- GET `/risk-lab` 读取当前模拟时钟、持久锁、交割版本及试件；POST 同路径按 [009](decisions/009-guardian.md) 写入演练事实。仅允许固定动作，口令复验、命令键、演练与账本双版本。不能指定账户、模式、价格、阈值、证券或有效提案。CHECK 的 PASS 仅是离线校验，TEST_READY 不可执行。原收据重放不代表当前状态。
- 已关联委托的成交数量从当前有效 SIM 交割重建，冲正会重新计算；已拒绝后出现成交、取消后出现满额等矛盾标 UNKNOWN。CANCELLED/REJECTED 仅记录人工确认，无撤单路径。快照回放范围限本地小样本，非生产账户服务。

## 增量 008 · 隔离交割单回放
- GET `/portfolio` 查询最新投影或 `as_of` 次日只读预览；POST `/portfolio/records` 须身份复验、CSRF、命令键及 expected_version。严格字段见 [008](decisions/008-ledger.md)。同成交号同事实返回原版本收据，客户端必须再读当前快照；异参、重复冲正、版本冲突拒绝。differences 为最近对账时的审计差异，不随之后的分红等变化。
- 仅两个样本日和单一 SIM 证券，所有金额用十进制字符串。无真实券商、订单发送、自动账务操作、银行或实盘能力。记录集合仅限小样本、未做生产分页。

## 增量 007 · 预测验证
- GET `/predictions` 返回首版、冻结规则、修订、判定历史与能否修订；GET `/calibration` 输出分箱、覆盖、首版和最近修订的独立统计。[007 契约](decisions/007-calibration.md)。目前仅固定 SIM-A 一个事件，无历史页面校准查询。
- POST `/predictions/{id}/revisions` 接收 `{p,reason,expected_version}`。p 为 0–1 十进制字符串，至多 6 位小数。幂等、版本匹配且关联项目均在等待并未暂停时追加；无任何用户或模型写结果路由。到期依据模拟披露独立判定，未验证不计入 BS。

## 增量 006 · 研究实验
- GET/POST `/research-projects`、POST `/research-projects/{id}/advance`、GET `/development-requests`、POST `/development-requests/{id}/review`、GET `/development-requests/{id}/markdown` 见 [006](decisions/006-research.md)。实验项目取最新 50 条，最多 3 个活跃项目；提交/推进返回 202，需等 Worker 独立确认状态。每轮任务和可见事件唯一绑定，不能提前推进或靠转载唤醒。
- Markdown 只含固定建议模板、状态、次数及内部任务 ID。审核仅改变状态并写审计，无自动部署或模型自改权限。旧 `/research` 路径仍只创建单次研究。

## 增量 005 · ATLAS 与 VAULT
- GET `/memory` 和 `/companies/SIM-A/profile?level=1` 均可选 `as_of`，省略用当前 UTC；画像层级 0–3，资料缺口明确列出。按实际形成时间和研究截止双重过滤，未完成任务的历史检查点不能重建时返回 null。记忆、等待意图和未完成列表各限 20 条。
- GET `/system/resources` 统计当前用量，非历史资源查询。检查项目与离线数据库目录，同硬链接去重，不遍历链接目标。`complete=false` 不允许据此授权新研究；不实际删除任何缓存。[005 接口](decisions/005-atlas.md)。

## 增量 004 · 离线公告
- GET `/events?as_of=2024-04-03T02:00:00Z` 登录后按 [004](decisions/004-hermes.md) 获取时点事件、来源和独立提醒，时间必填，拒绝未来、无时区。快照各取最新 50 条；当前只有 2 条事件和 1 条提醒，扩展数据前需补分页。来源标识不可导航。Worker 的 notice.major、event.created、event.source_added 进入 SSE，不传原文。无公网导入路由。

## 增量 003 · 离线市场
- GET `/market/overview?as_of=2024-04-03T02:00:00Z` 按 [003](decisions/003-oracle.md) 返回同一数据库读快照中的证券、模拟报价、来源状态和当时可见的财务版本。未知时点、缺失和未授权区分。必须登录并传带时区的非未来时间。
- GET `/stocks/SIM-A-1/history?as_of=2024-04-03T07:02:00Z&limit=1` 只返回已可见的未复权日线，按市场日倒序，limit 1–100，下一页 cursor=上一页 meta.next_cursor（日期，不含该日）。数量为股，换手率小数，价格和金额十进制字符串。仅 SIM 测试数据。

## 增量 002 · 研究复核和配置
- POST `/research/{key}/review`：仅 OFFLINE 只读任务失租转 review_required 后允许；传 expected_version（任务版本）、reason、password，未锁定且复验成功后 202 `{task_id,status:'ready',version}`。同键重放返回原收据，不保证当前状态仍为 ready。
- GET `/models` 返回研究映射 model、cny_per_million、price_version、version、effective_at。POST 同路径传 model（offline-research-v1 或 offline-research-compact）、cny_per_million（0–9999.999999 十进制字符串）、expected_version（配置版本）、reason、password，200 返回新增版本。仅本地模拟，分别为 8192 / 4096 上下文计数上限，不承诺供应商能力。任务创建同事务绑定版本，旧任务仍用原配置。
- 两项写入均需会话、CSRF 和 Idempotency-Key；冲突 409，身份复验失败 401。口令不参与指纹与持久化；事件不含操作原因。

## 0.1.0 已实现范围
[首切片契约](decisions/001-offline.md)：仅本地登录/会话/退出、状态、研究/紧急锁、研究创建与查询、任务详情及 SSE；登录后 `/astra/api/v1/openapi.json` 查路由。研究写入和控制按命令键幂等；登录签发新会话、退出撤销，尚不重放原会话响应。HTTP 仅限本机回环，禁止公网托管。以下其余能力仍为设计目标。

## 公共协议
- 所有业务路由含 SSE 要求鉴权。登录、退出、会话查询、敏感操作重新认证及 CSRF 防护；会话 Cookie 限子路径，HTTPS、HttpOnly、合适 SameSite，服务端校验过期/撤销。无凭据时不开放公网。请求与响应带 trace_id；时间为带时区 ISO 8601，金额/费率字符串，比例约定小数 0.15=15%，数量带单位。
- 成功返回 data、meta（as_of、freshness、version、warnings、next_cursor、mode 按适用）；错误 error.code/message/retryable/fields，不泄露内部堆栈。列表 cursor 分页、大小上限、明确排序。异步入队 HTTP 202 返回 task_id 和查询链接；200/201 才表示对应资源完成。
- 所有副作用要求 Idempotency-Key 或等价命令 ID，作用域含用户/操作。相同键同正文返回原结果，异参拒绝 409。敏感状态更新使用 If-Match 或 expected_version，冲突回最新版本，禁止静默覆盖。401/403 身份与权限、404 不存在、409 版本/锁定、422 参数、429 限频、503 依赖不可用；资金事实录入不依赖大模型可用性。

## 路由族（相对 API 根）
|域|读取 GET|写入（默认 POST）|
|---|---|---|
|控制|/system/status, /system/health, /system/resources, /settings, /audit|/system/pause, /system/resume, /system/maintenance, /system/emergency-stop, PATCH /settings；记录 scope、reason、版本|
|金融|/market/overview, /market/sectors, /stocks, /stocks/{id}, /stocks/{id}/{profile,history,financials,events}, /events, /sources|仅授权的数据刷新任务|
|研究|/agent/status, /agent/activity, /agent/context, /tasks/{id}, /research, /research/{id}, /hypotheses, /predictions, /calibration, /memory|/research, /research/{id}/{pause,cancel,supplement}|
|账户|/portfolio, /portfolio/{positions,risk,performance}, /proposals, /proposals/{id}, /executions, /reconciliations|/proposals/{id}/{reject,reevaluate}, /manual-orders, /executions, /reconciliations；只记人工结果|
|交流|/conversations, /conversations/{id}, /notifications, /development-requests|/messages, /human-requests/{id}/reply, /development-requests/{id}/review|
|模型|/models, /costs|/models, PATCH /models/{id}, /models/{id}/test（实际请求需授权）|

`{a,b}` 表示备选子路径。没有真实券商执行路由。用户研究提交至少含 question、as_of（可缺省当前）、related_ids、conversation_id；返回任务 ID。成交录入至少含账户、真实成交识别、时点、证券、方向、价量、费用状态、委托/提案引用、核对版本。范围校验和账本事务详见 11–13。

## SSE
`GET /stream`：先读状态快照与 event_cursor，再订阅后续事件。SSE id 为单调游标，事件有 type、at、resource_id、version、summary、trace_id。支持心跳和 Last-Event-ID。重复事件按 id/version 去重；游标过期给出要求全量重取的 resync 事件。断线显示陈旧标志，不自动重放写请求。严禁将原始密钥、长文本、未脱敏隐私及隐藏推理推送给浏览器。

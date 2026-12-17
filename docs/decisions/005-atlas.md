# 005 · ATLAS 离线接口 v1

UTC 固定微秒 Z；API 沿用 001 与 003；GET 以下路径均需认证。lead 负责 API、路由、0008、归档、Agent 接入及资源保护。队友只在任务范围编写，不外联、不转派。

- queue：`astra.maintenance.vault.inspect(roots:list[Path],write_root:Path)->dict[str,Any]` 返回 {used_bytes:int,free_bytes:int,limit_bytes:5000000000,level:str,complete:bool}；`allow(snapshot:dict[str,Any],kind:str,peak:int)->bool`，kind critical/research/history，按 docs/08 3/3.8/4.3/4.6/5 GB 分级 NORMAL/WATCH/CLEAN/NO_HISTORY/ESSENTIAL/FULL。峰值含预留，写入盘留 >=100MB，同硬链接与嵌套根去重，不跟随符号链接和目录联接，不确定保守拒绝，不删除。GET `/system/resources` 返回 inspect 字典。测试边界不造大文件。
- brain：`astra.atlas.profile.build(db:sqlite3.Connection,company_id:str,as_of:str,level:int)->dict[str,Any]`，GET `/companies/{company_id}/profile?level=1&as_of=...`。level 0–3；统一返回 {company_id,name,as_of,level,sections:[{title:string,text:string,refs:string[]}],missing:string[]}；无可见身份 KeyError。使用现有 ORACLE、HERMES 或直接按时点 SQL 查最新及历史，分层限制，引用包含稳定 ID，不暴露未来数据。历史研究可直接查 `tasks` join `runtime_events` (resource_id=task_id,type='research.completed',at<=cutoff)，result JSON.evidence[].source_id 关联 sim_disclosures，禁止按 question 模糊匹配。无须新表。测试不依赖 0008。
- lead：GET `/memory` 可选 `as_of`（默认现在）返回 {as_of,memories:[{task_id,as_of,formed_at,summary,layer,refs:string[],next_step}],pending:[{task_id,status,stage:string|null}],intentions:[{task_id,trigger,description,due_at:string|null}]}。layer SHORT/MEDIUM/LONG，trigger DATA，均仅本地只读，记忆和意图列表最多各20条，稳定 ID 引用可跳 `/astra/research/{task_id}`。历史回放任务完成时间晚于所查时间则记忆不可见。
- ui：新增 `/astra/memory` 页面，导航、退出和紧急停止可用，当前记忆、未完成任务和意图、配额、画像（SIM-A/B/C、0–3层、3月/4月样本以及当前）。资源盘点按需请求，勿轮询。注意 360px。沿用 /astra/market 和研究现有流程。

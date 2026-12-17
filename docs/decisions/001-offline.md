# 001 · 首切片 v1 冻结契约

Python 3.13+，导入 astra.*，pytest 配置 pythonpath backend。UTC ISO 8601 含时区；存储固定微秒 Z；交易日北京时间单列，available_at 不早于发布与抓取。UUID hex；人民币/价格/比例用 Decimal 传字符串，0.15=15%，数量整数股/份。runtime/offline 隔离，仅 OFFLINE。数据库由 lead 提供 astra.database.connect(path: Path) -> sqlite3.Connection（row_factory=sqlite3.Row, autocommit via isolation_level=None，WAL FK busy_timeout），initialize(path: Path)->None 执行 migrations/0001_queue.sql 和 0002_auth.sql（纯 DDL/DML 无事务语句，一条语句结束后换行）。

## queue 独占 astra.scheduler，导出如下模块函数
首参 db: sqlite3.Connection（调用者关闭），写操作函数自管 BEGIN IMMEDIATE 与回滚。字典均 dict[str,Any]，冲突抛 Conflict(ValueError)，不存在 KeyError。
- enqueue(db,key:str,payload:dict,trace_id:str)->str 返回 task_id；payload 为规范化用户输入 {question,as_of:str|null,related_ids:list[str],conversation_id:str|null}，as_of 缺省入库时补当前，幂等指纹用补前。get_task(db,task_id)->dict {task_id,question,as_of,status,version,checkpoint:dict|null,result:dict|null,error:str|null}；list_tasks(db,limit:int,before:str|None)->list[dict] 同结构，按新至旧，before 为 task_id。
- claim(db,owner:str,lease_seconds:int=30)->dict|None 同上；heartbeat(db,owner:str,task_id:str)->bool；save_checkpoint(db,owner,task_id,checkpoint:dict)->bool；finish(db,owner,task_id,result:dict|None,error:str|None)->bool；失租或暂停返回 False。owner 每次认领新 UUID。过期运行任务转 review_required 不擅自继续。状态按 04 小写。
- control(db,key:str,action:str,scope:str,reason:str,expected_version:int,trace_id:str)->dict，action pause/resume，scope research/emergency，暂停使 running 失租，显式恢复后才可续；status(db)->dict {paused:bool,scopes:string[],version:int,event_cursor:int}。events(db,after:int,limit:int)->list[dict] 升序，id:int,type,at,resource_id,version,summary,trace_id。领域变更和 outbox 同事务，按 02/04/07/16。

## brain 独占 astra.agent
导出 run(task_id:str,question:str,as_of:str,checkpoint:dict[str,Any]|None,save:Callable[[dict[str,Any]],bool],guard:Callable[[],bool])->dict[str,Any] 同步；每次模型/工具前 guard()，False 或 save 返回 False 则 raise InterruptedError。每个步骤持久检查点，恢复校验；只读授权，模拟，协议按 03–05。报告至少 {summary:str,as_of:str,evidence:[{source_id:str,available_at:str,summary:str}],counterexample:str,next_step:str,cost:{status:str,amount:str|null},model:str,tools:string[]}。检查点含 stage:str。独立测试不依赖数据库。

## API 与 ui
/astra/api/v1，成功 {data,meta:{mode:'OFFLINE',next_cursor?:string|null},trace_id}，错误按 16。POST /auth/login {password}，GET /auth/session 返回 data:{csrf:string}，POST /auth/logout {}。Cookie 同源，写操作带 X-CSRF-Token（登录除外）、Idempotency-Key UUID。GET /system/status 返回 status 字典 + worker_online:bool。POST /system/pause 或 /system/resume {scope:'research'|'emergency',reason,expected_version,password?:string} 恢复必须再输入密码，返回 status。POST /research 同 enqueue payload（仅 question 必填 1–500 字）202 data:{task_id,url}，GET /research?limit=20&cursor=... data 为 task 数组，GET /research/{task_id} 同 get_task。GET /stream?after=整数，Last-Event-ID 优先，默认 message 事件 JSON 为上述 event；type=resync 时重拉。先取 status 游标再取列表及订阅。前端 React 19、TS strict、Vite base /astra/，研究页及深链，禁止 CDN。lead 独占 frontend/package.json、锁文件和依赖安装。

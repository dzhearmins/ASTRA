# 008 · 隔离交割单回放 v1

严格 OFFLINE。只有手工输入的 SIM 回放记录，单一离线数据根、空库无资金，不创建证券账户、不运行影子账户、无投资绩效、无外部交易或预填余额。仅允许虚构 SIM-A-1 主板样本（其他品种待核实），T+1；可卖重放按明确的模拟交易日 2024-03-05、2024-04-03 两个样本日期，不外推。北京时间输入、UTC 存储，成交价格必须大于零，价格与金额严格非负十进制字符串（最多两位，整数部最多10位，无指数、符号或前导零），数量整数 1..1000000。佣金预估仅供展示，实际回放必须输入费用合计，含税费，不再额外扣佣金。

## 统一命令
POST `/portfolio/records`，扁平 JSON，必填 kind、at（带时区 ISO，样本日）、expected_version（初始 0）、password（复验）、以及以下按类型要求字段；拒绝无关字段。GET `/portfolio?as_of=...` 省略用最后一条记录时点；仅允许查询最后时点或其后第二交易日的状态，空库可不传。POST 返回 200 data 同状态。仅在 /astra/portfolio 录入，不调用模型。
- OPEN: cash,frozen,quantity,sellable,cost（期初持有总成本，0 股时为 0；数量可 0），reference（凭据标识，仅 SIM- 前缀大写英数连字符，长度 5..48）。现金是含冻结总额。只能第一条。
- BUY/SELL: quantity,price,fee（本笔费用合计，可 0）,fee_status（CONFIRMED/ESTIMATED），execution_id,order_id（同 reference 规则；execution_id 唯一，order_id 可分笔）。同成交号同事实重传返回原收据，不同事实 409；缺号不自动猜测合并，首版拒绝。录入是已发生事实，不按交易整手过滤；余额或数量不符保留异常与锁定，不能凭空构造可卖或成本。
- DIVIDEND: amount 正数、reference 唯一（税后现金）。
- REVERSE: target_id（原 BUY/SELL/DIVIDEND 的 record_id），reason（1..200 非空）。追加一次，不能冲正冲正/期初/核对；原始数据不删，冲正后可用新成交号重新录入。
- RECONCILE: cash,frozen,quantity,sellable,fees（累计实际费），reference 唯一，reason（1..200）。逐项比对，明确提交即本人确认；差异锁持续到后续有理由的正确核对，未确认费用或异常重放不能清锁。锁定期间允许记录和对账。按 at 非递减录入。

## 模块与响应
- brain task-26：`astra.portfolio.math.replay(records:list[dict[str,Any]],trade_date:str)->dict[str,Any]` 纯函数，records 已由 lead 过滤 RECONCILE、REVERSE 及冲正目标，按顺序包含 OPEN、BUY/SELL、DIVIDEND 各自字段及 record_id、at、trade_date（北京 YYYY-MM-DD）、kind。trade_date 参数为本次查询日。使用整数分，按移动加权总成本分摊，最终售尽清零，分笔仅扣实际输入。输出 `{cash,frozen,available,quantity:int,sellable:int,cost,fees,realized,dividends,issues:string[],commissions:[{order_id,amount,estimate}]}`，金额均两位字符串，成本/已实现不可知时 null，超卖/可卖不足/负余额/估算费需 issues；佣金按同 order_id 合并，预估每边万五最低5元，模拟半入到分。`fen(value:str)->int` 严格解析，`money(value:int)->str`，`commission(amount:str)->str`。非法输入 ValueError。无数据库依赖。
- lead task-29：`astra.portfolio.ledger.apply(db:sqlite3.Connection,key:str,payload:dict[str,Any],trace_id:str)->dict[str,Any]` payload 不含 password，含 expected_version；`snapshot(db,as_of:str|None=None)->dict`。错误 ValueError，冲突 scheduler.Conflict，找不到 KeyError。输出 `{version:int,as_of:string|null,trade_date:string|null,initialized:bool,projection:上述 replay 返回或 null,locked:bool,differences:string[],last_reconciled_at:string|null,records:[上述命令原始字段（不含 expected_version/password）+record_id,trade_date,version,reversed:bool]}`，倒序。未核对或新流水一律 locked。流水、审计、outbox、幂等同事务提交。数据库由 astra.database.initialize(path)/connect(path) 管理。无真实账户接口。
- ui task-27：仅 frontend/src，/astra/portfolio「交割回放」，表单按类型、北京时间、口令复验、状态、佣金、对账和点击原记录冲正，永久标识仅 SIM、不发送交易、不填真实数据。保留紧急停止与原导航。测试 pnpm.cmd --dir frontend test/build，告知浏览器操作标签。
- audit task-28：仅 tests/test_ledger_audit.py，独立构造并发、重复、负例、锁、精度、冲正反例，重点核验实际账本，独立审查。全员不外联不转派；pytest/mypy/ruff 使用 .venv 和 .venv313。

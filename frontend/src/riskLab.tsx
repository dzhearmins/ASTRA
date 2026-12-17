import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, beijing, HttpError, message } from './api'
import './riskLab.css'

const labels = {
  CHECK: '创建固定试件', DROP8: '注入回撤 8%', DROP12: '注入回撤 12%', DROP15: '注入回撤 15%',
  RECOVER: '注入净值回升', RESET: '人工复位回撤锁', EXPIRE: '推进至到期',
  ACK: '确认已读', REJECT: '拒绝试件', RECORD: '记录已人工提交', CANCELLED: '记录余单已取消',
  REJECTED: '记录已拒单', UNKNOWN: '记录结果未知',
}
const proposals = { BLOCKED: '已阻断', TEST_READY: '试件就绪', ACKNOWLEDGED: '已读', EXPIRED: '已到期', REJECTED: '已拒绝', LINKED_TO_ORDER: '已关联人工记录' }
const manual = { SUBMITTED: '已人工提交', PARTIAL: '部分成交', FILLED: '全部成交', CANCELLED: '余单已取消', REJECTED: '已拒单', UNKNOWN: '结果未知，待核对' }
const levels = { NONE: '无', REVIEW: '专项复盘', TIGHTEN: '收紧', FREEZE: '冻结新增风险', HALT: '暂停' }
const verdicts = { PASS: '模拟通过', WARN: '警告', BLOCK: '阻断' }
type Check = {
  verdict: keyof typeof verdicts; action: keyof typeof levels; drawdown: string | null; daily_loss: string | null; reasons: string[]
}
type Case = {
  case_id: string; proposal: keyof typeof proposals; manual: keyof typeof manual | null; quantity: number; filled: number
  expires_at: string; order_id: string | null; check: Check; reason: string
}
export type State = {
  version: number; at: string; lock: keyof typeof levels; nav?: string; paused: boolean; ledger_version: number; ledger_locked: boolean
  cases: Case[]; last_check: Check | null
}
const scenarios = ['CHECK', 'DROP8', 'DROP12', 'DROP15', 'RECOVER', 'RESET', 'EXPIRE'] as const
type Scenario = typeof scenarios[number]
type CaseAction = Exclude<keyof typeof labels, Scenario>
type Choice = {action: Scenario; item?: never} | {action: CaseAction; item: Case}

export function actions(item: Case): CaseAction[] {
  if (item.filled > item.quantity) return []
  if (item.manual === 'SUBMITTED' || item.manual === 'PARTIAL' || item.manual === 'UNKNOWN') {
    const result: CaseAction[] = ['CANCELLED', 'UNKNOWN']
    if (item.manual !== 'PARTIAL' && item.filled === 0) result.push('REJECTED')
    return result
  }
  if (item.manual !== null) return []
  if (item.proposal === 'TEST_READY') return ['ACK', 'REJECT']
  if (item.proposal === 'ACKNOWLEDGED') return ['RECORD', 'REJECT']
  return []
}

export function request(state: State, choice: Choice, form: FormData) {
  const reason = String(form.get('reason') ?? '').trim()
  const password = String(form.get('password') ?? '')
  if (!reason || reason.length > 200 || !password) throw Error('请填写原因（最多 200 字）和管理员密码。')
  const order = String(form.get('order_id') ?? '')
  if (choice.action === 'RECORD' && !/^SIM-[A-Z0-9-]{1,44}$/.test(order)) throw Error('仅限 SIM- 开头的模拟委托号，使用大写字母、数字或连字符，共 5–48 位。')
  return {
    action: choice.action, expected_version: state.version, expected_ledger_version: state.ledger_version, reason, password,
    ...(choice.item && {case_id: choice.item.case_id}), ...(choice.action === 'RECORD' && {order_id: order}),
  }
}

function Decision({check}: {check: Check}) {
  return <div className="risk-decision">
    <b className={check.verdict === 'PASS' ? 'online' : 'stale'}>{verdicts[check.verdict]} · {check.verdict}</b>
    <p>回撤等级：{levels[check.action]} · {check.action}</p>
    <p>回撤比率 {check.drawdown ?? '未知'}　单日亏损比率 {check.daily_loss ?? '未知'}</p>
    {check.reasons.map((reason, i) => <p key={i}>{reason}</p>)}
  </div>
}

export function Board({state, choose, disabled}: {state: State; choose: (choice: Choice) => void; disabled: boolean}) {
  const [limit, setLimit] = useState(10)
  const recovered = state.nav !== undefined ? state.nav === '1.00' : /^0(\.0+)?$/.test(state.last_check?.drawdown ?? '')
  const canReset = state.lock !== 'NONE' && !state.paused && recovered
  return <>
    <div className="risk-columns">
      <section className="card">
        <h2>模拟时钟 · {beijing(state.at)}</h2>
        <p>演练 v{state.version} · {state.paused ? '系统已暂停' : '系统未暂停'}　交割回放 v{state.ledger_version} · {state.ledger_locked ? '账本已锁定' : '账本已核对'}</p>
        <p className={state.lock === 'NONE' ? '' : 'stale'}>持久回撤锁：{levels[state.lock]} · {state.lock}　样本单位净值 {state.nav ?? '未知'}</p>
        <h3>最近检查</h3>
        {state.last_check ? <Decision check={state.last_check}/> : <p>尚无检查结果</p>}
      </section>
      <section className="card">
        <h2>演练条件</h2>
        <p>注入回撤会保留锁定，净值回升不自动解锁。回升且未暂停时可人工复位，不改变紧急停止和账本锁。推进时间不可回退。</p>
        <div className="risk-buttons">{scenarios.map(action => <button key={action} className={action === 'CHECK' ? 'primary' : ''}
          disabled={disabled || (action === 'RESET' && !canReset) || (action === 'EXPIRE' && Date.parse(state.at) >= Date.parse('2024-03-05T02:01:01Z'))}
          onClick={() => choose({action})}>{labels[action]}</button>)}</div>
      </section>
    </div>
    <section className="card">
      <h2>试件与人工记录</h2>
      <p>已读不表示已提交。登记后，在「交割回放」用相同委托号记录买入，再刷新演练查看分笔合计。暂停或到期不改变已登记的委托，余单取消不抹去成交。</p>
      {!state.cases.length && <p>暂无试件</p>}
      {state.cases.slice(0, limit).map(item => <article key={item.case_id}>
        <div className="row"><code>试件 {item.case_id}</code><time>到期 {beijing(item.expires_at)}</time></div>
        <div className="risk-columns">
          <div>
            <b>试件：{proposals[item.proposal]} · {item.proposal}</b>
            <p>人工状态：{item.manual ? `${manual[item.manual]} · ${item.manual}` : '未登记'}</p>
            <p>委托号 {item.order_id ?? '—'}　已成交 {item.filled} / {item.quantity} 股</p>
            <p>原因：{item.reason}</p>
          </div>
          <div><small>试件检查快照</small><Decision check={item.check}/></div>
        </div>
        <div className="risk-buttons">{actions(item).map(action => <button key={action} disabled={disabled} onClick={() => choose({action, item})}>{labels[action]}</button>)}</div>
      </article>)}
      {state.cases.length > limit && <button onClick={() => setLimit(n => n + 10)}>显示更多试件</button>}
    </section>
  </>
}

export default function RiskLab({csrf, refresh, expired}: {csrf: string; refresh: number; expired: () => void}) {
  const [state, setState] = useState<State>()
  const [choice, choose] = useState<Choice>()
  const [busy, setBusy] = useState(false)
  const [generation, reload] = useState(0)
  const [error, setError] = useState('')
  const [invalid, setInvalid] = useState('')
  const [notice, setNotice] = useState('')
  const [synced, setSynced] = useState<Date>()
  const confirm = useRef<HTMLFormElement>(null)
  useEffect(() => {
    if (busy) return
    let disposed = false
    choose(undefined); setState(undefined); setError(''); setNotice('')
    void api<State>('/risk-lab').then(({data}) => {
      if (!disposed) { setState(data); setSynced(new Date()) }
    }).catch(err => {
      if (disposed) return
      if (err instanceof HttpError && [401, 403].includes(err.status)) expired()
      else setError(message(err))
    })
    return () => { disposed = true }
  }, [refresh, generation, expired])
  useEffect(() => {
    if (choice) { confirm.current?.focus(); confirm.current?.scrollIntoView() }
  }, [choice])

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!state || !choice || busy) return
    const fields = new FormData(e.currentTarget)
    const password = e.currentTarget.elements.namedItem('password') as HTMLInputElement
    password.value = ''
    let payload
    try { payload = request(state, choice, fields) }
    catch (err) { setInvalid((err as Error).message); return }
    setBusy(true); setInvalid(''); setNotice('')
    try {
      const result = await api<State>('/risk-lab', payload, csrf)
      setState(result.data); setSynced(new Date()); setNotice(`已记录：${labels[choice.action]}。`)
    } catch (err) {
      setError(message(err) + ' 未自动重放，请刷新演练并核对。'); setState(undefined)
    } finally {
      choose(undefined); setBusy(false); window.scrollTo(0, 0)
    }
  }
  return <div className="risk-lab">
    <div className="warning">仅 SIM 离线演练 · 不产生有效投资提案，不发送交易，不自动清仓。请勿输入真实数据。<br/>
      固定试件：SIM-A-1 买入 100 股，单价 12 元，样本总费用 5 元。请先在「交割回放」以 2024 年 3 月 5 日 10:00 前的北京时间记录期初并核对一致。</div>
    <div className="row"><small>手动刷新 · 最近读取 {synced ? beijing(synced) : '暂无'}</small><button disabled={busy} onClick={() => reload(n => n + 1)}>刷新演练</button></div>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!state && !error && <p>正在读取演练状态…</p>}
    {state && choice && <form className="card" onSubmit={save} ref={confirm} tabIndex={-1} autoComplete="off">
      <h2>{labels[choice.action]}</h2>
      {choice.item && <p>试件 {choice.item.case_id} · 委托号 {choice.item.order_id ?? '未登记'} · 已成交 {choice.item.filled} 股</p>}
      <p className="warning">仅在离线演练中记录，不改变券商状态。{choice.action === 'RESET' && '仅复位回撤锁，其他锁定不变。'}{choice.action === 'EXPIRE' && '模拟时钟单向推进，不能回退。'}</p>
      {choice.action === 'RECORD' && <label>模拟委托号<input name="order_id" placeholder="SIM-" maxLength={48} required/></label>}
      <div className="risk-columns">
        <label>操作原因<input name="reason" required maxLength={200}/></label>
        <label>管理员密码复验<input name="password" type="password" required autoComplete="off"/></label>
      </div>
      {invalid && <p role="alert">{invalid}</p>}
      <div className="risk-buttons"><button type="button" disabled={busy} onClick={() => choose(undefined)}>返回</button><button className="primary" disabled={busy}>{busy ? '记录中…' : '确认记录'}</button></div>
    </form>}
    {state && <Board state={state} choose={next => { setInvalid(''); setNotice(''); choose(next) }} disabled={busy || !!choice}/>}
  </div>
}

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, beijing, HttpError, message } from './api'
import './portfolio.css'

const kinds = { OPEN: '期初', BUY: '买入', SELL: '卖出', DIVIDEND: '分红', RECONCILE: '对账', REVERSE: '冲正' }
type Kind = keyof typeof kinds
type Entry = {
  kind: Kind; record_id: string; version: number; at: string; trade_date: string; reversed: boolean
  reference?: string; cash?: string; frozen?: string; quantity?: number; sellable?: number; cost?: string
  order_id?: string; execution_id?: string; price?: string; fee?: string; fee_status?: 'CONFIRMED' | 'ESTIMATED'
  amount?: string; fees?: string; reason?: string; target_id?: string
}
export type Snapshot = {
  version: number; initialized: boolean; locked: boolean; as_of: string | null; trade_date: string | null
  last_reconciled_at: string | null; differences: string[]; records: Entry[]
  projection: null | {
    cash: string; frozen: string; available: string; quantity: number; sellable: number; cost: string | null
    fees: string; realized: string | null; dividends: string; issues: string[]
    commissions: {order_id: string; amount: string; estimate: string}[]
  }
}
const days = ['2024-03-05', '2024-04-03']
const money = /^(0|[1-9]\d{0,9})(\.\d{1,2})?$/
const id = /^SIM-[A-Z0-9-]{1,44}$/
const fields = {
  cash: '现金合计（含冻结）', frozen: '冻结金额', quantity: '数量（股）', sellable: '可卖（股）', cost: '期初总成本',
  reference: '凭据标识', price: '成交单价', fee: '本笔费用合计（含税费）', execution_id: '成交号', order_id: '委托号',
  amount: '税后分红', fees: '累计实际费用', reason: '原因',
}
type Field = keyof typeof fields
const trade: Field[] = ['execution_id', 'order_id', 'quantity', 'price', 'fee']
const balances: Field[] = ['reference', 'cash', 'frozen', 'quantity', 'sellable']
const inputs: Record<Kind, Field[]> = {
  OPEN: [...balances, 'cost'], BUY: trade, SELL: trade, DIVIDEND: ['reference', 'amount'],
  RECONCILE: [...balances, 'fees', 'reason'], REVERSE: ['reason'],
}
const identifier = (name: Field) => name === 'reference' || name === 'execution_id' || name === 'order_id'
const shares = (name: Field) => name === 'quantity' || name === 'sellable'
const reversible = (r: Entry) => !r.reversed && ['BUY', 'SELL', 'DIVIDEND'].includes(r.kind)

export function command(form: FormData, kind: Kind, snapshot: Snapshot, target?: Entry) {
  const text = (name: string) => String(form.get(name) ?? '')
  const day = text('day'), time = text('time')
  if (!days.includes(day) || !/^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$/.test(time)) throw Error('请填写样本日与北京时间。')
  const at = `${day}T${time.length === 5 ? time + ':00' : time}+08:00`
  if (snapshot.records[0] && Date.parse(at) < Date.parse(snapshot.records[0].at)) throw Error('时间不能早于最新记录。')
  const payload: Record<string, string | number> = { kind, at, expected_version: snapshot.version, password: text('password') }
  for (const name of inputs[kind]) {
    const value = text(name)
    if (identifier(name)) {
      if (!id.test(value)) throw Error(`${fields[name]}须以 SIM- 开头，仅限大写字母、数字和连字符，共 5–48 位。`)
    } else if (shares(name)) {
      if (!/^(0|[1-9]\d{0,6})$/.test(value) || Number(value) > 1000000 || (value === '0' && (kind === 'BUY' || kind === 'SELL'))) throw Error(`请检查${fields[name]}，最多 100 万股，成交不能为零。`)
      payload[name] = Number(value)
      continue
    } else if (name === 'reason') {
      if (!value.trim() || value.length > 200) throw Error('请填写原因（最多 200 字）。')
    } else if (!money.test(value) || ((name === 'amount' || name === 'price') && /^0(\.00?)?$/.test(value))) throw Error(`请检查${fields[name]}，使用非负十进制，整数最多十位、小数最多两位，分红与成交单价须大于零。`)
    payload[name] = value.trim()
  }
  if (kind === 'BUY' || kind === 'SELL') {
    if (!['CONFIRMED', 'ESTIMATED'].includes(text('fee_status'))) throw Error('请选择费用状态。')
    payload.fee_status = text('fee_status')
  }
  if (kind === 'REVERSE') {
    if (!target || !reversible(target)) throw Error('请选择尚未冲正的原记录。')
    payload.target_id = target.record_id
  }
  return payload
}

export function Summary({ data }: {data: Snapshot}) {
  const p = data.projection
  return <section className="card">
    <div className="row"><h2>SIM-A-1 · 持仓与现金</h2><code>版本 {data.version}</code></div>
    <p>{data.as_of ? `回放至 ${beijing(data.as_of)}` : '尚无期初记录，未设定余额。'}</p>
    <p className={data.locked ? 'warning' : 'online'}>{data.locked ? '新增风险已锁定 · 仍可记录与对账' : '核对一致 · 仅限离线回放'}</p>
    <p>最近核对：{data.last_reconciled_at ? beijing(data.last_reconciled_at) : '尚未核对'}</p>
    {data.differences.map((diff, i) => <p className="stale" key={i}>最近对账差异：{Object.hasOwn(fields, diff) ? fields[diff as Field] : diff}</p>)}
    {p && <>
      {p.issues.map((item, i) => <p className="stale" key={i}>回放异常：{item}</p>)}
      <div className="ledger-metrics">{Object.entries({ '现金合计': p.cash, '可用': p.available, '冻结': p.frozen, '持有（股）': p.quantity, '可卖（股）': p.sellable, '持仓总成本': p.cost, '累计费用': p.fees, '已实现盈亏': p.realized, '累计分红': p.dividends }).map(([label, value]) => <div key={label}><small>{label}</small><div>{value ?? '未知'}</div></div>)}</div>
      <h3>按委托合并预估佣金</h3><p>仅供比较，不重复扣费。每边万五，最低 5 元。</p>
      {!p.commissions.length && <p>暂无成交</p>}
      {p.commissions.map((c, i) => <div key={i} className="row"><code>{c.order_id}</code>价款 {c.amount} · 预估 {c.estimate}</div>)}
    </>}
  </section>
}

export function RecordForm({data, target, cancel, submit, disabled}: {
  data: Snapshot; target?: Entry; cancel: () => void; submit: (e: FormEvent<HTMLFormElement>, kind: Kind) => void; disabled: boolean
}) {
  const [kind, setKind] = useState<Kind>(target ? 'REVERSE' : data.initialized ? 'BUY' : 'OPEN')
  return <form className="card" autoComplete="off" onSubmit={e => submit(e, kind)}>
    <fieldset disabled={disabled}>
      <h2>人工记录</h2>
      {target ? <p className="warning">冲正原记录 #{target.version} · {kinds[target.kind]} · {target.execution_id ?? target.reference}。保留原文并重算。<button type="button" onClick={cancel}>取消冲正</button></p> :
        <label>记录类型<select name="kind" value={kind} onChange={e => setKind(e.target.value as Kind)}>{(Object.keys(kinds) as Kind[]).filter(k => k !== 'REVERSE' && (data.initialized ? k !== 'OPEN' : k === 'OPEN')).map(k => <option key={k} value={k}>{kinds[k]}</option>)}</select></label>}
      <div className="ledger-fields">
        <label>样本日<select name="day" defaultValue={data.trade_date ?? days[0]}>{days.map(day => <option key={day} disabled={!!data.trade_date && day < data.trade_date}>{day}</option>)}</select></label>
        <label>北京时间<input type="time" step="1" required name="time"/></label>
      </div>
      <div key={kind}>
        <div className="ledger-fields">
          {inputs[kind].map(name => <label key={name}>{fields[name]}<input required name={name} maxLength={identifier(name) ? 48 : name === 'reason' ? 200 : undefined} placeholder={identifier(name) ? 'SIM-' : undefined} inputMode={shares(name) ? 'numeric' : identifier(name) || name === 'reason' ? 'text' : 'decimal'}/></label>)}
          {(kind === 'BUY' || kind === 'SELL') && <label>费用状态<select name="fee_status" required defaultValue=""><option value="" disabled>请选择</option><option value="CONFIRMED">已确认</option><option value="ESTIMATED">暂估</option></select></label>}
        </div>
        {kind === 'RECONCILE' && <p className="warning">提交即表示本人确认核对。差异、暂估费用或异常会保持锁定。</p>}
        <label>管理员密码复验<input name="password" required type="password" autoComplete="off"/></label>
        <button className={target ? 'danger' : 'primary'}>{kind === 'RECONCILE' ? '确认对账' : `确认记录${kinds[kind]}`}</button>
      </div>
    </fieldset>
  </form>
}

export function History({records, reverse}: {records: Entry[]; reverse?: (r: Entry) => void}) {
  const [limit, setLimit] = useState(10)
  return <section className="card"><h2>原始流水 · 最新在前</h2>
    {!records.length && <p>暂无记录</p>}
    {records.slice(0, limit).map(r => <article key={r.record_id}>
      <div className="row"><b>#{r.version} · {kinds[r.kind]} {r.reversed && '（已冲正）'}</b><time>{beijing(r.at)}</time>
        {reverse && reversible(r) && <button onClick={() => reverse(r)}>冲正此笔</button>}</div>
      <p>{inputs[r.kind].map(name => `${fields[name]} ${r[name]}`).join(' · ')} {r.fee_status && (r.fee_status === 'CONFIRMED' ? '已确认' : '暂估')}</p>
      <code>记录 {r.record_id}{r.target_id && ` · 冲正目标 ${r.target_id}`}</code>
    </article>)}
    {records.length > limit && <button onClick={() => setLimit(limit + 10)}>显示更早记录</button>}
  </section>
}

export default function Portfolio({csrf, expired, refresh}: {csrf: string; expired: () => void; refresh: number}) {
  const [data, setData] = useState<Snapshot>()
  const [target, setTarget] = useState<Entry>()
  const [second, setSecond] = useState(false)
  const [generation, reload] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState('')
  const [synced, setSynced] = useState<Date>()
  const editor = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (busy) return
    let disposed = false
    setData(undefined); setTarget(undefined); setError('')
    const query = second ? '?as_of=2024-04-03T15:00:00%2B08:00' : ''
    void api<Snapshot>('/portfolio' + query).then(({data}) => {
      if (!disposed) { setData(data); setSynced(new Date()) }
    }).catch(err => {
      if (disposed) return
      if (err instanceof HttpError && [401, 403].includes(err.status)) expired()
      else setError(message(err))
    })
    return () => { disposed = true }
  }, [refresh, generation, second, expired, busy])

  async function submit(e: FormEvent<HTMLFormElement>, kind: Kind) {
    e.preventDefault()
    if (!data || busy || second) return
    const form = new FormData(e.currentTarget)
    const password = e.currentTarget.elements.namedItem('password') as HTMLInputElement
    password.value = ''
    setNotice(''); setFailure(''); setError('')
    let payload
    try { payload = command(form, kind, data, target) }
    catch (err) { setError((err as Error).message); return }
    setBusy(true)
    try {
      const result = await api<Snapshot>('/portfolio/records', payload, csrf)
      setNotice(`已收到${kinds[kind]}记录回执（版本 ${result.data.version}），请以最新流水为准。`)
    } catch (err) { setFailure(message(err) + ' 请核对最新流水，未自动重试。') }
    finally {
      // A repeated execution returns its original receipt, not the current snapshot.
      setData(undefined); setBusy(false); window.scrollTo(0, 0)
    }
  }
  return <div className="ledger">
    <p className="warning">仅 SIM 离线回放 · 不发送交易 · 请勿填写真实数据。金额单位为元，仅按两个样本交易日回放 T+1。</p>
    <div className="row"><small>手动刷新 · 最近读取 {synced ? beijing(synced) : '暂无'}</small>
      {(second || data?.trade_date === days[0]) && <button disabled={busy} onClick={() => { setNotice(''); setSecond(!second) }}>{second ? '返回最新记录' : '查看第二交易日'}</button>}
    </div>
    {notice && <p role="status">{notice}</p>}
    {failure && <p role="alert">{failure}</p>}
    {!data && (error ? <p role="alert">{error} <button onClick={() => reload(n => n + 1)}>重试</button></p> : <p>正在读取交割回放…</p>)}
    {data && <>
      <div className="ledger-columns">
        <Summary data={data}/>
        {second ? <p>第二交易日只读预览 · 返回最新记录后可录入。</p> : <div ref={editor} tabIndex={-1}>
          <RecordForm key={target?.record_id ?? 'new'} data={data} target={target} disabled={busy} cancel={() => { setTarget(undefined); setError('') }} submit={submit}/>
          {error && <p role="alert">{error}</p>}
        </div>}
      </div>
      <History records={data.records} reverse={busy || second ? undefined : r => { setTarget(r); setError(''); setNotice(''); editor.current?.focus(); editor.current?.scrollIntoView() }}/>
    </>}
  </div>
}

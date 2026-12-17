import { useEffect, useState, type FormEvent } from 'react'
import { api, beijing, HttpError, message } from './api'
import { Icon } from './views'
import { Events } from './events'
import './market.css'

const examples = {
  '3 月样本': '2024-03-05T10:00', '4 月样本': '2024-04-03T10:00', '空白时点': '2023-12-01T10:00',
}
const labels: Record<string, string> = {
  OPEN: '开市', LUNCH: '午休', CLOSED: '闭市', HOLIDAY: '休市日', UNKNOWN: '日历未知',
  ACTIVE: '正常', SUSPENDED: '停牌', DELISTED: '退市', HEALTHY: '正常', STALE: '已过期',
  PARTIAL: '部分缺失', CONFLICT: '存在冲突', UNAVAILABLE: '不可用', DISABLED: '已禁用',
}
export type Snapshot = {
  as_of: string; trade_date: string; phase: string
  securities: { security_id: string; company_id: string; name: string; status: string; price: string | null
    unit: string; observed_at: string | null; freshness: string }[]
  sources: {source_id: string; status: string; reason: string}[]
  financials: { company_id: string; source_id: string; report_period: string; revision: number
    published_at: string; fetched_at: string; available_at: string; cash_flow: string | null
    reason: string | null; summary: string; unit: string }[]
}

// The date picker represents Beijing wall time, not the browser's local time.
export function asUtc(value: string, now = Date.now()) {
  const date = Date.parse(value + ':00Z')
  if (!Number.isFinite(date) || new Date(date).toISOString().slice(0, 16) !== value) return null
  const instant = date - 8 * 3600000
  return instant > now ? null : new Date(instant).toISOString().replace('.000Z', '.000000Z')
}
export function checkSnapshot(data: Snapshot, asOf: string) {
  // Fixed-width UTC allows exact comparison without losing sub-millisecond revisions.
  const visible = (value: string) => /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$/.test(value) && value <= asOf
  if (data.as_of !== asOf || !data.securities.every(s => s.observed_at === null || visible(s.observed_at)) ||
      !data.financials.every(f => [f.available_at, f.fetched_at, f.published_at].every(visible))) {
    throw new HttpError(0, '返回数据与查询时点不符，已停止展示。')
  }
  return data
}
export function researchAt(as_of: string) {
  return { question: '根据当时已披露的经营现金流，比较样本公司，指出反证与数据缺口。', as_of }
}
function Status({ value }: {value: string}) {
  return <span className={'badge ' + (value === 'HEALTHY' || value === 'ACTIVE' ? 'completed' : 'waiting')}>{labels[value] ?? value}</span>
}
export function Results({ data }: {data: Snapshot}) {
  return <div className="market-results">
    <div className="market-main">
      <section className="card"><h3><Icon name="pulse"/>证券快照 · {data.securities.length}</h3>
        {!data.securities.length && <p>该时点暂无证券记录。</p>}
        {data.securities.map(s => <div key={s.security_id} className="quote">
          <div><b>{s.name}</b> <Status value={s.status}/><br/><code>{s.security_id}</code></div>
          <div><b>{s.price === null ? '报价缺失' : `${s.price} ${s.unit}`}</b><br/>
            <small>观测 · {s.observed_at ? beijing(s.observed_at) : '无记录'}</small></div>
          <Status value={s.freshness}/>
        </div>)}
      </section>
      <section className="card"><h3><Icon name="note"/>经营现金流 · 按当时可用版本</h3>
        {!data.financials.length && <p>该时点暂无可用财务披露。</p>}
        {data.financials.map(f => <article key={f.source_id} className="disclosure">
          <div className="row"><b>{data.securities.find(s => s.company_id === f.company_id)?.name ?? f.company_id}</b>
            <b>{f.cash_flow === null ? '金额缺失' : `${f.cash_flow} ${f.unit}`}</b></div>
          <p>{f.summary}</p>{f.reason && <p className="stale">{f.reason}</p>}
          <small>报告期 {f.report_period}　版本 {f.revision} · {f.source_id}</small>
          <details><summary>可用时间 · {beijing(f.available_at)}</summary>
            <small>公开 · {beijing(f.published_at)}<br/>获取 · {beijing(f.fetched_at)}</small>
          </details>
        </article>)}
      </section>
    </div>
    <aside className="card"><h3>来源状态</h3>
      {!data.sources.length && <p>暂无来源记录。</p>}
      {data.sources.map(s => <div className="source" key={s.source_id}>
        <div className="row"><code>{s.source_id}</code><Status value={s.status}/></div>
        <p>{s.reason}</p>
      </div>)}
    </aside>
  </div>
}

type Props = { refresh: number; disabled: boolean; expired: () => void; enqueue: (payload: ReturnType<typeof researchAt>, key: ReturnType<typeof crypto.randomUUID>) => void }
export default function Market({ refresh, disabled, expired, enqueue }: Props) {
  const [draft, setDraft] = useState(examples['4 月样本'])
  const [query, setQuery] = useState({ value: draft, key: crypto.randomUUID() })
  const [data, setData] = useState<Snapshot>()
  const [error, setError] = useState('')
  const [last, setLast] = useState<Date>()
  function search(value: string) {
    setDraft(value); setError(''); setData(undefined)
    setQuery({ value, key: crypto.randomUUID() })
  }
  useEffect(() => {
    let disposed = false
    setData(undefined); setError('')
    const time = asUtc(query.value)
    if (!time) { setError('请填写有效的北京时间，不能晚于现在。'); return }
    api<Snapshot>('/market/overview?as_of=' + encodeURIComponent(time)).then(response => {
      if (disposed) return
      setData(checkSnapshot(response.data, time)); setLast(new Date())
    }).catch(err => {
      if (disposed) return
      if (err instanceof HttpError && [401,403].includes(err.status)) expired()
      else setError(message(err))
    })
    return () => { disposed = true }
  }, [query, expired, refresh])
  function submit(e: FormEvent) { e.preventDefault(); search(draft) }
  return <div className="market">
    <section className="card compose">
      <div className="row"><h2>离线市场回放</h2><small>模拟样本 · 非实时行情</small></div>
      <form onSubmit={submit}>
        <label>查询时点（北京时间）<input type="datetime-local" name="as_of" required value={draft} onChange={e => setDraft(e.target.value)}/></label>
        <button>查询时点</button>
        <div className="examples">{Object.entries(examples).map(([label, value]) => <button type="button" key={value}
          aria-pressed={query.value === value && draft === value} onClick={() => search(value)}>{label}</button>)}</div>
      </form>
      {error ? <p role="alert">{error}</p> : !data ? <p>正在读取历史快照…</p> : <div className="row snapshot-head">
        <div><b>{beijing(data.as_of)}　{labels[data.phase] ?? data.phase}</b><br/>
          <small>市场日期 · {data.trade_date || '未知'}{draft !== query.value && '　输入已更改，请重新查询'}</small></div>
        <button className="primary" disabled={disabled || draft !== query.value || !data.financials.length}
          onClick={() => enqueue(researchAt(data.as_of), query.key)}>委托现金流研究<Icon name="send"/></button>
      </div>}
      <small>最近成功读取 · {last ? beijing(last) : '尚无记录'}</small>
    </section>
    {data && <Results data={data}/>}
    {data && <Events key={data.as_of} cutoff={data.as_of}/>}
  </div>
}

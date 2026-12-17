import { useEffect, useState } from 'react'
import { api, beijing, HttpError, message } from './api'
import { Icon } from './views'

type Source = {
  source_id: string; document_id: string; url: string; sha256: string
  published_at: string; fetched_at: string; available_at: string
}
type Entry = {
  event_id: string; company_id: string; chain_id: string; previous_id: string | null
  title: string; category: string; fact: string; inference: string; uncertainty: string
  priority: string; available_at: string; sources: Source[]
}
type Alert = {
  alert_id: string; company_id: string; document_id: string; available_at: string; summary: string
}
export type Feed = {as_of: string; events: Entry[]; alerts: Alert[]}

// Local SIM identifiers and timestamps are display data, never navigation targets.
const strings = (...fields: unknown[]) => fields.every(field => typeof field === 'string')
function visible(value: string, cutoff: string) {
  if (typeof value !== 'string' || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$/.test(value) || value > cutoff) return false
  const date = new Date(value)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 23) === value.slice(0, 23)
}
function validSource(s: Source, cutoff: string) {
  return !!s && strings(s.source_id, s.document_id, s.sha256, s.url) && s.url.startsWith('https://fixture.invalid/') &&
    visible(s.available_at, cutoff) && visible(s.published_at, s.available_at) && visible(s.fetched_at, s.available_at)
}
function validEvent(e: Entry, cutoff: string) {
  return !!e && strings(e.event_id, e.company_id, e.chain_id, e.title, e.category, e.fact, e.inference, e.uncertainty, e.priority) &&
    (e.previous_id === null || strings(e.previous_id)) && visible(e.available_at, cutoff) &&
    Array.isArray(e.sources) && e.sources.every(s => validSource(s, cutoff))
}
export function checkFeed(data: Feed, cutoff: string) {
  if (data?.as_of !== cutoff || !visible(cutoff, cutoff)) throw new HttpError(0, '事件响应与查询时点不符，已停止展示。')
  // An unusable timeline must not hide a separately valid alert, or vice versa.
  const events = Array.isArray(data.events) && data.events.every(e => validEvent(e, cutoff)) ? data.events : null
  const alerts = Array.isArray(data.alerts) && data.alerts.every(a => a && visible(a.available_at, cutoff) &&
    strings(a.alert_id, a.company_id, a.document_id, a.summary)) ? data.alerts : null
  return {events, alerts}
}

type Checked = ReturnType<typeof checkFeed>
export function EventPanels({ events, alerts }: Checked) {
  return <div className="market-results feed">
    <section className="card"><h3><Icon name="history"/>事件时间线 · {events?.length ?? '—'}</h3>
      <p>本地虚构资料，按可用时间倒序。研究优先级不代表价格走势。</p>
      {!events ? <p role="alert">事件或来源时点异常，未展示时间线。</p> : !events.length ?
        <p>该时点暂无事件记录。</p> : <ol>{events.map(e => <li key={e.event_id}>
          <div className="row"><time>{beijing(e.available_at)}</time><span className="badge">优先级 {e.priority}</span></div>
          <h4>{e.title}</h4><small>{e.company_id} · {e.category} · {e.previous_id ? '后续进展' : '初始事件'}</small>
          <dl><dt>披露事实</dt><dd>{e.fact}</dd><dt>分析推断</dt><dd>{e.inference}</dd><dt>不确定性</dt><dd>{e.uncertainty}</dd></dl>
          <details><summary>来源明细 · {e.sources.length}</summary>
            <small>事件链 · {e.chain_id}<br/>事件 · {e.event_id}{e.previous_id && <><br/>前序 · {e.previous_id}</>}</small>
            {e.sources.map(s => <div key={s.url} className="evidence">
              <code>{s.source_id} · {s.document_id}</code>
              <p>公开 · {beijing(s.published_at)}<br/>获取 · {beijing(s.fetched_at)}<br/>可用 · {beijing(s.available_at)}</p>
              <small>来源标识 · {s.url}<br/>SHA-256 · {s.sha256}</small>
            </div>)}
          </details>
        </li>)}</ol>}
    </section>
    <aside className="card"><h3>独立模拟持仓提醒 · {alerts?.length ?? '—'}</h3>
      <p>本地虚构，非真实持仓。提醒不受事件优先级影响。</p>
      {!alerts ? <p role="alert">提醒数据或时点异常，未展示提醒。</p> : !alerts.length ?
        <p>该时点暂无独立提醒。</p> : alerts.map(a => <article className="source" key={a.alert_id}>
          <time>{beijing(a.available_at)}</time><div>{a.summary}</div>
          <small>{a.company_id} · {a.document_id}</small>
        </article>)}
    </aside>
  </div>
}

export function Events({ cutoff }: {cutoff: string}) {
  const [feed, setFeed] = useState<Checked>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let disposed = false
    api<Feed>('/events?as_of=' + encodeURIComponent(cutoff)).then(({ data }) => {
      if (!disposed) setFeed(checkFeed(data, cutoff))
    }).catch(err => { if (!disposed) setError(message(err)) })
    return () => { disposed = true }
  }, [cutoff, attempt])
  if (error) return <div role="alert">事件和提醒暂不可用。{error} <button onClick={() => {
    setError(''); setAttempt(n => n + 1)
  }}>重试事件查询</button></div>
  if (!feed) return <p>正在读取事件和独立模拟提醒…</p>
  return <>
    <EventPanels {...feed}/>
    {(!feed.events || !feed.alerts || (!feed.events.length && !feed.alerts.length)) &&
      <small>仅显示已入库的本地回放资料。若尚未运行 Worker，请启动后刷新数据。</small>}
  </>
}

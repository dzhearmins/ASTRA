import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, beijing, HttpError, message } from './api'
import './feishu.css'

const kinds = { receipt: '接收回执', result: '研究结果', notice: '通知', proposal: '风控试件' }
const statuses = {
  created: '已创建', queued: '待投递', sending: '投递中', sent: '模拟已投递', acknowledged: '已确认收到',
  resolved: '已处理', failed: '投递失败', unknown: '结果未知，不重发', expired: '已失效',
}
export type Delivery = {
  delivery_id: string; kind: keyof typeof kinds; text: string; link: string; status: string; version: number
  expires_at: string | null; attempts: number
}
type Snapshot = {transport: 'online' | 'offline'; version: number; deliveries: Delivery[]}
type Receipt = {kind: 'control' | 'research' | 'read' | 'redirect'; task_id: string | null; summary: string}
type Props = {csrf: string; expired: () => void; refresh: number; cursor?: number; onEvent: () => void}
const route = /^\/astra\/(?:trades|research\/[0-9a-f]{32})?$/
const controls = ['/pause', '/pause_ai', '/freeze', '/stop']

// Never normalize surrounding whitespace into a control command.
export function eventBody(text: string) {
  if (!text.trim() || text.length > 500) throw Error('请输入 1–500 字模拟文本。')
  return {text}
}
export function cardState(card: Delivery, now: number) {
  const deadline = card.expires_at === null ? null : Date.parse(card.expires_at)
  const invalid = (deadline !== null && !(deadline > now)) || (card.kind === 'proposal' && deadline === null)
  const status = invalid ? 'expired' : card.status
  const open = (status === 'sent' || status === 'acknowledged') && route.test(card.link)
  return {status, open, confirmable: open && status === 'sent'}
}
export function Cards({items, disabled, ack}: {items: Delivery[]; disabled: boolean; ack: (card: Delivery) => void}) {
  const [, tick] = useState(0)
  const now = Date.now()
  const next = Math.min(...items.map(item => Date.parse(item.expires_at ?? '')).filter(t => t > now))
  useEffect(() => {
    if (!Number.isFinite(next)) return
    const timer = window.setTimeout(() => tick(n => n + 1), Math.max(0, next - Date.now() + 1))
    return () => clearTimeout(timer)
  }, [next])
  if (!items.length) return <p>暂无模拟投递。研究完成后刷新查看结果卡片。</p>
  return <div className="feishu-list">{items.map(card => {
    const {status, open, confirmable} = cardState(card, now)
    return <article key={card.delivery_id} data-kind={card.kind} data-status={status}>
      <div className="row"><b>{kinds[card.kind]}</b><span className={open ? 'badge completed' : 'badge waiting'}>{Object.hasOwn(statuses, status) ? statuses[status as keyof typeof statuses] : '状态未知'}</span></div>
      <p>{card.text}</p>
      <small>尝试 {card.attempts} 次 · v{card.version}{card.expires_at && Number.isFinite(Date.parse(card.expires_at)) && ` · 到期 ${beijing(card.expires_at)}`}</small>
      {open && <div className="row">
        <a href={card.link} onClick={e => { if (!cardState(card, Date.now()).open) e.preventDefault() }}>打开关联页面</a>
        {confirmable && <button disabled={disabled} onClick={() => { if (cardState(card, Date.now()).confirmable) ack(card) }}>确认收到卡片</button>}
      </div>}
    </article>
  })}</div>
}

export default function Feishu({csrf, expired, refresh, cursor, onEvent}: Props) {
  const [data, setData] = useState<Snapshot>()
  const [text, edit] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [readError, setReadError] = useState('')
  const [synced, setSynced] = useState<Date>()
  const [revision, reload] = useState(0)
  const key = useRef(crypto.randomUUID())
  const sequence = useRef(0)
  useEffect(() => {
    if (busy) return
    const request = ++sequence.current
    void api<Snapshot>('/sim-feishu').then(({data}) => {
      if (request === sequence.current) { setReadError(''); setData(data); setSynced(new Date()) }
    }).catch(err => {
      if (request !== sequence.current) return
      if (err instanceof HttpError && [401, 403].includes(err.status)) expired()
      else { setData(undefined); setReadError(message(err)) }
    })
    return () => { sequence.current++ }
  }, [expired, refresh, cursor, revision, busy])

  async function send(action: 'events' | 'transport' | 'ack', card?: Delivery) {
    if (busy || !data) return
    sequence.current++
    setBusy(true); setError(''); setNotice('')
    try {
      if (action === 'events') {
        const {data: receipt} = await api<Receipt>('/sim-feishu/events', eventBody(text), csrf, key.current)
        key.current = crypto.randomUUID(); edit(''); onEvent()
        setNotice(receipt.kind === 'research' ? `已接收研究请求，等待 Worker 异步处理。${receipt.summary}` : receipt.summary)
      } else {
        const payload = card ? {delivery_id: card.delivery_id, expected_version: card.version}
          : {transport: data.transport === 'online' ? 'offline' : 'online', expected_version: data.version}
        const result = await api<Snapshot>('/sim-feishu/' + action, payload, csrf)
        setData(result.data); setSynced(new Date())
        setNotice(card ? '已记录模拟卡片回执。' : '已更新本地模拟传输状态。')
      }
    } catch (err) {
      if (err instanceof HttpError && [401, 403].includes(err.status)) expired()
      else { setError(message(err)); setData(undefined) }
    } finally { setBusy(false) }
  }
  function submit(e: FormEvent) { e.preventDefault(); if (text.trim()) void send('events') }
  return <section className="card feishu">
    <div className="row"><h3>飞书演练</h3><span className="mode">仅本地模拟</span></div>
    <p className="warning">不连接真实飞书，不发送外部消息。禁止输入凭据、个人信息或真实交易数据。</p>
    <form onSubmit={submit} autoComplete="off">
      <label>模拟私聊文本<textarea name="feishu_text" rows={3} required maxLength={500} placeholder="输入 /status 或虚构样本研究问题" value={text} disabled={busy} onChange={e => { edit(e.target.value); key.current = crypto.randomUUID() }}/></label>
      <p>仅精确输入 /pause、/pause_ai、/freeze、/stop 会锁定本地对应范围。恢复须在 Web 复验。</p>
      {controls.includes(text) && <p className="warning">将执行本地暂停指令：{text}</p>}
      <div className="row"><small>{text.length} / 500</small><button className="primary" disabled={busy || !data || !text.trim()}>发送模拟事件</button></div>
    </form>
    {notice && <p role="status">{notice}</p>}
    {(error || readError) && <p role="alert">{error || readError}</p>}
    <div className="row">
      <b>本地投递 · {data ? data.transport === 'online' ? '模拟在线' : '模拟离线' : '状态未知'}</b>
      <button disabled={busy} onClick={() => { setError(''); reload(n => n + 1) }}>刷新投递</button>
      {data && <button disabled={busy} onClick={() => void send('transport')}>{data.transport === 'online' ? '模拟断线' : '模拟重连'}</button>}
    </div>
    <small>最近读取 {synced ? beijing(synced) : '暂无'} · 最新 50 项</small>
    <p>投递成功不代表已读。确认只记录模拟回执，不执行交易。</p>
    {data ? <Cards items={data.deliveries} disabled={busy} ack={card => void send('ack', card)}/> : !error && !readError && <p>正在读取模拟投递…</p>}
  </section>
}

import { useEffect, useRef, useState } from 'react'
import { api, beijing, HttpError, message, research, taskId } from './api'
import './development.css'

type Source = 'HUMAN' | 'CURIOSITY'
type Round = {
  task_id: string; as_of: string; status: string; conclusion: string; decision: string
  counterexample: string; summary: string; refs: string[]; next_step: string
}
export type Project = {
  project_id: string; source: Source; question: string | null; status: string; version: number; as_of: string
  plan: null | {question: string; hypothesis: string; method: string; invalid_if: string; initial_value: string}
  rounds: Round[]
}
export type Suggestion = {
  request_id: string; title: string; description: string; value: string; acceptance: string
  count: number; task_ids: string[]; status: 'pending' | 'accepted' | 'rejected'; version: number
}
const projectLabels: Record<string,string> = {
  idea: '待规划', running: '研究中', waiting: '等待同链事件', review: '复核中', completed: '已完成', rejected: '假设被否定', failed: '失败',
}
const conclusions: Record<string,string> = {inconclusive: '证据不足', supported: '支持假设', rejected: '否定假设'}
const reviews = { pending: '待审核', accepted: '已接受', rejected: '已拒绝' }
export function payload(source: Source, question: string) {
  if (source === 'CURIOSITY') return {source}
  const text = question.trim()
  if (!text || text.length > 300) throw new HttpError(422, '请填写 1–300 字的研究问题。')
  return {source, question: text}
}
export function canAdvance(p: Project) {
  return p.status === 'waiting' && p.rounds.length === 1 && p.rounds[0]?.status === 'waiting'
}
function Link({id}: {id: string}) {
  const url = `${research}/${id}`
  return taskId(url) === id ? <a href={url}>研究报告 · #{id.slice(0,8)}</a> : <small>无有效任务引用</small>
}
export function ProjectCard({ item: p, disabled, advance }: {item: Project; disabled: boolean; advance: () => void}) {
  return <article className="card experiment">
    <div className="row"><span className="badge">{p.source === 'HUMAN' ? '人工问题' : '自主探索'}</span>
      <b>{projectLabels[p.status] ?? p.status}</b></div>
    <h3>{p.plan?.question || p.question || '等待 Worker 提出问题'}</h3>
    <small>模拟时钟 · {beijing(p.as_of)}　#{p.project_id.slice(0,8)} · v{p.version}</small>
    {p.plan && <dl><dt>原始假设</dt><dd>{p.plan.hypothesis}</dd><dt>首版数值</dt><dd>{p.plan.initial_value} 元</dd>
      <dt>验证方法</dt><dd>{p.plan.method}</dd><dt>失效条件</dt><dd>{p.plan.invalid_if}</dd></dl>}
    <ol>{p.rounds.map((r,i) => <li key={r.task_id}>
      <div className="row"><b>第 {i+1} 轮 · {conclusions[r.conclusion] ?? r.conclusion}</b>
        <span className="badge">{r.decision === 'NO_ACTION' ? '不行动 · NO_ACTION' : r.decision}</span></div>
      <time>{beijing(r.as_of)}</time><p>{r.summary}</p><p>反例 · {r.counterexample}</p><p>下一步 · {r.next_step}</p>
      <code>引用 · {r.refs.join('、') || '暂无'}</code><br/><Link id={r.task_id}/>
    </li>)}</ol>
    {canAdvance(p) && <div className="advance">
      <p>推进至 2024-04-03 10:00，仅在同链进展可见后唤醒一次。</p>
      <button disabled={disabled} onClick={advance}>推进模拟时钟</button>
    </div>}
  </article>
}
export function Proposal({ item, disabled, decide, download }: {
  item: Suggestion; disabled: boolean; decide: (action: 'accept' | 'reject', reason: string) => void; download: () => void
}) {
  const [reason, setReason] = useState('')
  return <article className="card proposal">
    <div className="row"><span className="badge">{reviews[item.status]}</span><small>出现 {item.count} 次 · v{item.version}</small></div>
    <h3>{item.title}</h3><p>{item.description}</p><p>价值 · {item.value}</p><p>验收 · {item.acceptance}</p>
    <details><summary>关联研究 · {item.task_ids.length}</summary>{item.task_ids.map(id => <Link key={id} id={id}/>)}</details>
    {item.status === 'pending' && <>
      <label>审核原因<input name="reason" value={reason} disabled={disabled} maxLength={150} onChange={e => setReason(e.target.value)}/></label>
      <div className="row"><button disabled={disabled || !reason.trim()} onClick={() => decide('accept', reason.trim())}>接受建议</button>
        <button disabled={disabled || !reason.trim()} onClick={() => decide('reject', reason.trim())}>拒绝建议</button></div>
    </>}
    <button className="export" disabled={disabled} onClick={download}>导出 Markdown</button>
  </article>
}
export async function markdown(id: string) {
  const {data} = await api<{markdown: string}>(`/development-requests/${encodeURIComponent(id)}/markdown`)
  if (typeof data.markdown !== 'string' || !data.markdown.trim()) throw new HttpError(0, '导出内容为空。')
  return new Blob([data.markdown], {type: 'text/markdown;charset=utf-8'})
}

type Props = {csrf: string; disabled: boolean; expired: () => void; refresh: number}
export default function Development({csrf, disabled, expired, refresh}: Props) {
  const [projects, setProjects] = useState<Project[]>()
  const [requests, setRequests] = useState<Suggestion[]>()
  const [readError, setReadError] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [last, setLast] = useState<Date>()
  const [reload, setReload] = useState(0)
  const [question, setQuestion] = useState('')
  const human = useRef(crypto.randomUUID()), auto = useRef(crypto.randomUUID())
  const [sent, setSent] = useState<Record<string, number>>({})
  useEffect(() => {
    let disposed = false, reading = false
    async function load() {
      if (disposed || reading || document.hidden) return
      reading = true
      const [items, ideas] = await Promise.allSettled([api<Project[]>('/research-projects'), api<Suggestion[]>('/development-requests')])
      reading = false
      if (disposed) return
      const failures: string[] = []
      for (const r of [items, ideas]) {
        if (r.status === 'rejected') {
          if (r.reason instanceof HttpError && [401,403].includes(r.reason.status)) { expired(); return }
          failures.push(message(r.reason))
        }
      }
      if (items.status === 'fulfilled') setProjects(items.value.data)
      if (ideas.status === 'fulfilled') setRequests(ideas.value.data)
      setReadError(failures.join(' '))
      if (!failures.length) setLast(new Date())
    }
    void load()
    const timer = window.setInterval(load, 2000)
    document.addEventListener('visibilitychange', load)
    return () => { disposed = true; clearInterval(timer); document.removeEventListener('visibilitychange', load) }
  }, [expired, refresh, reload])
  async function act(operation: () => Promise<string>) {
    if (busy) return
    setBusy(true); setNotice(''); setError('')
    try { setNotice(await operation()) } catch (err) {
      if (err instanceof HttpError && [401,403].includes(err.status)) expired()
      else setError(message(err))
    } finally { setBusy(false); setReload(n => n+1) }
  }
  function start(source: Source) {
    const key = source === 'HUMAN' ? human : auto
    void act(async () => {
      const {data} = await api<{project_id: string}>('/research-projects', payload(source, question), csrf, key.current)
      key.current = crypto.randomUUID()
      if (source === 'HUMAN') setQuestion('')
      return `实验 #${data.project_id.slice(0,8)} 已提交，等待 Worker 处理。`
    })
  }
  function advance(p: Project) {
    if (!canAdvance(p) || sent[p.project_id] === p.version) return
    void act(async () => {
      await api(`/research-projects/${p.project_id}/advance`, {expected_version:p.version}, csrf)
      setSent(old => ({...old,[p.project_id]:p.version}))
      return '模拟时钟推进请求已提交，等待事件核验。'
    })
  }
  function decide(item: Suggestion, action: 'accept' | 'reject', reason: string) {
    void act(async () => {
      await api(`/development-requests/${item.request_id}/review`, {action, reason, expected_version:item.version}, csrf)
      setSent(old => ({...old,[item.request_id]:item.version}))
      return '审核结果已记录，不会自动修改程序或部署。'
    })
  }
  function download(id: string) {
    void act(async () => {
      const url = URL.createObjectURL(await markdown(id))
      const link = document.createElement('a')
      link.href = url; link.download = `astra-${id}.md`; link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 30000)
      return '已请求浏览器下载 Markdown。'
    })
  }
  const locked = busy || disabled || !!readError
  return <div className="laboratory">
    <section className="card compose">
      <div className="row"><h2>模拟甲 · 年度经营现金流</h2><small>仅离线样本 · 不产生真实交易</small></div>
      <p>从 2024-03-05 10:00 开始。选择由模拟模型提出问题，或填写与该样本相关的问题，检验后续修订能否支持原假设。</p>
      <label>人工研究问题<textarea name="question" rows={2} maxLength={300} disabled={busy} value={question}
        onChange={e => { setQuestion(e.target.value); human.current = crypto.randomUUID() }}/></label>
      <div className="row"><button disabled={locked || !question.trim()} onClick={() => start('HUMAN')}>提交人工问题</button>
        <button className="primary" disabled={locked} onClick={() => start('CURIOSITY')}>启动自主探索</button></div>
    </section>
    <div className="feedback" aria-live="polite">
      {readError && <p role="alert">{readError} 记录可能已过期。<button onClick={() => setReload(n => n+1)}>重试</button></p>}
      {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
      <small>上次同步 · {last ? beijing(last) : '尚未同步'}　仅在前台每 2 秒读取实验状态</small>
    </div>
    <div className="lab-columns">
      <section><h2>研究项目</h2>
        {!projects ? <p>{readError ? '项目暂不可用' : '正在读取项目…'}</p> : !projects.length && <p>暂无研究实验。</p>}
        {projects?.map(p => <ProjectCard key={p.project_id} item={p} disabled={locked || sent[p.project_id] === p.version} advance={() => advance(p)}/>)}
      </section>
      <aside><h2>开发建议</h2><p>仅记录人工审核结果，不自动改写或部署。</p>
        {!requests ? <p>{readError ? '建议暂不可用' : '正在读取建议…'}</p> : !requests.length && <p>暂无开发建议。</p>}
        {requests?.map(r => <Proposal key={`${r.request_id}:${r.version}`} item={r} disabled={busy || !!readError || sent[r.request_id] === r.version}
          decide={(action, reason) => decide(r,action,reason)} download={() => download(r.request_id)}/>)}
      </aside>
    </div>
  </div>
}

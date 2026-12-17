import { useEffect, useState } from 'react'
import { api, beijing, HttpError, message, research, taskId } from './api'
import { Badge, Icon } from './views'
import './memory.css'
import Calibration from './calibration'

const dates = { '当前': '', '3 月样本': '2024-03-05T02:00:00.000000Z', '4 月样本': '2024-04-03T02:00:00.000000Z' }
const layers: Record<string, string> = { SHORT: '短期', MEDIUM: '中期', LONG: '长期' }
const levels = ['名片', '画像', '标准', '深研']
const limits: Record<string, string> = {
  NORMAL: '正常', WATCH: '关注用量', CLEAN: '需清理低价值缓存', NO_HISTORY: '暂停非必要历史补充', ESSENTIAL: '仅必要写入', FULL: '配额已满',
}
export type Archive = {
  as_of: string
  memories: { task_id: string; as_of: string; formed_at: string; summary: string; layer: string; refs: string[]; next_step: string }[]
  pending: { task_id: string; status: string; stage: string | null }[]
  intentions: { task_id: string; trigger: string; description: string; due_at: string | null }[]
}
export type Profile = {
  company_id: string; name: string; as_of: string; level: number
  sections: { title: string; text: string; refs: string[] }[]; missing: string[]
}
type Resources = { used_bytes: number; free_bytes: number; limit_bytes: number; level: string; complete: boolean }
type Session = { expired: () => void }
function utc(value: string) {
  if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$/.test(value)) return false
  const date = new Date(value)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0,23) === value.slice(0,23)
}
export function checkArchive(data: Archive, cutoff: string) {
  if (!utc(data.as_of) || (cutoff && cutoff !== data.as_of) || !data.memories.every(m =>
    utc(m.formed_at) && utc(m.as_of) && m.formed_at <= data.as_of && m.as_of <= data.as_of) ||
    !data.intentions.every(i => i.due_at === null || utc(i.due_at))) {
    throw new HttpError(0, '研究记忆时点异常，已停止展示。')
  }
  return data
}
export function checkProfile(data: Profile, company: string, level: number, cutoff: string) {
  if (data.company_id !== company || data.level !== level || data.as_of !== cutoff) {
    throw new HttpError(0, '画像主体、层级或时点不符，已停止展示。')
  }
  return data
}
function failure(err: unknown, expired: () => void) {
  if (err instanceof HttpError && [401, 403].includes(err.status)) expired()
  return message(err)
}
function TaskLink({ id }: {id: string}) {
  const href = `${research}/${id}`
  return taskId(href) === id ? <a title={id} href={href}>查看研究 · #{id.slice(0, 8)}</a> : <small>引用不可用</small>
}
function References({ refs }: {refs: string[]}) {
  return <div className="refs">{refs.length ? refs.map((r,i) => <code key={i}>{r}</code>) : <small>无证据引用</small>}</div>
}
export function Journal({ data }: {data: Archive}) {
  return <div className="journal">
    <section className="card"><h3><Icon name="history"/>研究记忆 · {data.memories.length}</h3>
      {!data.memories.length && <p>该时点暂无已形成的研究记忆。</p>}
      {data.memories.map(m => <article key={m.task_id}>
        <div className="row"><span className="badge">{layers[m.layer] ?? m.layer}</span><TaskLink id={m.task_id}/></div>
        <small>研究时点 · {beijing(m.as_of)}<br/>形成时间 · {beijing(m.formed_at)}</small>
        <p>{m.summary}</p><References refs={m.refs}/><p>下一步 · {m.next_step}</p>
      </article>)}
    </section>
    <div className="stack">
      <section className="card"><h3>未完成任务 · {data.pending.length}</h3>
        {!data.pending.length && <p>暂无未完成任务。</p>}
        {data.pending.map(t => <article key={t.task_id}><div className="row"><Badge status={t.status}/><TaskLink id={t.task_id}/></div>
          <small>检查点 · {t.stage ?? '尚未记录'}</small></article>)}
      </section>
      <section className="card"><h3>后续意图 · {data.intentions.length}</h3>
        {!data.intentions.length && <p>暂无后续意图。</p>}
        {data.intentions.map((i,index) => <article key={index}><div className="row">
          <span className="badge">{i.trigger === 'DATA' ? '数据触发' : i.trigger}</span><TaskLink id={i.task_id}/></div>
          <p>{i.description}</p><small>{i.due_at ? `到期 · ${beijing(i.due_at)}` : '未指定到期时间'}</small>
        </article>)}
      </section>
    </div>
  </div>
}
function Company({ company, level, cutoff, expired }: Session & {company: string; level: number; cutoff: string}) {
  const [profile, setProfile] = useState<Profile>()
  const [error, setError] = useState('')
  useEffect(() => {
    let disposed = false
    const params = new URLSearchParams({level: String(level), as_of: cutoff})
    api<Profile>(`/companies/${company}/profile?${params}`).then(({ data }) => {
      if (!disposed) setProfile(checkProfile(data, company, level, cutoff))
    }).catch(err => {
      if (!disposed) setError(err instanceof HttpError && err.status === 404 ? '该时点无可见公司身份。' : failure(err, expired))
    })
    return () => { disposed = true }
  }, [company, level, cutoff, expired])
  if (error) return <p role="alert">{error}</p>
  if (!profile) return <p>正在读取公司画像…</p>
  return <div className="profile">
    <h2>{profile.name} <small>{profile.company_id} · L{profile.level}</small></h2>
    {!profile.sections.length && <p>该层暂无可见资料。</p>}
    {profile.sections.map((s, i) => <article key={i}><b>{s.title}</b><p>{s.text}</p><References refs={s.refs}/>
      {s.title === '历史研究' && s.refs[0] && <TaskLink id={s.refs[0]}/>}
    </article>)}
    {!!profile.missing.length && <p className="warning">资料缺口 · {profile.missing.join('；')}</p>}
  </div>
}
export function Usage({ data }: {data: Resources}) {
  const bytes = (n: number) => `${n.toLocaleString('zh-CN')} B`
  const complete = data.complete && Object.hasOwn(limits, data.level)
  return <>
    <p className={complete && data.level === 'NORMAL' ? 'online' : 'warning'}>
      {complete ? limits[data.level] : '盘点不完整，无法确认可用容量。'}
    </p>
    <dl><dt>已统计用量</dt><dd>{bytes(data.used_bytes)}</dd><dt>项目上限</dt><dd>{bytes(data.limit_bytes)}</dd>
      <dt>同盘剩余</dt><dd>{bytes(data.free_bytes)}</dd></dl>
  </>
}
function Vault({ expired }: Session) {
  const [snapshot, setSnapshot] = useState<{data: Resources; time: Date}>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function inspect() {
    setBusy(true); setError(''); setSnapshot(undefined)
    try {
      const { data } = await api<Resources>('/system/resources')
      setSnapshot({ data, time: new Date() })
    } catch (err) { setError(failure(err, expired)) } finally { setBusy(false) }
  }
  return <aside className="card vault"><h3>项目配额 · 当前</h3>
    <p>按需盘点本地占用，不随历史时点变化，不清理文件。</p>
    {snapshot && <><Usage data={snapshot.data}/><small>盘点时间 · {beijing(snapshot.time)}</small></>}
    {error && <p role="alert">{error}</p>}
    <button disabled={busy} onClick={inspect}>{busy ? '正在盘点…' : '盘点资源'}</button>
  </aside>
}
export default function Memory({ expired, refresh }: Session & {refresh: number}) {
  const [company, setCompany] = useState('SIM-A')
  const [level, setLevel] = useState(1)
  const [cutoff, setCutoff] = useState('')
  const [archive, setArchive] = useState<Archive>()
  const [error, setError] = useState('')
  useEffect(() => {
    let disposed = false
    setError(''); setArchive(undefined)
    api<Archive>('/memory' + (cutoff ? '?as_of=' + encodeURIComponent(cutoff) : '')).then(({data}) => {
      if (!disposed) setArchive(checkArchive(data, cutoff))
    }).catch(err => { if (!disposed) setError(failure(err, expired)) })
    return () => { disposed = true }
  }, [expired, cutoff, refresh])
  return <div className="atlas stack">
    <section className="card row"><div><h3>知识快照 · 离线模拟</h3>
      <small>{archive ? `截至 ${beijing(archive.as_of)} 北京时间` : error ? '快照不可用' : '正在读取记忆…'}</small></div>
      <div className="choices">{Object.entries(dates).map(([label, at]) => <button key={label} aria-pressed={cutoff === at}
        onClick={() => { if (at !== cutoff) { setArchive(undefined); setCutoff(at) } }}>{label}</button>)}</div>
    </section>
    {error && <p role="alert">{error} 请点击顶部刷新数据。</p>}
    <div className="journal">
      <section className="card"><div className="row"><h3>公司画像</h3>
        <div className="choices"><label>主体<select name="company_id" value={company} onChange={e => setCompany(e.target.value)}>
          {['SIM-A','SIM-B','SIM-C'].map(c => <option key={c}>{c}</option>)}
        </select></label><label>层级<select name="level" value={level} onChange={e => setLevel(Number(e.target.value))}>
          {levels.map((name, i) => <option value={i} key={name}>L{i} · {name}</option>)}
        </select></label></div></div>
        {archive ? <Company key={`${company}:${level}:${archive.as_of}`} company={company} level={level} cutoff={archive.as_of} expired={expired}/> : <p>等待快照时点。</p>}
      </section>
      <Vault expired={expired}/>
    </div>
    {!cutoff && <Calibration key={refresh} expired={expired}/>}
    {archive && <Journal data={archive}/>}
  </div>
}

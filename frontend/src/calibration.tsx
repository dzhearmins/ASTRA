import { useEffect, useState, type FormEvent } from 'react'
import { api, beijing, HttpError, message } from './api'
import './calibration.css'

type Ratio = string | null
type Bin = { lower: string; upper: string; count: number; mean_p: Ratio; observed: Ratio }
export type Scores = {
  registered: number; pending: number; verified: number; unverifiable: number; abstained: number
  bs: Ratio; bs_ref: Ratio; bss: Ratio; accuracy: Ratio; accuracy_low: Ratio; accuracy_high: Ratio; bins: Bin[]
}
type Report = Scores & { revised: Scores; projects: number; linked: number; overlap: number; coverage: Ratio; small_sample: boolean }
type Forecast = {
  prediction_id: string; model: string; created_at: string; can_revise: boolean; status: string; reason: string; y: number | null
  rule: {question: string; as_of: string; due_at: string; invalid_if: string; refs: string[]; comparison: string; counterexample: string}
  version: number; p: string; q: string; refs: string[]; revisions: {version:number; p:string; reason:string; created_at:string}[]
}
export const percent = (value: Ratio) => value === null ? '不可评价' : `${Number((Number(value)*100).toFixed(2))}%`
export function Scorecard({data,title}:{data:Scores;title:string}) {
  return <div className="scorecard"><h3>{title}</h3>
    <small>登记 {data.registered} · 待定 {data.pending} · 已验证 {data.verified} · 无法验证 {data.unverifiable} · 放弃 {data.abstained}</small>
    <dl><dt>BS</dt><dd>{data.bs ?? '不可评价'}</dd><dt>参考 BS</dt><dd>{data.bs_ref ?? '不可评价'}</dd>
      <dt>BSS</dt><dd>{data.bss ?? '不可评价'}</dd><dt>准确率</dt><dd>{percent(data.accuracy)}</dd>
      <dt>95% 区间</dt><dd>{data.accuracy_low === null ? '不可评价' : `${percent(data.accuracy_low)} – ${percent(data.accuracy_high)}`}</dd></dl>
    <details><summary>概率分箱</summary>
      <table><thead><tr><th>区间</th><th>样本</th><th>平均预测</th><th>实际比例</th></tr></thead><tbody>
      {data.bins.map(b=><tr key={b.lower}><td>{percent(b.lower)}–{percent(b.upper)}</td><td>{b.count}</td><td>{b.mean_p===null?'—':percent(b.mean_p)}</td><td>{b.observed===null?'—':percent(b.observed)}</td></tr>)}
      </tbody></table><small>区间含左端，不含右端；最后一箱包含 100%。</small>
    </details>
  </div>
}
export function revision(fields:FormData, expected_version:number) {
  const p=String(fields.get('p')??'').trim(),reason=String(fields.get('reason')??'').trim()
  if (!/^(0(\.\d{1,6})?|1(\.0{1,6})?)$/.test(p) || !reason || reason.length>200) throw new HttpError(422,'概率须为 0–1，最多六位小数，并填写修订原因。')
  return {p, reason, expected_version}
}
export default function Calibration({expired}:{expired:()=>void}) {
  const [snapshot,set]=useState<{items:Forecast[];report:Report;csrf:string}>()
  const [error,fail]=useState(''),[refresh,reload]=useState(0),[busy,lock]=useState(false)
  useEffect(()=>{
    let disposed=false
    set(undefined);fail('')
    Promise.all([api<Forecast[]>('/predictions'),api<Report>('/calibration'),api<{csrf:string}>('/auth/session')]).then(([a,b,s])=>{
      if(!disposed) set({items:a.data,report:b.data,csrf:s.data.csrf})
    }).catch(err=>{if(!disposed){if(err instanceof HttpError && [401,403].includes(err.status))expired();else fail(message(err))}})
    return ()=>{disposed=true}
  },[expired,refresh])
  async function save(e:FormEvent<HTMLFormElement>,row:Forecast){
    e.preventDefault();if(!snapshot||busy)return
    lock(true);fail('')
    try {
      const input=revision(new FormData(e.currentTarget),row.version)
      await api(`/predictions/${row.prediction_id}/revisions`,input,snapshot.csrf)
      reload(n=>n+1)
    } catch(err){
      if(err instanceof HttpError && [401,403].includes(err.status))expired()
      else {fail(message(err));if(err instanceof HttpError && err.status===409)set(undefined)}
    } finally {lock(false)}
  }
  const stats=snapshot?.report
  return <section className="card calibration">
    <div className="row"><h3>预测校准</h3><button disabled={busy} onClick={()=>reload(n=>n+1)}>刷新校准</button></div>
    <p>离线模拟 · 首版每个事件只计一次。概率 ≥ 0.5 判正；准确率采用 Wilson 区间。预测表现不等于投资收益。</p>
    {error && <p role="alert">{error}</p>}
    {!snapshot || !stats ? !error && <p>正在读取校准记录…</p> : <>
      <p>研究覆盖率 {percent(stats.coverage)} · 关联 {stats.linked} / {stats.projects} · 重叠项目 {stats.overlap}</p>
      {stats.small_sample && <p className="warning">样本不足 30 个，不能据此推断预测能力。</p>}
      <div className="journal"><Scorecard title="主报告 · 首版" data={stats}/><Scorecard title="修订报告 · 最近一次" data={stats.revised}/></div>
      <h3>冻结预测</h3>
      {!snapshot.items.length && <p>暂无登记。在「研究实验」完成新项目首轮后可查看模拟预测。</p>}
      {snapshot.items.map(row=><article key={row.prediction_id}>
        <b>{row.rule.question}</b><p>首版 {percent(row.p)} · 固定基准 {percent(row.q)} · {row.model}</p>
        <small>模拟截止 {beijing(row.rule.as_of)} · 验证 {beijing(row.rule.due_at)} · 登记 {beijing(row.created_at)}</small>
        <p>{row.rule.comparison}</p><p>反证 · {row.rule.counterexample}</p><p>无效条件 · {row.rule.invalid_if}</p>
        <div className="refs">{[...new Set([...row.rule.refs,...row.refs])].map(id=><code key={id}>{id}</code>)}</div>
        <p>{row.status==='verified'?`已验证 · y=${row.y}`:row.status==='pending'?'待验证':'无法验证'} · {row.reason}</p>
        {row.revisions.map(v=><p key={v.version}>修订 v{v.version} · {percent(v.p)} · {beijing(v.created_at)} · {v.reason}</p>)}
        {row.can_revise && <form onSubmit={e=>void save(e,row)}><label>修订概率（0–1）<input name="p" required maxLength={8} inputMode="decimal"/></label>
          <label>修订原因<input name="reason" required maxLength={200}/></label><button disabled={busy}>追加修订</button></form>}
      </article>)}
    </>}
  </section>
}

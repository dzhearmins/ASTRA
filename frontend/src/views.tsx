import { useEffect, useState } from 'react'
import { beijing, type Task } from './api'

const paths = {
  plus: 'M5 12h14M12 5v14', pause: 'M8 5v14M16 5v14', play: 'M6 4l13 8-13 8z',
  stop: 'M9 3h6l6 6v6l-6 6H9l-6-6V9z M9 9h6v6H9z', refresh: 'M20 10a8 8 0 1 0-1 7M20 4v6h-6',
  exit: 'M11 4H4v16h7M9 12h12m-5-5 5 5-5 5', send: 'M4 12h16m-7-7 7 7-7 7',
  pulse: 'M2 12h5l3-8 4 16 3-8h5', history: 'M3 10a9 9 0 1 1 1 6M3 4v6h6m3-3v5l3 2',
  note: 'M5 3h10l4 4v14H5zM9 12h6m-6 4h4', panel: 'M3 4h18v16H3zM9 4v16',
  lock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 5v2',
}
export function Icon({ name }: {name: keyof typeof paths}) {
  return <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>
}
export function Brand() {
  return <div className="brand"><svg aria-hidden="true" width="32" height="32" viewBox="0 0 32 32">
    <path fill="#9c9dff" d="M1 29 15 2h3L9 29z"/><path fill="#7477ff" d="m18 9 13 20h-8l-7-14z"/>
    <path fill="#b4eaff" d="m15 18 1.6 4.4L21 24l-4.4 1.6L15 30l-1.6-4.4L9 24l4.4-1.6z"/>
  </svg>ASTRA</div>
}
export function Clock() {
  const [now, set] = useState(new Date())
  useEffect(() => {
    const tick = setInterval(() => set(new Date()), 1000)
    return () => clearInterval(tick)
  }, [])
  return <span className="clock">北京时间 <time>{beijing(now, true)}</time></span>
}
const labels: Record<string,string> = {
  pending: '待处理', ready: '排队中', running: '研究中', completed: '已完成', waiting: '等待中', paused: '已暂停',
  failed: '失败', cancelled: '已取消', expired: '已过期', interrupted: '已中断', review_required: '需复核',
}
export function Badge({ status }: { status: string }) {
  return <span className={'badge ' + status}>{labels[status] ?? status}</span>
}
const stages: Record<string, string> = {
  ready: '准备就绪', tool_requested: '已请求工具', tool_result: '已取得工具结果', completed: '已完成', blocked: '已阻止',
}
const costs: Record<string, string> = { estimated: '估算', unknown: '未知' }
export function Detail({ task, children }: { task: Task; children?: React.ReactNode }) {
  const data = task.result
  return <article className="card detail">
    <div className="row"><Badge status={task.status}/><code>#{task.task_id.slice(0, 8)} · v{task.version}</code></div>
    <h2>{task.question}</h2><small>研究时点 · {beijing(task.as_of)} 北京时间</small>
    {task.error && <p className="warning">⚠ {task.error}</p>}
    {task.checkpoint && <p className="stage">最近检查点 · {stages[task.checkpoint.stage] ?? task.checkpoint.stage}</p>}
    {children}
    {!data ? <section><h3>暂无报告</h3>仅在研究完成后显示结论与证据。</section> : <>
      <section><h3>研究结论 <small>模拟报告</small></h3>{data.summary}</section>
      <section><h3>引用证据 · {data.evidence.length}</h3>{data.evidence.length === 0 && '暂无可用证据'}
        {data.evidence.map((item, i) => <div className="evidence" key={i}><code>{item.source_id}</code>
          <p>{item.summary}</p><small>可用时间 · {beijing(item.available_at)}</small></div>)}
      </section>
      <section><h3>反证与局限</h3>{data.counterexample}</section>
      <section><h3>下一步</h3>{data.next_step}</section>
      <section className="meta">模型 · {data.model}<br/>工具 · {data.tools.join('、') || '无记录'}<br/>
        模拟费用 · {data.cost.amount === null ? '未知' : `¥${data.cost.amount}`}（{costs[data.cost.status] ?? data.cost.status}）</section>
    </>}
  </article>
}

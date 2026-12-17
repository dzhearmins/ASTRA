import {useEffect, useRef, useState, type FormEvent} from 'react'
import {api, beijing, HttpError, message, research, type Scope, type Status} from './api'
import {Badge} from './views'
import Feishu from './feishu'
import './command.css'

type Props={page:'overview'|'chat'|'monitor'|'settings';csrf:string;refresh:number;expired:()=>void;models:()=>void;control:(scope:Scope)=>void;status?:Status}
export type Overview={as_of:string;worker_at:string|null;queue:Record<string,number>;risk_lock:string
  cost:{estimated:string|null;unknown:number;calls:number;input_tokens:number;output_tokens:number}
  process:{rss_bytes:number|null;cpu_seconds:string|null}
  account:{initialized:boolean;locked:boolean;cash:string|null;quantity:number|null;market_value:string|null;equity:string|null;as_of:string|null;valuation_reason?:string|null}
  activity:{id:number;type:string;at:string;summary:string}[]
  models:{version:number;model:string;cny_per_million:string;effective_at:string}[]
  sources:{source_id:string;status:string;reason:string}[]}
type Resource={used_bytes:number;limit_bytes:number;free_bytes:number;complete:boolean;level:string}
type ChatRow={message_id:string;channel:'web'|'astra'|'feishu';at:string;text:string;task_id:string;reply_to:string|null;status:string}
const names:Record<Scope,string>={gpt:'GPT',deepseek:'DeepSeek',paid:'全部付费',research:'研究',proposals:'新提案',maintenance:'维护',emergency:'紧急停止'}
const display=(value:string|null)=>value===null?'暂无数据':`¥${value}`
function errorText(err:unknown,expired:()=>void){
  if(err instanceof HttpError && [401,403].includes(err.status))expired()
  return message(err)
}
export function Summary({data}:{data:Overview}) {
  const a=data.account
  return <>
    <section className="card cmd-balance">
      <div className="row"><h3>交割回放 · 账户估值</h3><span className={a.locked?'stale':'online'}>{a.locked?'未核对或有差异':'样本已核对'}</span></div>
      <div className="cmd-kpis">{Object.entries({'估算总资产':display(a.equity),'现金合计':display(a.cash),'证券市值':display(a.market_value),'持有股数':a.quantity??'未登记'}).map(([name,value])=><div key={name}><small>{name}</small><b>{value}</b></div>)}</div>
      <p>{a.as_of?`账本时点 ${beijing(a.as_of)}`:'尚未登记模拟期初，不使用预算推算余额。'} {a.valuation_reason}</p>
      <small>未接入真实行情。暂无连续净值或基准序列，今日盈亏、累计收益和超额不可评价。</small>
    </section>
    <section className="card"><h3>监督与待办</h3>
      <dl><dt>演练回撤锁</dt><dd>{data.risk_lock}</dd><dt>中断待复核</dt><dd>{data.queue.review_required??0}</dd><dt>费用未知任务</dt><dd>{data.cost.unknown}</dd></dl>
      <div className="cmd-jumps"><a href="/astra/portfolio">核对交割 →</a><a href="/astra/trades">检查演练 →</a></div>
    </section>
  </>
}
function Work({data}:{data:Overview}){
  const cost=data.cost
  return <><section className="card"><h3>研究队列</h3>
    {!Object.keys(data.queue).length && <p>还没有研究任务。</p>}
    {Object.entries(data.queue).map(([key,n])=><div className="row cmd-line" key={key}><Badge status={key}/><b>{n}</b></div>)}
    <a href="/astra/research">打开研究记录 →</a></section>
    <section className="card"><h3>模拟模型 · 使用量</h3><dl>
      <dt>已知估算合计</dt><dd>{display(cost.estimated)}</dd><dt>未知费用任务</dt><dd>{cost.unknown}</dd>
      <dt>调用次数</dt><dd>{cost.calls}</dd><dt>输入 / 输出</dt><dd>{cost.input_tokens} / {cost.output_tokens}</dd>
    </dl><p>模拟计数按字符估算，非服务商 Token 或真实账单。</p></section>
    <section className="card cmd-wide"><h3>最近活动</h3>
      {!data.activity.length&&<p>暂未记录活动。</p>}
      {data.activity.map(e=><div className="cmd-event" key={e.id}><time>{beijing(e.at)}</time><code>{e.type}</code><span>{e.summary}</span></div>)}
    </section></>
}
function Monitor({data,expired}:{data:Overview;expired:()=>void}){
  const [disk,set]=useState<Resource>(),[error,fail]=useState('')
  useEffect(()=>{let active=true;api<Resource>('/system/resources').then(r=>{if(active)set(r.data)}).catch(err=>{if(active)fail(errorText(err,expired))});return()=>{active=false}},[expired])
  return <><section className="card"><h3>Web 进程与心跳</h3><dl>
    <dt>常驻内存</dt><dd>{data.process.rss_bytes===null?'未知':`${(data.process.rss_bytes/1048576).toFixed(1)} MiB`}</dd>
    <dt>累计 CPU 时间</dt><dd>{data.process.cpu_seconds===null?'未知':`${data.process.cpu_seconds} s`}</dd>
    <dt>Worker 最近心跳</dt><dd>{data.worker_at?beijing(data.worker_at):'暂无心跳'}</dd></dl><p>开发机进程读数，不是目标服务器负载。</p></section>
    <section className="card"><h3>磁盘与项目额度</h3>{error?<p role="alert">{error}</p>:disk?<><dl>
      <dt>去重统计</dt><dd>{(disk.used_bytes/1e6).toFixed(2)} MB</dd><dt>项目上限</dt><dd>{disk.limit_bytes/1e6} MB</dd>
      <dt>同盘剩余</dt><dd>{(disk.free_bytes/1e9).toFixed(2)} GB</dd></dl><p className={disk.complete&&disk.level==='NORMAL'?'online':'stale'}>{disk.complete?disk.level:'盘点不完整'}</p></>:<p>正在盘点…</p>}</section>
    <section className="card cmd-wide"><h3>数据来源 · 当前</h3>{data.sources.map(s=><div className="cmd-event" key={s.source_id}><code>{s.source_id}</code><b>{s.status}</b><span>{s.reason}</span></div>)}</section></>
}
function Settings({data,props}:{data:Overview;props:Props}){
  return <><section className="card"><h3>独立控制</h3><p>解除某个锁不会解除其他锁，也不会开通外联或真实提案。</p>
    {(Object.keys(names) as Scope[]).map(scope=>{
      const locked=props.status?.scopes.includes(scope)
      const label=scope==='maintenance'?(locked?'退出维护':'进入维护'):scope==='emergency'?(locked?'解除紧急停止':'紧急停止'):(locked?'恢复':'暂停')+names[scope]
      return <div key={scope} className="row cmd-line"><span>{names[scope]} · {locked===undefined?'未知':locked?'已锁定':'未锁定'}</span><button aria-label={scope==='research'||scope==='emergency'?`设置：${label}`:label} disabled={!props.status} onClick={()=>props.control(scope)}>{label}</button></div>
    })}</section><section className="card"><h3>研究模型与模拟价格</h3>
    <button className="primary" onClick={props.models}>编辑模型映射</button>
    {data.models.map(m=><article key={m.version}><b>v{m.version} · {m.model}</b><p>¥{m.cny_per_million} / 百万模拟 Token</p><time>{beijing(m.effective_at)}</time></article>)}
    <h3>运行边界</h3><p>仅本地管理员 · 外联关闭 · 实盘禁用。GPT 暂停位同时阻断离线研究。DeepSeek 和全部付费暂停位仅登记限制，当前无真实调用。</p></section></>
}
function Chat({csrf,expired,status,refresh}:Props){
  const [rows,set]=useState<ChatRow[]>(),[error,fail]=useState(''),[text,edit]=useState(''),[reply,quote]=useState(''),[busy,lock]=useState(false),[rev,reload]=useState(0)
  const key=useRef(crypto.randomUUID())
  useEffect(()=>{
    let active=true
    api<ChatRow[]>('/conversations/main').then(r=>{if(active){set(r.data);fail('')}}).catch(err=>{if(active)fail(errorText(err,expired))})
    return()=>{active=false}
  },[status?.event_cursor,expired,refresh,rev])
  async function submit(e:FormEvent){
    e.preventDefault();if(busy||!text.trim())return
    lock(true);fail('')
    try {await api('/messages',{text:text.trim(),reply_to:reply||null},csrf,key.current);edit('');quote('');key.current=crypto.randomUUID();reload(x=>x+1)}
    catch(err){fail(errorText(err,expired))}finally{lock(false)}
  }
  return <div className="chat-columns"><section className="card cmd-chat"><h3>共享会话 · 本地模拟</h3><p>仅使用离线财务样本。文字不能改变权限或账本。不要输入个人资料、凭据或真实交易信息。</p>
    {error&&<p role="alert">{error}</p>}{!rows&&!error&&<p>正在加载…</p>}{rows?.length===0&&<p>尚无消息。发送问题后由 Worker 异步研究。</p>}
    {rows?.map(row=><article className={row.channel==='astra'?'answer':'question'} key={row.message_id}>
      <div className="row"><b>{row.channel==='astra'?'ASTRA':row.channel==='web'?'我 · Web':'我 · 模拟飞书'}</b><time>{beijing(row.at)}</time></div>
      {row.reply_to&&<small>回复 #{row.reply_to.slice(0,8)}</small>}<p>{row.text}</p>
      <div className="row"><Badge status={row.status}/><a href={`${research}/${row.task_id}`}>查看委托</a><button disabled={busy} onClick={()=>{quote(row.message_id);key.current=crypto.randomUUID()}}>引用</button></div></article>)}
    <form onSubmit={submit}>{reply&&<button type="button" onClick={()=>{quote('');key.current=crypto.randomUUID()}}>取消引用 #{reply.slice(0,8)}</button>}
      <label>研究消息<textarea name="message" required maxLength={500} value={text} disabled={busy} onChange={e=>{edit(e.target.value);key.current=crypto.randomUUID()}}/></label>
      <div className="row"><small>{text.length} / 500</small><button className="primary" disabled={busy||!text.trim()||status?.paused!==false}>发送研究消息</button></div></form>
  </section>
  <Feishu csrf={csrf} expired={expired} refresh={refresh} cursor={status?.event_cursor} onEvent={()=>reload(x=>x+1)}/>
  </div>
}
export default function Command(props:Props){
  const {page,expired,refresh,status}=props
  const [data,set]=useState<Overview>(),[error,fail]=useState('')
  useEffect(()=>{
    if(page==='chat')return
    let active=true
    api<Overview>('/system/overview').then(r=>{if(active){set(r.data);fail('')}}).catch(err=>{if(active)fail(errorText(err,expired))})
    return()=>{active=false}
  },[expired,page,refresh,status?.event_cursor])
  if(page==='chat')return <Chat {...props}/>
  return <div className="cmd">{error&&<p role="alert">{error} 最近数据可能陈旧，请刷新。</p>}
    {!data?(!error&&<p>正在读取工作台…</p>):<><div className="row cmd-time"><small>快照 · {beijing(data.as_of)} 北京时间</small><small>实时行情未接入</small></div>
    <div className="cmd-panels">{page==='settings'?<Settings data={data} props={props}/>:<>
      {page==='monitor'?<Monitor key={refresh} data={data} expired={expired}/>:<Summary data={data}/>}
      <Work data={data}/></>}</div></>}
  </div>
}

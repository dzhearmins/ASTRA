import { useRef, useState } from 'react'
import { research, type Scope } from './api'
import './navigation.css'

export const pages = {
  overview: ['总览', '/astra/', 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z'],
  research: ['研究工作台', research, 'M15 15l6 6M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M7 10h6m-3-3v6'],
  market: ['市场时点', '/astra/market', 'M5 3v5m0 8v5M3 8h4v8H3zM12 2v3m0 8v5M10 5h4v8h-4zM19 6v4m0 7v5m-2-12h4v7h-4z'],
  chat: ['ASTRA 对话', '/astra/chat', 'M3 4h18v13H10l-6 4v-4H3zM7 9h10M7 12h6'],
  trades: ['风控演练', '/astra/trades', 'M12 2 3 6v5q0 7 9 11 9-4 9-11V6zM8 12l3 3 5-6'],
  portfolio: ['交割回放', '/astra/portfolio', 'M4 3h16v18H4zM8 3v18M11 8h5m-5 4h5m-5 4h3'],
  memory: ['记忆与画像', '/astra/memory', 'M2 8l10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5'],
  development: ['研究实验', '/astra/development', 'M8 3h8m-6 0v7L4 20h16l-6-10V3M8 14h8'],
  monitor: ['系统监控', '/astra/monitor', 'M2 12h5l3-8 4 16 3-8h5'],
  settings: ['系统设置', '/astra/settings', 'M3 6h3m4 0h11M6 4h4v4H6zM3 12h11m4 0h3M14 10h4v4h-4zM3 18h5m4 0h9M8 16h4v4H8z'],
} as const
export type Page = keyof typeof pages
const all = Object.keys(pages) as Page[]
const direct: Page[] = ['overview', 'market', 'chat', 'trades']
export function pageAt(path: string): Page | undefined {
  if (path.startsWith(research + '/')) return 'research'
  return all.find(key => pages[key][1] === path || pages[key][1] === path.replace(/\/$/, ''))
}
export const controls: Record<Scope, [string, string, string]> = {
  research: ['暂停研究', '恢复研究', '阻止新的研究调用并中断正在执行的研究任务。'],
  emergency: ['紧急停止', '解除紧急停止', '紧急锁定研究与风控试件，不影响人工事实登记。'],
  gpt: ['暂停GPT', '恢复GPT', '锁定 GPT 调用，离线模拟研究也将暂停。'],
  deepseek: ['暂停DeepSeek', '恢复DeepSeek', '仅锁定 DeepSeek 调用，不暂停模拟研究。'],
  paid: ['暂停全部付费', '恢复全部付费', '仅锁定付费调用，离线模拟不产生费用。'],
  proposals: ['暂停新提案', '恢复新提案', '阻断新的风控试件，不影响人工事实登记。'],
  maintenance: ['进入维护', '退出维护', '维护期间暂停研究，其他锁定保持不变。'],
}
export function LockBanner({scopes}: {scopes: Scope[]}) {
  if (!scopes.length) return null
  return <p className="warning">Ⅱ 已锁定：{scopes.map(s => controls[s]?.[0] ?? '未知范围').join('、')}。需分别确认恢复。</p>
}
function Glyph({path}: {path: string}) {
  return <svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={path}/></svg>
}
export function Navigation({active, open, disabled}: {active?: Page; open: (url: string) => void; disabled: boolean}) {
  const [fold, setFold] = useState(false)
  const [more, setMore] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const dismiss = () => { setMore(false); trigger.current?.focus() }
  const link = (page: Page) => {
    const [name, path, icon] = pages[page]
    return <button key={page} aria-current={active === page ? 'page' : undefined} title={name} aria-label={name} disabled={disabled}
      onClick={() => { setMore(false); open(path) }}><Glyph path={icon}/><span>{name}</span></button>
  }
  return <nav aria-label="主导航" className={'app-nav' + (fold ? ' folded' : '')} onKeyDown={e => {
    if (more && e.key === 'Escape') dismiss()
  }} onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setMore(false) }}>
    <div className="nav-rail">
      <button className="nav-fold" aria-expanded={!fold} aria-label={fold ? '展开导航' : '折叠导航'} title={fold ? '展开导航' : '折叠导航'} onClick={() => setFold(!fold)}>
        <Glyph path="M3 4h18v16H3zM9 4v16"/><span>COMMAND</span>
      </button>
      <div className="nav-list">{all.map(link)}</div>
    </div>
    <div className="nav-dock">
      {direct.map(link)}
      <button ref={trigger} aria-expanded={more} aria-controls="nav-extra" className={active && !direct.includes(active) ? 'nav-selected' : ''} onClick={() => setMore(!more)}>
        <Glyph path="M4 12h1m6 0h1m6 0h1"/><span>更多</span>
      </button>
      <div id="nav-extra" hidden={!more}>{all.filter(page => !direct.includes(page)).map(link)}</div>
    </div>
  </nav>
}

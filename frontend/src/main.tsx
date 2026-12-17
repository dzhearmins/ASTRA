import { lazy, Suspense, useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { api, beijing, HttpError, message, research, taskId, type Scope } from './api'
import { Badge, Brand, Clock, Detail, Icon } from './views'
import { useDesk } from './useDesk'
import './style.css'
import { AdminPanel, type Review } from './admin'

import { controls, LockBanner, Navigation, pageAt, pages as routes } from './navigation'

const CommandPage = lazy(() => import('./command'))
const RiskLab = lazy(() => import('./riskLab'))
const Portfolio = lazy(() => import('./portfolio'))
const Market = lazy(() => import('./market'))
const Memory = lazy(() => import('./memory'))
const Development = lazy(() => import('./development'))
const mode = <span className="mode">离线模拟</span>
function App() {
  const [csrf, setCsrf] = useState('')
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const expired = useCallback(() => { setCsrf(''); setError('会话已结束，请重新登录。') }, [])
  async function session(password?: string) {
    setBusy(true); setError('')
    try {
      if (password !== undefined) await api('/auth/login', { password })
      setCsrf((await api<{csrf: string}>('/auth/session')).data.csrf)
    } catch (err) {
      if (password !== undefined || !(err instanceof HttpError && err.status === 401)) setError(message(err))
    } finally { setBusy(false) }
  }
  useEffect(() => { void session() }, [])
  if (csrf) return <Desk csrf={csrf} expired={expired} logout={() => { setCsrf(''); setError('') }}/>
  return <main className="login"><form className="card" onSubmit={e => {
    e.preventDefault(); void session(String(new FormData(e.currentTarget).get('password'))); e.currentTarget.reset()
  }}>
    <div className="row"><Brand/>{mode}</div>
    <h1>研究工作台</h1><p>使用本地管理员密码访问离线研究记录。</p>
    <label>管理员密码<input required type="password" name="password" autoComplete="current-password" disabled={busy}/></label>
    {error && <p role="alert">{error}</p>}
    <button className="primary" disabled={busy}><Icon name="lock"/>{busy ? '验证会话中…' : '登录工作台'}</button>
    <small>仅使用模拟模型与隔离样本，不连接真实账户。</small>
  </form></main>
}

type Command = { scope: Scope; resume: boolean; version: number; title: string }
function Desk({ csrf, expired, logout }: {csrf: string; expired: () => void; logout: () => void}) {
  const [path, setPath] = useState(location.pathname)
  const [pages, setPages] = useState([''])
  const [collapsed, setCollapsed] = useState(false)
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [command, setCommand] = useState<Command>()
  const [admin, setAdmin] = useState<Review | 'models'>()
  const dialog = useRef<HTMLDialogElement>(null)
  const editor = useRef<HTMLTextAreaElement>(null)
  const key = useRef(crypto.randomUUID())
  const id = taskId(path)
  const page = pageAt(path)
  const heading = useRef<HTMLHeadingElement>(null)
  const commandPage = page === 'overview' || page === 'chat' || page === 'settings' || page === 'monitor' ? page : undefined
  const [pageRefresh, setPageRefresh] = useState(0)
  const { status, list, record, events, syncTime, live, issue, refresh } = useDesk(id, pages.at(-1)!, expired)
  useEffect(() => {
    const back = () => { setPath(location.pathname); setNotice(''); setError(''); dialog.current?.close(); setAdmin(undefined) }
    addEventListener('popstate', back)
    return () => removeEventListener('popstate', back)
  }, [])
  function open(target: string) {
    if (target !== path) history.pushState(null, '', target)
    setPath(target); setNotice(''); setError('')
    heading.current?.focus({preventScroll: true})
    window.scrollTo(0, 0)
  }
  async function write(name: string, fn: () => Promise<void>) {
    setBusy(name); setError(''); setNotice('')
    try { await fn() } catch (err) {
      if (err instanceof HttpError && err.status === 401 && name !== 'control') expired()
      else { setError(message(err)); refresh() }
    } finally { setBusy('') }
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    enqueue({question: question.trim()}, key.current)
  }
  function enqueue(payload: {question: string; as_of?: string}, requestKey: ReturnType<typeof crypto.randomUUID>) {
    void write('research', async () => {
      const { data } = await api<{task_id: string}>('/research', payload, csrf, requestKey)
      if (!payload.as_of) { setQuestion(''); key.current = crypto.randomUUID() }
      setPages(['']); open(`${research}/${data.task_id}`)
      setNotice('已提交到研究队列，结果将在这里更新。')
    })
  }
  function requestControl(scope: Scope) {
    if (!status || busy === 'control') return
    const resume = status.scopes.includes(scope)
    setError(''); setCommand({ scope, resume, version: status.version, title: controls[scope][resume ? 1 : 0] })
    dialog.current?.showModal()
  }
  function control(scope: Scope) {
    const resume = status?.scopes.includes(scope)
    return <button className={scope === 'emergency' ? 'danger' : ''} disabled={!status || busy === 'control'} onClick={() => requestControl(scope)}>
      <Icon name={resume ? 'play' : scope === 'emergency' ? 'stop' : 'pause'}/>{controls[scope][resume ? 1 : 0]}
    </button>
  }
  function confirm(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!command) return
    const form = e.currentTarget, fields = new FormData(form)
    const { resume, scope, version, title } = command
    void write('control', async () => {
      await api('/system/' + (resume ? 'resume' : 'pause'), {
        scope, expected_version: version, reason: String(fields.get('reason')).trim(),
        ...(resume ? {password: fields.get('password')} : {}),
      }, csrf)
      setNotice(`${title}指令已保存。`); dialog.current?.close(); refresh()
    })
    const password = form.elements.namedItem('password')
    if (password instanceof HTMLInputElement) password.value = ''
  }
  const stopped = status?.paused
  return <>
    <header><div className="bar"><Brand/>{mode}<Clock/>
      <div className="controls">{control('research')}{control('emergency')}</div>
      <button className="quiet" aria-label="退出登录" title="退出登录" disabled={!!busy} onClick={() => void write('logout', async () => { await api('/auth/logout', {}, csrf); logout() })}><Icon name="exit"/></button>
    </div></header>
    <div className="workspace">
    <Navigation active={page} open={open} disabled={!!busy}/>
    <main className="shell">
      <div className="heading">{page === 'research' && <button className="toggle" aria-label="切换委托列表" aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)}><Icon name="panel"/></button>}
        <h1 ref={heading} tabIndex={-1}>{page === 'development' ? '研究实验与开发建议' : page ? routes[page][0] : '页面不存在'}</h1>
        <span className={live && !issue ? 'online' : 'stale'}>{live ? issue ? '部分数据陈旧' : '实时同步' : '实时连接中断或建立中'}</span>
        <button className="quiet" aria-label="刷新数据" onClick={() => { refresh(); if (page !== 'research') setPageRefresh(v => v + 1) }}><Icon name="refresh"/></button>
      </div>
      {status && <LockBanner scopes={status.scopes}/>}
      {status && !status.worker_online && <p className="warning">⚠ Worker 离线，任务需等待处理。仍可暂停或紧急停止。</p>}
      {issue && <p role="alert">{issue} 最近记录可能未更新。<button onClick={refresh}>重试</button></p>}
      {!command && error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      <Suspense fallback={<p>正在加载{page && routes[page][0]}…</p>}>
      {!page ? <p role="alert">链接无效，请从导航选择页面。</p> : commandPage ?
        <CommandPage key={commandPage} page={commandPage} csrf={csrf} expired={expired} refresh={pageRefresh} status={status} models={() => setAdmin('models')} control={requestControl}/>
      : page === 'trades' ? <RiskLab key={status?.version} csrf={csrf} expired={expired} refresh={pageRefresh}/>
      : page === 'portfolio' ? <Portfolio csrf={csrf} expired={expired} refresh={pageRefresh}/>
      : page === 'development' ? <Development refresh={pageRefresh} csrf={csrf} expired={expired} disabled={!!busy || stopped !== false}/>
      : page === 'memory' ? <Memory refresh={pageRefresh} expired={expired}/>
      : page === 'market' ? <Market refresh={pageRefresh} expired={expired} enqueue={enqueue} disabled={!!busy || stopped !== false}/>
      : <div className={'grid' + (collapsed ? ' collapsed' : '')}>
        <aside className="card history"><h3><Icon name="history"/>委托记录</h3>
          {!list && <p>{issue ? '记录暂不可用' : '正在读取…'}</p>}
          {list?.rows.length === 0 && <p>还没有研究委托</p>}
          {list?.rows.map(t => <a key={t.task_id} href={`${research}/${t.task_id}`} aria-current={id === t.task_id ? 'page' : undefined} onClick={e => {
            if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return
            e.preventDefault(); open(e.currentTarget.pathname)
          }}><strong>{t.question}</strong><div className="row"><Badge status={t.status}/><time>{beijing(t.as_of)}</time></div></a>)}
          {(pages.length > 1 || list?.next) && <div className="paging"><button disabled={pages.length < 2} onClick={() => setPages(pages.slice(0,-1))}>上一页</button>
            <button disabled={!list?.next} onClick={() => list?.next && setPages([...pages, list.next])}>下一页</button></div>}
        </aside>
        <div className="center">
          <form className="card compose" onSubmit={submit}>
            <h3><Icon name="plus"/><label htmlFor="question">新建委托</label></h3>
            <textarea id="question" ref={editor} rows={3} maxLength={500} required value={question} disabled={busy === 'research'} placeholder="输入研究问题，例如：样本公司的盈利增长有哪些反证？" onChange={e => { setQuestion(e.target.value); key.current = crypto.randomUUID() }}/>
            <div className="row"><small>时点 · 提交时</small><code>{question.length}/500</code><button className="primary" disabled={!!busy || !question.trim() || !status || stopped}>{busy === 'research' ? '提交中…' : '提交研究'}<Icon name="send"/></button></div>
          </form>
          {id ? record ? <Detail task={record}>
            {record.status === 'review_required' && <div className="warning review">
              <div>{stopped ? '系统已锁定，不能重新入队。' : '上次执行中断，重新入队前需人工复核。'}</div>
              <button disabled={!!busy || stopped !== false} onClick={() => setAdmin(record)}>复核并重新入队</button>
            </div>}
          </Detail> : <div className="card empty">{issue ? '报告暂不可用' : '正在读取委托…'}</div> :
            <div className="card empty"><Icon name="note"/><h2>{path.startsWith(research + '/') && path !== research + '/' ? '委托链接无效' : '研究报告'}</h2>
              <p>选择已有委托查看结论、反证和证据，或提交新问题。</p><button onClick={() => editor.current?.focus()}>输入问题</button></div>}
        </div>
        <aside className="right"><section className="card"><h3><Icon name="pulse"/>运行状态</h3>
          <dl><dt>研究调度</dt><dd>{!status ? '未知' : stopped ? '已暂停' : '未暂停'}</dd>
            <dt>Worker</dt><dd>{!status ? '未知' : status.worker_online ? '在线' : '离线'}</dd>
            <dt>实时行情</dt><dd>未接入</dd><dt>最近同步</dt><dd>{syncTime ? beijing(syncTime, true) : '尚未同步'}</dd></dl>
          <button className="settings-link" disabled={!!busy} onClick={() => setAdmin('models')}>模型设置</button>
        </section><section className="card"><h3>实时活动</h3>
          {!events.length && <p>等待本次连接后的新事件</p>}
          <ol>{events.map(event => <li key={event.id}><time>{beijing(event.at, true)}</time><div>{event.summary}</div></li>)}</ol>
        </section></aside>
      </div>}
      </Suspense>
      <footer>ASTRA COMMAND · v0.1.0　模拟模型 · 无实时行情 · 非投资建议 · 时间均为北京时间</footer>
    </main>
    </div>
    {admin && <AdminPanel csrf={csrf} target={admin} current={record} paused={stopped} refresh={refresh}
      close={() => setAdmin(undefined)} saved={text => {
        setAdmin(undefined); setError(''); setNotice(text); refresh(); setPageRefresh(v => v + 1); window.scrollTo(0, 0)
      }}/>}
    <dialog ref={dialog} aria-labelledby="command" onCancel={e => { if (busy === 'control') e.preventDefault() }} onClose={() => { setCommand(undefined); setError('') }}>
      {command && <form onSubmit={confirm}><h2 id="command">{command.title}</h2>
        <p>{command.resume ? '仅解除当前锁定，其他暂停仍然有效。不启用真实服务。' : controls[command.scope][2]}不改变券商委托或持仓。</p>
        <label>操作原因<input required pattern=".*\S.*" name="reason" maxLength={150} defaultValue={command.resume ? '' : '管理员手动' + command.title}/></label>
        {command.resume && <label>管理员密码<input type="password" autoComplete="current-password" name="password" required/></label>}
        {error && <p role="alert">{error}</p>}
        <div className="row"><button type="button" disabled={busy === 'control'} onClick={() => dialog.current?.close()}>取消</button>
          <button className={command.resume ? 'primary' : 'danger'} disabled={!!busy || command.version !== status?.version}>{command.version !== status?.version ? '状态已变，请重新打开' : '确认' + command.title}</button></div>
      </form>}
    </dialog>
  </>
}
createRoot(document.getElementById('root')!).render(<App/>)

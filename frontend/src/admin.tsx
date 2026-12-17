import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, HttpError, message, type Task } from './api'
import './admin.css'

const models = { 'offline-research-v1': 8192, 'offline-research-compact': 4096 } as const
export type Settings = {
  model: keyof typeof models; cny_per_million: string; version: number; price_version: string
}
export type Review = Pick<Task, 'task_id' | 'version' | 'question'>
type Receipt = Pick<Task, 'task_id' | 'version'> & { status: 'ready' }
export const validPrice = (price: string) => /^(?:0|[1-9]\d{0,3})(?:\.\d{1,6})?$/.test(price)
export function canReview(target: Review, current: Task | undefined, paused: boolean | undefined) {
  return paused === false && current?.status === 'review_required' && current.task_id === target.task_id && current.version === target.version
}
export async function saveSettings(csrf: string, version: number, fields: FormData) {
  const model = fields.get('model'), price = fields.get('cny_per_million')
  if (typeof model !== 'string' || !Object.hasOwn(models, model) || typeof price !== 'string' || !validPrice(price)) {
    throw new HttpError(422, '请选择离线模型，价格须为 0–9999.999999 的十进制数，最多六位小数。')
  }
  return api<Settings>('/models', {
    model, cny_per_million: price, expected_version: version,
    password: fields.get('password'), reason: String(fields.get('reason')).trim(),
  }, csrf)
}

type Props = {
  csrf: string; target: Review | 'models'; current?: Task; paused?: boolean
  close: () => void; saved: (result: string) => void; refresh: () => void
}
export function AdminPanel({ csrf, target, current, paused, close, saved, refresh }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [settings, setSettings] = useState<Settings>()
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [conflict, setConflict] = useState(false)
  const reviewing = target !== 'models'
  const stale = reviewing && !canReview(target, current, paused)
  useEffect(() => {
    dialog.current?.showModal()
    if (reviewing) return
    let disposed = false
    api<Settings>('/models').then(({ data }) => {
      if (!Object.hasOwn(models, data.model) || !validPrice(data.cny_per_million) || !Number.isSafeInteger(data.version)) {
        throw new HttpError(0, '配置格式不受支持，无法编辑。')
      }
      if (!disposed) setSettings(data)
    }).catch(err => { if (!disposed) setError(message(err)) })
    return () => { disposed = true }
  }, [reviewing])
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (sending || conflict || stale) return
    const form = e.currentTarget, fields = new FormData(form)
    const password = form.elements.namedItem('password')
    if (password instanceof HTMLInputElement) password.value = ''
    setSending(true); setError('')
    try {
      if (reviewing) {
        const {data} = await api<Receipt>(`/research/${target.task_id}/review`, {
          expected_version: target.version, password: fields.get('password'), reason: String(fields.get('reason')).trim(),
        }, csrf)
        if (data.task_id !== target.task_id || data.status !== 'ready') throw new Error()
        saved(`委托 #${target.task_id.slice(0,8)} 已复核并重新入队。`)
      } else if (settings) {
        const {data} = await saveSettings(csrf, settings.version, fields)
        saved(`模型设置已保存 · v${data.version} · ${data.model} · ¥${data.cny_per_million}/百万 Token，仅用于新研究。`)
      }
    } catch (err) {
      setError(message(err))
      if (err instanceof HttpError && err.status === 409) { setConflict(true); refresh() }
    } finally { setSending(false) }
  }
  const ready = reviewing || !!settings
  return <dialog className="admin" ref={dialog} aria-labelledby="panel-title" onCancel={e => {
    if (sending) e.preventDefault()
  }} onClose={close}>
    <form onSubmit={submit}>
      <h2 id="panel-title">{reviewing ? '人工复核' : '模型设置'}</h2>
      {reviewing ? <>
        <p>请先核对上次执行记录和检查点。确认后，原任务将重新进入队列，不代表研究完成。</p>
        <div className="snapshot"><code>#{target.task_id.slice(0,8)} · v{target.version}</code><div>{target.question}</div></div>
      </> : <>
        <p>仅影响新研究。两种离线模拟模型仅上下文上限不同，修改估算单价不会产生真实费用。</p>
        {settings ? <>
          <div className="snapshot">配置 v{settings.version}　价格版本 · {settings.price_version}</div>
          <label>研究模型<select name="model" required defaultValue={settings.model}>
            {Object.entries(models).map(([name, limit]) => <option key={name} value={name}>{name} · {limit} Token</option>)}
          </select></label>
          <label>估算单价（元 / 百万 Token）<input name="cny_per_million" required inputMode="decimal" maxLength={11}
            defaultValue={settings.cny_per_million} aria-describedby="price-help"/></label>
          <small id="price-help">0–9999.999999，最多六位小数</small>
        </> : !error && <p>正在读取模型设置…</p>}
      </>}
      {ready && <>
        <label>操作原因<input name="reason" required pattern=".*\S.*" maxLength={150}/></label>
        <label>管理员密码<input type="password" name="password" required maxLength={128} autoComplete="current-password"/></label>
      </>}
      {error && <p role="alert">{error}</p>}
      {(conflict || stale) && <p className="warning">状态已变化或系统已锁定，请关闭并重新打开核对。</p>}
      <div className="row"><button type="button" disabled={sending} onClick={() => dialog.current?.close()}>取消</button>
        {ready && <button className="primary" disabled={sending || stale || conflict}>{sending ? '提交中…' : reviewing ? '确认重新入队' : '保存设置'}</button>}
      </div>
    </form>
  </dialog>
}

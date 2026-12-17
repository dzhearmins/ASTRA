export type Scope = 'research' | 'emergency' | 'gpt' | 'deepseek' | 'paid' | 'proposals' | 'maintenance'
export type Status = {
  paused: boolean; scopes: Scope[]; version: number; event_cursor: number; worker_online: boolean
}
export type Report = {
  summary: string; as_of: string; counterexample: string; next_step: string
  evidence: { source_id: string; available_at: string; summary: string }[]
  model: string; tools: string[]; cost: { status: string; amount: string | null }
}
export type Task = {
  task_id: string; question: string; status: string; as_of: string; version: number
  checkpoint: { stage: string } | null; result: Report | null; error: string | null
}
export type Change = {
  id: number; type: string; resource_id: string; at: string; summary: string; version: number
}
type ResponseBody<T> = { data: T; meta: { mode: 'OFFLINE'; next_cursor?: string | null } }
export const base = '/astra/api/v1'
export const research = '/astra/research'
export const taskId = (path: string) => /^\/astra\/research\/([a-f0-9]{32})\/?$/.exec(path)?.[1]
export const beijing = (date: string | Date, short = false) => new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', dateStyle: short ? undefined : 'medium', timeStyle: 'medium', hour12: false,
}).format(new Date(date))

export class HttpError extends Error {
  constructor(public status: number, text: string) { super(text) }
}
export function message(error: unknown) {
  return error instanceof HttpError ? error.message : '未收到有效响应，请检查本地服务。写入结果未知时请先核对记录。'
}
export async function api<T>(path: string, body?: object, csrf?: string, key = crypto.randomUUID()): Promise<ResponseBody<T>> {
  const headers: Record<string, string> = { 'X-Trace-Id': crypto.randomUUID().replaceAll('-', '') }
  if (body) {
    headers['Content-Type'] = 'application/json'
    headers['Idempotency-Key'] = key
    if (csrf) headers['X-CSRF-Token'] = csrf
  }
  const response = await fetch(base + path, {
    method: body ? 'POST' : 'GET', headers, body: JSON.stringify(body), cache: 'no-store',
    credentials: 'same-origin', redirect: 'error', signal: AbortSignal.timeout(12000),
  })
  const value = await response.json().catch(() => null)
  if (!response.ok) {
    const errors: Record<number, string> = {
      401: '身份验证失败，请重新输入密码。', 403: '权限不足或会话失效，请重新登录。',
      404: '未找到记录，请检查链接。', 409: '状态冲突，请刷新并核对后再操作。',
      422: '输入不符合要求，请检查。', 429: '操作过于频繁，请稍后重试。', 503: '服务暂不可用，请稍后重试。',
    }
    throw new HttpError(response.status, errors[response.status] ?? value?.error?.message ?? `请求失败 (${response.status})`)
  }
  if (value?.meta?.mode !== 'OFFLINE' || !('data' in value)) throw new HttpError(0, '响应格式或运行模式不符，已停止读取。')
  return value
}

// Each stream starts after its own snapshot. Resync replaces the entire stream.
export function consume(cursor: number, raw: string): Change | 'resync' | null {
  let event: Change
  try { event = JSON.parse(raw) } catch { return 'resync' }
  if (!event || event.type === 'resync' || !Number.isSafeInteger(event.id)) return 'resync'
  return event.id > cursor ? event : null
}

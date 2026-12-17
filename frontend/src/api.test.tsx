import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { api, beijing, consume, taskId, type Task } from './api'
import { Detail } from './views'

afterEach(() => vi.unstubAllGlobals())

it('只接受工作台内的完整研究深链', () => {
  const id = 'a'.repeat(32)
  expect(taskId(`/astra/research/${id}`)).toBe(id)
  expect(taskId(`/research/${id}`)).toBeUndefined()
  expect(taskId(`/astra/research/${id}/extra`)).toBeUndefined()
  expect(taskId('/astra/research/..')).toBeUndefined()
})

it('北京时间与浏览器所在时区无关', () => {
  expect(beijing('2024-01-01T18:03:04.000000Z', true)).toBe('02:03:04')
})

it('丢弃重复或旧事件，游标失效或坏包要求重拉', () => {
  const event = { id: 7, type: 'changed', resource_id: 'x', version: 2, at: '2024-01-01T00:00:00Z', summary: '已更新' }
  expect(consume(6, JSON.stringify(event))).toEqual(event)
  expect(consume(7, JSON.stringify(event))).toBeNull()
  expect(consume(8, JSON.stringify(event))).toBeNull()
  expect(consume(8, '{"type":"resync"}')).toBe('resync')
  expect(consume(8, 'broken')).toBe('resync')
})

it('同源提交、不缓存，携带幂等键和 CSRF，断线不自动重试', async () => {
  const fetcher = vi.fn().mockRejectedValue(new TypeError())
  vi.stubGlobal('fetch', fetcher)
  const key = crypto.randomUUID()
  await expect(api('/research', {question: '测试'}, 'unit-test', key)).rejects.toThrow()
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher).toHaveBeenCalledWith('/astra/api/v1/research', expect.objectContaining({
    cache: 'no-store', credentials: 'same-origin', method: 'POST',
    headers: expect.objectContaining({ 'X-CSRF-Token': 'unit-test', 'Idempotency-Key': key }),
  }))
})

it('拒绝错误模式并暴露版本冲突', async () => {
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(Response.json({ meta: {mode: 'OTHER'}, data: {} }))
    .mockResolvedValueOnce(Response.json({}, {status: 409})))
  await expect(api('/system/status')).rejects.toThrow('模式')
  await expect(api('/system/pause', {})).rejects.toMatchObject({ status: 409 })
})

it('报告转义原文，不将空费用当作零，明示缺少证据', () => {
  const at = '2024-01-01T00:00:00Z'
  const task: Task = {
    task_id: 'a'.repeat(32), question: '<b>问题</b>', status: 'completed', as_of: at,
    version: 1, checkpoint: null, error: null,
    result: { summary: '模拟', as_of: at, evidence: [], counterexample: '无', next_step: '等待',
      cost: { status: 'unknown', amount: null }, model: '模拟', tools: [] },
  }
  const text = renderToStaticMarkup(<Detail task={task}/>)
  expect(text).toContain('&lt;b&gt;问题&lt;/b&gt;')
  expect(text).toContain('暂无可用证据')
  expect(text).toContain('未知')
  expect(text).not.toContain('¥0')
})

import { afterEach, expect, it, vi } from 'vitest'
import { canReview, saveSettings, validPrice } from './admin'
import type { Task } from './api'

afterEach(() => vi.unstubAllGlobals())

it('只允许未锁且任务与复核时版本一致的中断任务重新入队', () => {
  const review: Task = {
    task_id: 'a'.repeat(32), status: 'review_required', version: 12, question: '测试',
    checkpoint: null, error: null, as_of: '2025-01-01T00:00:00Z', result: null,
  }
  expect(canReview(review, review, false)).toBe(true)
  expect(canReview(review, review, true)).toBe(false)
  expect(canReview(review, review, undefined)).toBe(false)
  expect(canReview(review, undefined, false)).toBe(false)
  expect(canReview(review, {...review, version: 13}, false)).toBe(false)
  expect(canReview(review, {...review, task_id: 'b'.repeat(32)}, false)).toBe(false)
  expect(canReview(review, {...review, status: 'ready'}, false)).toBe(false)
})

it('以字符串检验价格边界，拒绝非定点、超限和隐式转换', () => {
  for (const value of ['0', '0.000001', '5.000000', '9999.999999']) expect(validPrice(value)).toBe(true)
  for (const value of ['-1', '10000', '1e-5', '0.0000001', 'NaN', '', ' ', '1.', '+1']) expect(validPrice(value)).toBe(false)
})

it('模型白名单和价格校验在请求前生效；版本冲突不自动覆盖', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json({}, {status: 409}))
  vi.stubGlobal('fetch', fetcher)
  const fields = new FormData()
  fields.set('model', 'unsupported')
  fields.set('cny_per_million', '0.120000')
  fields.set('reason', ' 离线复验 ')
  fields.set('password', 'unit-test')
  await expect(saveSettings('test', 3, fields)).rejects.toMatchObject({status: 422})
  fields.set('model', 'offline-research-compact')
  fields.set('cny_per_million', '10000')
  await expect(saveSettings('test', 3, fields)).rejects.toMatchObject({status: 422})
  expect(fetcher).not.toHaveBeenCalled()
  fields.set('cny_per_million', '0.120000')
  await expect(saveSettings('test', 3, fields)).rejects.toMatchObject({status: 409})
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher.mock.calls[0]?.[0]).toBe('/astra/api/v1/models')
  expect(JSON.parse(fetcher.mock.calls[0]?.[1].body)).toEqual({
    model: 'offline-research-compact', cny_per_million: '0.120000', expected_version: 3,
    password: 'unit-test', reason: '离线复验',
  })
})

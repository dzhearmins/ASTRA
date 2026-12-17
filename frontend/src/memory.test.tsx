import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { checkArchive, checkProfile, Journal, Usage, type Archive } from './memory'

const cutoff = '2024-03-05T02:00:00.000000Z'
const later = '2024-03-05T02:00:00.000001Z'
const id = 'a'.repeat(32)
const memory = {task_id: id, as_of: cutoff, formed_at: cutoff, summary: '样本摘要', layer: 'SHORT', refs: ['模拟引用'], next_step: '复核'}
const archive: Archive = {
  as_of: cutoff, memories: [memory], pending: [{task_id: '../bad', status: 'paused', stage: null}],
  intentions: [{task_id: id, trigger: 'DATA', description: '新数据', due_at: later}],
}

it('不提前展示未来形成的回放记忆，允许未来到期的已知意图', () => {
  expect(checkArchive(archive, cutoff)).toBe(archive)
  expect(() => checkArchive(archive, later)).toThrow('时点')
  for (const field of ['formed_at', 'as_of']) {
    expect(() => checkArchive({...archive, memories: [{...memory, [field]:later}]}, cutoff)).toThrow('时点')
  }
})

it('画像的主体、层级和时点必须都匹配', () => {
  const profile = {company_id: 'SIM-A', name: '模拟甲', as_of: cutoff, level: 0, sections: [], missing: []}
  expect(checkProfile(profile, 'SIM-A', 0, cutoff)).toBe(profile)
  expect(() => checkProfile(profile, 'SIM-B', 0, cutoff)).toThrow()
  expect(() => checkProfile(profile, 'SIM-A', 3, cutoff)).toThrow()
  expect(() => checkProfile(profile, 'SIM-A', 0, later)).toThrow()
})

it('展示分层、证据、意图与待办，仅为有效任务生成深链', () => {
  const html = renderToStaticMarkup(<Journal data={archive}/>)
  for (const label of ['短期', '模拟引用', '新数据', '已暂停', '引用不可用', `/astra/research/${id}`]) expect(html).toContain(label)
  expect(html).not.toContain('../bad')
})

it('配额状态依赖服务端完整盘点，不完整时不标正常', () => {
  const data = {complete: true, level: 'ESSENTIAL', used_bytes: 4600000000, free_bytes: 100000000, limit_bytes: 5000000000}
  const html = renderToStaticMarkup(<Usage data={data}/>)
  expect(html).toContain('仅必要写入')
  expect(html).toContain('5,000,000,000 B')
  const incomplete = renderToStaticMarkup(<Usage data={{...data, level:'NORMAL', complete:false}}/>)
  expect(incomplete).toContain('盘点不完整')
  expect(incomplete).not.toContain('正常')
})

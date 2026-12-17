import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { asUtc, checkSnapshot, researchAt, Results, type Snapshot } from './market'

const cutoff = '2024-03-05T02:00:00.000000Z'
const data: Snapshot = {
  as_of: cutoff, trade_date: '2024-03-05', phase: 'OPEN', sources: [],
  securities: [{ security_id: 'SIM-X-1', company_id: 'SIM-X', name: '测试证券', status: 'SUSPENDED',
    price: null, observed_at: null, freshness: 'UNAVAILABLE', unit: '元/股' }],
  financials: [{ company_id: 'SIM-X', source_id: 'SIM-X-v1', revision: 1, report_period: '2023-12-31',
    published_at: cutoff, fetched_at: cutoff, available_at: cutoff, cash_flow: null, unit: 'CNY',
    reason: '未披露', summary: '测试' }],
}

it('按北京时间计算 UTC，覆盖跨日、无效日期和未来时点', () => {
  expect(asUtc('2024-03-05T10:00')).toBe(cutoff)
  expect(asUtc('2024-04-03T10:00')).toBe('2024-04-03T02:00:00.000000Z')
  expect(asUtc('2024-03-01T00:00')).toBe('2024-02-29T16:00:00.000000Z')
  expect(asUtc('2024-02-30T08:00')).toBeNull()
  expect(asUtc('2024-03-05T10:01', Date.parse(cutoff))).toBeNull()
})

it('拒绝跨时点响应、未来报价和晚一微秒才可见的修订', () => {
  const later = '2024-03-05T02:00:00.000001Z'
  expect(checkSnapshot(data, cutoff)).toBe(data)
  expect(() => checkSnapshot(data, later)).toThrow('时点')
  expect(() => checkSnapshot({...data, securities: data.securities.map(s => ({...s, observed_at: later}))}, cutoff)).toThrow('时点')
  expect(() => checkSnapshot({...data, financials: data.financials.map(f => ({...f, available_at: later}))}, cutoff)).toThrow('时点')
})

it('缺失报价和现金流不补零，空数据与停牌分别说明', () => {
  const text = renderToStaticMarkup(<Results data={data}/>)
  for (const label of ['停牌', '报价缺失', '金额缺失', '未披露']) expect(text).toContain(label)
  expect(text).not.toContain('0 CNY')
  expect(text).not.toContain('0 元/股')
  const empty = renderToStaticMarkup(<Results data={{...data, financials: [], securities: []}}/>)
  expect(empty).toContain('暂无证券记录')
  expect(empty).toContain('暂无可用财务披露')
})

it('研究委托沿用已展示的原始 UTC 时点', () => {
  expect(researchAt(data.as_of)).toEqual({question: expect.stringContaining('现金流'), as_of: cutoff})
})

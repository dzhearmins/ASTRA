import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { checkFeed, EventPanels, type Feed } from './events'

const cutoff = '2024-03-05T02:00:00.000000Z'
const later = '2024-03-05T02:00:00.000001Z'
const source = {
  source_id: '来源甲', document_id: '文件甲', url: 'https://fixture.invalid/test', sha256: 'a'.repeat(64),
  published_at: cutoff, fetched_at: cutoff, available_at: cutoff,
}
const event = {
  company_id: 'SIM-A', chain_id: '链一', event_id: '初版', previous_id: null, available_at: cutoff,
  title: '测试事件', category: '公告', priority: 'D', fact: '<b>模拟事实</b>', inference: '原判断', uncertainty: '缺口',
  sources: [source, {...source, document_id: '文件乙'}],
}
const alert = {alert_id: 'a', company_id: 'SIM-A', document_id: '文件甲', available_at: cutoff, summary: '独立通知'}
const feed: Feed = {as_of: cutoff, events: [event], alerts: [alert]}
const render = (data: Feed) => renderToStaticMarkup(<EventPanels {...checkFeed(data, cutoff)}/>)

it('错时点信封拒绝；未来事件、任一来源时间异常不淹没独立提醒', () => {
  expect(() => checkFeed(feed, later)).toThrow('时点')
  for (const item of [{...event, available_at: later}, ...['published_at', 'fetched_at', 'available_at'].map(field =>
    ({...event, sources: [source, {...source, [field]: later}]}))]) {
    const html = render({...feed, events: [item]})
    expect(html).not.toContain('测试事件')
    expect(html).toContain('独立通知')
  }
})

it('未来或无效提醒与时间线隔离', () => {
  for (const value of [later, '2024-02-30T02:00:00.000000Z', 'bad']) {
    const html = render({...feed, alerts: [{...alert, available_at: value}]})
    expect(html).not.toContain('独立通知')
    expect(html).toContain('测试事件')
  }
})

it('呈现同链前序与进展、低优先级提醒及多个纯文本来源', () => {
  const html = render({...feed, events: [{...event, event_id: '进展', previous_id: '初版', inference: '新判断'}, event]})
  for (const label of ['新判断', '原判断', '前序 · 初版', '优先级 D', '非真实持仓', '独立通知', '来源明细 · 2',
    '文件乙', '&lt;b&gt;模拟事实&lt;/b&gt;', source.url]) expect(html).toContain(label)
  expect(html).not.toMatch(/(?:href|src)=/)
})

it('空时点区分无资料和接口异常', () => {
  const html = render({as_of: cutoff, events: [], alerts: []})
  expect(html).toContain('该时点暂无事件记录。')
  expect(html).toContain('该时点暂无独立提醒。')
  expect(html).not.toContain('异常')
})

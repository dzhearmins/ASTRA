import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup as render } from 'react-dom/server'
import Feishu, { Cards, cardState, eventBody, type Delivery } from './feishu'

const item: Delivery = {delivery_id: 'sim-1', kind: 'result', status: 'sent', version: 3, text: '虚构样本结果',
  link: '/astra/research/' + 'a'.repeat(32), attempts: 1, expires_at: null}
const cards = (changes: Partial<Delivery>) => render(<Cards items={[{...item, ...changes}]} ack={() => {}} disabled={false}/>)

describe('G14 本地飞书演练', () => {
  it('仅显示模拟文本输入，不提供凭据、身份或恢复控制表单', () => {
    const html = render(<Feishu csrf="" expired={() => {}} onEvent={() => {}} refresh={0}/>)
    expect(html).toContain('仅本地模拟'); expect(html).toContain('发送模拟事件')
    expect(html).not.toContain('password'); expect(html).not.toContain('sender_id'); expect(html).not.toContain('/resume')
  })
  it('不将近似命令清洗为精确暂停命令，事件仅包含原文', () => {
    for (const text of ['/pause', ' /pause', '/pause_ai ', '/freeze?', '/stop\n', '/resume', '模拟问题']) {
      expect(eventBody(text)).toEqual({text})
    }
    expect(() => eventBody('   ')).toThrow(); expect(() => eventBody('测'.repeat(501))).toThrow()
  })
  it('仅可打开白名单同源页面，外部和形似站内的地址不能确认', () => {
    for (const link of ['/astra/', '/astra/trades', item.link]) expect(cards({link})).toContain(`href="${link}"`)
    for (const link of ['//example.invalid', 'https://example.invalid/astra/', '/astra/settings', '/astra/trades?x', item.link + '/..', '/astra/research/' + 'A'.repeat(32)]) {
      expect(cards({link})).not.toContain('href='); expect(cards({link})).not.toContain('确认收到卡片')
    }
  })
  it('未投递、失败、未知及已失效卡片均不可操作', () => {
    for (const status of ['queued', 'sending', 'failed', 'unknown', 'expired', 'other']) {
      const html = cards({status})
      expect(html).not.toContain('打开关联页面'); expect(html).not.toContain('确认收到卡片')
    }
    expect(cards({})).toContain('确认收到卡片')
    expect(cards({status: 'acknowledged'})).toContain('打开关联页面')
    expect(cards({status: 'acknowledged'})).not.toContain('确认收到卡片')
  })
  it('试件到期瞬间起禁用链接和确认，缺失或非法时限也拒绝', () => {
    const proposal = {...item, link: '/astra/trades', kind: 'proposal' as const, expires_at: '2024-03-05T02:00:40.000000Z'}
    const now = Date.parse(proposal.expires_at)
    expect(cardState(proposal, now - 1).confirmable).toBe(true)
    expect(cardState(proposal, now)).toEqual({status: 'expired', open: false, confirmable: false})
    for (const expires_at of [null, 'invalid']) expect(cardState({...proposal, expires_at}, now).open).toBe(false)
    expect(cardState({...proposal, status: 'acknowledged'}, now + 1).open).toBe(false)
  })
})

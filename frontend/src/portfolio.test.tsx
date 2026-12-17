import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup as render } from 'react-dom/server'
import Portfolio, { command, History, RecordForm, Summary, type Snapshot } from './portfolio'

const empty: Snapshot = {
  version: 0, initialized: false, locked: true, as_of: null, trade_date: null,
  last_reconciled_at: null, differences: [], records: [], projection: null,
}
const fill = {
  kind: 'BUY' as const, at: '2024-03-05T02:00:00Z', trade_date: '2024-03-05', version: 2, record_id: 'a'.repeat(32),
  execution_id: 'SIM-E', order_id: 'SIM-O', fee: '5.00', price: '18.72', quantity: 100, fee_status: 'CONFIRMED' as const, reversed: false,
}
const current: Snapshot = {
  ...empty, initialized: true, version: 2, records: [fill], trade_date: fill.trade_date, as_of: fill.at,
  projection: { cash: '18123.00', frozen: '0.00', available: '18123.00', quantity: 100, sellable: 0,
    cost: '1877.00', fees: '5.00', realized: '0.00', dividends: '0.00', issues: [],
    commissions: [{order_id: 'SIM-O', amount: '1872.00', estimate: '5.00'}] },
}
function form(values: Record<string, string> = {}) {
  const f = new FormData()
  for (const [k, v] of Object.entries({day: fill.trade_date, time: '10:00', password: ' offline ', reference: 'SIM-R',
    execution_id: fill.execution_id, order_id: fill.order_id, quantity: '100', price: fill.price, fee: fill.fee,
    fee_status: fill.fee_status, cash: '18123.00', frozen: '0', sellable: '0', cost: '1877', fees: '5', reason: ' 核实 ', ...values})) f.set(k, v)
  return f
}

describe('交割回放 · G11', () => {
  it('空库不填余额，仅提供期初和口令复验，始终标识 SIM', () => {
    const page = render(<Portfolio csrf="" expired={() => {}} refresh={0}/>)
    expect(page).toContain('不发送交易 · 请勿填写真实数据')
    const html = render(<RecordForm data={empty} submit={() => {}} disabled={false} cancel={() => {}}/>)
    expect(html).toContain('确认记录期初'); expect(html).not.toContain('BUY')
    expect(html).toContain('type="password"'); expect(html).not.toContain('20000')
    expect(render(<Summary data={empty}/>)).toContain('未设定余额')
  })
  it('期初、对账、分红仅发各自字段，零股与金额保持不同类型', () => {
    expect(command(form({quantity: '0', cost: '0'}), 'OPEN', empty)).toEqual({kind: 'OPEN', at: '2024-03-05T10:00:00+08:00',
      expected_version: 0, password: ' offline ', reference: 'SIM-R', cash: '18123.00', frozen: '0', quantity: 0, sellable: 0, cost: '0'})
    const check = command(form(), 'RECONCILE', current)
    expect(check).toMatchObject({fees: '5', reason: '核实', sellable: 0, expected_version: 2})
    expect(check).not.toHaveProperty('cost'); expect(check).not.toHaveProperty('fee')
    expect(command(form({amount: '0.01'}), 'DIVIDEND', current)).toMatchObject({amount: '0.01', reference: 'SIM-R'})
    expect(() => command(form({amount: '0.00'}), 'DIVIDEND', current)).toThrow()
  })
  it('保留分笔及费用精度，不按浏览器时区转换', () => {
    for (const kind of ['BUY','SELL'] as const) {
      expect(command(form({day: '2024-04-03', time: '14:20:31', quantity: '9', fee_status: 'ESTIMATED'}), kind, current)).toEqual({
        kind, at: '2024-04-03T14:20:31+08:00', expected_version: 2, password: ' offline ', execution_id: 'SIM-E', order_id: 'SIM-O',
        quantity: 9, price: '18.72', fee: '5.00', fee_status: 'ESTIMATED',
      })
    }
  })
  it('拒绝倒序、样本外、非法标识、指数金额、零成交及超精度输入', () => {
    for (const [name, value] of Object.entries({time: '09:59:59', day: '2024-03-06', execution_id: 'E', order_id: 'SIM-a',
      quantity: '0', fee: '1e2', price: '18.721', fee_status: ''})) expect(() => command(form({[name]: value}), 'BUY', current)).toThrow()
    for (const price of ['0.00','-1','01','12345678901']) expect(() => command(form({price}), 'SELL', current)).toThrow()
    expect(() => command(form({reason: ' '}), 'RECONCILE', current)).toThrow()
  })
  it('冲正只能选择有效原记录，保留原始金额及冲正链', () => {
    const reversed = {...fill, reversed: true}
    expect(() => command(form(), 'REVERSE', current, reversed)).toThrow()
    expect(command(form(), 'REVERSE', current, fill)).toMatchObject({target_id: fill.record_id, reason: '核实'})
    const html = render(<History records={[{...fill, kind: 'REVERSE', record_id: 'b'.repeat(32), target_id: fill.record_id, reason: '复查'}, reversed]} reverse={() => {}}/>)
    expect(html).toContain('已冲正'); expect(html).toContain('冲正目标'); expect(html).toContain('18.72'); expect(html).not.toContain('冲正此笔')
    expect(render(<History records={[fill]} reverse={() => {}}/>)).toContain('冲正此笔')
  })
  it('区分未知成本与零可卖，展示差异、锁和佣金预估', () => {
    const html = render(<Summary data={{...current, differences: ['cash'], projection: {...current.projection!, cost: null, issues: ['存在未确认费用']}}}/>)
    for (const value of ['未知','可卖（股）</small><div>0','已锁定','存在未确认费用','差异：现金合计','预估 5.00','不重复扣费']) expect(html).toContain(value)
  })
})

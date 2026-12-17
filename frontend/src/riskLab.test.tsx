import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup as render } from 'react-dom/server'
import RiskLab, { actions, Board, request, type State } from './riskLab'

const state: State = {
  version: 7, ledger_version: 3, at: '2024-03-05T02:00:00.000000Z', paused: false, ledger_locked: false,
  cases: [], last_check: null, lock: 'NONE', nav: '1.00',
}
const item: State['cases'][number] = {
  case_id: 'sim-test', proposal: 'TEST_READY', manual: null, filled: 0, quantity: 100,
  expires_at: '2024-03-05T02:00:40.000000Z', order_id: null, reason: '样本',
  check: {verdict: 'PASS', action: 'NONE', drawdown: '0.000000', daily_loss: '0.000000', reasons: []},
}
const board = (changes: Partial<State>) => render(<Board state={{...state, ...changes}} choose={() => {}} disabled={false}/>)
function fields() {
  const f = new FormData()
  f.set('password', ' test '); f.set('reason', ' 复核 '); f.set('order_id', 'SIM-1')
  return f
}

describe('风控演练 · G12', () => {
  it('永久标识隔离且没有真实执行能力', () => {
    const html = render(<RiskLab csrf="" refresh={0} expired={() => {}}/>)
    expect(html).toContain('不发送交易，不自动清仓')
    expect(html).toContain('SIM-A-1 买入 100 股，单价 12 元')
    expect(board({})).toContain('暂无试件')
  })
  it('全局和试件操作严格分离字段，绑定双版本', () => {
    const base = {expected_version: 7, expected_ledger_version: 3, reason: '复核', password: ' test '}
    expect(request(state, {action: 'CHECK'}, fields())).toEqual({...base, action: 'CHECK'})
    expect(request(state, {action: 'ACK', item}, fields())).toEqual({...base, action: 'ACK', case_id: item.case_id})
    expect(request(state, {action: 'RECORD', item: {...item, proposal: 'ACKNOWLEDGED'}}, fields())).toEqual({...base, action: 'RECORD', case_id: item.case_id, order_id: 'SIM-1'})
  })
  it('拒绝非 SIM 委托号和缺失复验信息', () => {
    for (const [key, value] of [['order_id','ABC'],['order_id','SIM-a'],['order_id','SIM-'],['reason',' '],['password','']] as const) {
      const f = fields(); f.set(key, value)
      expect(() => request(state, {action: 'RECORD', item}, f)).toThrow()
    }
  })
  it('就绪仅能已读或拒绝，已读后可登记，过期不再登记', () => {
    expect(actions(item)).toEqual(['ACK','REJECT'])
    expect(actions({...item, proposal: 'ACKNOWLEDGED'})).toEqual(['RECORD','REJECT'])
    for (const proposal of ['BLOCKED','EXPIRED','REJECTED'] as const) expect(actions({...item, proposal})).toEqual([])
  })
  it('暂停或过期不抹除人工部分成交，禁止已成交拒单和超量状态更改', () => {
    const partial = {...item, proposal: 'LINKED_TO_ORDER' as const, manual: 'PARTIAL' as const, order_id: 'SIM-O', filled: 40}
    const html = board({cases: [partial], paused: true, at: '2024-03-05T02:01:01Z'})
    expect(html).toContain('已成交 40 / 100 股'); expect(html).toContain('记录余单已取消'); expect(html).not.toContain('记录已拒单')
    expect(actions({...partial, manual: 'UNKNOWN', filled: 0})).toContain('REJECTED')
    expect(actions({...partial, manual: 'UNKNOWN', filled: 101})).toEqual([])
    expect(actions({...partial, manual: 'CANCELLED'})).toEqual([])
    expect(board({cases: [{...partial, manual: 'CANCELLED'}]})).toContain('已成交 40 / 100 股')
  })
  it('净值回升不等于解锁，暂停不能复位，缺数据不填零', () => {
    const locked = {lock: 'FREEZE' as const, last_check: {...item.check, verdict: 'BLOCK' as const, action: 'FREEZE' as const, drawdown: null, reasons: ['缺数据']}}
    const html = board(locked)
    expect(html).toContain('冻结新增风险 · FREEZE'); expect(html).toContain('回撤比率 未知'); expect(html).toContain('缺数据')
    expect(html).toMatch(/<button(?![^>]*disabled)[^>]*>人工复位回撤锁/)
    expect(board({...locked, paused: true})).toContain('disabled="">人工复位回撤锁')
    expect(board({...locked, nav: '0.88'})).toContain('disabled="">人工复位回撤锁')
  })
})

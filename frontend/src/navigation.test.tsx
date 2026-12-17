import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup as render } from 'react-dom/server'
import { controls, LockBanner, Navigation, pageAt, pages } from './navigation'

describe('COMMAND 十页导航与控制', () => {
  it('总览为根入口，十个主路由互不冲突，研究深链保留选中状态', () => {
    expect(pageAt('/astra/')).toBe('overview')
    expect(Object.keys(pages)).toHaveLength(10)
    for (const [key, [, path]] of Object.entries(pages)) expect(pageAt(path)).toBe(key)
    expect(pageAt('/astra/research/' + 'a'.repeat(32))).toBe('research')
    expect(pageAt('/astra/monitor/')).toBe('monitor')
    expect(pageAt('/astra/settings/unknown')).toBeUndefined()
    expect(pageAt('/research')).toBeUndefined()
  })
  it('桌面和手机导航各含十个明确标签，手机更多默认收起', () => {
    const html = render(<Navigation active="settings" open={() => {}} disabled={false}/>)
    const [rail = '', dock = ''] = html.split('<div class="nav-dock">')
    const [primary = '', extra = ''] = dock.split('<div id="nav-extra" hidden="">')
    for (const name of ['总览','研究工作台','市场时点','ASTRA 对话','风控演练','交割回放','记忆与画像','系统监控','研究实验','系统设置']) {
      expect(rail).toContain(`aria-label="${name}"`)
      const direct = ['总览','市场时点','ASTRA 对话','风控演练'].includes(name)
      expect(direct ? primary : extra).toContain(`aria-label="${name}"`)
      expect(direct ? extra : primary).not.toContain(`aria-label="${name}"`)
    }
    expect(rail).toContain('折叠导航'); expect(primary).toContain('aria-expanded="false"')
    expect(extra).toContain('aria-current="page" title="系统设置"')
  })
  it('锁提示不依赖研究暂停标志，独立显示未阻断研究的锁', () => {
    expect(render(<LockBanner scopes={[]}/>)).toBe('')
    const html = render(<LockBanner scopes={['paid','deepseek','proposals']}/>)
    expect(html).toContain('暂停全部付费、暂停DeepSeek、暂停新提案')
    expect(html).not.toContain('紧急停止'); expect(html).not.toContain('暂停研究')
  })
  it('七个控制范围各有唯一暂停和恢复标题，保留顶栏操作名称', () => {
    expect(new Set(Object.values(controls).flatMap(([pause, resume]) => [pause, resume])).size).toBe(14)
    expect(controls.emergency.slice(0,2)).toEqual(['紧急停止','解除紧急停止'])
    expect(controls.research.slice(0,2)).toEqual(['暂停研究','恢复研究'])
    expect(controls.maintenance.slice(0,2)).toEqual(['进入维护','退出维护'])
  })
})

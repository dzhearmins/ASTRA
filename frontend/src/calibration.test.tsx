import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import {percent, revision, Scorecard} from './calibration'

describe('预测校准',()=>{
  it('区分缺失和零',()=>{expect(percent(null)).toBe('不可评价');expect(percent('0')).toBe('0%')})
  it('保留概率字符串，拒绝指数与超精度',()=>{
    const f=new FormData();f.set('reason','复核');f.set('p','0.120000')
    expect(revision(f,3)).toEqual({reason:'复核',p:'0.120000',expected_version:3})
    for(const p of ['1.1','1e-1','0.1234567','-0.1','']){f.set('p',p);expect(()=>revision(f,3)).toThrow()}
  })
  it('展示负技能分数和末箱',()=>{
    const html=renderToStaticMarkup(<Scorecard title="首版" data={{registered:1,verified:1,abstained:0,pending:0,unverifiable:0,accuracy:'0',accuracy_low:'0',accuracy_high:'0.79',bs:'1',bs_ref:'0.25',bss:'-3',bins:[{lower:'0.9',upper:'1',count:1,mean_p:'1',observed:'0'}]}}/>)
    expect(html).toContain('90%–100%');expect(html).toContain('>-3<')
  })
})

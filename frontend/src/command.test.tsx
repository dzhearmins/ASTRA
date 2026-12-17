import {it,expect} from 'vitest'
import {renderToStaticMarkup} from 'react-dom/server'
import {Summary,type Overview} from './command'
const data:Overview={as_of:'2024-03-05T02:00:00Z',worker_at:null,queue:{review_required:2},risk_lock:'HALT',cost:{estimated:null,unknown:1,calls:0,input_tokens:0,output_tokens:0},process:{rss_bytes:null,cpu_seconds:null},account:{initialized:false,locked:true,cash:null,quantity:null,market_value:null,equity:null,as_of:null},activity:[],models:[],sources:[]}
it('空账本不生成预算、净值或收益',()=>{
 const html=renderToStaticMarkup(<Summary data={data}/>)
 expect(html).toContain('未登记');expect(html).toContain('暂无数据');expect(html).not.toContain('20000');expect(html).toContain('HALT')
})
it('估值缺失不掩盖已知现金',()=>{
 const html=renderToStaticMarkup(<Summary data={{...data,account:{...data.account,initialized:true,quantity:100,cash:'18123.00',as_of:data.as_of}}}/>)
 expect(html).toContain('¥18123.00');expect(html).toContain('未核对');expect(html).toContain('暂无数据')
})

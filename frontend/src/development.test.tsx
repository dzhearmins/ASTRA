import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { canAdvance, markdown, payload, ProjectCard, Proposal, type Project, type Suggestion } from './development'

afterEach(() => vi.unstubAllGlobals())
const round = {
  task_id: 'a'.repeat(32), as_of: '2024-03-05T02:00:00.000000Z', status:'waiting', conclusion:'inconclusive',
  decision:'NO_ACTION', summary:'首轮', counterexample:'反证', refs:['初始披露'], next_step:'等待',
}
const project: Project = {
  project_id:'b'.repeat(32), source:'CURIOSITY', question:null, status:'waiting', version:2, as_of:round.as_of,
  plan:{question:'问题', hypothesis:'原始主张', method:'比对', invalid_if:'下修', initial_value:'100'}, rounds:[round],
}

it('自主实验不带输入框内容，人工问题裁空并校验边界', () => {
  expect(payload('CURIOSITY','未提交的输入')).toEqual({source:'CURIOSITY'})
  expect(payload('HUMAN',' 问题 ')).toEqual({source:'HUMAN', question:'问题'})
  expect(() => payload('HUMAN','  ')).toThrow()
  expect(() => payload('HUMAN','测'.repeat(301))).toThrow()
  expect(() => payload('HUMAN','测'.repeat(300))).not.toThrow()
})

it('仅首轮等待状态可推进，保留原假设与各轮结论', () => {
  expect(canAdvance(project)).toBe(true)
  for (const status of ['idea','failed','running','completed','review','rejected']) expect(canAdvance({...project,status})).toBe(false)
  const rounds = [round,{...round,task_id:'c'.repeat(32),summary:'二轮',status:'rejected', conclusion:'rejected'}]
  expect(canAdvance({...project,rounds})).toBe(false)
  const html = renderToStaticMarkup(<ProjectCard item={{...project,rounds,status:'rejected'}} disabled={false} advance={() => {}}/>)
  for (const text of ['原始主张','首轮','二轮','证据不足','否定假设','NO_ACTION','初始披露']) expect(html).toContain(text)
  expect(html).not.toContain('推进模拟时钟')
})

it('待审核必须先填原因，已处理项只保留导出', () => {
  const item: Suggestion = {request_id:'a',title:'建议',description:'现象',value:'价值',acceptance:'验收',count:2,task_ids:[],version:1,status:'pending'}
  const render = (status: Suggestion['status']) => renderToStaticMarkup(<Proposal item={{...item,status}} disabled={false} decide={() => {}} download={() => {}}/>)
  expect(render('pending')).toMatch(/disabled="">接受建议/)
  for (const status of ['accepted','rejected'] as const) {
    expect(render(status)).not.toContain('审核原因')
    expect(render(status)).toContain('导出 Markdown')
  }
})

it('下载使用同源只读请求和原始 Markdown 文本，拒绝空文件', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json({data:{markdown:'# 中文\n'},meta:{mode:'OFFLINE'}}))
    .mockResolvedValueOnce(Response.json({data:{markdown:''},meta:{mode:'OFFLINE'}}))
  vi.stubGlobal('fetch',fetcher)
  const blob = await markdown('id')
  expect(await blob.text()).toBe('# 中文\n')
  expect(blob.type).toContain('text/markdown')
  expect(fetcher).toHaveBeenCalledWith('/astra/api/v1/development-requests/id/markdown', expect.objectContaining({method:'GET'}))
  await expect(markdown('id')).rejects.toThrow('为空')
})

import assert from 'node:assert/strict'
import test from 'node:test'
import { rewriteFollowup, defaultSlots, buildWorkspaceConditions, structuredRequestText } from '../src/features/chat/conversation.ts'

test('岗位与通勤只发送本场景字段，结构化表单可独立发出请求', () => {
  const slots = { ...defaultSlots, city: '北京', job: '前端', salary: '20', salaryMax: '30',
    company: '测试公司', origin: '起点', travel: 'driving', commute: '0' }
  assert.deepEqual(buildWorkspaceConditions('岗位筛选', slots), {
    city: '北京', job_title: '前端', salary_min_k: 20, salary_max_k: 30, company_name: '测试公司',
  })
  assert.deepEqual(buildWorkspaceConditions('岗位筛选', {...slots, commuteEnabled:true}), {
    city:'北京', job_title:'前端', salary_min_k:20, salary_max_k:30, company_name:'测试公司',
    origin:'起点', travel_mode:'driving', commute_max_minutes:0,
  })
  assert.deepEqual(buildWorkspaceConditions('自由对话', {...slots, commuteEnabled:true}), {})
  assert.equal(structuredRequestText('岗位筛选', defaultSlots, ''), '')

})

test('明确的简历追问继承最近候选；新任务、评分、非末轮候选不继承',()=>{
  const history: import('../src/features/chat/conversation.ts').Message[] = [{id:'a',role:'assistant',text:'候选正文',suggestion_id:'candidate',suggestion_state:'pending'}]
  assert.equal(rewriteFollowup('再简洁一点',history),'candidate')
  assert.equal(rewriteFollowup('MCP 那条再详细一些',history),'candidate')
  assert.equal(rewriteFollowup('给这段简历打分',history),undefined)
  assert.equal(rewriteFollowup('帮我准备后端面试',history),undefined)
  assert.equal(rewriteFollowup('再简洁一点',[...history,{id:'b',role:'assistant',text:'另一项任务'}]),undefined)
})

test('新聊天无本地示例响应；空条件不会沿用历史示例',()=>{
  assert.deepEqual(buildWorkspaceConditions('岗位筛选',defaultSlots),{})
  assert.deepEqual(buildWorkspaceConditions('岗位筛选',{...defaultSlots,commuteEnabled:true,origin:'起点',commute:'0'}).commute_max_minutes,0)
})

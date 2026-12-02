import assert from 'node:assert/strict'
import test from 'node:test'
import { createRun, defaultSlots, transition, type Session } from '../src/features/chat/conversation.ts'

function session(): Session {
  return { id: 'session', title: '测试', messages: [], run: createRun('run', '岗位筛选', '产品', defaultSlots) }
}

test('暂停冻结游标，继续沿用同一轮', () => {
  const started = transition(session(), 'tick', 12)
  const paused = transition(started, 'pause')
  assert.equal(paused.run?.status, 'paused')
  assert.equal(transition(paused, 'tick'), paused)
  const resumed = transition(transition(paused, 'resume'), 'tick')
  assert.equal(resumed.run?.id, 'run')
  assert.equal(resumed.run?.cursor, 13)
})

test('停止保留部分回复，且不发布正式岗位结果', () => {
  const original = session()
  const partial = transition(original, 'tick', original.run!.progress.length + 4)
  const stopped = transition(partial, 'stop')
  assert.equal(stopped.run, undefined)
  assert.equal(stopped.messages[0].text.length, 4)
  assert.equal(stopped.messages[0].partial, true)
  assert.equal(stopped.messages[0].jobIds, undefined)
  assert.equal(transition(stopped, 'resume'), stopped)
})

test('完成只提交一次，按词槽过滤', () => {
  const base = session()
  const completed = transition(base, 'tick', 1000)
  assert.equal(completed.messages.length, 1)
  assert.deepEqual(completed.messages[0].jobIds, ['douyin', 'meituan', 'baidu', 'jd', 'kuaishou', 'lingjing'])
  assert.equal(transition(completed, 'tick'), completed)
  const filtered = createRun('other', '岗位筛选', '前端', { ...defaultSlots, city: '上海' })
  assert.deepEqual(filtered.jobIds, ['frontend'])
})

test('未填写筛选条件时不沿用历史示例的北京或薪资条件', () => {
  const run = createRun('fresh', '岗位筛选', '看看有哪些岗位', defaultSlots)
  assert.ok(run.jobIds?.includes('frontend'))
  assert.ok(run.jobIds?.includes('agent'))
})

test('明确填写零分钟通勤上限时仍应用筛选', () => {
  const run = createRun('zero', '岗位筛选', '看看有哪些岗位', { ...defaultSlots, commute: '0' })
  assert.deepEqual(run.jobIds, ['agent', 'frontend'])
})

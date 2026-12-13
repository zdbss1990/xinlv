import assert from 'node:assert/strict'
import test from 'node:test'
import {alignParagraphs,diffCharacters} from '../src/features/chat/rewriteDiff.ts'

test('空格和折行不产生内容差异',()=>{
  const [a,b]=diffCharacters('基于 React\n开发页面','基于React 开发页面')
  assert.ok([...a,...b].every(x=>!x.changed))
})
test('插入一段不会让后续相同条目全部变红',()=>{
  const wrap=(xs:string[])=>xs.map(text=>({text}))
  const pairs=alignParagraphs(wrap(['第一条','相同的第二条','相同的第三条']),wrap(['第一条','新增段','相同的第二条','相同的第三条']))
  assert.deepEqual(pairs.map(([a,b])=>[a?.text,b?.text]),[['第一条','第一条'],[undefined,'新增段'],['相同的第二条','相同的第二条'],['相同的第三条','相同的第三条']])
})
test('真实内容修改仍标记差异',()=>{
  const [a,b]=diffCharacters('参与开发','主导开发')
  assert.equal(a.filter(x=>x.changed).map(x=>x.text).join(''),'参与')
  assert.equal(b.filter(x=>x.changed).map(x=>x.text).join(''),'主导')
})

test('混合真实改写和空白变化时不标记空白', () => {
  const [before,after] = diffCharacters('负责 React  开发。', '负责 React 实现。')
  assert.equal(before.map(s=>s.text).join(''), '负责 React  开发。')
  assert.equal(after.map(s=>s.text).join(''), '负责 React 实现。')
  assert.equal(before.filter(s=>s.changed).map(s=>s.text).join(''), '开发')
  assert.equal(after.filter(s=>s.changed).map(s=>s.text).join(''), '实现')
})

test('PDF 项目介绍折行合并不产生删除或新增标记',()=>{
  const before=[{text:'个人项目 · 主导架构设计'},{text:'支持版本回滚与离线包'},{text:'导出。项目由我主导架构设计。'},{text:'端到端交付：打通四条主链路。',list:'ul'}]
  const after=[{text:'个人项目 · 主导架构设计'},{text:'支持版本回滚与离线包导出。项目由我主导架构设计。'},{text:'端到端交付：打通四条主链路。',list:'ul'}]
  const pairs=alignParagraphs(before,after)
  assert.equal(pairs.length,3)
  for(const [a,b] of pairs) assert.ok(diffCharacters(a!.text,b!.text).flat().every(s=>!s.changed))
})
test('不把不同的列表条目合并成无变化正文',()=>{
  const pairs=alignParagraphs([{text:'负责页面',list:'ul'},{text:'接口联调',list:'ul'}],[{text:'负责页面接口联调',list:'ul'}])
  assert.equal(pairs.length,2)
})
test('折行归并之后真正新增的职责仍标记',()=>{
  const before=[{text:'支持离线包'},{text:'导出。'},{text:'参与设计',list:'ul'}]
  const after=[{text:'支持离线包导出。'},{text:'主导设计',list:'ul'}]
  const pairs=alignParagraphs(before,after)
  assert.ok(diffCharacters(pairs[0][0]!.text,pairs[0][1]!.text).flat().every(s=>!s.changed))
  assert.equal(diffCharacters(pairs[1][0]!.text,pairs[1][1]!.text)[1].filter(s=>s.changed).map(s=>s.text).join(''),'主导')
})

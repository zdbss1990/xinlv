import { Breadcrumb, Tabs } from 'antd'
import { Choice } from '../../components/Select'
import { useLocalState } from '../../lib/storage'
import { useState } from 'react'
import { BookOpen } from 'lucide-react'
import { Button, DataTable, Empty, ListRow, PageTitle, Modal } from '../../components/ui'

export const sseTitle = 'SSE 断线恢复'
export const topics = [
  { title: '前端工程化', area: '技术研发', docs: [{ title: '构建与测试', body: '构建验证产物能否生成。测试还应覆盖路由跳转、异常输入和关键用户路径。' }] },
  { title: 'React 与 TypeScript', area: '技术研发', docs: [{ title: 'React 状态更新', body: '依赖旧状态时使用函数式更新，避免闭包捕获过时的状态。' }] },
  { title: 'AI 应用前端', area: '技术研发', docs: [{ title: sseTitle, body: '重连与去重\n记录最后连续应用的事件 ID。恢复时从该位置请求重放，以稳定 ID 去重。若发现序列有缺口，先回补，再应用后续事件。重放窗口过期时重新加载状态快照。' }] },
  { title: 'Agent 工具调用', area: '技术研发', docs: [{ title: '工具失败与确认', body: '保留错误状态。对会改变外部状态的动作，在提交前展示确认信息。' }] },
  { title: 'RAG 与知识库', area: '技术研发', docs: [{ title: '检索引用', body: '记录文档版本、片段范围和引用，便于回到原文核对。' }] },
  { title: '产品面试', area: '产品设计', docs: [{ title: '项目深挖', body: '从目标、个人职责、关键决策和可核对成果展开。' }] },
  { title: 'B2B 销售', area: '销售与商务', docs: [{ title: '客户需求访谈', body: '围绕业务目标、决策参与人和验收标准整理问题。' }] },
  { title: '客户成功', area: '销售与商务', docs: [{ title: '续约沟通', body: '回顾已取得的成效，明确剩余风险与下一次跟进时间。' }] },
]
export type LearningTask = { title: string; source: string; document: string; done: boolean; question?: string }

export function Knowledge({ tasks, add, toggle, initialDocument, openInterview }: {
  tasks: LearningTask[]; add: (task: LearningTask) => void; toggle: (title: string) => void
  initialDocument?: string; openInterview: (question?: string) => void
}) {
  const [tab, setTab] = useState('专业资料')
  const [area, setArea] = useState('全部方向')
  const [directionQuery, setDirectionQuery] = useState('')
  const [search, setSearch] = useState('')
  const [topic, setTopic] = useState(topics.find(item => item.docs.some(doc => doc.title === initialDocument))?.title ?? '')
  const [document, setDocument] = useState(initialDocument ?? '')
  const [status, setStatus] = useState('全部')
  const [taskTitle, setTaskTitle] = useState('')
  const [imports, setImports] = useLocalState<typeof topics>('knowledge-imports', [])
  const [source, setSource] = useState('')
  const [original, setOriginal] = useState(false)
  const catalog = [...topics, ...imports]
  const current = catalog.find(item => item.title === topic)
  const currentDoc = current?.docs.find(doc => doc.title === document)
  const task = tasks.find(item => item.title === taskTitle)
  const query = search.trim().toLowerCase()
  const matching = catalog.filter(item => (area === '全部方向' || area === item.area) &&
    [item.title, ...item.docs.flatMap(doc => [doc.title, doc.body])].join(' ').toLowerCase().includes(query))
  return <section className="page module-page">
    <PageTitle title={tab === '专业资料' ? '知识库' : '学习清单'} actions={tab === '专业资料' && <label className="button">导入资料<input className="sr-only" type="file" accept=".txt,.md,text/plain,text/markdown" onChange={async event => {
      const file = event.currentTarget.files?.[0]
      if (!file) return
      const title = file.name
      const body = await file.text()
      setImports(items => [...items.filter(item => item.title !== title), { title, area: '我的资料', docs: [{ title, body }] }])
      setTopic(title); setDocument(title)
    }} /></label>} />
    <Tabs activeKey={tab} onChange={item => { setTab(item); setSearch('') }} items={['专业资料','学习清单'].map(item => ({ key: item, label: item }))} />
    {tab === '专业资料' ? current ? <>
      <Breadcrumb className="knowledge-crumb" items={[{ title: <button onClick={() => { setTopic(''); setDocument('') }}>知识库</button> }, { title: current.area }, { title: current.title }]} />
      <div className="knowledge-layout">
        <aside className="module-panel knowledge-library"><h2>{current.title}</h2><p>{current.docs.length} 份资料</p>
          {current.docs.map(doc => <div key={doc.title} className={document === doc.title ? 'selected' : undefined}>
            <ListRow onClick={() => setDocument(doc.title)}><span>{doc.title}</span></ListRow>
          </div>)}
        </aside>
        <article className="module-panel knowledge-reader">{currentDoc ? <>
          <header><div><h2>{currentDoc.title}</h2><p className="muted">{imports.includes(current) ? '本地导入 · v1' : '本地示例文档 · v1'}</p></div>
            <div className="filters"><Button onClick={() => setOriginal(true)}>打开原文</Button><Button disabled={tasks.some(item => item.document === currentDoc.title)} onClick={() => add({ title: currentDoc.title, document: currentDoc.title, source: current.title, done: false })}>加入学习清单</Button>
              <Button tone="quiet" aria-label="关闭文档" onClick={() => setDocument('')}>×</Button></div></header>
          {currentDoc.title === sseTitle ? <><h3>重连与去重</h3><p className="preserve-lines">{currentDoc.body.replace('重连与去重\n', '')}</p></> : <p className="preserve-lines">{currentDoc.body}</p>}
          {original && <Modal title={currentDoc.title} close={() => setOriginal(false)}><p className="preserve-lines">{currentDoc.body}</p></Modal>}
        </> : <Empty>选择资料预览原文。</Empty>}</article>
      </div>
    </> : <div className="knowledge-layout">
        <aside className="module-panel knowledge-library"><h2>方向目录</h2><input aria-label="搜索方向" placeholder="搜索方向" value={directionQuery} onChange={event => setDirectionQuery(event.target.value)} />
          {['全部方向','技术研发','产品设计','销售与商务','市场与运营','职能与管理', ...new Set(imports.map(item => item.area))].filter(item => item.includes(directionQuery)).map(item =>
            <div key={item} className={area === item ? 'selected' : ''}><ListRow onClick={() => setArea(item)}><span>{item}</span></ListRow></div>)}
        </aside>
        <section>
          <div className="knowledge-toolbar"><Breadcrumb items={[{ title: '知识库' }, { title: area }]} /><div className="filters">
            <input aria-label="搜索专题或资料" placeholder="搜索专题或资料" value={search} onChange={event => setSearch(event.target.value)} />
            <Choice label="方向" value={area} options={['全部方向', ...new Set(catalog.map(item => item.area)), '市场与运营','职能与管理']} onChange={setArea} />
          </div></div>
          {matching.length ? <div className="topic-grid reference-grid">{matching.map(item => <button key={item.title} className="topic-card reference-card" onClick={() => { setTopic(item.title); setDocument('') }}>
            <span className="topic-icon"><BookOpen size={22} /></span><span><strong>{item.title}</strong><small>{item.area}</small></span><footer>{item.docs.length} 份资料 <span>›</span></footer>
          </button>)}</div> : <Empty>没有匹配的专题或资料。</Empty>}
        </section>
      </div> : <>
      <div className="filters module-filters">{['全部', '未完成', '已完成'].map(item => <Button key={item} tone={item === status ? 'primary' : 'quiet'} onClick={() => setStatus(item)}>{item}</Button>)}
        <input aria-label="搜索学习任务" placeholder="搜索学习任务" value={search} onChange={event => setSearch(event.target.value)} />
        <Choice label="学习任务来源" value={source} options={[{ value: '', label: '全部来源' }, ...new Set(tasks.map(item => item.source))]} onChange={setSource} /></div>
      <div className={task ? 'module-columns wide-first' : undefined}>
        <DataTable rows={tasks.filter(item => item.title.includes(search.trim()) && (!source || item.source === source) && (status === '全部' || item.done === (status === '已完成')))} rowKey={item => item.title} columns={[
          { key: 'name', title: '学习任务', cell: item => <button className="text-button" onClick={() => setTaskTitle(item.title)}>{item.title}</button> },
          { key: 'source', title: '来源', cell: item => item.source },
          { key: 'status', title: '状态', cell: item => <span className={`status-label ${item.done ? 'learning-done' : ''}`}>{item.done ? '已完成' : '未完成'}</span> },
          { key: 'next', title: '下一步', cell: item => item.done && item.question ? '用新题复测' : '复习资料' },
        ]} />
        {task && <section className="module-panel learning-detail"><h2>{task.title}</h2><span className="status-label">{task.done ? '已完成' : '未完成'}</span>
          <div><h3>来自哪道题</h3><p>{task.source}</p>{task.question && <p>{task.question}</p>}</div>
          <div><h3>复习资料</h3><p>{task.document}</p></div>
          {task.question && <div><h3>练习目标</h3><p>说明重连起点、重复事件和历史缺口的处理。</p></div>}
          <div className="filters"><Button onClick={() => { setTab('专业资料'); setTopic(catalog.find(item => item.docs.some(doc => doc.title === task.document))?.title ?? ''); setDocument(task.document) }}>复习资料</Button><Button onClick={() => toggle(task.title)}>{task.done ? '标记未完成' : '标记完成'}</Button>
          {task.question && <Button tone="primary" onClick={() => openInterview(task.question)}>用新题复测</Button>}</div>
        </section>}
      </div>
    </>}
  </section>
}

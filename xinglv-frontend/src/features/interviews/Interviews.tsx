import { Tabs } from 'antd'
import { Bot, UserRound } from 'lucide-react'
import { defaultPreferences, InterviewSettings, type InterviewPreferences } from './InterviewSettings'
import type { Resume } from '../resumes/Resumes'
import { useState } from 'react'
import { BookOpen } from 'lucide-react'
import { Button, DataTable, Drawer, Empty, ListRow, PageTitle } from '../../components/ui'
import { sseTitle, type LearningTask } from '../knowledge/Knowledge'

const banks = [
  { title: '前端工程化', area: '前端', questions: ['如何缩短前端构建耗时？', '如何验证构建优化有效？'] },
  { title: 'React 与 TypeScript', area: '前端', questions: ['如何管理 React 中的异步状态？', '如何用 TypeScript 表达状态机？'] },
  { title: 'AI 应用前端', area: 'AI 应用', questions: ['请做一段 60 秒自我介绍。', '介绍一个 AI 应用项目及你的职责。', 'SSE 断线后，如何恢复流式回复并避免重复显示？'] },
  { title: 'Agent 工具调用', area: 'Agent', questions: ['工具调用失败后如何让用户继续操作？'] },
  { title: 'RAG 与知识库', area: 'AI 应用', questions: ['如何验证检索结果能支撑回复？'] },
  { title: '项目深挖与自我介绍', area: '综合', questions: ['请介绍你负责的项目，以及可核对的结果。'] },
]
type Bank = typeof banks[number]
export type Interview = { id: string; title: string; round: string; questions: string[]; answers: string[]; state: '进行中' | '已完成' | '已结束'; updated: string; createdAt?: string; resumeTitle?: string; preferences?: InterviewPreferences; pausedAt?: string }
const retestQuestion = '重连时发现事件 8 后直接收到事件 10，界面应该怎样处理？'

export function Interviews({ records, save, initialTitle, retest, addLearning, openDocument, resumes }: {
  records: Interview[]; save: (record: Interview) => void; initialTitle?: string; retest?: string
  resumes: Resume[]
  addLearning: (task: LearningTask) => void; openDocument: (title: string) => void
}) {
  const [view, setView] = useState(initialTitle || retest ? 'basic' : 'home')
  const [query, setQuery] = useState('')
  const [area, setArea] = useState('全部')
  const [filter, setFilter] = useState('全部')
  const [bank, setBank] = useState<Bank>()
  const [track, setTrack] = useState(banks[2].title)
  const [title, setTitle] = useState(initialTitle || (retest ? 'SSE 同类题复测' : ''))
  const [round, setRound] = useState('专业能力面')
  const [resumeId, setResumeId] = useState('')
  const [preferences, setPreferences] = useState(defaultPreferences)
  const [selected, setSelected] = useState('')
  const [answer, setAnswer] = useState('')
  const [review, setReview] = useState(0)
  const [paused, setPaused] = useState(false)
  const [added, setAdded] = useState(false)
  const current = records.find(item => item.id === selected)
  const go = (next: string) => { setView(next); setQuery(''); setSelected(''); setBank(undefined) }
  const open = (record: Interview) => { setSelected(record.id); setAnswer(''); setReview(0); setPaused(Boolean(record.pausedAt)); setAdded(false); setView(record.state === '进行中' ? 'practice' : 'report') }
  const create = () => {
    const questions = retest ? [retestQuestion] : round === 'HR 面' ? ['你希望下一份工作有哪些成长机会？', '为什么考虑这个职位？'] : round === '综合面' ? banks[5].questions : (banks.find(item => item.title === track) ?? banks[2]).questions
    const record: Interview = { id: crypto.randomUUID(), title: title.trim(), round, questions, answers: [], state: '进行中', updated: new Date().toLocaleString('zh-CN'), createdAt: new Date().toLocaleString('zh-CN'), resumeTitle: resumes.find(item => item.id === resumeId)?.title, preferences }
    save(record); open(record)
  }
  const list = (rows: Interview[], showDetails: boolean) => <DataTable rows={rows} rowKey={item => item.id} columns={[
    { key: 'name', title: '场次', cell: item => <button className="text-button" onClick={() => showDetails ? setSelected(item.id) : open(item)}>{item.title}<small>{item.round}</small></button> },
    { key: 'type', title: '类型', cell: item => <span className="status-label">{item.round}</span> },
    { key: 'progress', title: '作答进度', cell: item => <div className="record-progress">{item.answers.length} / {item.questions.length}<progress aria-label={`${item.title}作答进度`} value={item.answers.length} max={item.questions.length} /></div> },
    { key: 'time', title: '最近更新', cell: item => item.updated },
    { key: 'action', title: '操作', cell: item => <Button onClick={() => open(item)}>{item.state === '进行中' ? '继续面试' : '查看报告'}</Button> },
  ]} />
  const latest = records.find(record => record.state === '进行中')

  return <section className="page module-page">
    {view !== 'home' && <Button tone="quiet" onClick={() => go(view === 'report' ? 'history' : 'home')}>{view === 'report' ? '返回面试记录' : '返回模拟面试'}</Button>}
    {view === 'home' && <>
      <PageTitle title="模拟面试" actions={<div className="filters"><Button onClick={() => go('history')}>我的面试记录</Button><Button tone="primary" onClick={() => { setTitle(''); go('basic') }}>新建面试</Button></div>} />
      {latest && <div className="module-banner"><span>{latest.title} · {latest.round}</span><Button tone="primary" onClick={() => open(latest)}>继续面试</Button></div>}
      <div className="knowledge-toolbar"><h2>面试题库</h2><input aria-label="搜索题库" placeholder="搜索题库" value={query} onChange={event => setQuery(event.target.value)} /></div>
      <Tabs activeKey={area} onChange={setArea} items={['全部', '前端', 'AI 应用', 'Agent', '综合'].map(key => ({ key, label: key }))} />
      <div className="topic-grid reference-grid">{banks.filter(item => (area === '全部' || item.area === area) && (item.title + item.questions.join(' ')).toLowerCase().includes(query.trim().toLowerCase())).map(item => <button key={item.title} className="topic-card reference-card" onClick={() => setBank(item)}>
        <span className="topic-icon"><BookOpen size={22} /></span><span><strong>{item.title}</strong><small>{item.area} · {item.questions[0]}</small></span><footer>共 {item.questions.length} 道题 <span>查看题库 ›</span></footer>
      </button>)}</div>
      {bank && <div className="module-panel bank-preview"><header><h2>{bank.title}</h2><Button onClick={() => setBank(undefined)}>关闭</Button></header><ol className="timeline">{bank.questions.map(question => <li key={question}>{question}</li>)}</ol><Button tone="primary" onClick={() => { setTrack(bank.title); setTitle(bank.title); go('basic') }}>用此题库新建面试</Button></div>}
      <h2 className="section-title">最近面试</h2>{list(records.slice(0, 3), false)}
    </>}
    {view === 'history' && <>
      <PageTitle title="我的面试记录" actions={<Button tone="primary" onClick={() => { setTitle(''); go('basic') }}>新建面试</Button>} />
      <div className="application-filters"><input aria-label="搜索面试记录" placeholder="搜索职位、公司或题库" value={query} onChange={event => setQuery(event.target.value)} /><Tabs activeKey={filter} onChange={setFilter} items={['全部', '进行中', '已完成', '已结束'].map(key => ({ key, label: key }))} /></div>
      <div className={current ? 'module-columns wide-first' : undefined}>
        {list(records.filter(item => (filter === '全部' || item.state === filter) && item.title.includes(query.trim())), true)}
        {current && <Drawer title="场次详情" close={() => setSelected('')}><div className="module-banner"><div><span className="status-label">{current.state}</span><h2>{current.title}</h2><p>{current.round}</p></div></div><p>简历 · {current.resumeTitle ?? '未选择'}</p><p>作答进度 · {current.answers.length} / {current.questions.length}</p><progress aria-label="所选场次进度" value={current.answers.length} max={current.questions.length} />{current.state === '进行中' && <p className="module-banner">下次从第 {current.answers.length + 1} 题继续</p>}<h3>进度时间线</h3><ol className="timeline">
          {current.createdAt && <li>已创建<small>{current.createdAt}</small></li>}
          <li>已作答 {current.answers.length} 题<small>{current.updated}</small></li>
          {current.pausedAt && <li>上次暂停<small>{current.pausedAt}</small></li>}
        </ol><Button onClick={() => open(current)}>{current.state === '进行中' ? '继续面试' : '查看报告'}</Button></Drawer>}
      </div>
    </>}
    {(view === 'basic' || view === 'settings') && <InterviewSettings step={view === 'basic' ? 0 : 1}
      title={title} setTitle={setTitle} track={track} setTrack={setTrack} tracks={banks.map(item => item.title)}
      resumes={resumes} resumeId={resumeId} setResumeId={setResumeId} round={round} setRound={setRound}
      preferences={preferences} setPreferences={setPreferences} next={() => setView('settings')} back={() => setView('basic')} start={create} />}
    {view === 'practice' && current && <>
      <PageTitle title="模拟面试 · 进行中" description={current.title} actions={<div className="filters"><Button onClick={() => { setPaused(!paused); save({ ...current, pausedAt: paused ? undefined : new Date().toLocaleString('zh-CN') }) }}>{paused ? '继续' : '暂停'}</Button><Button onClick={() => { const finished = { ...current, state: '已结束' as const, updated: new Date().toLocaleString('zh-CN') }; save(finished); open(finished) }}>结束面试</Button></div>} />
      <div className="practice-layout"><section className="practice-thread">
        {current.answers.map((item, index) => <div className="practice-turn" key={index}><p className="practice-question"><Bot size={20} /> <span>{current.questions[index]}</span></p><p className="practice-answer"><span>{item}</span> <UserRound size={20} /></p></div>)}
        <p className="practice-question"><Bot size={20} /> <span>{current.questions[current.answers.length]}</span></p>
        <form className="dialog-form practice-editor" onSubmit={event => {
          event.preventDefault()
          if (paused || !answer.trim()) return
          const answers = [...current.answers, answer.trim()]
          const record: Interview = { ...current, answers, state: answers.length === current.questions.length ? '已完成' : '进行中', updated: new Date().toLocaleString('zh-CN') }
          save(record); setAnswer('')
          if (record.state === '已完成') open(record)
        }}><label>文字作答<textarea aria-label="文字作答" rows={4} disabled={paused} value={answer} onChange={event => setAnswer(event.target.value)} /></label><Button tone="primary" type="submit" disabled={paused || !answer.trim()}>提交回答</Button></form>
      </section><aside className="module-panel"><h2>答题进度</h2><progress aria-label="答题进度" value={current.answers.length} max={current.questions.length} /><ol className="timeline">{current.questions.map((question, index) => <li key={index} className={index === current.answers.length ? 'current-question' : undefined}><span>{index + 1}. {index <= current.answers.length ? question : ''}</span><small className="status-label">{index < current.answers.length ? '已答' : index === current.answers.length ? '当前' : '待答'}</small></li>)}</ol></aside></div>
    </>}
    {view === 'report' && current && <>
      <PageTitle title="面试报告" description={`${current.title} · 已答 ${current.answers.length} / ${current.questions.length} 题`} />
      <div className="module-columns narrow-first"><section className="module-panel"><h2>逐题复盘</h2>{current.answers.map((_, index) => <ListRow key={index} onClick={() => { setReview(index); setAdded(false) }}><span>{current.questions[index]}</span></ListRow>)}</section>
        <article className="module-panel">{current.answers[review] ? <>
          <h2>{current.questions[review]}</h2><h3>你的回答</h3><p className="preserve-lines">{current.answers[review]}</p>
          <h3>复盘要点</h3><p>{current.questions[review].includes('SSE') || current.questions[review].includes('事件 8') ? '检查回答是否覆盖续接游标、事件去重与缺口回补。' : '检查回答是否清楚交代背景、个人贡献及结果。'}</p>
          {(current.questions[review].includes('SSE') || current.questions[review].includes('事件 8')) && <div className="filters"><Button onClick={() => openDocument(sseTitle)}>查看复习资料</Button><Button tone="primary" disabled={added} onClick={() => { addLearning({ title: 'SSE 去重与缺口回补', source: current.title, document: sseTitle, done: false, question: current.questions[review] }); setAdded(true) }}>{added ? '已加入' : '加入学习清单'}</Button></div>}
        </> : <Empty>这场面试没有可复盘的回答。</Empty>}</article>
      </div>
    </>}
  </section>
}

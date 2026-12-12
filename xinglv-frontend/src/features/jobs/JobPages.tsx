import { useEffect, useState } from 'react'
import { Button, DataTable, Drawer, Empty, ListRow, Modal, PageTitle } from '../../components/ui'
import { applicationStates, jobs, salary, type Application, type ApplicationState, type Job } from './data'
import { JobResultCard } from './Jobs'
import { Choice } from '../../components/Select'
import { FileText, TrainFront, Pin } from 'lucide-react'
import { Checkbox, Progress, Tabs } from 'antd'

import type { Resume } from '../resumes/Resumes'

const terms = ['React', 'TypeScript', 'SSE', 'Agent', 'RAG', '组件', '性能', '流式']

const companySamples: Record<string, Record<string, string>> = {
  xinghe: { 企业规模: '100–499 人', 融资阶段: 'B 轮', 融资时间: '2025', 融资金额: '' },
  zhiyuan: { 企业规模: '50–99 人', 融资阶段: 'A 轮', 融资时间: '2024', 融资金额: '' },
  agent: { 企业规模: '100–499 人', 融资阶段: 'B 轮', 融资时间: '2025', 融资金额: '' },
  frontend: { 企业规模: '50–99 人', 融资阶段: 'A 轮', 融资时间: '2024', 融资金额: '' },
}

function ScreeningProgress({ rows, classify, close }: {
  rows: Job[]; classify: (job: Job) => string; close: () => void
}) {
  const [results, setResults] = useState<{ job: Job; outcome: string }[]>([])
  const [status, setStatus] = useState<'running' | 'paused' | 'stopped'>('running')
  const complete = results.length === rows.length
  const next = rows[results.length]
  useEffect(() => {
    if (!next || status !== 'running') return
    const timer = window.setTimeout(() => setResults(previous => [...previous, { job: next, outcome: classify(next) }]), 650)
    return () => window.clearTimeout(timer)
  }, [next, status, classify])
  return <Modal title="本地筛选进度" close={close}>
    <p>{complete ? '已完成' : status === 'stopped' ? '已停止' : status === 'paused' ? '已暂停' : `正在核对 · ${next.title}`}</p>
    <p>已筛选 {results.length} / {rows.length} · {Math.round(100 * results.length / rows.length)}%</p>
    <Progress percent={Math.round(100 * results.length / rows.length)} />
    <div className="filters module-filters">{['符合', '待确认', '不符合'].map(outcome => <span className="status-label" key={outcome}>{outcome} {results.filter(item => item.outcome === outcome).length}</span>)}</div>
    <DataTable rows={results} rowKey={item => item.job.id} columns={[
      { key: 'job', title: '职位', cell: item => item.job.title },
      { key: 'result', title: '筛选结果', cell: item => item.outcome },
    ]} empty="等待首条结果。" />
    <div className="filters module-filters">{complete || status === 'stopped' ? <Button onClick={close}>关闭</Button> : <>
      <Button tone="primary" onClick={() => setStatus(status === 'paused' ? 'running' : 'paused')}>{status === 'paused' ? '继续筛选' : '暂停筛选'}</Button>
      <Button onClick={() => setStatus('stopped')}>停止本次筛选</Button>
    </>}</div>
  </Modal>
}

export function Discover({ applications, add, resumes, initialJobId, commuteJob }: {
  applications: Application[]; add: (job: Job) => void; resumes: Resume[]; initialJobId?: string; commuteJob: (job: Job) => void
}) {
  const [query, setQuery] = useState(initialJobId ? jobs.find(item => item.id === initialJobId)?.title ?? '' : '')
  const [city, setCity] = useState('')
  const [minimum, setMinimum] = useState('')
  const [commute, setCommute] = useState('')
  const [unknown, setUnknown] = useState(true)
  const [more, setMore] = useState(false)
  const [sort, setSort] = useState('最近更新')
  const [selected, setSelected] = useState(initialJobId ?? '')
  const [task, setTask] = useState<{ job: Job; kind: 'match' | 'prepare'; step: 'job' | 'resume' }>()
  const [resumeId, setResumeId] = useState('')
  const [evaluation, setEvaluation] = useState<{ jobId: string; resume: Resume; terms: string[] }>()
  const selectedResume = resumes.find(item => item.id === resumeId)
  const startTask = (job: Job, kind: 'match' | 'prepare') => {
    setResumeId('')
    setTask({ job, kind, step: 'job' })
  }
  const [moreFilters, setMoreFilters] = useState<Record<string, string>>({})
  const [applied, setApplied] = useState<Record<string, string>>({})
  const [screening, setScreening] = useState<((job: Job) => string)>()
  const classify = (job: Job) => {
    if (city && job.city !== city) return '不符合'
    if (minimum && job.max < Number(minimum)) return '不符合'
    if (commute && job.commute !== null && job.commute > Number(commute)) return '不符合'
    let uncertain = Boolean((minimum && job.min < Number(minimum)) || (commute && job.commute === null))
    for (const [field, expected] of Object.entries(applied)) {
      if (!expected.trim()) continue
      const value = companySamples[job.id]?.[field]
      if (!value) uncertain = true
      else if (!value.toLowerCase().includes(expected.trim().toLowerCase())) return '不符合'
    }
    return uncertain ? '待确认' : '符合'
  }
  const candidates = jobs.filter(job => [job.company, job.title, job.description].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  const rows = candidates.filter(job => {
    const outcome = classify(job)
    return outcome === '符合' || (unknown && outcome === '待确认')
  })
  if (sort === '最近更新') rows.sort((a, b) => Number(b.updated === '今天') - Number(a.updated === '今天'))
  const job = rows.find(row => row.id === selected)
  const currentEvaluation = evaluation?.jobId === job?.id && resumes.some(item => item === evaluation?.resume) ? evaluation : undefined
  return <section className="page module-page">
    <PageTitle title="发现职位" actions={<div className="filters"><Button disabled={!candidates.length} onClick={() => setScreening(() => classify)}>查看筛选进度</Button><a className="button" href="?recruiting">招聘侧栏预览</a></div>} />
    <div className="filters discover-filters module-filters">
      <input aria-label="搜索职位" placeholder="搜索职位、公司或技能" value={query} onChange={event => setQuery(event.target.value)} />
      <Choice label="城市" value={city} options={[{ value: '', label: '全部城市' }, ...new Set(jobs.map(job => job.city))]} onChange={setCity} />
      <Choice label="月薪下限" value={minimum} options={[{ value: '', label: '不限月薪' }, ...['15','18','20','25','30','35','40'].map(value => ({ value, label: `月薪 ≥ ${value}K` }))]} onChange={setMinimum} />
      <Choice label="通勤上限" value={commute} options={[{ value: '', label: '不限通勤' }, ...['30','35','45','60','90'].map(value => ({ value, label: `通勤 ≤ ${value} 分钟` }))]} onChange={setCommute} />
      <Button aria-expanded={more} onClick={() => setMore(value => !value)}>更多筛选{Object.values(applied).some(Boolean) ? ` · ${Object.values(applied).filter(Boolean).length}` : ''}</Button>
    </div>
    <div className={more ? 'discover-layout discover-expanded' : 'discover-layout'}>
      <section className="discover-pane">
        <header><h2>职位列表 <small>{rows.length} 个示例职位</small></h2><Choice label="职位排序" value={sort} options={['最近更新','默认排序']} onChange={setSort} /></header>
        {rows.length ? rows.map(row => <button key={row.id} type="button" className={`job-result ${job?.id === row.id ? 'selected' : ''}`}
          aria-pressed={job?.id === row.id} onClick={() => setSelected(row.id)}><span className="job-result-icon"><FileText size={20} /></span>
          <span><strong>{row.title}</strong><small>{row.company} · {row.city}{row.district}</small></span>
          <span><strong>{salary(row)}</strong><small><TrainFront size={13} /> {row.commute === null ? '待确认' : `约 ${row.commute} 分钟`}</small></span>
</button>) : <Empty>没有符合条件的职位。</Empty>}
      </section>
      {!job && <section className="discover-pane"><Empty>搜索并选择一个岗位查看详情。</Empty></section>}
      {job && <section className="discover-pane job-overview"><header><div><h2>职位详情</h2></div>
        <div className="filters"><Button tone="primary" onClick={() => startTask(job, 'prepare')}>准备投递</Button><Button disabled={applications.some(item => item.jobId === job.id)} onClick={() => add(job)}>{applications.some(item => item.jobId === job.id) ? '已加入待投' : '＋ 加入待投'}</Button></div>
      </header>
        <JobResultCard job={job} commute={() => commuteJob(job)}/>
        <dl className="job-metrics">{[['月薪', salary(job)], ['单程通勤', job.commute === null ? '待确认' : `约 ${job.commute} 分钟`], ['招聘者活跃', '待确认'], ['历史回复率', '暂无样本']].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        <section><h3>职位描述</h3><ul>{job.description.split('。').filter(Boolean).map(line => <li key={line}>{line}。</li>)}</ul></section>
        <section><header><h3>岗位匹配</h3><Button onClick={() => startTask(job, 'match')}>选择简历评估</Button></header>
        {currentEvaluation ? <p>本地关键词对照 · {currentEvaluation.resume.title}。{currentEvaluation.terms.length ? `共同术语：${currentEvaluation.terms.join('、')}` : '未发现预设的共同术语，建议手动核对。'}</p>
          : <p className="muted">确认岗位并选择已保存的简历后可评估。</p>}
        {minimum && job.min < Number(minimum) && <p className="muted">薪资区间跨过下限，需要核对。</p>}</section>
      </section>}
      {more && <section className="discover-pane advanced-filters"><header><h2>更多筛选</h2><Button onClick={() => setMore(false)}>关闭</Button></header>
        <form className="dialog-form" onSubmit={event => { event.preventDefault(); setApplied(moreFilters); setMore(false) }}>
          <div className="status-label">前端转 AI 应用</div><h3>公司与团队</h3>
          {Object.entries({ 企业规模: ['50–99 人','100–499 人'], 融资阶段: ['A 轮','B 轮'], 融资时间: ['2025','2024'], 融资金额: ['千万级','亿元级'] }).map(([label, options]) =>
            <div className="advanced-filter-row" key={label}><span>{label}</span><Choice label={label} value={moreFilters[label] ?? ''}
              options={[{ value: '', label: '不限' }, ...options]} onChange={value => setMoreFilters({ ...moreFilters, [label]: value })} /></div>)}
          <Checkbox checked={unknown} onChange={event => setUnknown(event.target.checked)}>保留信息待确认</Checkbox>
          <footer><Button onClick={() => { setMoreFilters({}); setApplied({}); setUnknown(true) }}>重置</Button><Button tone="primary" type="submit">应用筛选</Button></footer>
        </form>
      </section>}
    </div>
    {task && <Modal title={task.kind === 'match' ? '岗位匹配' : '准备投递'} close={() => setTask(undefined)}>
      <div className="dialog-form"><p>{task.job.title} · {task.job.company}</p><p className="muted">来源：本地示例职位</p>
        {task.step === 'job' ? <footer><Button onClick={() => setTask(undefined)}>取消</Button>
          <Button tone="primary" onClick={() => setTask({ ...task, step: 'resume' })}>确认岗位</Button></footer> : <>
          {resumes.length ? <Choice label="选择简历" value={resumeId} options={[{ value: '', label: '请选择已保存的简历' }, ...resumes.map(item => ({ value: item.id, label: item.title }))]} onChange={setResumeId} /> : <Empty>简历库暂无已保存的简历。</Empty>}
          <footer><Button onClick={() => setTask({ ...task, step: 'job' })}>上一步</Button>
          {task.kind === 'match' ? <Button tone="primary" disabled={!selectedResume} onClick={() => {
            if (!selectedResume) return
            const jd = task.job.description.toLowerCase()
            const body = selectedResume.body.toLowerCase()
            setEvaluation({ jobId: task.job.id, resume: selectedResume, terms: terms.filter(term => jd.includes(term.toLowerCase()) && body.includes(term.toLowerCase())) })
            setTask(undefined)
          }}>确认评估</Button> : selectedResume && <a className="button" download={`${selectedResume.title}.txt`} href={`data:text/plain;charset=utf-8,${encodeURIComponent(selectedResume.body)}`}>下载所选简历</a>}
          </footer>
          {task.kind === 'prepare' && <p className="muted">实际投递由你在招聘平台完成。</p>}
        </>}
      </div>
    </Modal>}
    {screening && <ScreeningProgress rows={candidates} classify={screening} close={() => setScreening(undefined)} />}
  </section>
}

export function Applications({ entries, update, discover, prepare }: {
  entries: Application[]; update: (entry: Application) => void; discover: () => void; prepare: (job: Job) => void
}) {
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('全部')
  const [selected, setSelected] = useState('')
  const [note, setNote] = useState('')
  const rows = entries.flatMap(entry => {
    const job = jobs.find(job => job.id === entry.jobId)
    return job && (filter === '全部' || filter === entry.status) && `${job.title} ${job.company}`.includes(search.trim()) ? [{ entry, job }] : []
  })
  const current = rows.find(row => row.job.id === selected)
  return <section className="page module-page">
    <PageTitle title="我的职位" actions={<Button tone="primary" onClick={discover}>添加职位</Button>} />
    <div className="application-filters"><input aria-label="搜索跟进职位" placeholder="搜索公司、职位" value={search} onChange={event => setSearch(event.target.value)} />
      <Tabs activeKey={filter} onChange={setFilter} items={['全部', ...applicationStates].map(state => ({ key: state, label: state }))} /></div>
    <div className={current ? 'module-columns wide-first' : undefined}>
      <DataTable rows={rows} rowKey={row => row.entry.jobId} columns={[
        { key: 'pin', title: '', cell: () => <Pin size={14} aria-hidden /> },
        { key: 'job', title: '职位', cell: ({ job }) => <button className="text-button" onClick={() => { setSelected(job.id); setNote('') }}>{job.title}<small>{job.company} · {job.city}</small></button> },
        { key: 'state', title: '状态', cell: ({ entry }) => <span className="status-label">{entry.status}</span> },
        { key: 'next', title: '下一步', cell: ({ entry }) => entry.next || '待安排' },
        { key: 'updated', title: '更新', cell: ({ entry }) => entry.events?.at(-1)?.time ?? '—' },
      ]} />
      {current && <Drawer title="职位跟进" close={() => setSelected('')}><div className="followup-heading"><div><h2>{current.job.title}</h2><p className="muted">{current.job.company} · {current.job.city}</p></div><span className="status-label">{current.entry.status}</span></div>
        <div className="field-label">当前状态<Choice label="当前状态" value={current.entry.status} options={applicationStates} onChange={value => {
          const status = value as ApplicationState
          update({ ...current.entry, status, events: [...current.entry.events ?? [], { text: status, time: new Date().toLocaleString('zh-CN') }] })
        }} /></div>
        {current.entry.status === '已约面' && <div className="module-banner"><span>{current.entry.next || '面试时间待确认'}</span><Button tone="primary" onClick={() => prepare(current.job)}>准备面试</Button></div>}
        <h3>跟进记录</h3>
        <ol className="timeline">{current.entry.events?.map((event, index) => <li key={index}>{event.text}<small>{event.time}</small></li>)}</ol>
        <form className="dialog-form" onSubmit={event => {
          event.preventDefault()
          if (!note.trim()) return
          update({ ...current.entry, next: note.trim(), events: [...current.entry.events ?? [], { text: note.trim(), time: new Date().toLocaleString('zh-CN') }] })
          setNote('')
        }}><input aria-label="下一步" placeholder="输入下一步或跟进记录" value={note} onChange={event => setNote(event.target.value)} /><Button type="submit" disabled={!note.trim()}>保存跟进</Button></form>
      </Drawer>}
    </div>
  </section>
}

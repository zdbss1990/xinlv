import { useEffect, useState } from 'react'
import { Button, Input, Modal, Progress, Tabs, Tag } from 'antd'
import { Brand } from '../../components/ui'
import { jobs, salary, type Application, type Job } from './data'
import { useLocalState } from '../../lib/storage'

const sampleJobs = jobs.filter(job => ['xinghe','zhiyuan','yunce','lingjing','zhilian','qiming'].includes(job.id))
const greeting = '您好，我有 React 和流式对话项目经验，想了解这个岗位的具体职责。'

export function RecruitingPreview() {
  const [job, setJob] = useState<Job>(sampleJobs[0])
  const [tab, setTab] = useState('当前职位')
  const [draft, setDraft] = useState(greeting)
  const [status, setStatus] = useState('')
  const [applications, setApplications] = useLocalState<Application[]>('recruiting-preview-applications', [])
  const [run, setRun] = useState<'running' | 'paused' | 'stopped' | 'idle'>('idle')
  const [count, setCount] = useState(0)
  const [overlay, setOverlay] = useState(false)
  const [pending, setPending] = useState<Job>()
  const results = sampleJobs.slice(0, count).map(item => ({ item, verdict: item.commute === null ? '待确认' : item.commute > 45 || item.max < 25 ? '不符合' : item.min < 25 ? '待确认' : '符合' }))
  const progress = Math.round(count / sampleJobs.length * 100)
  const active = run === 'running' || run === 'paused'
  const controls = <div className="filters"><Button type="primary" onClick={() => setRun(run === 'paused' ? 'running' : 'paused')}>{run === 'paused' ? '继续筛选' : '暂停筛选'}</Button>
    <Button danger onClick={() => { setRun('stopped'); setOverlay(false) }}>停止本次筛选</Button></div>
  useEffect(() => {
    if (run !== 'running') return
    if (count === sampleJobs.length) {
      setRun('stopped')
      setOverlay(false)
      return
    }
    const timer = window.setTimeout(() => setCount(value => value + 1), 650)
    return () => window.clearTimeout(timer)
  }, [run, count])
  const copy = async () => {
    try { await navigator.clipboard.writeText(draft); setStatus('草稿已复制。') }
    catch { setStatus('无法访问剪贴板，请手动复制。') }
  }
  return <main className="recruiting-preview">
    <section className="recruiting-main"><header><a href={location.pathname}>返回行履</a><h1>招聘页面 · 本地预览</h1></header>
      <div className="discover-layout"><section className="discover-pane"><h2>职位搜索</h2>{sampleJobs.map(item =>
        <button type="button" className={`job-result ${item.id === job.id ? 'selected' : ''}`} key={item.id} onClick={() => { setJob(item); setTab('当前职位'); setStatus('') }}><strong>{item.title}</strong><small>{salary(item)}</small></button>)}</section>
        <section className="discover-pane job-overview"><header><div><h2>{job.title} · {job.company}</h2><p>{job.city} · {job.district}</p></div><strong>{salary(job)}</strong></header><section><h3>职位描述</h3><p>{job.description}</p></section></section>
      </div>
    </section>
    <aside className="recruiting-side"><header><Brand /><span>求职助手</span><small>本地示例</small></header>
      <Tabs activeKey={tab} onChange={setTab} items={['当前职位','本页采集','待投清单','打招呼'].map(key => ({ key, label: key }))} />
      {tab === '当前职位' && <><h2>{job.title}</h2><p>{job.company} · {job.city}{job.district}</p><strong>{salary(job)}</strong>
        <dl className="job-metrics">{[['通勤', `约 ${job.commute} 分钟`], ['HR 活跃','待确认'], ['回复率','暂无样本']].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        <h3>匹配依据</h3><p>{job.id === 'xinghe' ? '示例：React、TypeScript、SSE；RAG 项目经验待核对。' : '待核对简历中的相关项目经验。'}</p></>}
      {tab === '本页采集' && <><h2>筛选进度</h2><strong className="screening-count">{count} / {sampleJobs.length}</strong><Progress percent={progress} />
        <p>{['符合','待确认','不符合'].map(verdict => <Tag key={verdict}>{verdict} {results.filter(result => result.verdict === verdict).length}</Tag>)}</p>
        {active && <p className="module-banner">{run === 'paused' ? '已暂停' : '正在核对'} · {sampleJobs[count]?.title ?? '汇总结果'}</p>}
        <h3>已筛选结果</h3>{results.map(({ item, verdict }) => <p className="recruiting-item" key={item.id}>{item.title}<Tag color={verdict === '符合' ? 'green' : 'blue'}>{verdict}</Tag></p>)}
        {active && controls}</>}
      {tab === '待投清单' && <>{applications.filter(entry => entry.status === '待投递').map(entry => <p className="recruiting-item" key={entry.jobId}>{jobs.find(item => item.id === entry.jobId)?.title ?? entry.jobId}</p>)}</>}
      {(tab === '当前职位' || tab === '打招呼') && <><h3>打招呼草稿</h3><Input.TextArea rows={3} value={draft} onChange={event => setDraft(event.target.value)} />
        <Button type="link" onClick={() => void copy()}>复制草稿</Button>{status && <p role="status">{status}</p>}</>}
      <footer><Button onClick={() => { setTab('本页采集'); setOverlay(true); if (!active) { setCount(0); setRun('running') } }}>筛选本页</Button>
        <Button type="primary" disabled={applications.some(item => item.jobId === job.id)} onClick={() => setPending(job)}>加入待投</Button></footer>
    </aside>
    <Modal open={Boolean(pending)} title="确认加入待投" okText="确认加入" cancelText="取消" onCancel={() => setPending(undefined)}
      onOk={() => {
        if (!pending) return
        setApplications(current => current.some(item => item.jobId === pending.id) ? current : [...current, { jobId: pending.id, status: '待投递', next: '' }])
        setPending(undefined)
      }}><p>{pending?.title} · {pending?.company}</p><p>确认后加入行履的待投清单。</p></Modal>
    <Modal open={overlay && active} title="正在筛选岗位" footer={null} onCancel={() => setOverlay(false)}><p>已筛选 {count} / 目标 {sampleJobs.length}</p><Progress percent={progress} />{controls}</Modal>
  </main>
}

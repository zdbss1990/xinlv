import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { BookOpen, BriefcaseBusiness, ClipboardList, Compass, FileText, Headphones, House, MessageSquare, Plus } from 'lucide-react'
import { Brand, Button, Drawer, IconButton, Modal } from '../components/ui'
import { useLocalState } from '../lib/storage'
import { Composer, Conversation } from '../features/chat/Chat'
import { createRun, defaultSlots, initialSessions, transition, type RunAction, type Session, type Skill } from '../features/chat/conversation'
import { type Application, type Job } from '../features/jobs/data'
import { JobDetails, Queue } from '../features/jobs/Jobs'
import { readResume, type ResumePageProgress } from '../features/resumes/readResume'
import { ImportedResumePreview, ResumeDrawer, ResumeDrawerResizeHandle, type ImportedResume } from '../features/resumes/ResumeDrawer'
import { Resumes, exampleResumes, type Resume } from '../features/resumes/Resumes'
import { Applications, Discover } from '../features/jobs/JobPages'
import { Interviews, type Interview } from '../features/interviews/Interviews'
import { Knowledge, type LearningTask } from '../features/knowledge/Knowledge'
import { defaultProfile, ModelDialog } from '../features/models/ModelDialog'

const menu = [
  ['workspace', '工作台', House],
  ['resumes', '简历', FileText],
  ['discover', '发现职位', Compass],
  ['applications', '我的职位', BriefcaseBusiness],
  ['interviews', '模拟面试', Headphones],
  ['knowledge', '知识库', BookOpen],
] as const
type Page = typeof menu[number][0]
const restoreSessions = (saved: Session[]) => {
  if (!Array.isArray(saved) || !saved.length) return initialSessions
  return saved.map(session => session.run ? { ...session, run: { ...session.run, status: 'paused' as const } } : session)
}

export function App() {
  const [sessions, setSessions, storageError] = useLocalState('sessions', initialSessions, restoreSessions)
  const [selected, setSelected] = useLocalState('active-session', initialSessions[0].id)
  const [applications, setApplications] = useLocalState<Application[]>('applications', [])
  const [profile, setProfile] = useLocalState('model', defaultProfile)
  const [page, setPage] = useState<Page>('workspace')
  const [drawer, setDrawer] = useState<'queue' | 'resume' | null>(null)
  const [resumeDrawerWidth, setResumeDrawerWidth] = useState<number>()
  const [resumes, setResumes] = useLocalState('resumes', exampleResumes)
  const [resumeDraft, setResumeDraft] = useState<Resume>()
  const [importedResume, setImportedResume] = useState<ImportedResume>()
  const [resumeImport, setResumeImport] = useState<{
    fileName: string
    result: { status: 'reading'; progress?: ResumePageProgress } | { status: 'failed'; message: string }
  }>()
  const resumeFile = useRef<HTMLInputElement>(null)
  const importGeneration = useRef(0)
  const [records, setRecords] = useLocalState<Interview[]>('interviews', [])
  const [tasks, setTasks] = useLocalState<LearningTask[]>('learning', [])
  const [interviewTitle, setInterviewTitle] = useState<string>()
  const [retest, setRetest] = useState<string>()
  const [document, setDocument] = useState<string>()
  const [pendingApplication, setPendingApplication] = useState<Job>()
  const [discoveryJob, setDiscoveryJob] = useState<string>()
  const [job, setJob] = useState<Job>()
  const [modelOpen, setModelOpen] = useState(false)
  const [skill, setSkill] = useState<Skill>('岗位筛选')
  const [slots, setSlots] = useState(defaultSlots)
  const session = sessions.find(item => item.id === selected) ?? sessions[0]
  const activeRuns = sessions.some(item => item.run?.status === 'running')
  const queued = applications.filter(item => item.status === '待投递').length

  useEffect(() => {
    if (!activeRuns) return
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const timer = window.setInterval(() => {
      setSessions(current => current.map(item => item.run?.status === 'running' ? transition(item, 'tick', reducedMotion ? 35 : 1) : item))
    }, reducedMotion ? 220 : 52)
    return () => window.clearInterval(timer)
  }, [activeRuns, setSessions])

  const navigate = (nextPage: Page) => {
    importGeneration.current++
    setResumeImport(undefined)
    setDrawer(null)
    setResumeDraft(undefined)
    setDiscoveryJob(undefined)
    setInterviewTitle(undefined)
    setRetest(undefined)
    setDocument(undefined)
    setPage(nextPage)
  }
  const importResume = () => resumeFile.current?.click()
  const editImportedResume = async (file: File) => {
    const generation = ++importGeneration.current
    setResumeImport({ fileName: file.name, result: { status: 'reading' } })
    try {
      const body = await readResume(file, progress => {
        if (generation === importGeneration.current) {
          setResumeImport({ fileName: file.name, result: { status: 'reading', progress } })
        }
      })
      if (generation !== importGeneration.current) return
      const resume = { id: crypto.randomUUID(), title: file.name.replace(/\.[^.]+$/, '') || file.name, body }
      setResumeImport(undefined)
      if (page === 'workspace') {
        setImportedResume({ fileName: file.name, resume })
        setDrawer('resume')
      } else {
        navigate('resumes')
        setResumeDraft(resume)
      }
    } catch (error) {
      if (generation === importGeneration.current) {
        setResumeImport({
          fileName: file.name,
          result: { status: 'failed', message: error instanceof Error ? error.message : '读取失败，请重试。' },
        })
      }
    }
  }
  const saveResume = (resume: Resume) => setResumes(current => current.some(item => item.id === resume.id)
    ? current.map(item => item.id === resume.id ? resume : item) : [...current, resume])
  const addLearning = (task: LearningTask) => setTasks(current => current.some(item => item.title === task.title) ? current : [...current, task])
  const selectSession = (id: string) => {
    setSlots(defaultSlots)
    setSelected(id)
    importGeneration.current++
    setResumeImport(undefined)
    setPage('workspace')
  }
  const newSession = () => {
    const id = crypto.randomUUID()
    setSessions(current => [{ id, title: '新对话', messages: [] }, ...current])
    selectSession(id)
  }
  const control = (action: RunAction) => setSessions(current =>
    current.map(item => item.id === session.id ? transition(item, action) : item),
  )
  const send = (text: string, attachments: string[]) => {
    const id = crypto.randomUUID()
    setSessions(current => current.map(item => {
      if (item.id !== session.id || item.run) return item
      return {
        ...item,
        title: item.messages.length ? item.title : text.slice(0, 24),
        messages: [...item.messages, { id, role: 'user', text, attachments }],
        run: createRun(crypto.randomUUID(), skill, text, { ...slots, city: slots.city.trim() }),
      }
    }))
  }
  const toggle = (target: 'queue' | 'resume') => setDrawer(current => current === target ? null : target)
  const add = setPendingApplication
  const confirmApplication = (selectedJob: Job) => setApplications(current => current.some(item => item.jobId === selectedJob.id)
    ? current : [...current, {jobId: selectedJob.id, status: '待投递', next: ''}])

  const resumeImportStatus = resumeImport && <div className="resume-import-status">
    <FileText size={18} aria-hidden="true" />
    <div className="min-w-0 flex-1">
      <div className="truncate font-medium" title={resumeImport.fileName}>{resumeImport.fileName}</div>
      {resumeImport.result.status === 'reading' ? <>
        <div role="status">{resumeImport.result.progress
          ? `正在解析 PDF · ${resumeImport.result.progress.completed} / ${resumeImport.result.progress.total} 页`
          : '正在读取简历…'}</div>
        <progress aria-label="简历读取进度" max={resumeImport.result.progress?.total} value={resumeImport.result.progress?.completed} />
      </> : <div role="alert">{resumeImport.result.message}</div>}
    </div>
    {resumeImport.result.status === 'failed' && <Button tone="quiet" onClick={() => setResumeImport(undefined)}>关闭</Button>}
  </div>

  return <div className="app-shell grid h-dvh overflow-hidden">
    <aside className="sidebar flex min-h-0 flex-col">
      <div className="sidebar-brand"><Brand /></div>
      <nav aria-label="主导航">{menu.map(([id, label, Icon]) => <button type="button"
        className={`nav-item ${page === id ? 'selected' : ''}`} aria-current={page === id ? 'page' : undefined}
        key={id} onClick={() => navigate(id)}><Icon size={17} />{label}</button>)}</nav>
      <div className="history">
        <header><span>最近对话</span><IconButton label="新建对话" onClick={newSession}><Plus size={16} /></IconButton></header>
        {sessions.map(item => <button type="button" className={`history-item ${page === 'workspace' && session.id === item.id ? 'selected' : ''}`}
          title={item.title} key={item.id} onClick={() => selectSession(item.id)}><MessageSquare size={15} /><span>{item.title}</span>{item.run && <i aria-label={item.run.status === 'paused' ? '已暂停' : '运行中'} />}</button>)}
      </div>
    </aside>
    <main className="workspace flex min-h-0 min-w-0 flex-col">
      <header className="topbar flex items-center justify-end gap-3">
        <Button tone="quiet" aria-expanded={drawer === 'resume'} onClick={() => toggle('resume')}><FileText size={17} />我的简历</Button>
        <span className="top-separator" aria-hidden="true" />
        <Button tone="quiet" aria-expanded={drawer === 'queue'} onClick={() => toggle('queue')}><ClipboardList size={17} />待投清单<span className="count">{queued}</span></Button>
      </header>
      <input hidden ref={resumeFile} aria-label="选择简历文件" type="file" accept=".txt,.md,.pdf,text/plain,text/markdown,application/pdf" onChange={event => {
        const file = event.currentTarget.files?.[0]
        event.currentTarget.value = ''
        if (file) void editImportedResume(file)
      }} />
      {storageError && <p className="storage-alert" role="status">本机存储不可用，刷新后可能丢失更改。</p>}
      <div className={`workspace-body ${drawer ? 'with-drawer' : ''} ${drawer === 'resume' ? 'with-resume-drawer' : ''}`}
        style={resumeDrawerWidth === undefined ? undefined : { '--preferred-resume-width': `${resumeDrawerWidth}px` } as CSSProperties}>
        {page === 'workspace' ? <div className="chat-layout flex min-h-0 min-w-0 flex-col">
          <Conversation key={session.id} session={session} openJob={setJob} />
          <Composer key={session.id} skill={skill} setSkill={setSkill} slots={slots} setSlots={setSlots}
            model={profile.provider} importResume={importResume} resumeImportStatus={resumeImportStatus} openModel={() => setModelOpen(true)} run={session.run} send={send}
            pause={() => control('pause')} resume={() => control('resume')} stop={() => control('stop')} />
        </div> : page === 'discover' ? <Discover applications={applications} add={add} resumes={resumes} initialJobId={discoveryJob} />
          : page === 'applications' ? <Applications entries={applications}
            update={entry => setApplications(current => current.map(item => item.jobId === entry.jobId ? entry : item))}
            discover={() => navigate('discover')} prepare={job => { navigate('interviews'); setInterviewTitle(job.title) }} />
          : page === 'resumes' ? <Resumes key={resumeDraft?.id ?? 'library'} initialDraft={resumeDraft} importResume={importResume} importStatus={drawer !== 'resume' ? resumeImportStatus : undefined} resumes={resumes} remove={id => setResumes(current => current.filter(item => item.id !== id))} save={saveResume} />
          : page === 'interviews' ? <Interviews key={interviewTitle ?? retest ?? 'interviews'} records={records} resumes={resumes} initialTitle={interviewTitle} retest={retest}
            save={record => setRecords(current => [record, ...current.filter(item => item.id !== record.id)])}
            addLearning={addLearning} openDocument={title => { navigate('knowledge'); setDocument(title) }} />
          : <Knowledge key={document ?? 'knowledge'} tasks={tasks} add={addLearning} initialDocument={document}
            toggle={title => setTasks(current => current.map(item => item.title === title ? { ...item, done: !item.done } : item))}
            openInterview={question => { navigate('interviews'); setRetest(question) }} />}
        {drawer && <Drawer title={drawer === 'queue' ? '待投清单' : '我的简历'} close={() => setDrawer(null)}
          resizeHandle={drawer === 'resume' && <ResumeDrawerResizeHandle resize={setResumeDrawerWidth} />}>
          {drawer === 'queue' ? <Queue applications={applications} open={setJob} /> :
            <>
              {page !== 'workspace' && resumeImportStatus}
              {importedResume && <ImportedResumePreview key={importedResume.resume.id} draft={importedResume}
                discard={() => setImportedResume(undefined)}
                save={resume => {
                  saveResume(resume)
                  setImportedResume(undefined)
                }} />}
              <ResumeDrawer importResume={importResume} resumes={resumes} openModule={() => navigate('resumes')} />
            </>}
        </Drawer>}
      </div>
    </main>
    {job && <Modal title="职位详情" close={() => setJob(undefined)}>
      <JobDetails job={job} discover={() => { setJob(undefined); navigate('discover'); setDiscoveryJob(job.id) }} />
    </Modal>}
    {pendingApplication && <Modal title="确认加入待投" close={() => setPendingApplication(undefined)}
      description={`${pendingApplication.title} · ${pendingApplication.company}`}>
      <p>确认后加入行履的待投清单。</p>
      <div className="resume-delete-actions">
        <Button onClick={() => setPendingApplication(undefined)}>取消</Button>
        <Button tone="primary" onClick={() => {
          confirmApplication(pendingApplication)
          setPendingApplication(undefined)
        }}>确认加入</Button>
      </div>
    </Modal>}
    {modelOpen && <ModelDialog profile={profile} close={() => setModelOpen(false)} save={value => { setProfile(value); setModelOpen(false) }} />}
  </div>
}

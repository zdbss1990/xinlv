import { Button as AntButton } from 'antd'
import { apiFetch } from '../lib/api'
import { useCallback, useEffect, useRef, useState } from 'react'
import { BookOpen, BriefcaseBusiness, ClipboardList, Compass, FileText, Headphones, House, MessageSquare, PanelLeftClose, PanelLeftOpen, Plus } from 'lucide-react'
import { Brand, Button, Drawer, IconButton, Modal } from '../components/ui'
import { useLocalState } from '../lib/storage'
import { Composer, Conversation } from '../features/chat/Chat'
import { activeChatStates, rewriteFollowup, buildWorkspaceConditions, defaultSlots, initialSessions, restoreSessions, skills, workspaceTags, type ChatControl, type WorkspaceTag, type Message, type Session, type Skill } from '../features/chat/conversation'
import { type Application, type Job } from '../features/jobs/data'
import { JobDetails, Queue } from '../features/jobs/Jobs'
import { ResumeGallery, type UploadHistoryItem } from '../features/resumes/ResumeGallery'
import { ResumeDrawer } from '../features/resumes/ResumeDrawer'
import { rewriteRequest, subscribeRewrite, type RewriteDocument, type RewriteRun, type RewriteSuggestion, type SuggestionAction, type SuggestionResult } from '../features/resumes/rewriteApi'
import { UploadPreview, type ResumeReference } from "../features/resumes/UploadPreview"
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
const restoreResumes = (saved: Resume[]) => Array.isArray(saved) ? saved.filter(resume =>
  !exampleResumes.some(sample => !resume.version && sample.id === resume.id &&
    sample.title === resume.title && sample.body === resume.body),
) : []

export function App({ signOut }: { signOut: () => void }) {
  const [freshSession] = useState(() => [{ ...initialSessions[0], id: crypto.randomUUID() }])
  const [sessions, setSessions, storageError] = useLocalState('sessions', freshSession, restoreSessions)
  const [restoredSessions] = useState(() => sessions.filter(item => item.id !== freshSession[0].id))
  const [selected, setSelected] = useLocalState<string>('active-session', freshSession[0].id)
  const [applications, setApplications] = useLocalState<Application[]>('applications', [])
  const [profile, setProfile] = useState(defaultProfile)
  const [page, setPage] = useState<Page>('workspace')
  const [drawer, setDrawer] = useState<'queue' | 'resume' | null>(null)
  const [previewContainer, setPreviewContainer] = useState<HTMLDivElement | null>(null)
  const openResumeDrawer = useCallback(() => setDrawer('resume'), [])
  const workspaceResumeFile = useRef<HTMLInputElement>(null)
  const [resumes, setResumes] = useLocalState<Resume[]>('resumes', [], restoreResumes)
  const [savedResumes, setSavedResumes] = useState<Resume[]>([])
  useEffect(() => {
    const abort = new AbortController()
    void apiFetch('/api/resumes', { signal: abort.signal }).then(response => {
      if (!response.ok) throw new Error('无法加载正式简历库')
      return response.json() as Promise<Resume[]>
    }).then(setSavedResumes).catch(error => {
      if (!abort.signal.aborted) setImportError(String(error))
    })
    return () => abort.abort()
  }, [])
  const resumeLibrary = [...savedResumes, ...resumes.filter(item => !savedResumes.some(saved => saved.id === item.id))]
  const persistResume = async (resume: Resume) => {
    const response = await apiFetch(`/api/resumes/${encodeURIComponent(resume.id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() },
      body: JSON.stringify({ title: resume.title, body: resume.body, version: resume.version ?? 0 }),
    })
    const data = await response.json()
    if (!response.ok) throw new Error(data.detail)
    setSavedResumes(current => [data as Resume, ...current.filter(item => item.id !== resume.id)])
    setResumes(current => current.filter(item => item.id !== resume.id))
  }
  const removeResume = async (resume: Resume) => {
    if (resume.version) {
      const response = await apiFetch(`/api/resumes/${encodeURIComponent(resume.id)}?version=${resume.version}`, { method: 'DELETE' })
      if (!response.ok) throw new Error((await response.json()).detail)
      setSavedResumes(current => current.filter(item => item.id !== resume.id))
    }
    setResumes(current => current.filter(item => item.id !== resume.id))
  }
  const [resumeDraft, setResumeDraft] = useState<Resume>()
  const [importError, setImportError] = useState('')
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
  const [skill, setSkill] = useState<Skill>('自由对话')
  const [slots, setSlots] = useState(defaultSlots)
  const session = sessions.find(item => item.id === selected) ?? sessions[0]
  const [initialSessionError, setInitialSessionError] = useState('')
  const [initialSessionRetry, setInitialSessionRetry] = useState(0)
  const bootstrapping = session.id === freshSession[0].id
  useEffect(() => {
    if (!bootstrapping) return
    const abort = new AbortController()
    setInitialSessionError('')
    void apiFetch('/api/sessions', {method: 'POST', signal: abort.signal,
      headers: {'Idempotency-Key': freshSession[0].id}}).then(async response => {
      if (!response.ok) throw new Error('无法加载新对话。')
      const {session_id: id} = await response.json() as {session_id: string}
      if (abort.signal.aborted) return
      setSessions(current => current.map(item => item.id === freshSession[0].id ? { ...item, id } : item))
      setSelected(current => current === freshSession[0].id ? id : current)
    }).catch(error => { if (!abort.signal.aborted) setInitialSessionError(String(error)) })
    return () => abort.abort()
  }, [bootstrapping, freshSession, initialSessionRetry, setSelected, setSessions])
  const [resumeInstruction, setResumeInstruction] = useState<{ text: string }>()
  const clearResumeInstruction = useCallback(() => setResumeInstruction(undefined), [])
  const [attachmentBusy, setAttachmentBusy] = useState(false)
  const [resumeReference, selectResumeReference] = useState<ResumeReference>()
  const [sidebarExpanded, setSidebarExpanded] = useState(false)
  const [previewRevision, setPreviewRevision] = useState(0)
  const activeSession = useRef(session.id)
  activeSession.current = session.id
  const suggestionKeys = useRef(new Map<string, string>())
  const [requestedPreview, setRequestedPreview] = useState<{ id: string }>()
  const [chatError, setChatError] = useState('')
  const [sending, setSending] = useState(false)
  const [submittingRewrite, setSubmittingRewrite] = useState<string>()
  const [controls, setControls] = useState<Record<string, ChatControl>>({})
  const [commandBusy, setCommandBusy] = useState(false)
  const [decisionBusy, setDecisionBusy] = useState(false)
  const operationPending = useRef(false)
  const commandReplay = useRef<{ fingerprint: string; key: string }>()
  const updateControl = useCallback((sessionId: string, control: ChatControl) => {
    if (activeSession.current !== sessionId) return
    setControls(current => {
      const previous = current[control.id]
      if (previous && (previous.generation > control.generation ||
        (previous.generation === control.generation && ((previous.eventId ?? 0) >= (control.eventId ?? 0) || !activeChatStates.has(previous.status))))) return current
      return { ...current, [control.id]: control }
    })
  }, [])
  const activeRun = [...session.messages].reverse().flatMap((message): ChatControl[] => {
    if (!message.chat_run) return []
    const stored: ChatControl = { id: message.chat_run, status: message.chat_status ?? '',
      generation: message.chat_generation ?? 1, eventId: message.chat_event_id }
    const live = controls[message.chat_run]
    const current = live && (live.eventId ?? 0) >= (stored.eventId ?? 0) ? live : stored
    return activeChatStates.has(current.status) ? [current] : []
  })[0]
  const latestUser = [...session.messages].reverse().find(message => message.role === 'user')
  const pendingAction = latestUser?.chat_action
  const pendingChat = useRef<{ fingerprint: string; key: string }>()
  const queued = applications.filter(item => item.status === '待投递').length

  useEffect(() => {
    const abort = new AbortController()
    for (const cached of restoredSessions) {
      const id = encodeURIComponent(cached.id)
      void Promise.all([
        apiFetch(`/api/chat/${id}/messages`, { signal: abort.signal }),
        apiFetch(`/api/sessions/${id}/uploads`, { signal: abort.signal }),
      ]).then(async ([history, attachments]) => {
        const missing = history.status === 404 && attachments.status === 404
        if (!missing && (!history.ok || !attachments.ok)) throw new Error('无法同步会话记录')
        const messages = missing ? [] : await history.json() as Message[]
        const uploads: unknown[] = missing ? [] : await attachments.json()
        if (!Array.isArray(messages) || !Array.isArray(uploads) || abort.signal.aborted) return
        if (!messages.length && !uploads.length) sessionStorage.removeItem(`preview:${cached.id}`)
        setSessions(current => {
          const remains = current.flatMap(item => {
            if (item !== cached) return [item]
            if (messages.length || uploads.length) return [{ ...item, messages }]
            return []
          })
          return remains.length ? remains : freshSession
        })
      }).catch(error => { if (!abort.signal.aborted) setChatError(String(error)) })
    }
    return () => abort.abort()
  }, [freshSession, restoredSessions, setSessions])

  const refreshMessages = useCallback(async () => {
    const response = await apiFetch(`/api/chat/${encodeURIComponent(session.id)}/messages`)
    if (!response.ok) throw new Error('无法读取会话记录')
    const messages = await response.json() as Message[]
    setSessions(current => current.map(item => item.id === session.id ? { ...item, messages } : item))
  }, [session.id, setSessions])

  const [rewriteStreams, setRewriteStreams] = useState<Record<string, { generation: number; reconnecting?: boolean; stage?: number }>>({})
  const liveRewrites = session.messages.filter(message => message.role === 'user' && message.rewrite_run &&
    ['queued', 'running', 'waiting_input'].includes(message.rewrite_status ?? ''))
    .map(message => message.rewrite_run).join(',')
  useEffect(() => {
    setRewriteStreams({})
    if (!liveRewrites) return
    let active = true
    const stops = liveRewrites.split(',').map(run => {
      let generation = 0
      let lastStatus: string | undefined
      let terminal = false
      const refresh = () => void refreshMessages().then(() => {
        if (terminal && active) stop()
      }).catch(error => { if (active) setChatError(String(error)) })
      const stop = subscribeRewrite(session.id, run, result => {
        if (result.generation < generation) return
        if (result.generation > generation) {
          generation = result.generation
          lastStatus = undefined
          setRewriteStreams(current => ({ ...current, [run]: { generation: result.generation, reconnecting: current[run]?.reconnecting, stage: current[run]?.stage } }))
        }
        // Use real milestones, never candidate text or internal retries.
        const stage = result.reason === 'PDF_LAYOUT_CHECK' ? 3 : result.reason === 'SEMANTIC_REVIEW' ? 2 : ['MODEL_REQUESTED','MODEL_RETRYING','MODEL_TOKEN'].includes(result.reason) ? 1 : 0
        setRewriteStreams(current => {
          const previous = current[run]
          if (previous && (previous.stage ?? 0) >= stage) return current
          return {...current, [run]: {...previous, generation, stage}}
        })
        if (result.delta !== undefined) return
        if (lastStatus === result.status) return
        lastStatus = result.status
        terminal = !['queued', 'running', 'waiting_input'].includes(result.status)
        if (result.status !== 'queued') refresh()
      }, connected => {
        if (terminal && connected) refresh()
        setRewriteStreams(current => ({
          ...current, [run]: { ...current[run], generation, reconnecting: !connected },
        }))
      })
      return stop
    })
    return () => { active = false; stops.forEach(stop => stop()) }
  }, [liveRewrites, session.id, refreshMessages])

  const refreshAfterSuggestion = async () => {
    await Promise.all([refreshMessages(), apiFetch('/api/resumes').then(async response => {
      if (!response.ok) throw new Error('无法刷新正式简历库')
      setSavedResumes(await response.json() as Resume[])
    })])
  }

  const settleSuggestion = async (message: Message, action: SuggestionAction, confirmFacts = false) => {
    const version = action === 'undo' ? message.applied_version : message.source_version
    const id = message.suggestion_id
    if (!id || version == null) throw new Error('无法确认建议版本，请刷新后重试。')
    const fingerprint = [session.id, id, action, version, confirmFacts].join(':')
    const key = suggestionKeys.current.get(fingerprint) ?? crypto.randomUUID()
    suggestionKeys.current.set(fingerprint, key)
    let result: SuggestionResult
    try {
      result = await rewriteRequest<SuggestionResult>(
        session.id + '/suggestions/' + id + '/commands', { action, expected_version: version, ...(action === 'apply' ? { layout_mode: 'structured' } : {}), ...(confirmFacts ? { confirm_facts: true } : {}) }, key,
      )
    } catch (error) {
      await refreshMessages().catch(() => undefined)
      if (activeSession.current === session.id) setPreviewRevision(current => current + 1)
      throw error
    }
    suggestionKeys.current.delete(fingerprint)
    setSessions(current => current.map(item => item.id === session.id ? {
      ...item,
      messages: item.messages.map(entry => entry.suggestion_id === id ? {
        ...entry, suggestion_state: result.state,
        applied_version: result.state === 'applied' ? result.version : entry.applied_version,
        undone_version: result.state === 'undone' ? result.version : entry.undone_version,
      } : entry),
    } : item))
    if (activeSession.current === session.id && action !== 'withdraw') {
      selectResumeReference(undefined)
      clearResumeInstruction()
      setPreviewRevision(current => current + 1)
      if (message.rewrite_source_id) setRequestedPreview({ id: message.rewrite_source_id })
    }
    void refreshAfterSuggestion().catch(() => {
      if (activeSession.current === session.id) setChatError('操作已保存，会话或简历库同步失败。可以刷新重试。')
    })
  }

  const continueSuggestion = async (id: string, instruction?: string, fitToPdf?: boolean, confirmedFact?: string) => {
    if(confirmedFact && (sending || activeRun || operationPending.current)) throw new Error("上一轮正在处理")
    if(confirmedFact) operationPending.current=true
    setChatError('')
    try {
      const item = await rewriteRequest<RewriteSuggestion>(`${session.id}/suggestions/${id}`)
      const source = await rewriteRequest<RewriteDocument>(`${session.id}/sources/${item.source_id}`)
      const section = source.sections.find(value => value.id === item.section_id)
      if (!section) throw new Error('简历模块已变化，请重新选择。')
      setRequestedPreview({ id: item.source_id })
      if(confirmedFact){
        const payload={source_id:item.source_id,section_id:section.id,version:source.version,text:instruction || item.instruction,shortcut_ids:item.shortcut_ids,confirmed:true,parent_suggestion:id,confirmed_fact:confirmedFact}
        const fingerprint=session.id+JSON.stringify(payload)
        if(pendingChat.current?.fingerprint!==fingerprint) pendingChat.current={fingerprint,key:crypto.randomUUID()}
        await rewriteRequest<RewriteRun>(`${session.id}/runs`,payload,pendingChat.current.key)
        pendingChat.current=undefined
        await refreshMessages()
        return
      }
      selectResumeReference({ id: item.source_id, name: section.title, blocks: [], section: {
        id: section.id, title: section.title, version: source.version, confirmed: true,
        parent: id, fitToPdf, confirmedFact, shortcutIds: item.shortcut_ids,
      } })
      setResumeInstruction({ text: instruction || item.instruction })
    } catch (error) { setChatError(String(error)); if(confirmedFact) throw error }
    finally { if(confirmedFact) operationPending.current=false }
  }

  const commandRewrite = async (run: string, generation: number, action: 'cancel' | 'supply_jd' | 'continue_general' | 'retry', jd?: string) => {
    try {
      await rewriteRequest<RewriteRun>(`${session.id}/runs/${run}/commands`, { action, generation, jd })
    } finally {
      await refreshMessages()
    }
  }

  const navigate = (nextPage: Page) => {
    setDrawer(null)
    if(nextPage === "workspace" && page !== "workspace"){
      const id=sessionStorage.getItem(`preview:${session.id}`)
      if(id){setRequestedPreview({id});setPreviewRevision(v=>v+1);setDrawer("resume")}
    }
    setResumeDraft(undefined)
    setDiscoveryJob(undefined)
    setInterviewTitle(undefined)
    setRetest(undefined)
    setDocument(undefined)
    setPage(nextPage)
  }
  const importResume = () => (page === 'workspace' ? workspaceResumeFile : resumeFile).current?.click()
  const editImportedResume = async (file: File) => {
    const generation = ++importGeneration.current
    setImportError('')
    try {
      if (!/\.(txt|md)$/i.test(file.name)) throw new Error('当前支持 TXT 或 Markdown 简历。')
      const body = await file.text()
      if (!body.trim()) throw new Error('简历内容为空，请选择其他文件。')
      if (generation !== importGeneration.current) return
      navigate('resumes')
      setResumeDraft({ id: crypto.randomUUID(), title: file.name.replace(/\.[^.]+$/, ''), body })
    } catch (error) {
      if (generation === importGeneration.current) setImportError(error instanceof Error ? error.message : '读取失败，请重试。')
    }
  }
  const addLearning = (task: LearningTask) => setTasks(current => current.some(item => item.title === task.title) ? current : [...current, task])
  const selectSession = (id: string) => {
    setSlots(defaultSlots)
    setAttachmentBusy(false)
    selectResumeReference(undefined)
    clearResumeInstruction()
    setRequestedPreview(undefined)
    setSelected(id)
    setPage('workspace')
    const cached = sessions.find(item => item.id === id)
    if (!cached || id === session.id) return
    void apiFetch(`/api/chat/${encodeURIComponent(id)}/messages`).then(async response => {
      if (!response.ok) return
      const messages: Message[] = await response.json()
      setSessions(current => current.map(item => item.id === id && item.messages === cached.messages
        ? { ...item, messages } : item))
    }).catch(() => { if (activeSession.current === id) setChatError('会话暂时无法同步，可刷新重试。') })
  }
  const editHistoryResume = (item: UploadHistoryItem) => {
    setSessions(current => current.some(entry => entry.id === item.session_id) ? current
      : [{ id: item.session_id, title: item.name, messages: [] }, ...current])
    selectSession(item.session_id)
    setRequestedPreview({ id: item.id })
    openResumeDrawer()
  }
  const removeHistoryResume = (item: UploadHistoryItem) => {
    if (sessionStorage.getItem(`preview:${item.session_id}`) === item.id) {
      sessionStorage.removeItem(`preview:${item.session_id}`)
    }
    setRequestedPreview(current => current?.id === item.id ? undefined : current)
    selectResumeReference(resumeReference?.id === item.id ? undefined : resumeReference)
    void refreshAfterSuggestion().catch(cause => setImportError(String(cause)))
  }
  const newSession = async () => {
    setChatError('')
    try {
      const response = await apiFetch('/api/sessions', {method: 'POST', headers: {'Idempotency-Key': crypto.randomUUID()}})
      if (!response.ok) throw new Error('无法新建对话，请重试。')
      const {session_id: id} = await response.json() as {session_id: string}
      setSessions(current => [{ id, title: '新对话', messages: [] }, ...current])
      selectSession(id)
    } catch (error) { setChatError(String(error)) }
  }
  const runCommand = async (action: 'pause' | 'resume' | 'stop') => {
    if (!activeRun || operationPending.current) return
    const fingerprint = [session.id, activeRun.id, activeRun.generation, action].join(':')
    if (commandReplay.current?.fingerprint !== fingerprint) {
      commandReplay.current = { fingerprint, key: crypto.randomUUID() }
    }
    operationPending.current = true
    setCommandBusy(true)
    setChatError('')
    try {
      const response = await apiFetch(`/api/chat/${encodeURIComponent(session.id)}/runs/${activeRun.id}/commands`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': commandReplay.current.key },
        body: JSON.stringify({ action, generation: activeRun.generation }),
      })
      if (!response.ok) {
        if (response.status === 409) await refreshMessages()
        throw new Error(response.status === 409 ? '运行状态已变化，请重试。' : '命令提交失败，请重试。')
      }
      const next = await response.json()
      updateControl(session.id, { id: activeRun.id, status: next.status, generation: next.generation, eventId: next.event_id })
      commandReplay.current = undefined
    } catch (error) { if (activeSession.current === session.id) setChatError(String(error)) }
    finally { operationPending.current = false; setCommandBusy(false) }
  }
  const decide = async (action: 'switch' | 'dismiss') => {
    if (!latestUser?.chat_run || !pendingAction || operationPending.current) return
    operationPending.current = true
    setDecisionBusy(true)
    setChatError('')
    try {
      const response = await apiFetch(`/api/chat/${encodeURIComponent(session.id)}/runs/${latestUser.chat_run}/decision`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action }),
      })
      if (!response.ok) {
        if (response.status === 409) await refreshMessages()
        throw new Error('操作未能完成，请重新确认。')
      }
      const result: { tag_id?: WorkspaceTag } = await response.json()
      if (result.tag_id && activeSession.current === session.id) {
        const nextSkill = skills.find(item => workspaceTags[item] === result.tag_id)
        if (nextSkill) setSkill(nextSkill)
      }
      await refreshMessages()
    } catch (error) { if (activeSession.current === session.id) setChatError(String(error)) }
    finally { operationPending.current = false; setDecisionBusy(false) }
  }
  const send = async (text: string) => {
    if (sending || activeRun || operationPending.current) throw new Error('上一轮正在处理')
    setChatError('')
    setSending(true)
    try {
      if (resumeReference?.section && (skill === '自由对话' || skill === '简历优化')) {
        setSubmittingRewrite(session.id)
        const { section, id } = resumeReference
        const payload = { source_id: id, section_id: section.id, version: section.version, text, shortcut_ids: section.shortcutIds,
          confirmed: section.confirmed, parent_suggestion: section.parent,
          ...(section.fitToPdf ? { fit_to_pdf: true } : {}), ...(section.confirmedFact ? { confirmed_fact: section.confirmedFact } : {}) }
        const fingerprint = session.id + JSON.stringify(payload)
        if (pendingChat.current?.fingerprint !== fingerprint) {
          pendingChat.current = { fingerprint, key: crypto.randomUUID() }
        }
        await rewriteRequest<RewriteRun>(`${session.id}/runs`, payload, pendingChat.current.key)
        pendingChat.current = undefined
        if (activeSession.current === session.id) selectResumeReference(undefined)
        await refreshMessages()
        return
      }
      const followup = !resumeReference && (skill === '自由对话' || skill === '简历优化') ? rewriteFollowup(text, session.messages) : undefined
      if (followup) {
        setSubmittingRewrite(session.id)
        const item = await rewriteRequest<RewriteSuggestion>(`${session.id}/suggestions/${followup}`)
        const payload = { source_id: item.source_id, section_id: item.section_id, version: item.version,
          text, shortcut_ids: item.shortcut_ids, confirmed: true, parent_suggestion: followup }
        const fingerprint = session.id + JSON.stringify(payload)
        if (pendingChat.current?.fingerprint !== fingerprint) pendingChat.current = {fingerprint,key:crypto.randomUUID()}
        await rewriteRequest<RewriteRun>(`${session.id}/runs`,payload,pendingChat.current.key)
        pendingChat.current = undefined
        await refreshMessages()
        return
      }
      const url = `/api/chat/${encodeURIComponent(session.id)}/messages`
      const conditions = buildWorkspaceConditions(skill, slots)
      const payload = JSON.stringify({ text, tag_id: workspaceTags[skill], conditions, attachment: resumeReference?.id, attachment_version: resumeReference?.attachmentVersion, anchors: resumeReference?.blocks.map(block => block.anchor) })
      const fingerprint = session.id + payload
      if (pendingChat.current?.fingerprint !== fingerprint) {
        pendingChat.current = { fingerprint, key: crypto.randomUUID() }
      }
      const response = await apiFetch(url + "?stream=true", {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': pendingChat.current.key },
        body: payload,
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail)
      const history = await apiFetch(url)
      if (!history.ok) throw new Error('消息已提交，会话读取失败')
      const messages: Message[] = await history.json()
      setSessions(current => current.map(item => item.id === session.id ? {
        ...item, title: item.messages.length ? item.title : text.slice(0, 24), messages,
      } : item))
      if (result.attachment && activeSession.current === session.id) setRequestedPreview({ id: result.attachment })
      if (activeSession.current === session.id) selectResumeReference(undefined)
      pendingChat.current = undefined
    } finally {
      setSending(false)
      setSubmittingRewrite(undefined)
    }
  }
  const toggle = (target: 'queue' | 'resume') => setDrawer(current => current === target ? null : target)
  const add = setPendingApplication
  const confirmApplication = (selectedJob: Job) => setApplications(current => current.some(item => item.jobId === selectedJob.id)
    ? current : [...current, {jobId: selectedJob.id, status: '待投递', next: ''}])

  return <div className={"app-shell grid h-dvh overflow-hidden" + (page === "workspace" ? " rewrite-workspace" + (sidebarExpanded ? "" : " workspace-collapsed") : "")}>
    <aside className="sidebar flex min-h-0 flex-col">
      <div className="sidebar-brand"><Brand small={page === "workspace" && !sidebarExpanded} /></div>
      <nav aria-label="主导航">{menu.map(([id, label, Icon]) => <button type="button"
        className={`nav-item ${page === id ? 'selected' : ''}`} aria-current={page === id ? 'page' : undefined}
        key={id} aria-label={label} title={label} onClick={() => navigate(id)}><Icon size={17} /><span>{label}</span></button>)}</nav>
      <div className="history">
        <header><span>最近对话</span><IconButton label="新建对话" onClick={newSession}><Plus size={16} /></IconButton></header>
        {sessions.map(item => <button type="button" className={`history-item ${page === 'workspace' && session.id === item.id ? 'selected' : ''}`}
          title={item.title} key={item.id} onClick={() => selectSession(item.id)}><MessageSquare size={15} /><span>{item.title}</span>{item.run && <i aria-label={item.run.status === 'paused' ? '已暂停' : '运行中'} />}</button>)}
      </div>
      {page === 'workspace' && <div className="workspace-sidebar-toggle">
        <IconButton tone="quiet" aria-expanded={sidebarExpanded}
          label={sidebarExpanded ? '收起侧栏' : '展开侧栏'} onClick={() => setSidebarExpanded(value => !value)}>
          {sidebarExpanded ? <PanelLeftClose size={17} /> : <PanelLeftOpen size={17} />}
        </IconButton>
      </div>}
    </aside>
    <main className="workspace flex min-h-0 min-w-0 flex-col">
      <header className="topbar flex items-center justify-end gap-3">
        <AntButton size="small" icon={<FileText size={15} />} aria-expanded={drawer === 'resume'} onClick={() => toggle('resume')}>我的简历</AntButton>
        {import.meta.env.DEV && <AntButton size="small" href="?acceptance">研发验收</AntButton>}
        <span className="top-separator" aria-hidden="true" />
        <AntButton size="small" icon={<ClipboardList size={15} />} aria-expanded={drawer === 'queue'} onClick={() => toggle('queue')}>待投清单<span className="count">{queued}</span></AntButton>
        <AntButton size="small" onClick={signOut}>退出登录</AntButton>
      </header>
      <input hidden ref={resumeFile} aria-label="选择简历文件" type="file" accept=".txt,.md,text/plain,text/markdown" onChange={event => {
        const file = event.currentTarget.files?.[0]
        event.currentTarget.value = ''
        if (file) void editImportedResume(file)
      }} />
      {importError && <p className="storage-alert" role="alert">{importError} <Button tone="quiet" onClick={() => setImportError('')}>关闭</Button></p>}
      {storageError && <p className="storage-alert" role="status">本机存储不可用，刷新后可能丢失更改。</p>}
      <div className={`workspace-body ${drawer ? 'with-drawer' : ''} ${drawer === 'resume' ? 'with-resume-drawer' : ''}`}>
        {page === 'workspace' && bootstrapping && <div className="storage-alert" role="status">
          {initialSessionError || '正在准备对话…'}
          {initialSessionError && <Button onClick={() => setInitialSessionRetry(value => value + 1)}>重试</Button>}
        </div>}
        {!bootstrapping && <div style={page === 'workspace' ? undefined : { display: 'none' }} className={`chat-layout flex min-h-0 min-w-0 flex-col ${session.messages.length ? "" : "chat-layout-empty"}`}>
          <Conversation key={`conversation:${session.id}`} session={session} submittingRewrite={submittingRewrite === session.id && !liveRewrites} openJob={setJob} openFile={id => { setRequestedPreview({ id }); if (page === 'workspace') openResumeDrawer() }} settleSuggestion={settleSuggestion} rewriteCommand={commandRewrite} rewriteStreams={rewriteStreams} refreshChat={refreshMessages} onControl={updateControl} continueRewrite={(id, instruction, fitToPdf, confirmedFact) => continueSuggestion(id, instruction, fitToPdf, confirmedFact)} />
          {chatError && <p role="alert">{chatError}</p>}
          {pendingAction && <section className="workspace-action-panel" aria-label="待确认操作">
            <div><strong>{pendingAction.title}</strong>
              <p>{pendingAction.decision === 'clarify' ? pendingAction.description : '切换后沿用刚才的问题。'}</p></div>
            <div className="workspace-action-buttons">
              {pendingAction.decision === 'clarify' ?
                <AntButton type="primary" onClick={() => globalThis.document.getElementById('workspace-message-input')?.focus()}>{pendingAction.button_label ?? '填写地址'}</AntButton> : <>
                  <AntButton disabled={decisionBusy} onClick={() => void decide('dismiss')}>保留当前模式</AntButton>
                  <AntButton type="primary" loading={decisionBusy} onClick={() => void decide('switch')}>切换并继续</AntButton>
                </>}
            </div>
          </section>}
          <Composer key={`composer:${session.id}`} skill={skill} setSkill={setSkill} slots={slots} setSlots={setSlots}
            model={profile.provider} attachmentBusy={attachmentBusy} shortcutIds={resumeReference?.section?.shortcutIds} instruction={resumeInstruction} consumeInstruction={clearResumeInstruction} resumeImport={(toolbar, conditions, editor, actions) => <UploadPreview workspaceActive={page === "workspace"} allowAttachment toolbar={toolbar} conditions={conditions} editor={editor} actions={actions}
              historyQuery={new URLSearchParams(sessions.map(entry => ['session_id', entry.id])).toString()} key={session.id} sessionId={session.id}
              input={workspaceResumeFile} setAttachmentBusy={setAttachmentBusy} previewContainer={previewContainer} openDrawer={openResumeDrawer} closeDrawer={() => setDrawer(null)}
              reference={resumeReference} selectReference={selectResumeReference}
              addInstruction={text => setResumeInstruction({ text })} revision={previewRevision}
              requestedPreview={page === 'workspace' ? requestedPreview : undefined}
              editDraft={(name, body) => {
                navigate('resumes')
                setResumeDraft({ id: crypto.randomUUID(), title: name.replace(/\.[^.]+$/, '') || name, body })
              }} />} openModel={() => setModelOpen(true)}
            run={activeRun} commandBusy={commandBusy || decisionBusy} send={send}
            pause={() => void runCommand('pause')} resume={() => void runCommand('resume')} stop={() => void runCommand('stop')} />
        </div>}
        {page === 'workspace' ? null : page === 'discover' ? <Discover applications={applications} add={add} resumes={resumeLibrary} initialJobId={discoveryJob} />
          : page === 'applications' ? <Applications entries={applications}
            update={entry => setApplications(current => current.map(item => item.jobId === entry.jobId ? entry : item))}
            discover={() => navigate('discover')} prepare={job => { navigate('interviews'); setInterviewTitle(job.title) }} />
           : page === 'resumes' ? (resumeDraft
            ? <Resumes key={resumeDraft.id} initialDraft={resumeDraft} importResume={importResume} resumes={resumeLibrary} remove={removeResume} save={persistResume} />
            : <ResumeGallery sessionId={session.id} workspaceUploadBusy={attachmentBusy}
              historyQuery={new URLSearchParams(sessions.map(entry => ['session_id', entry.id])).toString()}
              edit={editHistoryResume} removed={removeHistoryResume} />)
          : page === 'interviews' ? <Interviews key={interviewTitle ?? retest ?? 'interviews'} records={records} resumes={resumeLibrary} initialTitle={interviewTitle} retest={retest}
            save={record => setRecords(current => [record, ...current.filter(item => item.id !== record.id)])}
            addLearning={addLearning} openDocument={title => { navigate('knowledge'); setDocument(title) }} />
          : <Knowledge key={document ?? 'knowledge'} tasks={tasks} add={addLearning} initialDocument={document}
            toggle={title => setTasks(current => current.map(item => item.title === title ? { ...item, done: !item.done } : item))}
            openInterview={question => { navigate('interviews'); setRetest(question) }} />}
        {drawer && <Drawer title={drawer === 'queue' ? '待投清单' : '我的简历'} close={() => setDrawer(null)}>
          {drawer === 'queue' ? <Queue applications={applications} open={setJob} /> :
            page === 'workspace' ? <div ref={setPreviewContainer} /> :
              <ResumeDrawer importResume={importResume} resumes={resumeLibrary} openModule={() => navigate('resumes')} />}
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

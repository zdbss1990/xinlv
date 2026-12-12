import type { ShortcutId } from '../resumes/rewriteShortcuts'
import { jobs } from '../jobs/data.ts'

export const skills = ['岗位筛选', '简历优化', '面试准备', '自由对话'] as const
export type Skill = typeof skills[number]
export const workspaceTags = {
  '岗位筛选': 'job_search', '简历优化': 'resume_optimize',
  '面试准备': 'interview_prep', '自由对话': 'free_chat',
} as const
export type WorkspaceTag = typeof workspaceTags[Skill]
export const activeChatStates = new Set(['queued', 'waiting_input', 'running', 'paused'])
export type ChatControl = { id: string; status: string; generation: number; eventId?: number }
export type WorkspaceAction =
  | { decision: 'suggest_switch' | 'offer_free_chat'; target_tag: WorkspaceTag; title: string }
  | { decision: 'clarify'; title: string; description: string; button_label?: string }
export type Slots = { commuteEnabled?: boolean; regionCodes?: string[]; originPoint?: {lat:number;lng:number}; city: string; salary: string; salaryMax: string; commute: string; job: string; employment: string; experience: string; education: string; industry: string; scale: string; funding: string; company: string; origin: string; travel: string }
export const defaultSlots: Slots = { city: '', salary: '', salaryMax: '', commute: '', job: '', employment: '', experience: '', education: '', industry: '', scale: '', funding: '', company: '', origin: '', travel: 'transit' }

export function buildWorkspaceConditions(skill: Skill, slots: Slots) {
  const text = (key: Exclude<keyof Slots, "regionCodes" | "originPoint" | "commuteEnabled">, field: string) => slots[key].trim() ? { [field]: slots[key].trim() } : {}
  const number = (key: Exclude<keyof Slots, "regionCodes" | "originPoint" | "commuteEnabled">, field: string) => slots[key].trim() ? { [field]: Number(slots[key]) } : {}
  if (skill === '岗位筛选') return {
    ...text('city', 'city'), ...(slots.regionCodes?.length ? {region_codes: slots.regionCodes} : {}), ...text('job', 'job_title'), ...number('salary', 'salary_min_k'), ...number('salaryMax', 'salary_max_k'),
    ...text('employment', 'employment_type'), ...text('experience', 'experience'), ...text('education', 'education'),
    ...(slots.commuteEnabled && slots.origin.trim() ? {...text('origin', 'origin'), ...(slots.originPoint ? {origin_point: slots.originPoint} : {}), ...text('travel', 'travel_mode'), ...number('commute', 'commute_max_minutes')} : {}),
    ...text('industry', 'industry'), ...text('scale', 'company_size'), ...text('funding', 'funding_stage'), ...text('company', 'company_name'),
  }
  return {}
}

export function structuredRequestText(skill: Skill, slots: Slots, draft: string) {
  if (draft.trim()) return draft.trim()
  if (skill === '岗位筛选' && Object.keys(buildWorkspaceConditions(skill, slots)).length) return '按已选条件筛选岗位'
  return ''
}


export type Message = {
  id: string
  role: 'user' | 'assistant'
  text: string
  jobIds?: string[]
  progress?: string
  partial?: boolean
  attachments?: string[]
  file_id?: string
  file_name?: string
  file_available?: boolean
  shortcut_ids?: ShortcutId[]
  section_title?: string
  applied_version?: number
  undone_version?: number
  rewrite_source_id?: string
  source_version?: number
  comparison_before?: string | null
  before_text?: string
  suggestion_id?: string
  suggestion_state?: string
  metric_hints?: string[]
  paragraph_evidence?: string[][]
  evaluation?: {method: string; score: number; threshold: number; technical_coverage: number; text_overlap: number; semantic_verified: boolean; goal_notes: string[]; semantic_review?: {fact_status:string;goal_status:string;feedback:string[]}; layout_adjustment?: {font_fallback:boolean;size_adjusted:boolean}} | null
  review_findings?: (
    { code: 'MODEL_CONCERNS' | 'UNSUPPORTED_TERMS' | 'INSUFFICIENT_REWRITE' | 'PDF_LAYOUT_UNSAFE' | 'CONCISE_TARGET_MISSED' | 'CONTRIBUTION_TARGET_MISSED' | 'DRAFT_PARTIAL'; values: string[] } |
    { code: 'UNSUPPORTED_LINE_QUANTITIES'; lines: { line: number; values: string[] }[] }
  )[]
  chat_run?: string
  chat_status?: string
  chat_generation?: number
  chat_event_id?: number
  chat_attachment_version?: number
  chat_action?: WorkspaceAction | null
  map_route?: import("../../components/LocationPicker").RouteResult | null
  rewrite_run?: string
  rewrite_status?: string
  rewrite_generation?: number
  rewrite_mode?: "auto" | "targeted" | "general"
  jd_requested?: number
  jd_action?: 'supply_jd' | 'continue_general' | 'cancel'
}
export type RunStatus = 'running' | 'paused'
export type Run = {
  id: string
  skill: Skill
  status: RunStatus
  progress: string
  response: string
  jobIds?: string[]
  cursor: number
}
export type Session = { id: string; title: string; messages: Message[]; run?: Run }

const demoSessions: Session[] = [
  { id: 'jobs', title: '筛选北京 25K+ 的产品岗位', messages: [
    { id: 'question-1', role: 'user', text: '帮我筛选北京月薪 25K 以上的产品岗位。' },
    { id: 'answer-1', role: 'assistant', text: '我筛出了 5 个符合「北京、月薪 ≥ 25K」的产品岗位。', jobIds: jobs.slice(0, 5).map(job => job.id) },
  ] },
  { id: 'resume', title: '优化简历的项目描述', messages: [
    { id: 'question-2', role: 'user', text: '项目描述怎么写得更有说服力？' },
    { id: 'answer-2', role: 'assistant', text: '先选一段项目经历，把你的职责、采取的动作和可以核验的成果放在同一段里。可以上传简历，或在「我的简历」里选中一段。' },
  ] },
]

export const initialSessions: Session[] = [{ id: 'jobs', title: '新对话', messages: [] }]

export function restoreSessions(saved: Session[]): Session[] {
  if (!Array.isArray(saved) || !saved.length) return initialSessions
  return saved.map(session => {
    const demo = demoSessions.find(item => item.id === session.id)
    const messages = session.messages.filter(message => !demo?.messages.some(
      sample => sample.id === message.id && sample.role === message.role && sample.text === message.text,
    ))
    const title = demo?.title === session.title
      ? messages.find(message => message.role === 'user')?.text.slice(0, 24) || '新对话'
      : session.title
    return { ...session, title, messages, run: undefined }
  })
}

export function createRun(id: string, skill: Skill, query: string, slots: Slots): Run {
  if (skill === '岗位筛选') {
    const limit = Number(slots.commute)
    const minimum = Number(slots.salary)
    const requestedRole = query.includes('产品') ? '产品' : query.includes('前端') ? '前端' : ''
    const selected = jobs.filter(job =>
      (!slots.city || job.city.includes(slots.city)) &&
      (!minimum || job.max >= minimum) &&
      (!slots.commute.trim() || job.commute === null || job.commute <= limit) &&
      (!requestedRole || job.title.includes(requestedRole)),
    )
    const uncertain = selected.filter(job => job.commute === null || (minimum && job.min < minimum)).length
    return {
      id, skill, status: 'running', cursor: 0,
      progress: `已读取 ${jobs.length} 个示例岗位，正在按已填条件筛选。\n正在核对薪资区间与参考通勤，缺失信息保留待确认。`,
      response: selected.length
        ? `筛出了 ${selected.length} 个示例岗位可进一步核对。${uncertain ? `其中 ${uncertain} 个岗位的薪资或通勤仍需确认。` : '通勤时间为示例估算。'}`
        : '暂未找到符合当前条件的示例岗位，可以调整城市、薪资或通勤上限。',
      jobIds: selected.map(job => job.id),
    }
  }
  const responses: Record<Exclude<Skill, '岗位筛选'>, [string, string]> = {
    简历优化: ['正在梳理项目职责与可验证的成果。', '建议把项目描述拆成背景、个人行动和验收结果。可以从「我的简历」选择具体段落继续。'],
    面试准备: ['正在整理自我介绍、项目追问和复习方向。', '先准备 60 秒自我介绍，接着练习一个项目案例：目标、难点、决策和结果。你也可以到「模拟面试」开始练习。'],
    自由对话: ['正在整理你的求职问题。', '这是本地示例对话。你可以切换到岗位筛选、简历优化或面试准备，体验对应模块。'],
  }
  const [progress, response] = responses[skill]
  return { id, skill, status: 'running', cursor: 0, progress, response }
}

export type RunAction = 'tick' | 'pause' | 'resume' | 'stop'
export function transition(session: Session, action: RunAction, increment = 1): Session {
  const run = session.run
  if (!run) return session
  if (action === 'pause') return run.status === 'running' ? { ...session, run: { ...run, status: 'paused' } } : session
  if (action === 'resume') return run.status === 'paused' ? { ...session, run: { ...run, status: 'running' } } : session
  const total = run.progress.length + run.response.length
  const cursor = action === 'stop' ? run.cursor : Math.min(run.cursor + increment, total)
  if (action === 'tick' && run.status !== 'running') return session
  if (action === 'tick' && cursor < total) return { ...session, run: { ...run, cursor } }
  return {
    ...session,
    run: undefined,
    messages: [...session.messages, {
      id: run.id, role: 'assistant',
      text: run.response.slice(0, Math.max(0, cursor - run.progress.length)),
      progress: run.progress.slice(0, cursor),
      partial: action === 'stop',
      jobIds: action === 'tick' ? run.jobIds : undefined,
    }],
  }
}

// An explicit follow-up is not a new general question; ambiguous questions stay in the normal router.
export function rewriteFollowup(text: string, messages: Message[]) {
  const latest = messages.at(-1)
  if (latest?.role !== 'assistant' || !latest.suggestion_id || !['pending','needs_review','unchanged','applied'].includes(latest.suggestion_state ?? '')) return undefined
  const value = text.trim()
  if (!(/^(?:再|继续|上一稿|刚才|这段|这版|上面|太长了|太短了)/.test(value) || /(?:那条|这一条|那一段|该条)/.test(value)) || !/(?:简洁|精简|简短|详细|改写|优化|润色|表达|突出|重写|换个说法|太长|太短)/.test(value)) return undefined
  if (/[？?]|打分|评分|面试|岗位筛选|找工作/.test(value)) return undefined
  return latest.suggestion_id
}

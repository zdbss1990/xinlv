import { Dropdown, Input, Tag } from 'antd'
import { hasRewriteInstruction, rewriteShortcuts, type ShortcutId } from '../resumes/rewriteShortcuts'
import { Choice } from '../../components/Select'
import { useEffect, useRef, useState, Fragment, type ReactNode } from 'react'
import { ChevronDown, CirclePause, FileText, Paperclip, Play, Send, SlidersHorizontal, Square, UserRound, X, Ellipsis } from 'lucide-react'
import { Brand, Button, Chip, IconButton } from '../../components/ui'
import { jobs, type Job } from '../jobs/data'
import { JobTable } from '../jobs/Jobs'
import { skills, type Run, type Session, type Skill, type Slots } from './conversation'

function MessageRow({ role, children }: { role: 'user' | 'assistant'; children: ReactNode }) {
  return <article className={`message message-${role}`} aria-label={role === 'user' ? '用户消息' : '助手消息'}>
    {role === 'assistant' ? <Brand small /> : <span className="user-avatar"><UserRound size={17} /></span>}
    <div className="message-content">{children}</div>
  </article>
}

const replyHeadings = new Set([
  '优化建议', '改写示例', '原文引用', '优化后（建议）', '优化后', '关键成果', '修改说明',
  '工作内容', '工作职责', '工作业绩', '项目描述', '项目职责', '项目成果', '技术栈',
  '教育背景', '个人优势', '主要职责', '主要成果',
])
type ReplyBlock = { heading?: string; body: string; list?: 'ordered' | 'unordered'; items?: string[]; quote?: boolean }
function cleanReplyLine(line: string) {
  return line.trim().replace(/^#{1,3}\s*/, '').replace(/^\*\*(.*?)\*\*$/, '$1').trim()
}
function parseReplyBlocks(lines: string[]): ReplyBlock[] {
  const groups: string[][] = []; let current: string[] = []
  for (const line of lines) {
    if (!line.trim()) { if (current.length) groups.push(current); current = [] }
    else current.push(line.trim())
  }
  if (current.length) groups.push(current)
  const blocks: ReplyBlock[] = []
  for (let index=0; index<groups.length; index+=1) {
    const group=groups[index], heading=cleanReplyLine(group[0]).replace(/[：:]$/,'')
    const hasHeading=replyHeadings.has(heading), contentLines=hasHeading?group.slice(1):group
    if(hasHeading && contentLines.length===0 && groups[index+1]) { contentLines.push(...groups[index+1]); index+=1 }
    const items=contentLines.map(line=>line.trim()).filter(Boolean)
    const ordered=items.length>0 && items.every(line=>/^(?:\d+[.、)]|[一二三四五六七八九十]+[、.])\s*/.test(line))
    const unordered=items.length>0 && items.every(line=>/^[-*•]\s+/.test(line))
    const quote=items.length>0 && items.every(line=>/^>\s?/.test(line))
    blocks.push({heading:hasHeading?heading:undefined,body:contentLines.join('\n'),
      list:ordered?'ordered':unordered?'unordered':undefined,
      items:ordered?items.map(line=>line.replace(/^(?:\d+[.、)]|[一二三四五六七八九十]+[、.])\s*/,'')):
        unordered?items.map(line=>line.replace(/^[-*•]\s+/,'')):undefined,quote})
  }
  return blocks
}
export function AssistantReply({ text }: { text: string }) {
  const normalized=text.replace(/\r\n?/g,'\n').trim(), validationFailure=normalized.includes('模型返回的结构或原文引用无法验证')
  const lines=normalized.split('\n'), first=lines.findIndex(line=>line.trim())
  const title=first>=0?cleanReplyLine(lines[first]):''
  const second=first>=0?lines.slice(first+1).findIndex(line=>line.trim()):-1
  const metadataIndex=second>=0?first+1+second:-1, metadata=metadataIndex>=0?cleanReplyLine(lines[metadataIndex]):''
  const hasResumeHeader=Boolean(title&&metadata&&title.length<=100&&metadata.length<=90
    && (/(?:19|20)\d{2}[.年/-]/.test(metadata)||/(?:前端|后端|开发|工程师|经理|主管|负责人|产品|设计|教师|顾问)/.test(metadata))
    && !replyHeadings.has(title.replace(/[：:]$/,'')))
  const bodyLines=hasResumeHeader?lines.filter((_,index)=>index!==first&&index!==metadataIndex):lines
  const blocks=parseReplyBlocks(bodyLines)
  return <div className={`assistant-reply${validationFailure?' assistant-reply-error':''}`} role={validationFailure?'alert':undefined}>
    {validationFailure&&<strong className="assistant-reply-error-title">本次回复未通过服务端校验</strong>}
    {hasResumeHeader&&<header className="assistant-resume-heading"><h3>{title}</h3><p>{metadata}</p></header>}
    {blocks.map((block,index)=><section className={block.heading?'assistant-reply-section':'assistant-reply-block'} key={index}>
      {block.heading&&<h4>{block.heading}</h4>}
      {block.items&&block.list==='ordered'?<ol>{block.items.map((item,itemIndex)=><li key={itemIndex}>{item}</li>)}</ol>
        :block.items&&block.list==='unordered'?<ul>{block.items.map((item,itemIndex)=><li key={itemIndex}>{item}</li>)}</ul>
        :block.quote?<blockquote>{block.body.split('\n').map(line=>line.replace(/^>\s?/, '')).join('\n')}</blockquote>
        :block.body&&<p>{block.body}</p>}
    </section>)}
  </div>
}
function RunProgress({ run }: { run: Run }) {
  const [expanded, setExpanded] = useState(true)
  const progress = run.progress.slice(0, run.cursor)
  const answer = run.response.slice(0, Math.max(0, run.cursor - run.progress.length))
  return <MessageRow role="assistant">
    <details className="progress" open={expanded} onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary>{run.status === 'paused' ? '已暂停' : `正在${run.skill === '自由对话' ? '整理回复' : run.skill}`}{run.status === 'running' && <span className="dots" aria-hidden="true"><i /><i /><i /></span>}</summary>
      <div className="progress-copy" data-testid="progress-copy">{progress}{run.status === 'running' && !answer && <span className="caret" aria-hidden="true" />}</div>
    </details>
    {answer && <><AssistantReply text={answer} />{run.status === 'running' && <span className="caret" aria-hidden="true" />}</>}
  </MessageRow>
}

type RewriteAction = 'supply_jd' | 'continue_general' | 'cancel'

function RewritePrompt({ message, command }: {
  message: Session['messages'][number]
  command: (run: string, generation: number, action: RewriteAction, jd?: string) => Promise<void>
}) {
  const [jd, setJd] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const status = message.rewrite_status
  const pending = status === 'queued' || status === 'running'
  if (!message.rewrite_run) return null
  if (status !== 'waiting_input' && !pending) return null
  const run = message.rewrite_run
  const generation = message.rewrite_generation ?? 1
  const invoke = async (action: RewriteAction) => {
    if (busy) return
    setBusy(true)
    setError('')
    try { await command(run, generation, action, action === 'supply_jd' ? jd.trim() : undefined) }
    catch (cause) { setError(cause instanceof Error ? cause.message : '操作失败，请重试。') }
    finally { setBusy(false) }
  }
  if (pending) return <MessageRow role="assistant">
    <section className="rewrite-streaming" aria-label="AI 正在生成改写建议">
      <div className="rewrite-streaming-heading"><span role="status">正在生成改写建议</span><span className="dots" aria-hidden="true"><i /><i /><i /></span></div>
      {message.rewrite_stream_text
        ? <><AssistantReply text={message.rewrite_stream_text} /><span className="caret" aria-hidden="true" /></>
        : <p className="muted">正在连接模型并整理简历内容…</p>}
      <Button className="rewrite-cancel-button" tone="quiet" disabled={busy} onClick={() => void invoke('cancel')}>取消生成</Button>
      {error && <p role="alert">{error}</p>}
    </section>
  </MessageRow>

  if (status !== 'waiting_input') return null
  const resolved = message.jd_action === 'continue_general' ? '已改为通用优化' : '已补充'
  return <MessageRow role="assistant">
    <section className="w-[min(440px,100%)] rounded-xl border border-line bg-white p-3 text-xs"
      aria-label="补充岗位描述">
      <div className="mb-2 flex items-center gap-2">
        <strong>补充岗位描述</strong>
        {status === 'waiting_input' ? <Tag color="gold">等待补充</Tag>
          : <Tag>{status === 'cancelled' ? '已取消' : status === 'failed' ? '未完成' : pending ? `${resolved} · 处理中` : resolved}</Tag>}
      </div>
      {status === 'waiting_input' && <>
        <p className="mb-2 text-muted">补充岗位描述后，我可以按岗位要求调整这段。</p>
        <Input.TextArea aria-label="岗位 JD" placeholder="粘贴岗位职责与任职要求…" rows={3}
          maxLength={6000} value={jd} disabled={busy} onChange={event => setJd(event.target.value)} />
        <div className="mt-2 flex flex-wrap gap-2">
          <Button tone="primary" disabled={busy || !jd.trim()} onClick={() => void invoke('supply_jd')}>补充并继续</Button>
          <Button disabled={busy} onClick={() => void invoke('continue_general')}>改为通用优化</Button>
          <Button tone="quiet" disabled={busy} onClick={() => void invoke('cancel')}>取消</Button>
        </div>
      </>}
      {error && <p role="alert">{error}</p>}
    </section>
  </MessageRow>
}

export function Conversation({ session, openJob, compare, openFile, rewriteCommand }: {
  session: Session; openJob: (job: Job) => void; openFile: (id: string) => void; compare: (id: string) => void
  rewriteCommand: Parameters<typeof RewritePrompt>[0]["command"]
}) {
  const viewport = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const [showLatest, setShowLatest] = useState(false)
  useEffect(() => {
    if (follow.current && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight
  }, [session.messages, session.run?.cursor])
  return <section className="conversation" aria-label="对话">
    <div className="conversation-scroll" ref={viewport} onScroll={() => {
      const el = viewport.current
      if (!el) return
      follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 72
      setShowLatest(!follow.current)
    }}>
      <div className="conversation-inner">
        {!session.messages.length && <div className="chat-empty"><Brand small /><h1>今天想推进哪一步？</h1><p>从筛选职位、优化简历或准备面试开始。</p></div>}
        {session.messages.map(message => <Fragment key={message.id}><MessageRow role={message.role}>
          {message.progress && <details className="progress"><summary>{message.partial ? '已停止' : '已完成 · 查看执行过程'}</summary><div className="progress-copy">{message.progress}</div></details>}
          {message.role === 'user' && <div className="message-references">
            {message.file_name && <button type="button" className="resume-file-card"
              title={message.file_name} disabled={!message.file_available || !message.file_id}
              onClick={() => { if (message.file_id) openFile(message.file_id) }}>
              <FileText size={16} aria-hidden="true" />
              <span className="resume-file-name">{message.file_name}</span>
            </button>}
            {!!message.attachments?.length && <div className="attachment-list">{message.attachments.map(name => <Chip key={name}>{name}</Chip>)}</div>}
            {(message.section_title || !!message.shortcut_ids?.length) && <div className="attachment-list" aria-label="已发送的简历引用">
              {message.section_title && <Chip>{message.section_title}{message.source_version ? ` · v${message.source_version}` : ' · 原版'}</Chip>}
              {message.shortcut_ids?.map(id => <Chip key={id}>{rewriteShortcuts.find(item => item.id === id)?.label ?? id}</Chip>)}
            </div>}
          </div>}
          {message.text && (message.role === 'user'
            ? <p className="bubble">{message.text}</p>
            : <AssistantReply text={message.text} />)}
          {message.jobIds && <JobTable rows={jobs.filter(job => message.jobIds?.includes(job.id))} open={openJob} />}
          {message.suggestion_id && <div className="rewrite-suggestion-actions">
            {['applied', 'withdrawn', 'undone', 'needs_review'].includes(message.suggestion_state ?? '') &&
              <span className={`rewrite-suggestion-state state-${message.suggestion_state}`}>
                {({ applied: '已应用', withdrawn: '已撤回', undone: '已撤销', needs_review: '待核对' } as Record<string, string>)[message.suggestion_state ?? '']}
                {message.suggestion_state === 'applied' && message.applied_version != null && ` · v${message.applied_version}`}
              </span>}
            <button type="button" className="rewrite-suggestion-link" onClick={() => compare(message.suggestion_id!)}>
              {message.suggestion_state === 'applied' ? '查看改写记录'
                : message.suggestion_state === 'withdrawn' || message.suggestion_state === 'undone' ? '查看历史记录'
                  : '查看对比'}
            </button>
          </div>}
          {message.role === 'assistant' && message.text && <div className="message-actions">
            <Dropdown trigger={['click']} menu={{ items: [{ key: 'copy', label: '复制回复' }],
              onClick: ({ key }) => { if (key === 'copy' && navigator.clipboard) void navigator.clipboard.writeText(message.text) },
            }}>
              <span><IconButton label="更多回复操作"><Ellipsis size={16} /></IconButton></span>
            </Dropdown>
          </div>}
          {message.partial && <small className="muted">回复未完成</small>}
        </MessageRow>
          {message.role === 'user' && <RewritePrompt message={message} command={rewriteCommand} />}
        </Fragment>)}
        {session.run && <RunProgress key={session.run.id} run={session.run} />}
      </div>
    </div>
    {showLatest && <Button className="jump-latest" onClick={() => {
      follow.current = true
      if (viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight
      setShowLatest(false)
    }}>回到最新</Button>}
  </section>
}

type ComposerProps = {
  skill: Skill
  setSkill: (value: Skill) => void
  slots: Slots
  setSlots: (value: Slots) => void
  model: string
  openModel: () => void
  resumeImport: (toolbar: ReactNode) => ReactNode
  shortcutIds?: ShortcutId[]
  instruction?: { text: string }
  consumeInstruction: () => void
  run?: Run
  send: (text: string, attachments: string[]) => Promise<void>
  pause?: () => void
  resume?: () => void
  stop?: () => void
}
const slotFields = [
  { key: 'city', label: '城市', placeholder: '输入城市' },
  { key: 'salary', label: '月薪下限', placeholder: '不限', unit: 'K', max: 999 },
  { key: 'commute', label: '通勤上限', placeholder: '不限', unit: '分钟', max: 600 },
] as const

export function Composer({ skill, setSkill, slots, setSlots, model, openModel, resumeImport, shortcutIds, instruction, consumeInstruction, run, send, pause, resume, stop }: ComposerProps) {
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState('')
  const [files, setFiles] = useState<string[]>([])
  const [showSlots, setShowSlots] = useState(false)
  const [activeSlot, setActiveSlot] = useState<keyof Slots>()
  const fileInput = useRef<HTMLInputElement>(null)
  const messageInput = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (!instruction) return
    setDraft(current => current.trim() === instruction.text ? current : current ? `${current.trimEnd()}\n${instruction.text}` : instruction.text)
    consumeInstruction()
    messageInput.current?.focus()
  }, [instruction, consumeInstruction])
  const composing = useRef(false)
  const conditionsButton = useRef<HTMLButtonElement>(null)
  const supportsSlots = skill === '岗位筛选' || skill === '核对通勤'
  const toggleSlots = () => {
    setShowSlots(!showSlots)
    setActiveSlot(undefined)
  }
  const canSend = hasRewriteInstruction(draft, shortcutIds ?? [])
  const submit = async () => {
    if (sending || run || !canSend) return
    if (!shortcutIds && supportsSlots && slotFields.some(field => 'max' in field && slots[field.key] &&
      (Number(slots[field.key]) < 0 || Number(slots[field.key]) > field.max))) {
      setShowSlots(true)
      setActiveSlot(slotFields.find(field => 'max' in field && Number(slots[field.key]) > field.max)?.key)
      return
    }
    setSending(true)
    setSendError('')
    try {
      await send(draft.trim(), files)
      setDraft('')
      setFiles([])
    } catch (error) { setSendError(String(error)) }
    finally { setSending(false) }
  }
  return <div className="composer-shell">
    <form className="composer" onSubmit={event => { event.preventDefault(); submit() }}>
      {sendError && <p role="alert">{sendError}</p>}
      {sending && <p role="status">正在等待回复…</p>}
      {resumeImport(<div className="skill-control"><SlidersHorizontal size={14} /><Choice label="技能" value={skill} disabled={Boolean(run)}
        options={skills} onChange={value => setSkill(value as Skill)} /></div>)}
      <div className="composer-chips">
        {supportsSlots && slotFields.filter(({ key }) => showSlots || slots[key].trim()).map(field => {
          const value = slots[field.key]
          const label = field.key === 'city' ? value : field.key === 'salary' ? `月薪 ≥ ${value}K` : `通勤 ≤ ${value} 分钟`
          return <span className={`chip slot-token ${value ? '' : 'slot-empty'}`} key={field.key}>
            {activeSlot === field.key && !run ? <>
              {field.key !== 'city' && <span>{field.key === 'salary' ? '月薪 ≥' : '通勤 ≤'}</span>}
              <input autoFocus aria-label={field.label} placeholder={field.placeholder} value={value}
                style={{ width: `${Math.max(3, value.length + 1)}em` }}
                inputMode={field.key === 'city' ? 'text' : 'decimal'}
                onChange={event => {
                  const next = event.target.value
                  if (!('max' in field) || (/^\d*(\.\d*)?$/.test(next) && next !== '.' && Number(next) <= field.max)) {
                    setSlots({ ...slots, [field.key]: next })
                  }
                }}
                onBlur={() => setActiveSlot(undefined)}
                onKeyDown={event => {
                  if (event.nativeEvent.isComposing || event.keyCode === 229) return
                  if (event.key === 'Enter' || event.key === 'Escape') {
                    event.preventDefault()
                    messageInput.current?.focus()
                  }
                }} />
              {'unit' in field && <span>{field.unit}</span>}
            </> : <button type="button" disabled={Boolean(run)} onClick={() => setActiveSlot(field.key)}>
              {value.trim() ? label : `＋ ${field.label}`}
            </button>}
            {value && activeSlot !== field.key && !run && <button className="chip-remove" type="button" aria-label={`移除${field.label}`}
              onClick={() => setSlots({ ...slots, [field.key]: '' })}><X size={12} /></button>}
          </span>
        })}
        {supportsSlots && <button className="button button-quiet" type="button" ref={conditionsButton} disabled={Boolean(run)}
          aria-expanded={showSlots} onClick={toggleSlots}>{showSlots ? '收起条件' : '＋ 筛选条件'}</button>}
        {files.map(name => <Chip key={name} onRemove={() => setFiles(files.filter(item => item !== name))}>{name}</Chip>)}
      </div>
      <textarea ref={messageInput} aria-label="输入求职需求" placeholder="输入你的求职需求…" rows={2} value={draft} onChange={event => setDraft(event.target.value)}
        onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }}
        onKeyDown={event => {
          if (event.key === 'Enter' && !event.shiftKey && !composing.current && !event.nativeEvent.isComposing && event.keyCode !== 229) {
            event.preventDefault()
            submit()
          }
        }} />
      <div className="composer-tools">
        <IconButton label="添加附件" onClick={() => fileInput.current?.click()}><Paperclip size={16} /></IconButton>
        <input hidden ref={fileInput} type="file" multiple onChange={event => {
          const names = Array.from(event.target.files ?? [], file => file.name)
          setFiles(current => [...new Set([...current, ...names])])
          event.target.value = ''
        }} />
        <div className="composer-spacer" />
        <Dropdown trigger={['click']} menu={{ items: [{ key: 'current', label: model, disabled: true }, { key: 'settings', label: '模型配置' }], onClick: openModel }}>
          <Button tone="quiet" aria-label="模型菜单">{model}<ChevronDown size={14} /></Button>
        </Dropdown>
        {run ? <>
          <Button onClick={run.status === 'running' ? pause : resume}>{run.status === 'running' ? <><CirclePause size={15} />暂停</> : <><Play size={15} />继续</>}</Button>
          <IconButton label="停止生成" onClick={stop}><Square size={15} /></IconButton>
        </> : <Button tone="primary" type="submit" aria-label="发送" disabled={!canSend || sending}><Send size={16} /></Button>}
      </div>
    </form>
  </div>
}

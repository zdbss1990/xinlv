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
type ReplyBlock = { heading?: string; body: string; list?: 'ordered' | 'unordered'; items?: { text: string; number?: number }[]; quote?: boolean }
function cleanReplyLine(line: string) {
  return line.trim().replace(/^#{1,3}\s*/, '').replace(/^\*\*(.*?)\*\*$/, '$1').trim()
}
const orderedMarker = /^((?:\d+[.、)）．]|[一二三四五六七八九十]+[、.]))\s*/
const unorderedMarker = /^(?:[-*]\s+|[•●▪·◦]\s*)/

function parseReplyBlocks(lines: string[]): ReplyBlock[] {
  const blocks: ReplyBlock[] = []
  let current: ReplyBlock | undefined
  for (const raw of lines) {
    const line = raw.trim()
    if (!line) {
      if (current?.body || current?.items?.length) current = undefined
      continue
    }
    const heading = cleanReplyLine(line).replace(/[：:]$/, '')
    if (replyHeadings.has(heading) || /^#{1,6}\s/.test(line)) {
      current = { heading, body: '' }
      blocks.push(current)
      continue
    }
    const marker = orderedMarker.exec(line) ?? unorderedMarker.exec(line)
    const list = marker ? marker[1] ? 'ordered' : 'unordered' : undefined
    const quote = /^>/.test(line)
    if (current && (current.body || current.items?.length) && (current.list !== list || Boolean(current.quote) !== quote)) {
      current = undefined
    }
    if (!current) {
      current = { body: '', list, quote }
      blocks.push(current)
    }
    current.list = list
    current.quote = quote
    if (marker) {
      const item = line.slice(marker[0].length)
      if (item) {
        const number = list === 'ordered' ? /^\d+/.exec(marker[0])?.[0] : undefined
        current.items ??= []
        current.items.push({ text: item, number: number ? Number(number) : undefined })
      }
    } else {
      current.body += (current.body ? '\n' : '') + line
    }
  }
  return blocks
}
export function AssistantReply({ text, streaming }: { text: string; streaming?: boolean }) {
  const normalized=text.replace(/\r\n?/g,'\n').trim(), validationFailure=normalized.includes('模型返回的结构或原文引用无法验证')
  const lines=normalized.split('\n')
  if (streaming && !text.endsWith('\n') && /^(?:\d+|[一二三四五六七八九十]+|[-*])$/.test(lines.at(-1)?.trim() ?? '')) lines.pop()
  const first=lines.findIndex(line=>line.trim())
  const title=first>=0?cleanReplyLine(lines[first]):''
  const second=first>=0?lines.slice(first+1).findIndex(line=>line.trim()):-1
  const metadataIndex=second>=0?first+1+second:-1, metadata=metadataIndex>=0?cleanReplyLine(lines[metadataIndex]):''
  const hasResumeHeader=Boolean(title&&metadata&&title.length<=100&&metadata.length<=90
    && ![title, metadata].some(line => orderedMarker.test(line) || unorderedMarker.test(line))
    && (/^(?:岗位|职位|工作时间|任职时间)\s*[:：]/.test(metadata) ||
      /(?:19|20)\d{2}[.年/-]/.test(metadata) || /(?:工程师|经理|主管|负责人|教师|顾问)$/.test(metadata))
    && !replyHeadings.has(title.replace(/[：:]$/,'')))
  const bodyLines=hasResumeHeader?lines.filter((_,index)=>index!==first&&index!==metadataIndex):lines
  const blocks=parseReplyBlocks(bodyLines)
  const caret = <span className="caret" aria-hidden="true" />
  return <div className={`assistant-reply${validationFailure?' assistant-reply-error':''}`} role={validationFailure?'alert':undefined}>
    {validationFailure&&<strong className="assistant-reply-error-title">本次回复未通过服务端校验</strong>}
    {hasResumeHeader&&<header className="assistant-resume-heading"><h3>{title}</h3><p>{metadata}</p></header>}
    {streaming && !blocks.length && caret}
    {blocks.map((block,index)=>{
      const atEnd = streaming && index === blocks.length - 1
      return <section className={block.heading?'assistant-reply-section':'assistant-reply-block'} key={index}>
      {block.heading&&<h4>{block.heading}</h4>}
      {block.items&&block.list==='ordered'?<ol>{block.items.map((item,itemIndex)=><li key={itemIndex} value={item.number}>{item.text}{atEnd && itemIndex === block.items!.length - 1 && caret}</li>)}</ol>
        :block.items&&block.list==='unordered'?<ul>{block.items.map((item,itemIndex)=><li key={itemIndex}>{item.text}{atEnd && itemIndex === block.items!.length - 1 && caret}</li>)}</ul>
        :block.quote?<blockquote>{block.body.split('\n').map(line=>line.replace(/^>\s?/, '')).join('\n')}</blockquote>
        :block.body ? <p>{block.body}{atEnd && caret}</p> : atEnd && caret}
    </section>})}
  </div>
}
type RewriteAction = 'supply_jd' | 'continue_general' | 'cancel'

function RewritePrompt({ message, command, stream }: {
  message: Session['messages'][number]
  stream?: { generation: number; text: string; reconnecting?: boolean }
  command: (run: string, generation: number, action: RewriteAction, jd?: string) => Promise<void>
}) {
  const [jd, setJd] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const status = message.rewrite_status
  const pending = status === 'queued' || status === 'running'
  if (!message.rewrite_run) return null
  if (status === 'cancelled') return <MessageRow role="assistant"><span role="status">已取消改写</span></MessageRow>
  if (!pending && status !== 'waiting_input') return null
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
    <section className="rewrite-reply-card" aria-busy="true">
      <strong role="status">正在生成改写建议</strong>
      <RewriteSectionTitle title={message.section_title} />
      {stream?.reconnecting && <p role="status">连接中断，正在重连…</p>}
      {stream?.generation === generation ? <AssistantReply text={stream.text} streaming /> :
        <span className="caret" aria-hidden="true" />}
    </section>
    <div className="rewrite-suggestion-actions">
      {message.rewrite_mode === 'targeted' && <Button tone="quiet" disabled={busy}
        onClick={() => void invoke('continue_general')}>改为通用优化</Button>}
      <Button className="rewrite-cancel-button" tone="quiet" disabled={busy} onClick={() => void invoke('cancel')}>取消改写</Button>
    </div>
    {error && <p role="alert">{error}</p>}
  </MessageRow>

  return <MessageRow role="assistant">
    <section className="w-[min(440px,100%)] rounded-xl border border-line bg-white p-3 text-xs"
      aria-label="补充岗位描述">
      <div className="mb-2 flex items-center gap-2">
        <strong>补充岗位描述</strong>
        <Tag color="gold">等待补充</Tag>
      </div>
      <p className="mb-2 text-muted">补充岗位描述后，我可以按岗位要求调整这段。</p>
      <Input.TextArea aria-label="岗位 JD" placeholder="粘贴岗位职责与任职要求…" rows={3}
        maxLength={6000} value={jd} disabled={busy} onChange={event => setJd(event.target.value)} />
      <div className="mt-2 flex flex-wrap gap-2">
        <Button tone="primary" disabled={busy || !jd.trim()} onClick={() => void invoke('supply_jd')}>补充并继续</Button>
        <Button disabled={busy} onClick={() => void invoke('continue_general')}>改为通用优化</Button>
        <Button tone="quiet" disabled={busy} onClick={() => void invoke('cancel')}>取消</Button>
      </div>
      {error && <p role="alert">{error}</p>}
    </section>
  </MessageRow>
}

function RewriteSectionTitle({ title }: { title?: string }) {
  if (!title || title === '待确认范围') return null
  const name = title.replace(/（第 \d+ 页）$/, '')
  const date = /\s+((?:19|20)\d{2}[.年/-].*)$/.exec(name)
  const heading = date ? name.slice(0, date.index) : name
  const [company, ...role] = heading.split(/\s*[｜|丨]\s*|\s+[—–·-]\s+/)
  return <header className="assistant-resume-heading">
    <h3>{company}</h3>
    {role.length > 0 && <p>{role.join(' · ')}</p>}
    {date && <p>{date[1]}</p>}
  </header>
}

function RewriteReply({ message, compare, continueRewrite }: {
  message: Session['messages'][number]
  compare: (id: string) => void
  continueRewrite: (id: string) => void
}) {
  const id = message.suggestion_id!
  if (message.suggestion_state === 'applied') return <div className="rewrite-reply-card rewrite-applied-card">
    <strong className="rewrite-suggestion-state">已应用{message.applied_version != null && ' · v' + message.applied_version}</strong>
    <Button tone="quiet" onClick={() => compare(id)}>撤销修改</Button>
  </div>
  if (message.suggestion_state === 'undone' || message.suggestion_state === 'withdrawn') {
    return <span className="rewrite-suggestion-state">{message.suggestion_state === 'undone' ? '已撤销' : '已撤回'}</span>
  }
  return <section className="rewrite-reply-card" aria-label="改写建议">
    <header className="rewrite-suggestion-actions">
      <strong>AI 改写建议</strong><Tag color="blue">{message.suggestion_state === 'needs_review' ? '待核对' : '待确认'}</Tag>
    </header>
    <RewriteSectionTitle title={message.section_title} />
    <div className="resume-comparison-grid">
      <article className="resume-comparison-pane resume-comparison-original">
        <strong>原文</strong><AssistantReply text={message.before_text ?? ''} />
      </article>
      <article className="resume-comparison-pane resume-comparison-proposed">
        <strong>AI 改写建议</strong><AssistantReply text={message.text} />
      </article>
    </div>
    <div className="rewrite-suggestion-actions">
      <Button tone="primary" onClick={() => compare(id)}>
        {message.suggestion_state === 'needs_review' ? '查看对比' : '对比并替换'}
      </Button>
      <Button onClick={() => continueRewrite(id)}>继续优化</Button>
    </div>
  </section>
}

export function Conversation({ session, openJob, compare, openFile, rewriteCommand, rewriteStreams, continueRewrite }: {
  session: Session; openJob: (job: Job) => void; openFile: (id: string) => void; compare: (id: string) => void
  rewriteStreams: Record<string, NonNullable<Parameters<typeof RewritePrompt>[0]['stream']>>
  continueRewrite: (id: string) => void
  rewriteCommand: Parameters<typeof RewritePrompt>[0]["command"]
}) {
  const viewport = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const [showLatest, setShowLatest] = useState(false)
  useEffect(() => {
    if (follow.current && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight
  }, [session.messages, rewriteStreams])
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
          {!message.suggestion_id && message.text && (message.role === 'user'
            ? <p className="bubble">{message.text}</p>
            : <AssistantReply text={message.text} />)}
          {message.jobIds && <JobTable rows={jobs.filter(job => message.jobIds?.includes(job.id))} open={openJob} />}
          {message.suggestion_id && <RewriteReply message={message} compare={compare} continueRewrite={continueRewrite} />}
          {message.role === 'assistant' && message.text && !message.suggestion_id && <div className="message-actions">
            <Dropdown trigger={['click']} menu={{ items: [{ key: 'copy', label: '复制回复' }],
              onClick: ({ key }) => { if (key === 'copy' && navigator.clipboard) void navigator.clipboard.writeText(message.text) },
            }}>
              <span><IconButton label="更多回复操作"><Ellipsis size={16} /></IconButton></span>
            </Dropdown>
          </div>}
          {message.partial && <small className="muted">回复未完成</small>}
        </MessageRow>
          {message.role === 'user' && <RewritePrompt message={message} command={rewriteCommand} stream={rewriteStreams[message.rewrite_run ?? ""]} />}
        </Fragment>)}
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

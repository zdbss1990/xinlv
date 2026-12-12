import { apiFetch } from '../../lib/api'
import { AutoComplete, Button as AntButton, Dropdown, Input, Tag, Select, Radio, Tooltip } from 'antd'
import { hasRewriteInstruction, rewriteShortcuts, type ShortcutId } from '../resumes/rewriteShortcuts'
import { Choice } from '../../components/Select'
import { useCallback, useEffect, useMemo, useRef, useState, Fragment, type ReactNode } from 'react'
import { Bike, Car, ChevronDown, FileText, MapPin, CircleDot, Pause, Play, Send, SlidersHorizontal, TrainFront, UserRound, Ellipsis } from 'lucide-react'
import { Brand, Button, Chip, IconButton } from '../../components/ui'
import { jobs, type Job } from '../jobs/data'
import { JobResultCard } from '../jobs/Jobs'
import { rewriteRequest, type SuggestionAction } from '../resumes/rewriteApi'
import { diffCharacters } from './rewriteDiff'
import { activeChatStates, skills, structuredRequestText, type ChatControl, type Session, type Skill, type Slots } from './conversation'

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
type RewriteAction = 'supply_jd' | 'continue_general' | 'cancel' | 'retry'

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
  if (!pending && status !== 'waiting_input' && status !== 'failed') return null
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
  if (status === 'failed') return <MessageRow role="assistant">
    <Button disabled={busy} onClick={() => void invoke('retry')}>重试同一选区</Button>
    {error && <p role="alert">{error}</p>}
  </MessageRow>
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
  const [company, ...role] = heading.trim().split(/\s*[｜|丨]\s*|\s+[—–·-]\s+|\s{2,}/)
  return <header className="assistant-resume-heading">
    <h3>{company}</h3>
    {role.length > 0 && <p>{role.join(' · ')}</p>}
    {date && <p>{date[1]}</p>}
  </header>
}

function RewriteComparison({ original, revised }: { original: string; revised: string }) {
  const rows = useMemo(() => {
    const lines = (text: string) => text.replace(/\r\n?/g, '\n').trim().split('\n')
    const before = lines(original)
    const after = lines(revised)
    const read = (value = '') => {
      const line = value.trim()
      const ordered = orderedMarker.exec(line)?.[0]
      const marker = ordered ?? unorderedMarker.exec(line)?.[0]
      const list = ordered ? 'ol' : marker ? 'ul' : undefined
      const heading = cleanReplyLine(line)
      const isHeading = !marker && (replyHeadings.has(heading.replace(/[：:]$/, '')) || /^#{1,6}\s/.test(line))
      return { marker, list, heading: isHeading, text: marker ? line.slice(marker.length) : isHeading ? heading : line }
    }
    return Array.from({ length: Math.max(before.length, after.length) }, (_, index) => {
      const left = read(before[index])
      const right = read(after[index])
      const [deleted, inserted] = diffCharacters(left.text, right.text)
      return [{ ...left, segments: deleted }, { ...right, segments: inserted }] as const
    })
  }, [original, revised])

  return <div className="rewrite-comparison" style={{ gridTemplateRows: 'auto repeat(' + rows.length + ', auto)' }}>
    {([0, 1] as const).map(side => {
      const lines = rows.map(pair => pair[side])
      const content = (line: typeof lines[number]) => line.segments.map((segment, part) => !segment.changed
        ? <Fragment key={part}>{segment.text}</Fragment>
        : side ? <ins key={part}>{segment.text}</ins> : <del key={part}>{segment.text}</del>)
      return <section key={side} aria-label={side ? 'AI 改写建议' : '原文'}
        className={side ? 'rewrite-column rewrite-column-proposed' : 'rewrite-column rewrite-column-original'}>
        <h4><span className="rewrite-column-label">{side ? 'AI 改写建议' : '原文'}</span></h4>
        {lines.map((line, index) => {
          if (!line.list) return line.heading ? <h5 key={index}>{content(line)}</h5> : <p key={index}>{content(line)}</p>
          if (lines[index - 1]?.list === line.list) return null
          let end = index + 1
          while (lines[end]?.list === line.list) end++
          const List = line.list === 'ol' ? 'ol' : 'ul'
          return <List key={index} role="list" className="rewrite-list" style={{ gridRow: 'span ' + (end - index) }}>
            {lines.slice(index, end).map((item, offset) => <li key={offset} className="rewrite-list-line">
              <span className="rewrite-list-marker">{item.marker?.trim()}</span><span>{content(item)}</span>
            </li>)}
          </List>
        })}
      </section>
    })}
  </div>
}

function RewriteReviewFindings({ findings }: { findings: NonNullable<Session['messages'][number]['review_findings']> }) {
  if (!findings.length) return <p className="rewrite-review-error">此历史建议的拦截明细未记录，请继续优化后重新核对。</p>
  return <ul className="rewrite-review-error">
    {findings.map((finding, index) => <li key={`${finding.code}-${index}`}>
      {finding.code === 'INSUFFICIENT_REWRITE' ? '正文改写幅度不足，请继续优化。'
        : ['PDF_LAYOUT_UNSAFE', 'CONCISE_TARGET_MISSED', 'CONTRIBUTION_TARGET_MISSED', 'DRAFT_PARTIAL'].includes(finding.code) && 'values' in finding
          ? finding.values.join('；')
        : finding.code === 'UNSUPPORTED_LINE_QUANTITIES' ? '原文对应行未包含这些数字：' + finding.lines.map(item => '第 ' + item.line + ' 行（' + item.values.join('、') + '）').join('；')
        : (finding.code === 'MODEL_CONCERNS' ? '模型报告疑虑：' : '规则发现原文未包含的术语、职责词或数字：') + finding.values.join('；')}
    </li>)}
  </ul>
}

type RewriteDiagnostic = {
  section_id: string
  source_version: number
  reason: string
  attempts: {
    generation: number
    reason: string
    source: string
    raw?: string
    parsed_text?: string
    issues?: { paragraph?: number; code: string }[]
    kept?: string[]
  }[]
}

function RewriteRunDetails({ sessionId, run }: { sessionId: string; run: string }) {
  const [diagnostic, setDiagnostic] = useState<RewriteDiagnostic>()
  const [error, setError] = useState('')
  return <details onToggle={event => {
    if (event.currentTarget.open) void rewriteRequest<RewriteDiagnostic>(
      `${encodeURIComponent(sessionId)}/runs/${encodeURIComponent(run)}/diagnostics`,
    ).then(data => { setDiagnostic(data); setError('') })
      .catch(() => setError('无法读取本次运行明细。'))
  }}>
    <summary>查看运行明细</summary>
    <p>Run ID · {run}</p>
    {error && <p role="alert">{error}</p>}
    {diagnostic && <>
      <p>选区 {diagnostic.section_id} · 源版本 {diagnostic.source_version} · {diagnostic.reason}</p>
      {!diagnostic.attempts.length && <p>本次运行没有可用的逐次记录。</p>}
      {diagnostic.attempts.map(attempt => <details key={attempt.generation}>
        <summary>第 {attempt.generation} 次 · {attempt.reason}</summary>
        {attempt.issues?.map((issue, index) => <p key={index}>
          {issue.paragraph ? `第 ${issue.paragraph} 段 · ` : ''}{issue.code}
        </p>)}
        <label>模型输入<textarea readOnly rows={4} value={attempt.source} /></label>
        <label>模型原始回复<textarea readOnly rows={4} value={attempt.raw ?? ''} /></label>
        <label>已解析正文<textarea readOnly rows={4} value={attempt.parsed_text ?? ''} /></label>
        <label>保留段落<textarea readOnly rows={4} value={attempt.kept?.join('\n') ?? ''} /></label>
      </details>)}
    </>}
  </details>
}

function RewriteReply({ message, settle, continueRewrite }: {
  message: Session['messages'][number]
  settle: (message: Session['messages'][number], action: SuggestionAction) => Promise<void>
  continueRewrite: (id: string, instruction?: string, fitToPdf?: boolean) => void
}) {
  const [reviewAnswer, setReviewAnswer] = useState('')
  const [copyStatus, setCopyStatus] = useState('')
  const [action, setAction] = useState<SuggestionAction>()
  const pending = useRef(false)
  const [error, setError] = useState('')
  const submit = async (next: SuggestionAction) => {
    if (pending.current) return
    pending.current = true
    setAction(next)
    setError('')
    try { await settle(message, next) }
    catch (cause) { setError(cause instanceof Error ? cause.message : '操作失败，请重试。') }
    finally { pending.current = false; setAction(undefined) }
  }
  const state = message.suggestion_state
  const review = state === 'needs_review'
  const findings = message.review_findings ?? []
  const onlyFinding = findings.length === 1 ? findings[0] : undefined
  const layoutOnly = onlyFinding?.code === 'PDF_LAYOUT_UNSAFE'
  const partialDraft = findings.some(finding => finding.code === 'DRAFT_PARTIAL')
  const concerns = findings.flatMap(finding => finding.code === 'MODEL_CONCERNS' ? finding.values : [])
  const question = concerns.length === 1 ? concerns[0] : undefined
  const unchanged = state === 'unchanged' || (state === 'pending' || review) &&
    message.before_text !== undefined &&
    message.before_text.trim().split(/\r\n?|\n/).map(line => line.trim()).join('\n') ===
      message.text.trim().split(/\r\n?|\n/).map(line => line.trim()).join('\n')
  if (unchanged) return <section className="rewrite-reply-card rewrite-review-card" aria-label="改写建议">
    <div className="rewrite-review-status">
      <strong role="status">正文未变化</strong>
      <Button onClick={() => continueRewrite(message.suggestion_id!)}>继续优化</Button>
    </div>
    <p>建议与原文一致，简历版本未更新。</p>
    {findings.length > 0 && <RewriteReviewFindings findings={findings} />}
  </section>
  if (state === 'applied' || state === 'undone' || state === 'withdrawn') {
    const version = state === 'applied' ? message.applied_version : state === 'undone' ? message.undone_version : undefined
    return <section className="rewrite-reply-card rewrite-review-card">
      <div className="rewrite-review-status">
        <strong role="status">{state === 'applied' ? '已应用' : state === 'undone' ? '已撤销' : '已撤回'}{version != null && ' · v' + version}</strong>
        {state === 'applied' && <Button disabled={Boolean(action)} onClick={() => void submit('undo')}>{action ? '撤销中…' : '撤销'}</Button>}
      </div>
      {error && <p className="rewrite-review-error" role="alert">{error}</p>}
    </section>
  }
  return <section className="rewrite-reply-card rewrite-review-card" aria-label="改写建议" aria-busy={Boolean(action)}>
    <header className="rewrite-suggestion-actions">
      <strong>AI 改写建议</strong><Tag color="blue">{layoutOnly ? '成稿可保留 · PDF 待适配' : partialDraft ? '已保留部分成稿' : review ? '待核对' : '待确认 · 尚未写入'}</Tag>
    </header>
    <RewriteSectionTitle title={message.section_title} />
    <RewriteComparison original={message.comparison_before ?? message.before_text ?? ''} revised={message.text} />
    {Boolean(message.paragraph_evidence?.length) && <details className="rewrite-review-error">
      <summary>查看各段原文依据</summary>
      <ol>{message.paragraph_evidence?.map((quotes, index) =>
        <li key={index}>第 {index + 1} 段：{quotes.join(' / ')}</li>)}</ol>
    </details>}
    {review && <RewriteReviewFindings findings={findings} />}
    {review && question &&
      <div className="rewrite-review-actions">
        <input aria-label="疑点核对回复" placeholder="确认原文或补充这一处" value={reviewAnswer}
          onChange={event => setReviewAnswer(event.target.value)} />
        <Button disabled={!reviewAnswer.trim()} onClick={() => continueRewrite(message.suggestion_id!,
          `针对疑点「${question}」，用户回复：${reviewAnswer.trim()}。只处理该处，保留其他成稿。`)}>带回复继续</Button>
        <Button onClick={() => continueRewrite(message.suggestion_id!,
          `保留疑点「${question}」涉及的原文，只优化其他已核实内容。`)}>保留原句继续</Button>
      </div>}
    {review && findings.some(finding => finding.code === 'PDF_LAYOUT_UNSAFE') &&
      <Button onClick={() => continueRewrite(message.suggestion_id!,
        '根据当前草稿生成适合原 PDF 位置的精简版。保留关键事实和原文结构，每个条目控制在原行可用宽度内。', true)}>
        生成原位精简版
      </Button>}

    {Boolean(message.metric_hints?.length) && <div>
      <strong>可补充的量化依据</strong>
      <ul>{message.metric_hints?.map(hint => <li key={hint}>{hint}</li>)}</ul>
    </div>}
    {error && <p className="rewrite-review-error" role="alert">{error}</p>}
    <footer className="rewrite-review-actions">
      {(partialDraft || layoutOnly || state === 'pending') && <Button onClick={async () => {
        try { await navigator.clipboard.writeText(message.text); setCopyStatus('已复制成稿') }
        catch { setCopyStatus('复制失败，可选择正文手动复制。') }
      }}>复制可用正文</Button>}
      {copyStatus && <span role="status">{copyStatus}</span>}
      <Button tone="quiet" disabled={Boolean(action)} onClick={() => void submit('withdraw')}>撤回建议</Button>
      <Button disabled={Boolean(action)} onClick={() => continueRewrite(message.suggestion_id!)}>继续优化</Button>
      <Button tone="primary" disabled={Boolean(action) || state !== 'pending'} onClick={() => void submit('apply')}>
        {action === 'apply' ? '保存中…' : '确认替换'}
      </Button>
    </footer>
  </section>
}

function ChatProgress({ sessionId, run, initialStatus, initialGeneration, initialEventId, refresh, onUpdate, openFile, onControl }: {
  sessionId: string
  run: string
  initialStatus: string
  initialGeneration: number
  initialEventId: number
  refresh: () => Promise<void>
  onUpdate: () => void
  onControl: (sessionId: string, control: ChatControl) => void
  openFile: (id: string) => void
}) {
  const [state, setState] = useState({ status: initialStatus, generation: initialGeneration, text: '', reason: '', eventId: initialEventId })
  const [offline, setOffline] = useState(false)
  const [error, setError] = useState('')
  const onOpenFile = useRef(openFile)
  onOpenFile.current = openFile
  const controlHandler = useRef(onControl)
  controlHandler.current = onControl
  useEffect(() => {
    controlHandler.current(sessionId, { id: run, status: state.status, generation: state.generation, eventId: state.eventId })
  }, [run, sessionId, state.status, state.generation, state.eventId])
  const path = '/api/chat/' + encodeURIComponent(sessionId) + '/runs/' + encodeURIComponent(run)

  useEffect(() => {
    const source = new EventSource(path + '/events')
    let cursor = 0
    let alive = true
    let terminal = false
    const sync = () => void refresh().then(() => { if (alive) source.close() })
      .catch(() => { if (alive) setError('回复已保存，暂时无法同步，可刷新重试。') })
    source.onopen = () => {
      setOffline(false)
      if (terminal) sync()
    }
    source.onerror = () => { if (alive && !terminal) setOffline(true) }
    source.onmessage = event => {
      const sequence = Number(event.lastEventId)
      if (sequence <= cursor) return
      cursor = sequence
      const update = JSON.parse(event.data) as {
        status: string; generation: number; reason: string; delta?: string; attachment?: string
      }
      setState(previous => update.generation < previous.generation ? previous : {
        status: sequence >= previous.eventId ? update.status : previous.status,
        generation: update.generation, reason: sequence >= previous.eventId ? update.reason : previous.reason,
        eventId: Math.max(sequence, previous.eventId),
        text: (update.generation === previous.generation ? previous.text : '') + (update.delta ?? ''),
      })
      terminal = !activeChatStates.has(update.status)
      if (terminal) {
        if (update.attachment) onOpenFile.current(update.attachment)
        sync()
      }
    }
    return () => { alive = false; source.close() }
  }, [path, refresh])

  useEffect(onUpdate, [onUpdate, state.text, state.status])

  const label = state.status === 'paused'
    ? state.reason === 'WORKER_RESTART' ? '服务重启已暂停，继续会重新生成' : '已暂停，继续会重新生成'
    : state.status === 'waiting_input' ? '等待附件解析完成…'
      : state.status === 'queued' ? '等待生成…' : state.status === 'running' ? '正在生成回复…' : '正在同步回复…'
  return <MessageRow role="assistant">
    <div className="rewrite-reply-card" aria-label="问答执行状态">
      <span role="status">{offline ? '连接中断，正在重连…' : label}</span>
      {state.text && <AssistantReply text={state.text} streaming={state.status === 'running'} />}
      {error && <p role="alert">{error}</p>}
    </div>
  </MessageRow>
}

export function Conversation({ session, openJob, commuteJob, settleSuggestion, openFile, rewriteCommand, rewriteStreams, continueRewrite, refreshChat, onControl }: {
  session: Session; openJob: (job: Job) => void; commuteJob: (job: Job) => void; openFile: (id: string) => void; settleSuggestion: Parameters<typeof RewriteReply>[0]["settle"]
  rewriteStreams: Record<string, NonNullable<Parameters<typeof RewritePrompt>[0]['stream']>>
  continueRewrite: (id: string, instruction?: string, fitToPdf?: boolean) => void
  refreshChat: () => Promise<void>
  onControl: (sessionId: string, control: ChatControl) => void
  rewriteCommand: Parameters<typeof RewritePrompt>[0]["command"]
}) {
  const viewport = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const [showLatest, setShowLatest] = useState(false)
  const [activeAnchor, setActiveAnchor] = useState<string>()
  const turns = session.messages.filter(message => message.role === 'user')
  const showAnchors = turns.length >= 3
  const jumpTo = (id: string) => {
    const el = viewport.current
    const target = Array.from(el?.querySelectorAll<HTMLElement>('[data-message-anchor]') ?? [])
      .find(node => node.dataset.messageAnchor === id)
    if (!el || !target) return
    follow.current = false
    el.scrollTo({ top: el.scrollTop + target.getBoundingClientRect().top - el.getBoundingClientRect().top - 12 })
    setActiveAnchor(id)
  }
  const followOutput = useCallback(() => {
    if (follow.current && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight
  }, [])
  useEffect(followOutput, [session.messages, rewriteStreams, followOutput])
  return <section className="conversation" aria-label="对话">
    <div className="conversation-scroll" ref={viewport} onScroll={() => {
      const el = viewport.current
      if (!el) return
      follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 72
      setShowLatest(!follow.current)
      const top = el.getBoundingClientRect().top
      const nodes = Array.from(el.querySelectorAll<HTMLElement>('[data-message-anchor]'))
        .filter(node => node.dataset.messageRole === 'user')
      const latest = follow.current ? nodes.at(-1) : nodes.filter(node => node.getBoundingClientRect().top <= top + 24).at(-1) ?? nodes[0]
      setActiveAnchor(latest?.dataset.messageAnchor)
    }}>
      <div className="conversation-inner">
        {!session.messages.length && <div className="chat-empty"><Brand small /><h1>今天想推进哪一步？</h1></div>}
        {session.messages.map(message => <div key={message.id} data-message-anchor={message.id} data-message-role={message.role}><MessageRow role={message.role}>
          {message.progress && <details className="progress"><summary>{message.partial ? '已停止' : '已完成 · 查看执行过程'}</summary><div className="progress-copy">{message.progress}</div></details>}
          {message.role === 'user' && <div className="message-references">
            {message.file_name && <button type="button" className="resume-file-card"
              title={message.file_name} disabled={!message.file_available || !message.file_id}
              onClick={() => { if (message.file_id) openFile(message.file_id) }}>
              <FileText size={16} aria-hidden="true" />
              <span className="resume-file-name">{message.file_name}</span>
              {message.chat_attachment_version != null && <span>{message.chat_attachment_version ? 'v' + message.chat_attachment_version : '原版'}</span>}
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
          {message.jobIds && <div className="job-result-list">{jobs.filter(job => message.jobIds?.includes(job.id)).map(job => <JobResultCard key={job.id} job={job} open={() => openJob(job)} commute={() => commuteJob(job)}/>)}</div>}
          {message.suggestion_id && <RewriteReply message={message} settle={settleSuggestion} continueRewrite={continueRewrite} />}
          {message.role === 'assistant' && message.rewrite_run &&
            <RewriteRunDetails sessionId={session.id} run={message.rewrite_run} />}
          {message.role === 'assistant' && message.text && !message.suggestion_id && <div className="message-actions">
            <Dropdown trigger={['click']} menu={{ items: [{ key: 'copy', label: '复制回复' }],
              onClick: ({ key }) => { if (key === 'copy' && navigator.clipboard) void navigator.clipboard.writeText(message.text) },
            }}>
              <span><IconButton label="更多回复操作"><Ellipsis size={16} /></IconButton></span>
            </Dropdown>
          </div>}
          {message.role === 'assistant' && message.chat_status === 'cancelled' && message.text !== '已停止生成。' &&
            <small className="muted">已停止生成，以上为部分回复</small>}
          {message.partial && <small className="muted">回复未完成</small>}
        </MessageRow>
          {message.role === 'user' && <RewritePrompt message={message} command={rewriteCommand} stream={rewriteStreams[message.rewrite_run ?? ""]} />}
          {message.chat_run && activeChatStates.has(message.chat_status ?? '') &&
            <ChatProgress sessionId={session.id} run={message.chat_run} initialStatus={message.chat_status!}
              initialGeneration={message.chat_generation ?? 1} initialEventId={message.chat_event_id ?? 0} refresh={refreshChat} onUpdate={followOutput} openFile={openFile} onControl={onControl} />}
        </div>)}
      </div>
    </div>
    {showAnchors && <nav className="conversation-anchors" aria-label="消息导航">
      {turns.map((message, index) => <Tooltip key={message.id} placement="left" title={message.text.slice(0, 80) || `第 ${index + 1} 轮`}>
        <button type="button" className={`conversation-anchor ${(activeAnchor ?? turns.at(-1)?.id) === message.id ? 'is-active' : ''}`}
          aria-label={`跳转第 ${index + 1} 轮消息`}
          aria-current={(activeAnchor ?? turns.at(-1)?.id) === message.id ? 'location' : undefined}
          onClick={() => jumpTo(message.id)}><span /></button>
      </Tooltip>)}
    </nav>}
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
  attachmentBusy: boolean
  resumeImport: (toolbar: ReactNode, conditions: ReactNode, editor: ReactNode, actions: ReactNode) => ReactNode
  shortcutIds?: ShortcutId[]
  instruction?: { text: string }
  consumeInstruction: () => void
  run?: ChatControl
  commandBusy?: boolean
  send: (text: string) => Promise<void>
  pause?: () => void
  resume?: () => void
  stop?: () => void
}
const cityOptions = '北京 上海 天津 重庆 石家庄 太原 呼和浩特 沈阳 大连 长春 哈尔滨 南京 苏州 无锡 常州 南通 徐州 扬州 镇江 盐城 泰州 宿迁 连云港 淮安 杭州 宁波 温州 嘉兴 绍兴 金华 湖州 台州 舟山 衢州 丽水 合肥 芜湖 蚌埠 福州 厦门 泉州 莆田 漳州 南昌 九江 济南 青岛 烟台 潍坊 威海 淄博 临沂 济宁 德州 郑州 洛阳 开封 新乡 武汉 宜昌 襄阳 长沙 株洲 湘潭 岳阳 衡阳 广州 深圳 佛山 东莞 珠海 惠州 中山 江门 汕头 湛江 南宁 桂林 柳州 海口 三亚 成都 绵阳 德阳 贵阳 遵义 昆明 大理 拉萨 西安 咸阳 宝鸡 兰州 西宁 银川 乌鲁木齐 香港 澳门'.split(' ')
const extraJobFields = [
  { key: 'employment', label: '求职类型', options: ['全职', '实习', '兼职'] },
  { key: 'experience', label: '工作经验', options: ['1年以内', '1–3年', '3–5年', '5–10年', '10年以上'] },
  { key: 'education', label: '学历要求', options: ['大专', '本科', '硕士', '博士'] },
  { key: 'industry', label: '公司行业', options: ['人工智能', '互联网', '企业服务', '金融', '电子商务', '制造业', '其他'] },
  { key: 'scale', label: '公司规模', options: ['20人以下', '20–99人', '100–499人', '500–999人', '1000人以上'] },
  { key: 'funding', label: '融资阶段', options: ['未融资', '天使轮', 'A轮', 'B轮', 'C轮及以后', '已上市'] },
  { key: 'company', label: '指定公司' },
] as const

function PlaceInput({ label, value, city, disabled, onChange, placeholder }: { label: string; value: string; city: string; disabled: boolean; onChange: (value: string) => void; placeholder: string }) {
  const [options, setOptions] = useState<{ value: string; label: ReactNode }[]>([])
  const [hint, setHint] = useState('')
  const [query, setQuery] = useState('')
  useEffect(() => {
    setOptions([])
    setHint('')
    if (disabled || query.trim().length < 2) return
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      try {
        const res = await apiFetch('/api/maps/suggestions?' + new URLSearchParams({ query: query.trim(), city: city || '全国' }), { signal: controller.signal })
        if (!res.ok) { setHint('地点联想暂不可用，可手动填写'); return }
        const data = await res.json()
        if (controller.signal.aborted) return
        if (!data.available) { setHint('地图服务未配置，可手动填写'); return }
        setOptions(Array.from(new Map<string, { value: string; label: ReactNode }>((data.items as { name: string; address: string }[]).map(item => {
          const value = [item.address, item.name].filter(Boolean).join(' ')
          return [value, { value, label: <div><strong>{item.name}</strong><div className="muted">{item.address}</div></div> }]
        })).values()))
      } catch { if (!controller.signal.aborted) setHint('地点联想暂不可用，可手动填写') }
    }, 550)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [query, city, disabled])
  return <><div className="place-input-row">{label === '出发地' ? <CircleDot size={17}/> : <MapPin size={17}/>}<AutoComplete aria-label={label} value={value} options={options} disabled={disabled}
    onChange={onChange} onSearch={setQuery} onSelect={() => { setQuery(''); setOptions([]) }} allowClear placeholder={placeholder} /></div>
    {hint && <small className="muted" role="status">{hint}</small>}</>
}

function invalidNumber(value: string, max: number, integer = false) {
  return Boolean(value && (!(integer ? /^\d+$/ : /^\d+(\.\d+)?$/).test(value) || Number(value) > max))
}

export function Composer({ skill, setSkill, slots, setSlots, model, openModel, attachmentBusy, resumeImport, shortcutIds, instruction, consumeInstruction, run, commandBusy, send, pause, resume, stop }: ComposerProps) {
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState('')
  const [showSlots, setShowSlots] = useState(false)
  const [slotDraft, setSlotDraft] = useState(slots)
  const messageInput = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (!instruction) return
    setDraft(current => current.trim() === instruction.text ? current : current ? `${current.trimEnd()}\n${instruction.text}` : instruction.text)
    consumeInstruction()
    messageInput.current?.focus()
  }, [instruction, consumeInstruction])
  const composing = useRef(false)
  const jobMode = skill === '岗位筛选'
  const commuteMode = skill === '核对通勤'
  const salaryValue = slots.salary || slots.salaryMax ? `${slots.salary}:${slots.salaryMax}` : undefined
  const salaryOptions = ['0:5', '5:10', '10:15', '15:20', '20:30', '30:40', '40:50', '50:100', '100:']
  if (salaryValue && !salaryOptions.includes(salaryValue)) salaryOptions.push(salaryValue)
  const salaryLabel = (value: string) => { const [min, max] = value.split(':'); return max ? `${min || '0'}–${max}K` : `${min}K以上` }
  const summary = jobMode ? [slots.city, slots.job, salaryValue ? salaryLabel(salaryValue) : '', ...extraJobFields.map(({ key }) => slots[key])].filter(Boolean) : []
  const invalid = jobMode && (invalidNumber(slots.salary, 999) || invalidNumber(slots.salaryMax, 999) ||
    Boolean(slots.salary && slots.salaryMax && Number(slots.salary) > Number(slots.salaryMax))) ||
    commuteMode && invalidNumber(slots.commute, 300, true)
  const toggleSlots = (open: boolean) => {
    if (open) setSlotDraft(slots)
    setShowSlots(open)
  }
  const applySlots = () => {
    setSlots({ ...slots, ...Object.fromEntries(extraJobFields.map(({ key }) => [key, slotDraft[key].trim()])) })
    setShowSlots(false)
  }
  const requestText = structuredRequestText(skill, slots, draft)
  const canSend = !invalid && (hasRewriteInstruction(requestText, shortcutIds ?? []) ||
    commuteMode && Boolean(slots.origin.trim() && slots.destination.trim()))
  const update = (key: keyof Slots, value: string) => setSlots({ ...slots, [key]: value })
  const submit = async () => {
    if (sending || run || commandBusy || attachmentBusy || !canSend) return
    setSending(true)
    setSendError('')
    try {
      await send(requestText)
      setDraft('')
    } catch (error) { setSendError(String(error)) }
    finally { setSending(false) }
  }
  return <div className="composer-shell">
    <form className={`composer ${commuteMode ? 'composer-commute-mode' : jobMode ? 'composer-job-mode' : ''}`} onSubmit={event => { event.preventDefault(); submit() }}>
      {sendError && <p role="alert">{sendError}</p>}
      {sending && <p role="status">正在等待回复…</p>}
      {resumeImport(<div className="skill-control"><SlidersHorizontal size={14} /><Choice label="技能" value={skill} disabled={Boolean(run)}
        options={skills} onChange={value => { setShowSlots(false); setSkill(value as Skill) }} /></div>, jobMode && <AntButton disabled={Boolean(run)} aria-expanded={showSlots} onClick={() => toggleSlots(!showSlots)}>
          {showSlots ? '收起筛选' : '更多筛选'} <ChevronDown size={13} aria-hidden="true" />
        </AntButton>, <>
      {jobMode && <div className="workspace-structured-form" aria-label="岗位筛选面板">
        <div className="composer-job-filters" role="group" aria-label="岗位筛选条件">
        <label><span>工作地点</span><Select aria-label="工作地点" showSearch placeholder="选择城市" allowClear
          disabled={Boolean(run)} value={slots.city || undefined} options={Array.from(new Set([...cityOptions, ...(slots.city ? [slots.city] : [])])).map(value => ({ value, label: value }))}
          onChange={value => update('city', value ?? '')} /></label>
        <label><span>岗位名称</span><Input aria-label="岗位名称" placeholder="如 AI 应用开发" allowClear maxLength={100}
          disabled={Boolean(run)} value={slots.job} onChange={event => update('job', event.target.value)} /></label>
        <label><span>薪资待遇</span><Select aria-label="薪资待遇" placeholder="不限" allowClear disabled={Boolean(run)}
          value={salaryValue} options={salaryOptions.map(value => ({ value, label: salaryLabel(value) }))}
          onChange={value => { const [salary, salaryMax] = (value ?? ':').split(':'); setSlots({ ...slots, salary, salaryMax }) }} /></label>
        </div>
        {showSlots && <div className="composer-filter-panel inline-filter-panel" role="group" aria-label="编辑筛选条件">
          {extraJobFields.map(field => <label className="composer-filter-field" key={field.key}>
            <span>{field.label}</span>
            {'options' in field ? <Select aria-label={field.label} value={slotDraft[field.key] || undefined}
              placeholder="不限" allowClear disabled={Boolean(run)} options={field.options.map(value => ({ value, label: value }))}
              onChange={value => setSlotDraft(current => ({ ...current, [field.key]: value ?? '' }))} />
              : <Input aria-label={field.label} allowClear maxLength={100} value={slotDraft[field.key]} disabled={Boolean(run)}
                placeholder="输入感兴趣的公司名称" onChange={event => setSlotDraft(current => ({ ...current, [field.key]: event.target.value }))} />}
          </label>)}
          <div className="composer-filter-actions">
            <AntButton disabled={Boolean(run)} onClick={() => setSlotDraft(current => {
              const cleared = { ...current }; for (const field of extraJobFields) cleared[field.key] = ''; return cleared
            })}>重置更多条件</AntButton>
            <AntButton type="primary" disabled={Boolean(run)} onClick={applySlots}>应用筛选</AntButton>
          </div>
        </div>}
      </div>}
      {commuteMode && <div className="composer-commute-filters workspace-structured-form" role="group" aria-label="通勤查询条件">
        <label><span>出发地</span><PlaceInput label="出发地" placeholder="小区、地铁站或具体地址" city={slots.city} disabled={Boolean(run)} value={slots.origin} onChange={value => update('origin', value.slice(0, 200))} /></label>
        <label><span>目标公司或地址</span><PlaceInput label="目标公司或地址" placeholder="公司办公地点" city={slots.city} disabled={Boolean(run)} value={slots.destination} onChange={value => update('destination', value.slice(0, 200))} /></label>
        <div className="composer-commute-options"><div><span>出行方式</span>
          <Radio.Group aria-label="出行方式" value={slots.travel} disabled={Boolean(run)} onChange={event => update('travel', event.target.value)}>
            <Radio value="transit"><span className="travel-label"><TrainFront size={15}/>地铁 / 公交</span></Radio>
            <Radio value="driving"><span className="travel-label"><Car size={15}/>驾车</span></Radio>
            <Radio value="cycling"><span className="travel-label"><Bike size={15}/>骑行</span></Radio>
          </Radio.Group>
        </div><label><span>通勤上限（选填）</span><Select aria-label="通勤上限" placeholder="不限" allowClear disabled={Boolean(run)} value={slots.commute || undefined} options={Array.from(new Set(['0','15','20','30','40','45','60','90','120', ...(slots.commute ? [slots.commute] : [])])).map(value => ({ value, label: `${value} 分钟` }))} onChange={value => update('commute', value ?? '')} /></label></div>
      </div>}
      {invalid && <p role="alert" className="composer-field-error">请填写有效范围，最低月薪不得超过最高月薪，通勤上限为 0–300 分钟的整数。</p>}
      {summary.length > 0 && <div className="composer-filter-summary" aria-label="已选条件">{summary.map((value, index) => <Tag color="blue" key={index}>{value}</Tag>)}</div>}
      <textarea id="workspace-message-input" className="composer-message-input" ref={messageInput} aria-label="输入求职需求" placeholder={commuteMode ? "补充通勤需求（选填）" : jobMode ? "补充你的求职需求，例如：希望双休、不接受外包…" : "输入你的求职需求…"} rows={3} value={draft} onChange={event => setDraft(event.target.value)}
        onCompositionStart={() => { composing.current = true }} onCompositionEnd={() => { composing.current = false }}
        onKeyDown={event => {
          if (event.key === 'Enter' && !event.shiftKey && !composing.current && !event.nativeEvent.isComposing && event.keyCode !== 229) {
            event.preventDefault()
            submit()
          }
        }} /></>, <>
        {!commuteMode && <Dropdown trigger={['click']} menu={{ items: [{ key: 'current', label: model, disabled: true }, { key: 'settings', label: '模型配置' }], onClick: openModel }}>
          <AntButton aria-label="模型菜单">{model}<ChevronDown size={14} /></AntButton>
        </Dropdown>}
        {run && <Dropdown trigger={['click']} menu={{ items: [{ key: 'stop', label: '停止生成', danger: true }], onClick: stop }}>
          <AntButton disabled={commandBusy} type="text" icon={<Ellipsis size={16} />} aria-label="更多运行操作" />
        </Dropdown>}
        <AntButton type="primary" htmlType={run ? 'button' : 'submit'}
          icon={run ? run.status === 'paused' ? <Play size={16} /> : <Pause size={16} /> : <Send size={15} />}
          aria-label={run ? run.status === 'paused' ? '继续生成' : '暂停生成' : commuteMode ? '查询通勤' : '发送'}
          title={run ? run.status === 'paused' ? '继续生成' : '暂停生成' : commuteMode ? '查询通勤' : '发送'}
          onClick={run ? run.status === 'paused' ? resume : pause : undefined}
          disabled={!run && (!canSend || attachmentBusy)}
          loading={sending || commandBusy}>{commuteMode && !run ? '查询通勤' : undefined}</AntButton>
      </>)}
    </form>
  </div>
}

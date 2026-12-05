import { Dropdown, Input, Tag } from 'antd'
import { hasRewriteInstruction, rewriteShortcuts, type ShortcutId } from '../resumes/rewriteShortcuts'
import { Choice } from '../../components/Select'
import { useCallback, useEffect, useMemo, useRef, useState, Fragment, type ReactNode } from 'react'
import { ChevronDown, CirclePause, FileText, Paperclip, Play, Send, SlidersHorizontal, Square, UserRound, X, Ellipsis } from 'lucide-react'
import { Brand, Button, Chip, IconButton } from '../../components/ui'
import { jobs, type Job } from '../jobs/data'
import { JobTable } from '../jobs/Jobs'
import { rewriteRequest, type SuggestionAction } from '../resumes/rewriteApi'
import { diffCharacters } from './rewriteDiff'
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
    issues?: { paragraph?: number; code: string; terms?: string[]; quantities?: string[] }[]
    kept?: string[]
  }[]
}

function RewriteRunDetails({ sessionId, run }: { sessionId: string; run: string }) {
  const [diagnostic, setDiagnostic] = useState<RewriteDiagnostic>()
  const [error, setError] = useState('')
  return <details className="rewrite-run-details" onToggle={event => {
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
          {[...(issue.terms ?? []), ...(issue.quantities ?? [])].length > 0 &&
            ` · 待核对：${[...(issue.terms ?? []), ...(issue.quantities ?? [])].join('、')}`}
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

const activeChatStates = new Set(['queued', 'waiting_input', 'running', 'paused'])

function ChatProgress({ sessionId, run, initialStatus, initialGeneration, refresh, onUpdate, openFile }: {
  sessionId: string
  run: string
  initialStatus: string
  initialGeneration: number
  refresh: () => Promise<void>
  onUpdate: () => void
  openFile: (id: string) => void
}) {
  const [state, setState] = useState({ status: initialStatus, generation: initialGeneration, text: '', reason: '' })
  const [offline, setOffline] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const commandKey = useRef<{ fingerprint: string; key: string }>()
  const commandPending = useRef(false)
  const onOpenFile = useRef(openFile)
  onOpenFile.current = openFile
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
        status: update.status, generation: update.generation, reason: update.reason,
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

  const command = async (action: 'pause' | 'resume' | 'stop') => {
    if (commandPending.current) return
    const fingerprint = action + ':' + state.generation
    if (commandKey.current?.fingerprint !== fingerprint) {
      commandKey.current = { fingerprint, key: crypto.randomUUID() }
    }
    commandPending.current = true
    setBusy(true)
    setError('')
    try {
      const response = await fetch(path + '/commands', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': commandKey.current.key },
        body: JSON.stringify({ action, generation: state.generation }),
      })
      if (!response.ok) throw new Error(response.status === 409 ? '运行状态已变化，请等待同步。' : '命令提交失败，请重试。')
      commandKey.current = undefined
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '命令提交失败，请重试。')
    } finally {
      commandPending.current = false
      setBusy(false)
    }
  }

  const label = state.status === 'paused'
    ? state.reason === 'WORKER_RESTART' ? '服务重启已暂停，继续会重新生成' : '已暂停，继续会重新生成'
    : state.status === 'waiting_input' ? '等待附件解析完成…'
      : state.status === 'queued' ? '等待生成…' : state.status === 'running' ? '正在生成回复…' : '正在同步回复…'
  return <MessageRow role="assistant">
    <div className="rewrite-reply-card" aria-label="问答执行状态">
      <span role="status">{offline ? '连接中断，正在重连…' : label}</span>
      {state.text && <AssistantReply text={state.text} streaming={state.status === 'running'} />}
      {activeChatStates.has(state.status) && <div className="rewrite-suggestion-actions">
        <Button disabled={busy} onClick={() => void command(state.status === 'paused' ? 'resume' : 'pause')}>
          {state.status === 'paused' ? '继续' : '暂停'}
        </Button>
        <Button tone="quiet" disabled={busy} onClick={() => void command('stop')}>停止</Button>
      </div>}
      {error && <p role="alert">{error}</p>}
    </div>
  </MessageRow>
}

export function Conversation({ session, openJob, settleSuggestion, openFile, rewriteCommand, rewriteStreams, continueRewrite, refreshChat }: {
  session: Session; openJob: (job: Job) => void; openFile: (id: string) => void; settleSuggestion: Parameters<typeof RewriteReply>[0]["settle"]
  rewriteStreams: Record<string, NonNullable<Parameters<typeof RewritePrompt>[0]['stream']>>
  continueRewrite: (id: string, instruction?: string, fitToPdf?: boolean) => void
  refreshChat: () => Promise<void>
  rewriteCommand: Parameters<typeof RewritePrompt>[0]["command"]
}) {
  const viewport = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const [showLatest, setShowLatest] = useState(false)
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
          {message.jobIds && <JobTable rows={jobs.filter(job => message.jobIds?.includes(job.id))} open={openJob} />}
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
              initialGeneration={message.chat_generation ?? 1} refresh={refreshChat} onUpdate={followOutput} openFile={openFile} />}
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

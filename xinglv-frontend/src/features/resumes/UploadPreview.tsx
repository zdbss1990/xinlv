import { useEffect, useRef, useState, type RefObject, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Dropdown, Progress, Tag, Tooltip } from 'antd'
import { Ellipsis, FileText } from 'lucide-react'
import { Button, IconButton } from '../../components/ui'
import { rewriteRequest, type RewriteDocument, type RewriteSuggestion } from './rewriteApi'
import { PdfPage, type ResumeBlock, type ResumeSection } from './PdfPage'
import { AssistantReply } from '../chat/Chat'

import { rewriteShortcuts, type ShortcutId } from './rewriteShortcuts'

export type ResumeReference = { id: string; name: string; blocks: ResumeBlock[]; section?: { id: string; title: string; version: number; confirmed: boolean; parent?: string; shortcutIds: ShortcutId[] } }

type Upload = { id: string; name: string; status: string; reason: string; trace_id: string; removed: number; has_pdf: number }
type Draft = { source_id: string; blocks: ResumeBlock[] }
const endpoint = '/api/uploads'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options)
  const raw = await response.text()
  let data: unknown
  try { data = JSON.parse(raw) as unknown }
  catch {
    const requestId = response.headers.get('X-Request-ID')
    throw new Error(`服务端返回非 JSON 响应（HTTP ${response.status}，Request ID: ${requestId ?? '未提供'}）。请检查对应后端日志。`)
  }
  const detail = data && typeof data === 'object' && 'detail' in data && typeof data.detail === 'string'
    ? data.detail : undefined
  if (!response.ok) throw new Error(detail ?? '请求失败')
  return data as T
}

function uploadFile(file: File, sessionId: string, progress: (percent: number) => void) {
  return new Promise<Upload>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${endpoint}?session_id=${encodeURIComponent(sessionId)}`)
    xhr.setRequestHeader('Idempotency-Key', crypto.randomUUID())
    xhr.responseType = 'json'
    xhr.upload.onprogress = event => {
      if (event.lengthComputable && event.total) progress(Math.round(event.loaded / event.total * 100))
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300 && xhr.response) resolve(xhr.response)
      else reject(new Error(typeof xhr.response?.detail === 'string' ? xhr.response.detail : '上传失败，请重试。'))
    }
    xhr.onerror = () => reject(new Error('上传失败，请检查网络连接。'))
    const data = new FormData()
    data.set('file', file)
    xhr.send(data)
  })
}

export function UploadPreview({ sessionId, editDraft, reference, selectReference, addInstruction, requestedPreview, input, previewContainer, openDrawer, closeDrawer, comparison, closeComparison, refresh, toolbar }: {
  sessionId: string
  editDraft: (name: string, content: string) => void
  reference?: ResumeReference
  selectReference: (reference?: ResumeReference) => void
  addInstruction: (text: string) => void
  requestedPreview?: { id: string }
  comparison?: RewriteSuggestion
  closeComparison: () => void
  refresh: () => Promise<void>
  toolbar: ReactNode
  input: RefObject<HTMLInputElement>
  previewContainer: HTMLDivElement | null
  openDrawer: () => void
  closeDrawer: () => void
}) {
  const [uploads, setUploads] = useState<Upload[]>([])
  const [rewriteDocument, setRewriteDocument] = useState<RewriteDocument>()
  const [revision, setRevision] = useState(0)
  const [pendingUpload, setPendingUpload] = useState<string>()
  const [listing, setListing] = useState<'loading' | 'ready' | 'failed'>('loading')
  const [prompt, setPrompt] = useState<{ section: string; text: string; parent: string; shortcutIds: ShortcutId[] }>()
  const [commandBusy, setCommandBusy] = useState(false)
  const suggestionCommand = useRef<{ fingerprint: string; key: string; busy: boolean }>()
  const [draft, setDraft] = useState<Draft>()
  const [open, setOpen] = useState(() => sessionStorage.getItem(`preview:${sessionId}`) ?? '')
  const [error, setError] = useState('')
  const [uploading, setUploading] = useState<{ name: string; percent: number }>()
  const active = uploads.filter(file => ['running', 'paused'].includes(file.status)).map(file => file.id).join(',')
  const selected = uploads.find(file => file.id === open && file.status === 'ready')
  const currentFile = uploads.find(file => file.status === 'ready')
  const incoming = uploads.find(file => file.id === pendingUpload)
  useEffect(() => {
    if (!selected) return
    let active = true
    void request<Draft>(`${endpoint}/${selected.id}/draft`).then(value => {
      if (active) setDraft(value)
    }).catch(cause => { if (active) setError(String(cause)) })
    return () => { active = false }
  }, [selected?.id])
  useEffect(() => {
    if (!selected) return
    let active = true
    void rewriteRequest<RewriteDocument>(`${sessionId}/sources/${selected.id}`).then(data => {
      if (active) setRewriteDocument(data)
    }).catch(cause => { if (active) setError(String(cause)) })
    return () => { active = false }
  }, [selected?.id, sessionId, revision])
  const update = (file: Upload) => setUploads(current => file.removed ? current.filter(item => item.id !== file.id)
    : current.some(item => item.id === file.id) ? current.map(item => item.id === file.id ? file : item) : [file, ...current])
  useEffect(() => {
    let mounted = true
    void request<Upload[]>(`/api/sessions/${encodeURIComponent(sessionId)}/uploads`).then(items => {
      if (!mounted) return
      setUploads(current => [...current, ...items.filter(item => !current.some(file => file.id === item.id))])
      setListing('ready')
    }).catch(() => { if (mounted) setListing('failed') })
    return () => { mounted = false }
  }, [sessionId])
  useEffect(() => {
    if (!active) return
    const sources = active.split(',').map(id => {
      const source = new EventSource(`${endpoint}/${id}/events`)
      source.onmessage = event => update(JSON.parse(event.data) as Upload)
      return source
    })
    return () => sources.forEach(source => source.close())
  }, [active])
  const show = (id: string) => {
    if (id !== open) setPrompt(undefined)
    setOpen(id)
    if (id) openDrawer()
    if (id) sessionStorage.setItem(`preview:${sessionId}`, id)
    else sessionStorage.removeItem(`preview:${sessionId}`)
  }
  useEffect(() => {
    if (listing === 'ready' && open && !uploads.some(file => file.id === open)) show('')
  }, [listing, open, uploads])
  useEffect(() => {
    if (!pendingUpload || (incoming && ['running', 'paused'].includes(incoming.status))) return
    setPendingUpload(undefined)
    if (!incoming) return
    if (incoming.status === 'ready') {
      selectReference(undefined)
      closeComparison()
      show(incoming.id)
    } else {
      setError(incoming.status === 'cancelled' ? '已停止导入简历。' : '简历处理失败，请检查文件后重试。')
    }
  }, [pendingUpload, incoming])
  useEffect(() => {
    if (previewContainer && !open && currentFile) show(currentFile.id)
  }, [previewContainer, open, currentFile?.id])
  useEffect(() => {
    if (selected) openDrawer()
  }, [selected?.id, openDrawer])
  useEffect(() => {
    if (requestedPreview) show(requestedPreview.id)
  }, [requestedPreview])
  useEffect(() => {
    if (comparison) show(comparison.source_id)
  }, [comparison?.id])
  const settleSuggestion = async (action: 'apply' | 'undo' | 'withdraw') => {
    if (!comparison || suggestionCommand.current?.busy) return
    if (action === 'undo' && !window.confirm('撤销该改动并保存新版本？')) return
    const fingerprint = [comparison.id, action, comparison.version].join(':')
    const key = suggestionCommand.current?.fingerprint === fingerprint ? suggestionCommand.current.key : crypto.randomUUID()
    const command = { fingerprint, key, busy: true }
    suggestionCommand.current = command
    setCommandBusy(true)
    setError('')
    try {
      await rewriteRequest<{ version: number }>(`${sessionId}/suggestions/${comparison.id}/commands`,
        { action, expected_version: comparison.version }, key)
      if (action !== 'withdraw') {
        setRevision(value => value + 1)
      }
      // Leave the PDF in its normal reading state after any suggestion decision.
      setPrompt(undefined)
      selectReference(undefined)
      closeComparison()
      await refresh()
    } catch (cause) { setError(String(cause)) }
    finally { command.busy = false; setCommandBusy(false) }
  }
  const send = async (file: File) => {
    setError('')
    setUploading({ name: file.name, percent: 0 })
    try {
      const state = await uploadFile(file, sessionId, percent => setUploading({ name: file.name, percent }))
      update(state)
      setPendingUpload(state.id)
    } catch (cause) { setError(String(cause)) }
    finally { setUploading(undefined) }
  }

  const control = async (id: string, action: string) => {
    setError('')
    try {
      update(await request<Upload>(`${endpoint}/${id}/commands`, {
        method: 'POST', body: JSON.stringify({ action }),
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() },
      }))
    } catch (cause) { setError(String(cause)) }
  }
  const sectionTitle = reference?.section?.title ?? ''
  const titleCharacters = Array.from(sectionTitle)
  const shortSectionTitle = titleCharacters.length > 18 ? `${titleCharacters.slice(0, 18).join('')}…` : sectionTitle

  return <section className="px-2 py-1" aria-label="简历上传">
    <input hidden ref={input} type="file" accept=".pdf,.docx,.txt,.md" onChange={event => {
      const file = event.currentTarget.files?.[0]
      event.currentTarget.value = ''
      if (file) void send(file)
    }} />
    <div className="resume-composer-toolbar">
    <div className="resume-composer-actions">{toolbar}
    <Button className="shrink-0" tone="quiet" disabled={Boolean(uploading || pendingUpload)} onClick={() => input.current?.click()}>导入简历</Button></div>
    <div className="resume-file-strip resume-toolbar-files" aria-label="简历文件">
      {uploading && <div className="resume-file-card" role="status">
        <FileText size={19} aria-hidden="true" />
        <div className="min-w-0 flex-1">
          <Tooltip title={uploading.name}><span className="block truncate">{uploading.name}</span></Tooltip>
          <Progress percent={uploading.percent} size="small" style={{ margin: 0 }} />
        </div>
      </div>}
      {uploads.filter(file => file.id === currentFile?.id || file.id === pendingUpload).map(file => {
        const previewing = open === file.id && Boolean(previewContainer)
        const wholeFile = reference?.id === file.id && !reference.blocks.length
        const actions = file.status === 'ready' ? [
          { key: 'preview', label: previewing ? '关闭预览' : '打开预览' },
          { key: 'reference', label: wholeFile ? '取消整份引用' : '引用整份简历' },
        ] : file.status === 'running' ? [{ key: 'pause', label: '暂停' }, { key: 'stop', label: '停止' }]
          : file.status === 'paused' ? [{ key: 'resume', label: '继续' }, { key: 'stop', label: '停止' }] : []
        const status = ({ running: '解析中', paused: '已暂停', ready: '可预览', failed: '处理失败', cancelled: '已停止' } as Record<string, string>)[file.status]
        const detail = ({
          PDF_REPAIRED_VERIFY_PAGES: '文件已修复，请核对页数。',
          TEXT_UNAVAILABLE_ON_SOME_PAGES: '部分页面没有可提取的正文。',
          DOCX_TEXT_FALLBACK: 'DOCX 转换不可用，当前展示可提取的正文。',
          IDENTIFIED_EMPTY_TEXT: '文件没有正文。',
        } as Record<string, string>)[file.reason] || (file.status === 'failed' ? '文件损坏、受保护或暂时无法转换。' : status)
        return <div key={file.id} className="resume-file-card">
          <FileText size={19} aria-hidden="true" />
          <Tooltip title={file.name}><button type="button" className="resume-file-name"
            disabled={file.status !== 'ready'} onClick={() => (previewing ? closeDrawer() : show(file.id))}>{file.name}</button></Tooltip>
          <Tooltip title={detail}><span className="shrink-0 text-muted">{status}</span></Tooltip>
          <Dropdown trigger={['click']} menu={{
            items: [...actions, { key: 'remove', label: '移除', danger: true }],
            onClick: ({ key }) => {
              if (key === 'preview') (previewing ? closeDrawer() : show(file.id))
              else if (key === 'reference') selectReference(wholeFile ? undefined : { id: file.id, name: file.name, blocks: [] })
              else if (key === 'remove') {
                if (!window.confirm(`移除「${file.name}」？`)) return
                if (reference?.id === file.id) selectReference(undefined)
                if (open === file.id) show('')
                void control(file.id, key)
              } else void control(file.id, key)
            },
          }}><IconButton label={`${file.name} 操作`}><Ellipsis size={15} /></IconButton></Dropdown>
        </div>
      })}
    </div>
    </div>
    {error && <p role="alert">{error}</p>}
    {reference && <div className="resume-file-strip composer-reference-strip" aria-label="本轮简历引用">
      {reference.section ? <>
        <Tag color="blue" closable onClose={event => { event.preventDefault(); selectReference(undefined) }}>
          <span className="composer-tag-label" title={reference.section.title}>
            {shortSectionTitle}
          </span>
        </Tag>
        {reference.section.shortcutIds.map(id => <Tag key={id} color="blue" closable onClose={event => {
          event.preventDefault()
          if (reference.section) selectReference({ ...reference, section: {
            ...reference.section, shortcutIds: reference.section.shortcutIds.filter(item => item !== id),
          } })
        }}><span className="composer-tag-label">{rewriteShortcuts.find(item => item.id === id)?.label}</span></Tag>)}
      </> : reference.blocks.length ? reference.blocks.map(block =>
        <Tag key={block.anchor} closable title={block.text} onClose={event => {
          event.preventDefault()
          const blocks = reference.blocks.filter(item => item.anchor !== block.anchor)
          selectReference(blocks.length ? { ...reference, blocks } : undefined)
        }}><span className="composer-tag-label" title={block.text}>{`P${block.page} · ${block.text.trim().replace(/\s+/g, ' ').slice(0, 120)}`}</span></Tag>)
        : <Tag closable title={reference.name} onClose={event => { event.preventDefault(); selectReference(undefined) }}>
          <span className="composer-tag-label">{`整份简历 · ${reference.name}`}</span>
        </Tag>}
    </div>}
    {previewContainer && createPortal(selected ? <div className="resume-preview">
      <h3 className="break-all">{selected.name}</h3>
      {error && <p role="alert">{error}</p>}
      {selected.has_pdf ? <PdfPage key={selected.id} id={selected.id} revision={revision}
        sections={rewriteDocument?.source_id === selected.id ? rewriteDocument.sections : []}
        originalSections={rewriteDocument?.source_id === selected.id ? rewriteDocument.original_sections : []}
        chunks={rewriteDocument?.source_id === selected.id ? rewriteDocument.chunks ?? [] : []}
        active={reference?.section?.id} initialPrompt={prompt}
        select={(section, instruction, confirmed, shortcutIds) => {
          const previous = reference?.id === selected.id && reference.section?.id === section.id
            && reference.section.version === rewriteDocument?.version ? reference.section : undefined
          selectReference({ id: selected.id, name: selected.name, blocks: [], section: {
            id: section.id, title: section.title, version: rewriteDocument?.version ?? 0,
            confirmed, parent: (prompt?.section === section.id ? prompt.parent : '') || previous?.parent,
            shortcutIds: [...new Set([...(previous?.shortcutIds ?? []), ...shortcutIds])],
          } })
          if (instruction) addInstruction(instruction)
          setPrompt(undefined)
        }} /> : rewriteDocument?.source_id === selected.id ? rewriteDocument.sections.map(section =>
          <section key={section.id}><h4>{section.title}</h4><AssistantReply text={section.text} /></section>)
          : draft?.source_id === selected.id && <AssistantReply text={draft.blocks.map(block => block.text).join('\n')} />}
      {comparison?.source_id === selected.id && <section role="dialog" aria-modal="false" aria-label="对比改写建议"
        className="resume-comparison">
        <header className="resume-comparison-header">
          <div className="resume-comparison-title">
            <h3>{comparison.state === 'applied' ? '撤销改写' : '对比改写建议'}</h3>
            <span className={`resume-comparison-state state-${comparison.state}`}>
              {comparison.state === 'pending' ? '待确认' : comparison.state === 'needs_review' ? '待核对'
                : comparison.state === 'applied' ? '已应用' : comparison.state === 'withdrawn' ? '已撤回' : comparison.state}
            </span>
            {comparison.state === 'pending' && <p>核对原文与建议内容，确认后才会写入简历</p>}
          </div>
          <IconButton label="关闭对比" onClick={closeComparison}>×</IconButton>
        </header>
        {comparison.state !== 'applied' && <div className="resume-comparison-grid">
          <article className="resume-comparison-pane resume-comparison-original">
            <strong>原文</strong><AssistantReply text={comparison.before_text} />
          </article>
          <article className="resume-comparison-pane resume-comparison-proposed">
            <strong>改写建议</strong><AssistantReply text={comparison.proposed} />
          </article>
        </div>}
        {comparison.state === 'needs_review' && <p className="resume-comparison-warning">建议含待核对内容，完成核对前不能应用。</p>}
        <footer className="resume-comparison-actions">
          {comparison.state !== 'applied' && <Button onClick={() => {
            setPrompt({ section: comparison.section_id, text: comparison.instruction, parent: comparison.id, shortcutIds: comparison.shortcut_ids })
            closeComparison()
          }}>继续优化</Button>}
          {comparison.state === 'pending' && <Button tone="primary" disabled={commandBusy}
            onClick={() => void settleSuggestion('apply')}>确认替换</Button>}
          {['pending', 'needs_review'].includes(comparison.state) && <Button disabled={commandBusy}
            onClick={() => void settleSuggestion('withdraw')}>撤回建议</Button>}
          {comparison.state === 'applied' && <Button disabled={commandBusy}
            onClick={() => void settleSuggestion('undo')}>撤销修改</Button>}
          <Button tone="quiet" onClick={closeComparison}>稍后处理</Button>
        </footer>
      </section>}
      {!selected.has_pdf && draft?.source_id === selected.id && (draft.blocks.length ?
        <Button onClick={() => editDraft(selected.name, draft.blocks.map(block => block.text).join('\n'))}>编辑提取文本</Button> :
        <p>当前工件未提取到正文，可以在简历模块手动补录。</p>)}
    </div> : <div className="resume-preview-state">
      {listing === 'failed' ? <p role="alert">无法加载简历，请刷新后重试。</p>
        : error && !uploading && !pendingUpload ? <>
          <p>{error}</p>
          <Button tone="primary" onClick={() => input.current?.click()}>重新导入</Button>
        </>
        : listing === 'loading' || uploading || pendingUpload || currentFile ? <p role="status">正在加载简历…</p>
        : <>
          <FileText size={20} aria-hidden="true" />
          <p>上传简历后可在这里预览</p>
          <Button tone="primary" onClick={() => input.current?.click()}>导入简历</Button>
        </>}
    </div>, previewContainer)}
  </section>
}

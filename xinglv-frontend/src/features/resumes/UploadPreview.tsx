import { apiFetch, invalidateApiSession, mutationHeaders } from '../../lib/api'
import { useEffect, useState, type RefObject, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Button as AntButton, Dropdown, Modal, Progress, Tag, Tooltip } from 'antd'
import { Ellipsis, FileText, Paperclip, X } from 'lucide-react'
import { Button } from '../../components/ui'
import { rewriteRequest, type RewriteDocument } from './rewriteApi'
import { PdfPage, type ResumeBlock, type ResumeSection } from './PdfPage'
import { StructuredResume } from './StructuredResume'
import { DeleteResumeDialog } from './DeleteResumeDialog'
import type { UploadHistoryItem } from './ResumeGallery'
import { AssistantReply } from '../chat/Chat'

import { rewriteShortcuts, type ShortcutId } from './rewriteShortcuts'

export type ResumeReference = { id: string; name: string; blocks: ResumeBlock[]; attachmentVersion?: number; section?: { id: string; title: string; version: number; confirmed: boolean; parent?: string; fitToPdf?: boolean; confirmedFact?: string; shortcutIds: ShortcutId[] } }

type UploadProgress = { stage: string; completed: number | null; total: number | null }
type Upload = { progress?: UploadProgress; generation?: number; session_id?: string; id: string; name: string; status: string; reason: string; trace_id: string; removed: number; has_pdf: number }
type Draft = { source_id: string; blocks: ResumeBlock[] }
const endpoint = '/api/uploads'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await apiFetch(url, options)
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

export function uploadFile(file: File, sessionId: string, progress: (percent: number) => void) {
  return new Promise<Upload>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${endpoint}?session_id=${encodeURIComponent(sessionId)}`)
    const authHeaders = mutationHeaders()
    for (const [header, value] of Object.entries(authHeaders)) xhr.setRequestHeader(header, value)
    xhr.setRequestHeader('Idempotency-Key', crypto.randomUUID())
    xhr.responseType = 'json'
    xhr.upload.onprogress = event => {
      if (event.lengthComputable && event.total) progress(Math.round(event.loaded / event.total * 100))
    }
    xhr.onload = () => {
      invalidateApiSession(xhr.status, authHeaders["X-CSRF-Token"])
      if (xhr.status >= 200 && xhr.status < 300 && xhr.response) resolve(xhr.response)
      else reject(new Error(typeof xhr.response?.detail === 'string' ? xhr.response.detail : '上传失败，请重试。'))
    }
    xhr.onerror = () => reject(new Error('上传失败，请检查网络连接。'))
    const data = new FormData()
    data.set('file', file)
    xhr.send(data)
  })
}

function previewHeader(name: string, version?: number) {
  return <div className="resume-preview-header">
    <h3 className="break-all">{name}</h3>
    {version !== undefined && <span className="resume-version">当前版本 · {version ? 'v' + version : '原版'}</span>}
  </div>
}

export function UploadPreview({ sessionId, editDraft, reference, selectReference, addInstruction, requestedPreview, input, previewContainer, openDrawer, closeDrawer, revision, toolbar, conditions, historyQuery, setAttachmentBusy, editor, actions, allowAttachment = true, workspaceActive = true }: {
  sessionId: string
  editDraft: (name: string, content: string) => void
  reference?: ResumeReference
  selectReference: (reference?: ResumeReference) => void
  addInstruction: (text: string) => void
  requestedPreview?: { id: string }
  revision: number
  workspaceActive?: boolean
  allowAttachment?: boolean
  toolbar: ReactNode
  editor: ReactNode
  actions: ReactNode
  conditions: ReactNode
  historyQuery: string
  setAttachmentBusy: (busy: boolean) => void
  input: RefObject<HTMLInputElement>
  previewContainer: HTMLDivElement | null
  openDrawer: () => void
  closeDrawer: () => void
}) {
  const [uploads, setUploads] = useState<Upload[]>([])
  const [rewriteDocument, setRewriteDocument] = useState<RewriteDocument>()
  const [showOriginal, setShowOriginal] = useState(false)
  const pendingKey = `workspace-upload:${sessionId}`
  const [pendingUpload, setPendingUpload] = useState<string | undefined>(() => {
    try { return sessionStorage.getItem(pendingKey) ?? undefined } catch { return undefined }
  })
  const rememberPending = (id?: string) => {
    try {
      if (id) sessionStorage.setItem(pendingKey, id)
      else sessionStorage.removeItem(pendingKey)
    } catch { /* In-memory navigation still works if storage is unavailable. */ }
    setPendingUpload(id)
  }
  const [listing, setListing] = useState<'loading' | 'ready' | 'failed'>('loading')
  const [draft, setDraft] = useState<Draft>()
  const [open, setOpen] = useState('')
  const [library, setLibrary] = useState<UploadHistoryItem[]>()
  const [libraryOpen, setLibraryOpen] = useState(false)
  const [libraryError, setLibraryError] = useState('')
  const [replacement, setReplacement] = useState<() => void>()
  const [removeTarget, setRemoveTarget] = useState<Upload>()
  const [removing, setRemoving] = useState(false)
  const [removeError, setRemoveError] = useState('')
  const [error, setError] = useState('')
  const [uploading, setUploading] = useState<{ name: string; percent: number }>()
  const active = uploads.filter(file => ['running', 'paused'].includes(file.status)).map(file => file.id).join(',')
  const selected = uploads.find(file => file.id === open && file.status === 'ready')
  const currentFile = selected ?? uploads.find(file => file.id === reference?.id)
  const selectedSession = selected?.session_id ?? sessionId
  useEffect(()=>setShowOriginal(false),[selected?.id,revision])
  const selectStructured = (section: ResumeSection, instruction: string, confirmed: boolean, shortcutIds: ShortcutId[]) => {
    if (!selected || selectedSession !== sessionId) return
    const previous = reference?.id === selected.id && reference.section?.id === section.id
      && reference.section.version === rewriteDocument?.version ? reference.section : undefined
    selectReference({ id: selected.id, name: selected.name, blocks: [], section: {
      id: section.id, title: section.title, version: rewriteDocument?.version ?? 0,
      confirmed, parent: previous?.parent,
      shortcutIds: [...new Set([...(previous?.shortcutIds ?? []), ...shortcutIds])],
    } })
    if (instruction) addInstruction(instruction)
  }
  const busy = Boolean(uploading || pendingUpload)
  useEffect(() => {
    setAttachmentBusy(busy)
    return () => setAttachmentBusy(false)
  }, [busy, setAttachmentBusy])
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
    void rewriteRequest<RewriteDocument>(`${selectedSession}/sources/${selected.id}`).then(data => {
      if (active) setRewriteDocument(data)
    }).catch(cause => { if (active) setError(String(cause)) })
    return () => { active = false }
  }, [selected?.id, selectedSession, revision])
  const update = (file: Upload) => setUploads(current => file.removed ? current.filter(item => item.id !== file.id)
    : current.some(item => item.id === file.id) ? current.map(item => {
      if (item.id !== file.id) return item
      if ((item.generation ?? 0) > (file.generation ?? 0)) return item
      if (item.generation === file.generation && item.status === 'ready' && file.status === 'running') return item
      if (item.generation === file.generation && item.status === 'running' && file.status === 'running' &&
          item.progress?.stage === 'parse_pages' &&
          (file.progress?.stage !== 'parse_pages' || (item.progress.completed ?? 0) > (file.progress.completed ?? 0))) return item
      return { ...item, ...file, progress: item.generation === file.generation ? file.progress ?? item.progress : file.progress }
    }) : [file, ...current])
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
    if (!incoming && listing !== 'ready') return
    rememberPending(undefined)
    if (!incoming) return
    if (incoming.status === 'ready') {
      selectReference({ id: incoming.id, name: incoming.name, blocks: [] })
      sessionStorage.setItem(`preview:${sessionId}`,incoming.id)
      if(workspaceActive) show(incoming.id)
    } else if (incoming.status !== 'cancelled') {
      setError('简历处理失败，请检查文件后重试。')
    }
  }, [pendingUpload, incoming, listing])
  useEffect(() => {
    if (previewContainer && !open && currentFile) show(currentFile.id)
    else if(previewContainer && !open && listing === "ready"){
      const remembered=sessionStorage.getItem(`preview:${sessionId}`)
      if(remembered && uploads.some(f=>f.id===remembered && f.status==="ready")) show(remembered)
    }
  }, [previewContainer, open, currentFile?.id, listing, uploads])
  useEffect(() => {
    if (selected && requestedPreview?.id === selected.id) openDrawer()
  }, [selected?.id, openDrawer, requestedPreview])
  useEffect(() => {
    if (!requestedPreview) return
    let mounted = true
    void request<Upload>(`${endpoint}/${requestedPreview.id}`).then(file => {
      if (mounted && file.status === "ready" && !file.removed) { update(file); show(file.id) }
      else if(mounted) show('')
    }).catch(cause => { if (mounted) {show('');setError(String(cause))} })
    return () => { mounted = false }
  }, [requestedPreview])
  const send = async (file: File) => {
    setError('')
    setUploading({ name: file.name, percent: 0 })
    try {
      const state = await uploadFile(file, sessionId, percent => setUploading({ name: file.name, percent }))
      update(state)
      rememberPending(state.id)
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
  const choose = (action: () => void, id?: string) => {
    if (reference && reference.id !== id) setReplacement(() => action)
    else action()
  }
  const openLibrary = async () => {
    setLibraryOpen(true)
    setLibrary(undefined)
    setLibraryError('')
    try {
      setLibrary((await request<UploadHistoryItem[]>(`${endpoint}?${historyQuery}`)).filter(file => file.status === 'ready'))
    } catch { setLibraryError('无法加载简历，请关闭后重试。') }
  }
  const bind = (item: UploadHistoryItem) => {
    setLibraryOpen(false)
    choose(() => {
      update({ ...item, removed: 0, reason: '', trace_id: '' })
      selectReference({ id: item.id, name: item.name, blocks: [], attachmentVersion: item.version })
    }, item.id)
  }
  const remove = async () => {
    if (!removeTarget || removing) return
    setRemoving(true)
    setRemoveError('')
    try {
      const file = await request<Upload>(`${endpoint}/${removeTarget.id}/commands`, {
        method: 'POST', body: JSON.stringify({ action: 'remove' }),
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() },
      })
      update(file)
      if (reference?.id === file.id) selectReference(undefined)
      if (open === file.id) show('')
      setRemoveTarget(undefined)
    } catch (cause) { setRemoveError(String(cause)) }
    finally { setRemoving(false) }
  }
  const sectionTitle = reference?.section?.title ?? ''
  const titleCharacters = Array.from(sectionTitle)
  const shortSectionTitle = titleCharacters.length > 18 ? `${titleCharacters.slice(0, 18).join('')}…` : sectionTitle

  return <section className="px-2 py-1" aria-label="简历上传">
    <input hidden ref={input} type="file" accept=".pdf,.docx,.txt,.md" onChange={event => {
      const file = event.currentTarget.files?.[0]
      event.currentTarget.value = ''
      if (file && !uploading && !pendingUpload) choose(() => void send(file))
    }} />
    <div className="resume-composer-toolbar">
    <div className="resume-composer-actions">{toolbar}
      {conditions}
    </div>
    <div className="resume-file-strip resume-toolbar-files" aria-label="简历文件">
      {uploading && <div className="resume-file-card composer-attachment-card" role="status">
        <span className="attachment-file-icon"><FileText size={22} aria-hidden="true" /></span>
        <div className="min-w-0 flex-1">
          <Tooltip title={uploading.name}><span className="block truncate">{uploading.name}</span></Tooltip>
          <span className="attachment-status">{uploading.name.split('.').at(-1)?.toUpperCase()} · {uploading.percent < 100 ? `上传中 · ${uploading.percent}%` : '等待服务端接收'}</span>
          <Progress percent={uploading.percent} showInfo={false} size="small" style={{ margin: 0 }} />
        </div>
      </div>}
      {uploads.filter(file => file.id === pendingUpload || file.id === reference?.id).map(file => {
        const previewing = open === file.id && Boolean(previewContainer)
        const actions = file.status === 'ready' ? [{ key: 'preview', label: previewing ? '关闭预览' : '打开预览' }]
          : file.status === 'running' ? [{ key: 'pause', label: '暂停' }, { key: 'stop', label: '停止' }]
          : file.status === 'paused' ? [{ key: 'resume', label: '继续' }, { key: 'stop', label: '停止' }] : []
        const progress = file.progress
        const pages = progress?.stage === 'parse_pages' && progress.total ? progress.total : undefined
        const completed = progress?.completed ?? 0
        const status = ({ running: pages ? (completed === pages ? '正在生成预览' : `正在解析 · ${completed} / ${pages} 页`)
          : progress?.stage === 'extract_text' ? '正在提取正文' : progress?.stage === 'convert_preview' ? '正在转换预览' : '等待解析',
          paused: pages ? `已暂停 · ${completed} / ${pages} 页` : '已暂停', ready: '可发送', failed: '处理失败', cancelled: '已停止' } as Record<string, string>)[file.status]
        const detail = ({
          PDF_REPAIRED_VERIFY_PAGES: '文件已修复，请核对页数。',
          TEXT_UNAVAILABLE_ON_SOME_PAGES: '部分页面没有可提取的正文。',
          DOCX_TEXT_FALLBACK: 'DOCX 转换不可用，当前展示可提取的正文。',
          IDENTIFIED_EMPTY_TEXT: '文件没有正文。',
        } as Record<string, string>)[file.reason] || (file.status === 'failed' ? '文件损坏、受保护或暂时无法转换。' : status)
        return <div key={file.id} className={`resume-file-card composer-attachment-card${file.status === 'ready' ? ' attachment-previewable' : ''}`}>
          {file.status === 'ready' && <AntButton type="text" className="attachment-preview-hit"
            aria-label={`${previewing ? '关闭预览' : '预览'} ${file.name}`} title={file.name}
            onClick={() => (previewing ? closeDrawer() : show(file.id))} />}
          <span className="attachment-file-icon"><FileText size={22} aria-hidden="true" /></span>
          <div className="min-w-0 flex-1">
            <span className="block truncate resume-file-title" title={file.name}>{file.name}</span>
            <Tooltip title={detail}><span className="attachment-status" role="status"><span className="attachment-file-type">{file.name.split('.').at(-1)?.toUpperCase()} · </span><span>{status}</span></span></Tooltip>
            {(file.status === 'running' || (file.status === 'paused' && pages)) && (pages ?
              <Progress percent={Math.round(completed / pages * 100)} status={file.status === 'running' && completed === pages ? 'active' : 'normal'}
                showInfo={false} size="small" style={{ margin: 0 }} />
              : <div className="attachment-progress-indeterminate" aria-hidden="true"><span /></div>)}
          </div>
          {reference?.id === file.id && <AntButton type="text" shape="circle" size="small" className="attachment-dismiss" aria-label={`从本条消息移除 ${file.name}`}
            icon={<X size={13} />} onClick={() => selectReference(undefined)} />}
          <Dropdown trigger={['click']} menu={{
            items: [...actions, { key: 'remove', label: '删除文件', danger: true }],
            onClick: ({ key }) => {
              if (key === 'preview') (previewing ? closeDrawer() : show(file.id))
              else if (key === 'remove') { setRemoveError(''); setRemoveTarget(file) }
              else void control(file.id, key)
            },
          }}><AntButton type="text" shape="circle" size="small" className="attachment-more" aria-label={`${file.name} 操作`} icon={<Ellipsis size={15} />} /></Dropdown>
        </div>
      })}
    </div>
    </div>
    {editor}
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
        : null}
    </div>}
    <div className="composer-tools">
      {allowAttachment && <Dropdown trigger={['click']} menu={{
        items: [{ key: 'upload', label: '上传文件' }, { key: 'library', label: '从我的简历选择' }],
        onClick: ({ key }) => { if (key === 'upload') input.current?.click(); else void openLibrary() },
      }}>
        <AntButton disabled={Boolean(uploading || pendingUpload)} icon={<Paperclip size={15} />}>添加附件</AntButton>
      </Dropdown>}
      <div className="composer-spacer" />
      {actions}
    </div>
    <Modal title="从我的简历选择" open={libraryOpen} onCancel={() => setLibraryOpen(false)}
      footer={<AntButton onClick={() => setLibraryOpen(false)}>取消</AntButton>}>
      {libraryError ? <p role="alert">{libraryError}</p> : !library ? <p role="status">正在加载简历…</p>
        : library.length === 0 ? <p>暂无可用简历，请上传文件。</p>
        : <div className="resume-library-picker">{library.map(item =>
          <AntButton key={item.id} title={item.name} icon={<FileText size={15} />} onClick={() => bind(item)}>
            {item.name} · {item.version ? `v${item.version}` : '原版'}
          </AntButton>)}</div>}
    </Modal>
    <Modal title="替换本条消息里的简历？" open={Boolean(replacement)} okText="确认替换" cancelText="取消"
      onCancel={() => setReplacement(undefined)} onOk={() => { replacement?.(); setReplacement(undefined) }}>
      <p>替换当前引用的「{reference?.name}」。原文件仍保存在我的简历中。</p>
    </Modal>
    {removeTarget && <DeleteResumeDialog name={removeTarget.name} pending={removing} error={removeError}
      confirm={() => void remove()} close={() => setRemoveTarget(undefined)} />}
    {previewContainer && createPortal(selected ? <div className="resume-preview">
      {!selected.has_pdf && previewHeader(selected.name, rewriteDocument?.source_id === selected.id ? rewriteDocument.version : undefined)}
      {error && <p role="alert">{error}</p>}
      {selected.reason === 'TEXT_UNAVAILABLE_ON_SOME_PAGES' &&
        <p className="text-xs">部分页面没有可提取的文字，只能预览这些页面。</p>}
      {rewriteDocument?.source_id === selected.id && rewriteDocument.structured_html && !showOriginal ? <StructuredResume key={selected.id} html={rewriteDocument.structured_html} sections={selectedSession === sessionId ? rewriteDocument.sections : []} active={reference?.id === selected.id ? reference.section?.id : undefined} revision={rewriteDocument.version} header={previewHeader(selected.name,rewriteDocument.version)} select={selectStructured} onOriginal={selected.has_pdf ? ()=>setShowOriginal(true) : undefined} /> : selected.has_pdf && rewriteDocument?.source_id !== selected.id ? <div role="status">正在加载当前生效版本…</div> : selected.has_pdf ? <PdfPage key={selected.id} id={selected.id}
        versionUrl={!showOriginal && rewriteDocument?.source_id === selected.id && rewriteDocument.sections.some(section => section.native_replacement)
          ? `/api/rewrite/${encodeURIComponent(selectedSession)}/sources/${encodeURIComponent(selected.id)}/pdf/${rewriteDocument.version}`
          : undefined}
        header={<>{previewHeader(selected.name, showOriginal ? 0 : rewriteDocument?.source_id === selected.id ? rewriteDocument.version : undefined)}{showOriginal && <Button onClick={()=>setShowOriginal(false)}>返回结构化预览</Button>}{rewriteDocument?.layout_mode === "reflow" && <span className="muted text-xs" role="status">已自动重新排版 · 原文件保留</span>}</>}
        revision={rewriteDocument?.source_id === selected.id ? rewriteDocument.version : undefined}
        sections={!showOriginal && selectedSession === sessionId && rewriteDocument?.source_id === selected.id ? rewriteDocument.sections : []}
        originalSections={selectedSession === sessionId && rewriteDocument?.source_id === selected.id ? rewriteDocument.original_sections : []}
        chunks={!showOriginal && selectedSession === sessionId && rewriteDocument?.source_id === selected.id ? rewriteDocument.chunks ?? [] : []}
        active={reference?.id === selected.id ? reference.section?.id : undefined}
        select={(section, instruction, confirmed, shortcutIds) => {
          const previous = reference?.id === selected.id && reference.section?.id === section.id
            && reference.section.version === rewriteDocument?.version ? reference.section : undefined
          selectReference({ id: selected.id, name: selected.name, blocks: [], section: {
            id: section.id, title: section.title, version: rewriteDocument?.version ?? 0,
            confirmed, parent: previous?.parent,
            shortcutIds: [...new Set([...(previous?.shortcutIds ?? []), ...shortcutIds])],
          } })
          if (instruction) addInstruction(instruction)
        }} /> : rewriteDocument?.source_id === selected.id ? rewriteDocument.sections.map(section =>
          <section key={section.id}><h4>{section.title}</h4><AssistantReply text={section.text} /></section>)
          : draft?.source_id === selected.id && <AssistantReply text={draft.blocks.map(block => block.text).join('\n')} />}
      {!selected.has_pdf && selectedSession === sessionId && draft?.source_id === selected.id && (draft.blocks.length ?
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

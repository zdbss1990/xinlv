import { useEffect, useRef, useState, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { getDocument, GlobalWorkerOptions } from 'pdfjs-dist'
import worker from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { Button } from '../../components/ui'

GlobalWorkerOptions.workerSrc = worker

type Upload = { id: string; name: string; status: string; reason: string; trace_id: string; removed: number; has_pdf: number }
type Draft = { source_id: string; blocks: { anchor: string; text: string }[] }
const endpoint = '/api/uploads'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options)
  const data = await response.json()
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败')
  return data
}

function PdfPage({ id }: { id: string }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [page, setPage] = useState(1)
  const [count, setCount] = useState(0)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    let render: ReturnType<Awaited<ReturnType<Awaited<ReturnType<typeof getDocument>['promise']>['getPage']>>['render']> | undefined
    const task = getDocument(`${endpoint}/${id}/pdf`)
    void task.promise.then(async pdf => {
      if (!active) return
      setCount(pdf.numPages)
      const sheet = await pdf.getPage(page)
      const element = canvas.current
      const context = element?.getContext('2d')
      if (!active || !element || !context) return
      const viewport = sheet.getViewport({ scale: 1.25 })
      element.height = viewport.height
      element.width = viewport.width
      render = sheet.render({ canvasContext: context, viewport })
      await render.promise
    }).catch(() => { if (active) setError('PDF 渲染失败，请重新打开预览。') })
    return () => { active = false; render?.cancel(); void task.destroy() }
  }, [id, page])
  return <div>
    <div className="flex items-center gap-2">
      <Button disabled={page <= 1} onClick={() => setPage(value => value - 1)}>上一页</Button>
      <span>{page} / {count || '…'}</span>
      <Button disabled={page >= count} onClick={() => setPage(value => value + 1)}>下一页</Button>
    </div>
    {error && <p role="alert">{error}</p>}
    <canvas ref={canvas} aria-label={`简历第 ${page} 页`} className="mx-auto block h-auto max-w-full" />
  </div>
}

export function UploadPreview({ sessionId, editDraft, attachment, selectAttachment, requestedPreview, input, previewContainer, openDrawer }: {
  sessionId: string
  editDraft: (name: string, content: string) => void
  attachment?: string
  selectAttachment: (id?: string) => void
  requestedPreview?: string
  input: RefObject<HTMLInputElement>
  previewContainer: HTMLDivElement | null
  openDrawer: () => void
}) {
  const [uploads, setUploads] = useState<Upload[]>([])
  const [draft, setDraft] = useState<Draft>()
  const [open, setOpen] = useState(() => sessionStorage.getItem(`preview:${sessionId}`) ?? '')
  const [error, setError] = useState('')
  const [uploading, setUploading] = useState('')
  const active = uploads.filter(file => ['running', 'paused'].includes(file.status)).map(file => file.id).join(',')
  const selected = uploads.find(file => file.id === open && file.status === 'ready')
  useEffect(() => {
    if (!selected) return
    let active = true
    void request<Draft>(`${endpoint}/${selected.id}/draft`).then(value => {
      if (active) setDraft(value)
    }).catch(cause => { if (active) setError(String(cause)) })
    return () => { active = false }
  }, [selected?.id])
  const update = (file: Upload) => setUploads(current => file.removed ? current.filter(item => item.id !== file.id)
    : current.some(item => item.id === file.id) ? current.map(item => item.id === file.id ? file : item) : [file, ...current])
  useEffect(() => {
    let mounted = true
    void request<Upload[]>(`/api/sessions/${encodeURIComponent(sessionId)}/uploads`).then(items => {
      if (!mounted) return
      setUploads(items)
    }).catch(() => { if (mounted) setError('无法连接简历处理服务。') })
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
    sessionStorage.setItem(`preview:${sessionId}`, id)
  }
  useEffect(() => {
    if (selected) openDrawer()
  }, [selected?.id, openDrawer])
  useEffect(() => {
    if (requestedPreview) show(requestedPreview)
  }, [requestedPreview])
  const send = async (file: File) => {
    setError('')
    setUploading(file.name)
    const data = new FormData()
    data.set('file', file)
    try {
      const state = await request<Upload>(`${endpoint}?session_id=${encodeURIComponent(sessionId)}`, {
        method: 'POST', body: data, headers: { 'Idempotency-Key': crypto.randomUUID() },
      })
      update(state)
      show(state.id)
    } catch (cause) { setError(String(cause)) }
    finally { setUploading('') }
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
  return <section className="px-2 py-1" aria-label="简历上传">
    <input hidden ref={input} type="file" accept=".pdf,.docx,.txt,.md" onChange={event => {
      const file = event.currentTarget.files?.[0]
      event.currentTarget.value = ''
      if (file) void send(file)
    }} />
    <Button tone="quiet" disabled={Boolean(uploading)} onClick={() => input.current?.click()}>导入简历</Button>
    {uploading && <div role="status">{uploading} · 上传中… <progress aria-label="简历上传进度" /></div>}
    {error && <p role="alert">{error}</p>}
    {uploads.map(file => <div key={file.id} className="flex flex-wrap items-center gap-2 py-1">
      <span>{file.name}</span>
      <span>{({ running: '处理中', paused: '已暂停', ready: '可预览', failed: '处理失败', cancelled: '已停止' } as Record<string, string>)[file.status]}</span>
      {file.reason === 'TEXT_UNAVAILABLE_ON_SOME_PAGES' && <span>部分页面没有可提取的正文。</span>}
      {file.reason === 'DOCX_TEXT_FALLBACK' && <span>DOCX 转换不可用，当前展示可提取的正文。</span>}
      {file.status === 'failed' && <span>{file.reason === 'IDENTIFIED_EMPTY_TEXT' ? '文件没有正文。' : '文件损坏、受保护或暂时无法转换。'}</span>}
      {file.reason === 'PDF_REPAIRED_VERIFY_PAGES' && <span>文件已修复，请核对页数。</span>}
      {file.status === 'ready' && <Button aria-pressed={attachment === file.id}
        onClick={() => selectAttachment(attachment === file.id ? undefined : file.id)}>
        {attachment === file.id ? '取消本轮引用' : '用于下一条消息'}
      </Button>}
      {file.status === 'ready' && <Button onClick={() => show(open === file.id && previewContainer ? '' : file.id)}>{open === file.id && previewContainer ? '关闭预览' : '打开预览'}</Button>}
      {file.status === 'running' && <Button onClick={() => void control(file.id, 'pause')}>暂停</Button>}
      {file.status === 'paused' && <Button onClick={() => void control(file.id, 'resume')}>继续</Button>}
      {['running', 'paused'].includes(file.status) && <Button onClick={() => void control(file.id, 'stop')}>停止</Button>}
      <Button onClick={() => { if (window.confirm(`移除「${file.name}」？`)) {
        if (attachment === file.id) selectAttachment(undefined)
        void control(file.id, 'remove')
      } }}>移除</Button>
    </div>)}
    {selected && previewContainer && createPortal(<div className="resume-preview">
      <h3 className="break-all">{selected.name}</h3>
      {selected.has_pdf ? <PdfPage key={selected.id} id={selected.id} /> :
        draft?.source_id === selected.id && <pre className="whitespace-pre-wrap">{draft.blocks.map(block => block.text).join('\n')}</pre>}
      {draft?.source_id === selected.id && (draft.blocks.length ?
        <Button onClick={() => editDraft(selected.name, draft.blocks.map(block => block.text).join('\n'))}>编辑提取文本</Button> :
        <p>当前工件未提取到正文，可以在简历模块手动补录。</p>)}
    </div>, previewContainer)}
  </section>
}

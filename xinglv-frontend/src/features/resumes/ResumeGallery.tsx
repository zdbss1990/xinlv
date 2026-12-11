import { apiFetch } from '../../lib/api'
import { useEffect, useRef, useState } from 'react'
import { Dropdown } from 'antd'
import type { RenderTask } from 'pdfjs-dist'
import { Ellipsis, Pencil, Trash2, Upload } from 'lucide-react'
import { Button, Empty, IconButton, Modal, PageTitle } from '../../components/ui'
import { openResumePdf } from './PdfPage'
import { uploadFile } from './UploadPreview'

export type UploadHistoryItem = {
  id: string; session_id: string; name: string; status: string; has_pdf: number
  uploaded_at: number; version: number
}

function Thumbnail({ item }: { item: UploadHistoryItem }) {
  const frame = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const [visible, setVisible] = useState(false)
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading')
  useEffect(() => {
    if (!frame.current || visible || !item.has_pdf) return
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) setVisible(true)
    }, { rootMargin: '160px' })
    observer.observe(frame.current)
    return () => observer.disconnect()
  }, [visible, item.has_pdf])
  useEffect(() => {
    if (!visible || !item.has_pdf || !canvas.current) return
    const surface = canvas.current
    const task = openResumePdf(item.id)
    let disposed = false
    let render: RenderTask | undefined
    void task.promise.then(pdf => pdf.getPage(1)).then(page => {
      if (disposed) return
      const original = page.getViewport({ scale: 1 })
      const viewport = page.getViewport({ scale: 640 / original.width })
      const canvasContext = surface.getContext('2d')
      if (!canvasContext) throw new Error('无法绘制缩略图')
      surface.width = Math.ceil(viewport.width)
      surface.height = Math.ceil(viewport.height)
      render = page.render({ canvasContext, viewport })
      return render.promise.then(() => { if (!disposed) setState('ready') })
    }).catch(() => { if (!disposed) setState('failed') })
    return () => {
      disposed = true
      render?.cancel()
      void task.destroy()
    }
  }, [visible, item.has_pdf, item.id])
  const placeholder = item.status === 'running' ? '正在处理简历'
    : item.status === 'paused' ? '已暂停处理'
    : !item.has_pdf || state === 'failed' ? '暂无首页缩略图'
    : state === 'loading' ? '正在加载缩略图' : ''
  return <div ref={frame} className="resume-gallery-preview">
    {item.has_pdf > 0 && <canvas ref={canvas} hidden={state !== 'ready'} role="img" aria-label={`${item.name} 首页缩略图`} />}
    {placeholder && <span>{placeholder}</span>}
  </div>
}

export function ResumeGallery({ sessionId, historyQuery, edit, removed }: {
  sessionId: string; historyQuery: string; edit: (item: UploadHistoryItem) => void; removed: (item: UploadHistoryItem) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [items, setItems] = useState<UploadHistoryItem[]>()
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const [progress, setProgress] = useState<number>()
  const [target, setTarget] = useState<UploadHistoryItem>()
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      try {
        const response = await apiFetch('/api/uploads?' + historyQuery, { signal: controller.signal })
        if (!response.ok) throw new Error('无法加载上传历史，请刷新后重试。')
        const history: UploadHistoryItem[] = await response.json()
        if (controller.signal.aborted) return
        setItems(history)
        if (history.some(item => item.status === 'running')) timer = setTimeout(load, 1000)
      } catch (cause) {
        if (!controller.signal.aborted) setError(String(cause))
      }
    }
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [revision, historyQuery])
  return <section className="page module-page resume-gallery">
    <PageTitle title="简历" actions={<Button tone="primary" className="resume-gallery-import" disabled={progress !== undefined} onClick={() => input.current?.click()}>
      <Upload size={18} />{progress === undefined ? '导入简历' : `上传中 ${progress}%`}
    </Button>} />
    <input hidden type="file" accept=".pdf,.docx,.txt,.md" ref={input} onChange={async event => {
      const file = event.currentTarget.files?.[0]
      event.currentTarget.value = ''
      if (!file) return
      setError('')
      setProgress(0)
      try {
        await uploadFile(file, sessionId, setProgress)
        setRevision(current => current + 1)
      } catch (cause) { setError(String(cause)) }
      finally { setProgress(undefined) }
    }} />
    {error && <p role="alert">{error}</p>}
    {!items && !error && <p role="status">正在加载简历</p>}
    {items?.length === 0 && <Empty>暂无上传的简历。</Empty>}
    <section className="resume-gallery-grid" aria-label="简历上传历史">
      {items?.map(item => <article key={item.id} className="resume-gallery-card" data-resume-id={item.id}>
        <Thumbnail item={item} />
        <footer>
          <div className="resume-gallery-label">
            <strong title={item.name}>{item.name}</strong>
            <time dateTime={new Date(item.uploaded_at * 1000).toISOString()}>
              上传于 {new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' })
                .format(item.uploaded_at * 1000).replaceAll('/', '.')}
            </time>
          </div>
          <Dropdown trigger={['click']} placement="bottomRight" arrow menu={{
            items: [
              { key: 'edit', label: '编辑', icon: <Pencil size={14} />, disabled: item.status !== 'ready' },
              { key: 'delete', label: '删除', icon: <Trash2 size={14} />, danger: true },
            ],
            onClick: ({ key }) => {
              if (key === 'edit') edit(item)
              else { setDeleteError(''); setTarget(item) }
            },
          }}><IconButton label={`${item.name} 操作`}><Ellipsis size={18} /></IconButton></Dropdown>
        </footer>
      </article>)}
    </section>
    {target && <Modal title="确认删除简历" description={`删除「${target.name}」后无法恢复。`}
      close={() => { if (!deleting) setTarget(undefined) }}>
      <div className="resume-delete-actions">
        {deleteError && <p role="alert">{deleteError}</p>}
        <Button autoFocus disabled={deleting} onClick={() => setTarget(undefined)}>取消</Button>
        <Button className="button-danger" disabled={deleting} onClick={async () => {
          setDeleting(true)
          setDeleteError('')
          try {
            const response = await apiFetch(`/api/uploads/${encodeURIComponent(target.id)}/commands`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() },
              body: JSON.stringify({ action: 'remove', expected_version: target.version }),
            })
            if (!response.ok) throw new Error((await response.json()).detail ?? '删除失败，请重试。')
            setItems(current => current?.filter(item => item.id !== target.id))
            setRevision(current => current + 1)
            removed(target)
            setTarget(undefined)
          } catch (cause) { setDeleteError(String(cause)) }
          finally { setDeleting(false) }
        }}>确认删除</Button>
      </div>
    </Modal>}
  </section>
}

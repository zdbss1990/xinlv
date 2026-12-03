import { useEffect, useState, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { Dropdown, Progress, Tag, Tooltip } from 'antd'
import { Ellipsis, FileText } from 'lucide-react'
import { Button, IconButton } from '../../components/ui'
import { PdfPage, type ResumeBlock } from './PdfPage'

export type ResumeReference = { id: string; name: string; blocks: ResumeBlock[] }

type Upload = { id: string; name: string; status: string; reason: string; trace_id: string; removed: number; has_pdf: number }
type Draft = { source_id: string; blocks: ResumeBlock[] }
const endpoint = '/api/uploads'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options)
  const data = await response.json()
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败')
  return data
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

export function UploadPreview({ sessionId, editDraft, reference, selectReference, addInstruction, requestedPreview, input, previewContainer, openDrawer }: {
  sessionId: string
  editDraft: (name: string, content: string) => void
  reference?: ResumeReference
  selectReference: (reference?: ResumeReference) => void
  addInstruction: (text: string) => void
  requestedPreview?: string
  input: RefObject<HTMLInputElement>
  previewContainer: HTMLDivElement | null
  openDrawer: () => void
}) {
  const [uploads, setUploads] = useState<Upload[]>([])
  const [draft, setDraft] = useState<Draft>()
  const [open, setOpen] = useState(() => sessionStorage.getItem(`preview:${sessionId}`) ?? '')
  const [error, setError] = useState('')
  const [uploading, setUploading] = useState<{ name: string; percent: number }>()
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
    setUploading({ name: file.name, percent: 0 })
    try {
      const state = await uploadFile(file, sessionId, percent => setUploading({ name: file.name, percent }))
      update(state)
      show(state.id)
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
  return <section className="px-2 py-1" aria-label="简历上传">
    <input hidden ref={input} type="file" accept=".pdf,.docx,.txt,.md" onChange={event => {
      const file = event.currentTarget.files?.[0]
      event.currentTarget.value = ''
      if (file) void send(file)
    }} />
    <Button tone="quiet" disabled={Boolean(uploading)} onClick={() => input.current?.click()}>导入简历</Button>
    <div className="resume-file-strip">
      {uploading && <div className="resume-file-card" role="status">
        <FileText size={19} aria-hidden="true" />
        <Tooltip title={uploading.name}><span className="resume-file-name">{uploading.name}</span></Tooltip>
        <Progress percent={uploading.percent} size="small" style={{ width: 72, flexShrink: 0, margin: 0 }} />
      </div>}
      {uploads.map(file => {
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
            disabled={file.status !== 'ready'} onClick={() => show(previewing ? '' : file.id)}>{file.name}</button></Tooltip>
          <Tooltip title={detail}><span className="shrink-0 text-muted">{status}</span></Tooltip>
          <Dropdown trigger={['click']} menu={{
            items: [...actions, { key: 'remove', label: '移除', danger: true }],
            onClick: ({ key }) => {
              if (key === 'preview') show(previewing ? '' : file.id)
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
    {error && <p role="alert">{error}</p>}
    {reference && <div className="resume-file-strip" aria-label="本轮简历引用">
      {reference.blocks.length ? reference.blocks.map(block =>
        <Tag key={block.anchor} closable title={block.text} onClose={event => {
          event.preventDefault()
          const blocks = reference.blocks.filter(item => item.anchor !== block.anchor)
          selectReference(blocks.length ? { ...reference, blocks } : undefined)
        }}>{`P${block.page} · ${block.text.trim().replace(/\s+/g, ' ').slice(0, 24)}`}</Tag>)
        : <Tag closable title={reference.name} onClose={event => { event.preventDefault(); selectReference(undefined) }}>
          {`整份简历 · ${reference.name.slice(0, 24)}`}
        </Tag>}
    </div>}
    {selected && previewContainer && createPortal(<div className="resume-preview">
      <h3 className="break-all">{selected.name}</h3>
      {selected.has_pdf ? <PdfPage key={selected.id} id={selected.id}
        blocks={draft?.source_id === selected.id ? draft.blocks : []}
        anchors={reference?.id === selected.id ? reference.blocks.map(block => block.anchor) : []}
        select={(block, instruction) => {
          const existing = reference?.id === selected.id ? reference.blocks : []
          const alreadySelected = existing.some(item => item.anchor === block.anchor)
          const blocks = alreadySelected
            ? (instruction ? existing : existing.filter(item => item.anchor !== block.anchor))
            : [...existing, block]
          if (blocks.length > 30) { setError('每条消息最多引用 30 个段落。'); return }
          selectReference(blocks.length ? { id: selected.id, name: selected.name, blocks } : undefined)
          if (instruction) addInstruction(instruction)
        }} /> :
        draft?.source_id === selected.id && <pre className="whitespace-pre-wrap">{draft.blocks.map(block => block.text).join('\n')}</pre>}
      {draft?.source_id === selected.id && (draft.blocks.length ?
        <Button onClick={() => editDraft(selected.name, draft.blocks.map(block => block.text).join('\n'))}>编辑提取文本</Button> :
        <p>当前工件未提取到正文，可以在简历模块手动补录。</p>)}
    </div>, previewContainer)}
  </section>
}

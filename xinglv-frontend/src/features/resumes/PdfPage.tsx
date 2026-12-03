import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { Input, Popover } from 'antd'
import { getDocument, GlobalWorkerOptions, type RenderTask, type PDFDocumentProxy } from 'pdfjs-dist'
import worker from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { Button } from '../../components/ui'

GlobalWorkerOptions.workerSrc = worker

export type ResumeBlock = { anchor: string; text: string; page?: number; bbox?: [number, number, number, number] }

function blockPosition(box: NonNullable<ResumeBlock['bbox']>, width: number, height: number, rotation: number): CSSProperties {
  const [left, right] = [box[0], box[2]].map(value => Math.min(1, Math.max(0, value / width)))
  const [top, bottom] = [box[1], box[3]].map(value => Math.min(1, Math.max(0, value / height)))
  const [x, y, w, h] = rotation === 90 ? [1 - bottom, left, bottom - top, right - left]
    : rotation === 180 ? [1 - right, 1 - bottom, right - left, bottom - top]
    : rotation === 270 ? [top, 1 - right, bottom - top, right - left]
    : [left, top, right - left, bottom - top]
  return { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` }
}

const suggestions = [
  { label: '更简洁', instruction: '请精简所选段落，保留原有事实和关键信息。' },
  { label: '突出成果', instruction: '请突出所选段落中已有的成果，不新增未经证实的数据。' },
  { label: '换个说法', instruction: '请给所选段落一个更清楚的表达版本，保留原意。' },
]

export type ResumeSection = {
  id: string; title: string; kind: string; text: string; confirmed: boolean
  regions: { page: number; bbox: NonNullable<ResumeBlock['bbox']> }[]
}

function Sheet({ pdf, page, sections, active, initialPrompt, select }: {
  pdf: PDFDocumentProxy; page: number; sections: ResumeSection[]; active?: string
  initialPrompt?: { section: string; text: string }
  select: (section: ResumeSection, instruction: string, confirmed: boolean) => void
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [visible, setVisible] = useState(page === 1)
  const [frame, setFrame] = useState<{ width: number; height: number; rotation: number }>()
  const [instruction, setInstruction] = useState('')
  const [openSection, setOpenSection] = useState<string>()
  const [confirmed, setConfirmed] = useState(false)
  const [error, setError] = useState(false)
  useEffect(() => {
    const element = canvas.current
    if (!element || visible) return
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) setVisible(true)
    }, { rootMargin: '300px' })
    observer.observe(element)
    return () => observer.disconnect()
  }, [visible])
  useEffect(() => {
    if (!visible) return
    let mounted = true
    let render: RenderTask | undefined
    void pdf.getPage(page).then(async sheet => {
      const element = canvas.current
      const context = element?.getContext('2d')
      if (!mounted || !element || !context) return
      const viewport = sheet.getViewport({ scale: 1.5 })
      const original = sheet.getViewport({ scale: 1, rotation: 0 })
      element.width = viewport.width
      element.height = viewport.height
      render = sheet.render({ canvasContext: context, viewport })
      await render.promise
      if (mounted) setFrame({ width: original.width, height: original.height, rotation: viewport.rotation })
    }).catch(() => { if (mounted) setError(true) })
    return () => { mounted = false; render?.cancel() }
  }, [pdf, page, visible])
  useEffect(() => {
    const section = sections.find(item => item.id === initialPrompt?.section)
    if (section?.regions[0]?.page === page && initialPrompt) {
      canvas.current?.scrollIntoView({ block: 'nearest' })
      setOpenSection(section.id)
      setInstruction(initialPrompt.text)
      setConfirmed(true)
    }
  }, [initialPrompt, page, sections])
  return <section className="mb-3" aria-label={`第 ${page} 页`}>
    <small>第 {page} 页</small>
    {error && <p role="alert">本页无法渲染。</p>}
    <div className="relative mx-auto w-full">
      <canvas ref={canvas} width={595} height={842} aria-label={`简历第 ${page} 页`} className="block h-auto w-full" />
      {frame && sections.map(section => {
        const regions = section.regions.filter(region => region.page === page)
        if (!regions.length) return null
        const [x, y, right, bottom] = [0, 1, 2, 3].map((axis) =>
          (axis < 2 ? Math.min : Math.max)(...regions.map(region => region.bbox[axis])))
        return <Popover key={section.id} trigger="click" open={openSection === section.id}
          onOpenChange={open => {
            if (open) { setInstruction(''); setConfirmed(section.confirmed) }
            setOpenSection(open ? section.id : undefined)
          }}
          content={<div className="w-[min(360px,75vw)] text-xs">
            <strong>修改「{section.title}」</strong>
            {!section.confirmed && <label className="my-2 flex gap-2"><input type="checkbox" checked={confirmed}
              onChange={event => setConfirmed(event.target.checked)} />确认高亮范围是要改写的模块</label>}
            <Input.TextArea aria-label="修改要求" placeholder="这块内容怎么改？" value={instruction}
              onChange={event => setInstruction(event.target.value)} />
            <div className="my-2 flex flex-wrap gap-1">
              {[...suggestions, { label: '补充量化依据', instruction: '标出需要我补充量化依据的位置。' },
                { label: '强调个人贡献', instruction: '突出原文已有的个人贡献。' },
                { label: '贴合目标岗位', instruction: '请结合 JD 贴合目标岗位。' }].map(item =>
                <Button key={item.label} tone="quiet" onClick={() => setInstruction(item.instruction)}>{item.label}</Button>)}
            </div>
            <Button tone="primary" disabled={!confirmed || !instruction.trim()}
              onClick={() => { select(section, instruction.trim(), confirmed); setOpenSection(undefined) }}>引入对话</Button>
          </div>}>
          <button type="button" aria-label={`选择模块：${section.title}`} aria-pressed={active === section.id}
            className="pdf-block-hitbox" style={blockPosition([x,y,right,bottom], frame.width, frame.height, frame.rotation)} />
        </Popover>
      })}
    </div>
  </section>
}

export function PdfPage({ id, ...props }: { id: string } & Omit<Parameters<typeof Sheet>[0], 'pdf' | 'page'>) {
  const [pdf, setPdf] = useState<PDFDocumentProxy>()
  const [error, setError] = useState(false)
  useEffect(() => {
    let mounted = true
    const task = getDocument(`/api/uploads/${id}/pdf`)
    void task.promise.then(document => { if (mounted) setPdf(document) })
      .catch(() => { if (mounted) setError(true) })
    return () => { mounted = false; void task.destroy() }
  }, [id])
  if (error) return <p role="alert">PDF 渲染失败，请重新打开预览。</p>
  return <div>{pdf && <>
    <p>共 {pdf.numPages} 页</p>
    {Array.from({ length: pdf.numPages }, (_, index) => <Sheet key={index} pdf={pdf} page={index + 1} {...props} />)}
  </>}</div>
}

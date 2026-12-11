import { apiFetch } from '../../lib/api'
import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react'
import { Input, Popover, Tag } from 'antd'
import { getDocument, GlobalWorkerOptions, type RenderTask, type PDFDocumentProxy } from 'pdfjs-dist'
import worker from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { ChevronLeft, ChevronRight, Minus, Plus } from 'lucide-react'
import { Button, IconButton } from '../../components/ui'
import { rewriteShortcuts, type ShortcutId } from './rewriteShortcuts'

GlobalWorkerOptions.workerSrc = worker

const cMaps = import.meta.glob<string>('/node_modules/pdfjs-dist/cmaps/*.bcmap', { eager: true, query: '?url', import: 'default' })
const standardFonts = import.meta.glob<string>('/node_modules/pdfjs-dist/standard_fonts/*.{pfb,ttf}', { eager: true, query: '?url', import: 'default' })

async function loadPdfAsset(url: string | undefined) {
  if (!url) throw new Error('PDF font asset is unavailable.')
  const response = await apiFetch(url)
  if (!response.ok) throw new Error('PDF font asset could not be loaded.')
  return new Uint8Array(await response.arrayBuffer())
}

class PdfCMapReader {
  async fetch({ name }: { name: string }) {
    const cMapData = await loadPdfAsset(cMaps['/node_modules/pdfjs-dist/cmaps/' + name + '.bcmap'])
    return { cMapData, isCompressed: true }
  }
}

class PdfStandardFontReader {
  fetch({ filename }: { filename: string }) {
    return loadPdfAsset(standardFonts['/node_modules/pdfjs-dist/standard_fonts/' + filename])
  }
}

export function openResumePdf(id: string, versionUrl?: string) {
  return getDocument({
    url: versionUrl ?? '/api/uploads/' + encodeURIComponent(id) + '/pdf',
    CMapReaderFactory: PdfCMapReader,
    StandardFontDataFactory: PdfStandardFontReader,
    useWorkerFetch: false,
  })
}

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

export type ResumeSection = {
  id: string; logical_id?: string; parent_id?: string | null; slice_id?: string; page?: number
  title: string; kind: string; text: string; confirmed: boolean
  rewrite_blocked?: boolean
  native_replacement?: boolean
  body_regions?: ResumeSection["regions"]
  anchors?: string[]
  regions: { page: number; bbox: NonNullable<ResumeBlock['bbox']> }[]
}

export type ResumeChunk = {
  chunk_id: string; title: string; content: string; source_pages: number[]
  segments: { segment_id: string; logical_id: string; page?: number; text: string
    regions: { page: number; bbox: NonNullable<ResumeBlock['bbox']> }[] }[]
}

function ReplacementLine({ text, style }: { text: string; style: CSSProperties }) {
  const line = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    const box = line.current
    const span = content.current
    if (!box || !span) return
    const fit = () => {
      span.style.transform = 'scaleX(' + Math.min(1, box.clientWidth / Math.max(1, span.offsetWidth)) + ')'
    }
    const observer = new ResizeObserver(fit)
    observer.observe(box)
    observer.observe(span)
    fit()
    return () => observer.disconnect()
  }, [text])
  return <div ref={line} className="pdf-replacement-line" style={style}>
    <span ref={content}>{text}</span>
  </div>
}

function Sheet({ pdf, page, sections, originalSections, chunks, active, hoveredSegmentId, selectedChunk, onHover, onSelectChunk, revision, zoom, select, referenceForChat }: {
  pdf: PDFDocumentProxy; page: number; sections: ResumeSection[]; originalSections: ResumeSection[]; chunks: ResumeChunk[]; active?: string
  hoveredSegmentId?: string; selectedChunk?: { chunkId: string; sectionId: string }
  onHover: (id?: string) => void; onSelectChunk: (selection: { chunkId: string; sectionId: string }) => void
  revision?: number
  zoom: number
  select: (section: ResumeSection, instruction: string, confirmed: boolean, shortcutIds: ShortcutId[]) => void
  referenceForChat: (section: ResumeSection) => void
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [visible, setVisible] = useState(page === 1)
  const [frame, setFrame] = useState<{ width: number; height: number; rotation: number }>()
  const [instruction, setInstruction] = useState('')
  const [shortcutIds, setShortcutIds] = useState<ShortcutId[]>([])
  const [openSection, setOpenSection] = useState<string>()
  const [confirmed, setConfirmed] = useState(false)
  const [error, setError] = useState(false)
  useEffect(() => {
    setOpenSection(undefined)
    setInstruction('')
    setShortcutIds([])
  }, [revision])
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
      const viewport = sheet.getViewport({ scale: 1.5 * zoom / 100 })
      const original = sheet.getViewport({ scale: 1, rotation: 0 })
      element.width = viewport.width
      element.height = viewport.height
      render = sheet.render({ canvasContext: context, viewport })
      await render.promise
      if (mounted) setFrame({ width: original.width, height: original.height, rotation: viewport.rotation })
    }).catch(() => { if (mounted) setError(true) })
    return () => { mounted = false; render?.cancel() }
  }, [pdf, page, visible, zoom])
  return <section data-pdf-page={page} className="pdf-page-section mb-3" aria-label={`第 ${page} 页`}>
    <div className="pdf-page-marker"><span>第 {page} 页</span></div>
    {error && <p role="alert">本页无法渲染。</p>}
    {sections.some(section => section.page === page && section.rewrite_blocked) &&
      <p className="text-xs">本页有表格、旋转或边界不明确的区域，相关区域仅供预览。</p>}
    <div className="relative overflow-hidden">
      <canvas ref={canvas} width={595} height={842} aria-label={`简历第 ${page} 页`} className="block h-auto w-full" />
      {frame && chunks.filter(chunk => chunk.chunk_id === selectedChunk?.chunkId).flatMap(chunk => {
        const regions = chunk.segments.flatMap(segment => segment.regions.filter(region => region.page === page))
        if (!regions.length) return []
        const bounds: [number, number, number, number] = [
          Math.min(...regions.map(region => region.bbox[0])) - 6,
          Math.min(...regions.map(region => region.bbox[1])) - 5,
          Math.max(...regions.map(region => region.bbox[2])) + 6,
          Math.max(...regions.map(region => region.bbox[3])) + 5,
        ]
        const toolbarSection = sections.find(section => section.id === selectedChunk?.sectionId && !section.rewrite_blocked &&
          section.regions.some(region => region.page === page))
        return <div key={`chunk:${chunk.chunk_id}:page:${page}`}
          className="pdf-chunk-selection" style={blockPosition(bounds, frame.width, frame.height, frame.rotation)}>
          {toolbarSection && <div className="pdf-chunk-toolbar" role="toolbar" aria-label={`操作：${chunk.title}`}
            onClick={event => event.stopPropagation()}>
            <button type="button" onClick={() => {
              const id = `${toolbarSection.id}:page:${page}`
              setInstruction(''); setShortcutIds([]); setConfirmed(toolbarSection.confirmed); setOpenSection(id)
            }}>编辑</button>
            {toolbarSection.anchors?.length && <button type="button" onClick={() => referenceForChat(toolbarSection)}>引用问答</button>}
            <button type="button" onClick={() => select(toolbarSection, '', true, [])}>引用</button>
            <button type="button" onClick={() => select(toolbarSection, '请改写这段内容，突出技术价值和业务成果。', true, [])}>改写</button>
            <button type="button" aria-label="复制原文" title="复制原文" onClick={() => {
              if (navigator.clipboard) void navigator.clipboard.writeText(toolbarSection.text)
            }}>···</button>
          </div>}
        </div>
      })}

      {frame && sections.flatMap(section => {
        const original = originalSections.find(item => item.id === section.id)
        if (section.native_replacement || !original || original.text === section.text) return []
        const regions = (original.body_regions ?? original.regions).filter(region => region.page === page)
        if (!regions.length) return []
        const before = original.text.split(/\r?\n/)
        const after = section.text.split(/\r?\n/)
        const originalLines = before.filter(line => line.trim())
        const revisedLines = after.filter(line => line.trim())
        if (revisedLines.length === regions.length && originalLines.length === regions.length && frame.rotation === 0) {
          return <div key={section.id} aria-label={'已替换：' + section.title} role="region">
            {regions.map((region, index) => originalLines[index] !== revisedLines[index] &&
              <ReplacementLine key={index} text={revisedLines[index]} style={{
                ...blockPosition(region.bbox, frame.width, frame.height, frame.rotation),
                fontSize: (region.bbox[3] - region.bbox[1]) / frame.width * 86 + 'cqw',
              }} />)}
          </div>
        }
        if (section.rewrite_blocked) return []
        const bounds: [number, number, number, number] = [
          Math.min(...regions.map(region => region.bbox[0])),
          Math.min(...regions.map(region => region.bbox[1])),
          Math.max(...regions.map(region => region.bbox[2])),
          Math.max(...regions.map(region => region.bbox[3])),
        ]
        return <div key={`replacement:${section.id}:${page}`}
          className="pdf-section-replacement"
          style={blockPosition(bounds, frame.width, frame.height, frame.rotation)}
          role="region" tabIndex={0} aria-label={`已替换：${section.title}`} title={section.text}>
          {section.text}
        </div>
      })}
      {frame && sections.flatMap(section => {
        // One interactive target per page-local Segment, not one target per PDF text line.
        if (section.rewrite_blocked) return []
        const pageRegions = section.regions.filter(region => region.page === page)
        if (!pageRegions.length) return []
        const boxes = pageRegions.map(region => region.bbox)
        const bounds: [number, number, number, number] = [
          Math.min(...boxes.map(box => box[0])),
          Math.min(...boxes.map(box => box[1])),
          Math.max(...boxes.map(box => box[2])),
          Math.max(...boxes.map(box => box[3])),
        ]
        const paddedBounds: [number, number, number, number] = [bounds[0] - 4, bounds[1] - 3, bounds[2] + 4, bounds[3] + 3]
        const position = blockPosition(paddedBounds, frame.width, frame.height, frame.rotation)
        const hitboxId = section.id + ':page:' + page
        const chunk = chunks.find(item => item.segments.some(segment => segment.logical_id === section.logical_id
          || segment.segment_id === (section.slice_id ?? section.id)))
        const segmentId = section.slice_id ?? section.id
        const isSelectedChunk = Boolean(chunk && selectedChunk?.chunkId === chunk.chunk_id)
        return <Popover key={hitboxId} trigger="click" open={openSection === hitboxId}
          onOpenChange={open => {
            if (open) { setInstruction(''); setShortcutIds([]); setConfirmed(section.confirmed) }
            setOpenSection(open ? hitboxId : undefined)
          }}
          content={<div className="w-[min(360px,75vw)] text-xs">
            <strong className="mb-2 block">修改「{section.title} · 第 {page} 页」</strong>
            {!section.confirmed && <label className="my-2 flex gap-2"><input type="checkbox" checked={confirmed}
              onChange={event => setConfirmed(event.target.checked)} />确认高亮范围是要改写的模块</label>}
            <Input.TextArea aria-label="修改要求" placeholder="这块内容怎么改？" value={instruction}
              onChange={event => setInstruction(event.target.value)} />
            <div className="my-2 flex flex-wrap gap-1">
              {rewriteShortcuts.map(item => <Tag.CheckableTag key={item.id}
                style={shortcutIds.includes(item.id)
                  ? { backgroundColor: '#e0e7ff', color: '#1e40af' }
                  : { backgroundColor: '#f1f5f9', color: '#334155' }}
                checked={shortcutIds.includes(item.id)}
                {...{
                  role: 'checkbox', tabIndex: 0, 'aria-checked': shortcutIds.includes(item.id),
                  onKeyDown: (event: KeyboardEvent<HTMLSpanElement>) => {
                    if (event.key !== ' ' && event.key !== 'Enter') return
                    event.preventDefault()
                    event.currentTarget.click()
                  },
                }}
                onChange={checked => setShortcutIds(current => checked
                  ? [...current, item.id] : current.filter(id => id !== item.id))}>{item.label}</Tag.CheckableTag>)}
            </div>
            <Button tone="primary" disabled={!confirmed}
              onClick={() => { select(section, instruction.trim(), confirmed, shortcutIds); setOpenSection(undefined) }}>引入对话</Button>
          </div>}>
          <button type="button" aria-label={'选择片段：' + section.title + '，第 ' + page + ' 页'}
            aria-pressed={active === section.id || isSelectedChunk}
            data-selected={isSelectedChunk}
            data-hovered={!isSelectedChunk && hoveredSegmentId === segmentId}
            onMouseEnter={() => { if (!isSelectedChunk) onHover(segmentId) }}
            onMouseLeave={() => onHover(undefined)}
            onClick={() => { if (chunk) onSelectChunk({ chunkId: chunk.chunk_id, sectionId: section.id }) }}
            className="pdf-block-hitbox" style={position} />
        </Popover>
      })}
    </div>
  </section>
}

export function PdfPage({ id, chunks, header, versionUrl, ...props }: { id: string; versionUrl?: string; chunks: ResumeChunk[]; header: ReactNode } & Omit<Parameters<typeof Sheet>[0], 'pdf' | 'page' | 'chunks' | 'zoom' | 'hoveredSegmentId' | 'selectedChunk' | 'onHover' | 'onSelectChunk'>) {
  const [hoveredSegmentId, setHoveredSegmentId] = useState<string>()
  const [selectedChunk, setSelectedChunk] = useState<{ chunkId: string; sectionId: string }>()
  const [pdf, setPdf] = useState<PDFDocumentProxy>()
  const [currentPage, setCurrentPage] = useState(1)
  const [zoom, setZoom] = useState(110)
  const [pageInput, setPageInput] = useState<string>()
  const zoomPage = useRef<number>()
  useEffect(() => {
    if (zoomPage.current === undefined) return
    sheets.current?.querySelector('[data-pdf-page="' + zoomPage.current + '"]')?.scrollIntoView({ block: 'start', inline: 'nearest' })
    zoomPage.current = undefined
  }, [zoom])
  const sheets = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!pdf || !sheets.current) return
    const pages = [...sheets.current.querySelectorAll<HTMLElement>('[data-pdf-page]')]
    const visible = new Map<Element, number>()
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) visible.set(entry.target, entry.intersectionRatio)
      const current = pages.reduce<HTMLElement | undefined>((best, page) =>
        (visible.get(page) ?? 0) > (best ? visible.get(best) ?? 0 : 0) ? page : best, undefined)
      if (current) setCurrentPage(Number(current.dataset.pdfPage))
    }, { threshold: [0, 0.1, 0.25, 0.5, 0.75, 1] })
    pages.forEach(page => observer.observe(page))
    return () => observer.disconnect()
  }, [pdf])
  const goToPage = (page: number) => {
    if (!pdf || !Number.isInteger(page) || page < 1 || page > pdf.numPages) return
    setCurrentPage(page)
    sheets.current?.querySelector('[data-pdf-page="' + page + '"]')?.scrollIntoView({ block: 'start', inline: 'nearest' })
  }
  const [error, setError] = useState(false)
  useEffect(() => { setHoveredSegmentId(undefined); setSelectedChunk(undefined) }, [id, props.revision])
  useEffect(() => {
    let mounted = true
    setError(false)
    setPdf(undefined)
    const task = openResumePdf(id, versionUrl)
    void task.promise.then(document => { if (mounted) setPdf(document) })
      .catch(() => { if (mounted) setError(true) })
    return () => { mounted = false; void task.destroy() }
  }, [id, versionUrl])
  if (error) return <p role="alert">PDF 渲染失败，请重新打开预览。</p>
  return <div>
    <div className="pdf-preview-toolbar">{header}{pdf && <nav className="pdf-page-controls" aria-label="简历预览工具栏">
      <div className="pdf-control-group">
        <IconButton tone="quiet" label="上一页" disabled={currentPage <= 1} onClick={() => goToPage(currentPage - 1)}><ChevronLeft size={16} /></IconButton>
        <input aria-label="当前页" inputMode="numeric" value={pageInput ?? currentPage}
          onChange={event => setPageInput(event.target.value)}
          onBlur={() => { if (pageInput !== undefined) goToPage(Number(pageInput)); setPageInput(undefined) }}
          onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} />
        <span aria-label={'共 ' + pdf.numPages + ' 页'}>/ {pdf.numPages}</span>
        <IconButton tone="quiet" label="下一页" disabled={currentPage >= pdf.numPages} onClick={() => goToPage(currentPage + 1)}><ChevronRight size={16} /></IconButton>
      </div>
      <div className="pdf-control-group">
        <IconButton tone="quiet" label="缩小" disabled={zoom <= 70} onClick={() => { zoomPage.current = currentPage; setZoom(zoom - 10) }}><Minus size={15} /></IconButton>
        <select aria-label="缩放比例" value={zoom} onChange={event => {
          zoomPage.current = currentPage
          setZoom(Number(event.target.value))
        }}>
          {Array.from({ length: 14 }, (_, index) => 70 + index * 10).map(percent =>
            <option key={percent} value={percent}>{percent}%</option>)}
        </select>
        <IconButton tone="quiet" label="放大" disabled={zoom >= 200} onClick={() => { zoomPage.current = currentPage; setZoom(zoom + 10) }}><Plus size={15} /></IconButton>
      </div>
    </nav>}</div>
    {pdf && <div className="pdf-scroll-width"><div ref={sheets} style={{ width: zoom + '%' }}>{Array.from({ length: pdf.numPages }, (_, index) =>
      <Sheet key={index} pdf={pdf} page={index + 1} chunks={chunks} zoom={zoom} hoveredSegmentId={hoveredSegmentId}
        selectedChunk={selectedChunk} onHover={setHoveredSegmentId} onSelectChunk={setSelectedChunk} {...props} />)}</div></div>}
  </div>
}

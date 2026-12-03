import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { Input, Popover } from 'antd'
import { getDocument, GlobalWorkerOptions, type RenderTask } from 'pdfjs-dist'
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

export function PdfPage({ id, blocks, anchors, select }: {
  id: string
  blocks: ResumeBlock[]
  anchors: string[]
  select: (block: ResumeBlock, instruction?: string) => void
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const [page, setPage] = useState(1)
  const [count, setCount] = useState(0)
  const [error, setError] = useState('')
  const [frame, setFrame] = useState<{ page: number; width: number; height: number; rotation: number }>()
  const [instruction, setInstruction] = useState('')
  const [openBlock, setOpenBlock] = useState<string>()
  useEffect(() => {
    let active = true
    let render: RenderTask | undefined
    const task = getDocument(`/api/uploads/${id}/pdf`)
    setError('')
    void task.promise.then(async pdf => {
      if (!active) return
      setCount(pdf.numPages)
      const sheet = await pdf.getPage(page)
      const element = canvas.current
      const context = element?.getContext('2d')
      if (!active || !element || !context) return
      const viewport = sheet.getViewport({ scale: 1.5 })
      const unrotated = sheet.getViewport({ scale: 1, rotation: 0 })
      element.height = viewport.height
      element.width = viewport.width
      render = sheet.render({ canvasContext: context, viewport })
      await render.promise
      if (active) setFrame({ page, width: unrotated.width, height: unrotated.height, rotation: viewport.rotation })
    }).catch(() => { if (active) setError('PDF 渲染失败，请重新打开预览。') })
    return () => { active = false; render?.cancel(); void task.destroy() }
  }, [id, page])

  const changePage = (delta: number) => {
    setOpenBlock(undefined)
    setPage(current => current + delta)
  }
  return <div>
    <div className="flex items-center gap-2">
      <Button disabled={page <= 1} onClick={() => changePage(-1)}>上一页</Button>
      <span>{page} / {count || '…'}</span>
      <Button disabled={page >= count} onClick={() => changePage(1)}>下一页</Button>
    </div>
    {error && <p role="alert">{error}</p>}
    <div className="relative mx-auto w-fit max-w-full">
      <canvas ref={canvas} aria-label={`简历第 ${page} 页`} className="block h-auto max-w-full" />
      {frame?.page === page && blocks.filter(block => block.page === page && block.bbox).map((block, index) => {
        const quoted = anchors.includes(block.anchor)
        return <Popover key={block.anchor} trigger="click" open={openBlock === block.anchor}
          onOpenChange={open => {
            if (open) setInstruction('')
            setOpenBlock(current => open ? block.anchor : current === block.anchor ? undefined : current)
          }}
          content={<div className="max-w-xs">
            <p className="max-h-40 overflow-auto whitespace-pre-wrap break-words">{block.text.trim()}</p>
            <div className="mt-2 flex gap-2">
              <Input aria-label="这段想怎么改" placeholder="这段想怎么改？" value={instruction}
                onChange={event => setInstruction(event.target.value)} />
              <Button disabled={!instruction.trim()} onClick={() => { select(block, instruction.trim()); setOpenBlock(undefined) }}>带入对话</Button>
            </div>
            <div className="mt-2 flex flex-wrap gap-1">
              {suggestions.map(suggestion => <Button key={suggestion.label} tone="quiet"
                onClick={() => { select(block, suggestion.instruction); setOpenBlock(undefined) }}>{suggestion.label}</Button>)}
              <Button tone="quiet" onClick={() => { select(block); setOpenBlock(undefined) }}>
                {quoted ? '移除引用' : '只引用这段'}
              </Button>
            </div>
          </div>}>
          <button type="button" aria-label={`选择第 ${page} 页第 ${index + 1} 段`} aria-pressed={quoted}
            className="pdf-block-hitbox" style={blockPosition(block.bbox!, frame.width, frame.height, frame.rotation)} />
        </Popover>
      })}
    </div>
    {frame?.page === page && !blocks.some(block => block.page === page && block.bbox) &&
      <p className="text-sm text-muted">本页没有可引用的文本块。</p>}
  </div>
}

import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Button, Input, Tag } from 'antd'
import { rewriteShortcuts, type ShortcutId } from './rewriteShortcuts'
import type { ResumeSection } from './PdfPage'

/** Server-generated escaped semantic HTML, not a PDF canvas or coordinate overlay.
 * The same HTML/CSS is used for print. The iframe has scripts disabled.
 */
export function StructuredResume({ html, sections, active, revision, header, select, onOriginal }: {
  html: string; sections: ResumeSection[]; active?: string; revision?: number; header: ReactNode
  select: (s: ResumeSection, instruction: string, confirmed: boolean, shortcuts: ShortcutId[]) => void
  onOriginal?: () => void
}) {
  const frame = useRef<HTMLIFrameElement>(null)
  const host = useRef<HTMLDivElement>(null)
  const [selected, setSelected] = useState<string>()
  const [instruction, setInstruction] = useState('')
  const [tags, setTags] = useState<ShortcutId[]>([])
  const [loaded, setLoaded] = useState(false)
  const [geometry, setGeometry] = useState({height:1123, scale:1})
  const [font, setFont] = useState('Noto Sans SC')
  const [size, setSize] = useState(10.5)
  const [leading, setLeading] = useState(1.5)
  const [accent, setAccent] = useState('#2453a5')
  useEffect(()=>{setSelected(undefined);setInstruction('');setTags([]);setLoaded(false)},[revision,html])
  const measure=()=>{
    const doc=frame.current?.contentDocument
    if(!doc || !host.current) return
    const scale=Math.min(1,host.current.clientWidth/794)
    setGeometry({height:Math.max(1123,doc.querySelector("main")?.scrollHeight ?? 1123),scale})
  }
  useEffect(()=>{
    if(!loaded || !frame.current?.contentDocument || !host.current) return
    const doc=frame.current.contentDocument
    const observer=new ResizeObserver(measure)
    observer.observe(host.current); if(doc.body) observer.observe(doc.body)
    const click=(event:Event)=>{
      const element=(event.target as Element | null)?.closest?.('[data-section-id]')
      if(element) {setSelected(element.getAttribute('data-section-id')??undefined);setInstruction('');setTags([])}
    }
    const key=(event: KeyboardEvent)=>{if(event.key==='Enter'||event.key===' '){const el=(event.target as Element|null)?.closest?.('[data-section-id]');if(el){event.preventDefault();click(event)}}}
    doc.addEventListener('click',click);doc.addEventListener('keydown',key)
    measure()
    return()=>{observer.disconnect();doc.removeEventListener('click',click);doc.removeEventListener('keydown',key)}
  },[loaded,html])
  useEffect(()=>{
    if(!loaded) return
    const doc=frame.current?.contentDocument
    if(!doc) return
    const style=doc.documentElement.style
    style.setProperty('--resume-font',`"${font}","Noto Sans CJK SC","Microsoft YaHei",sans-serif`)
    style.setProperty('--resume-size',size+'pt')
    style.setProperty('--resume-leading',String(leading))
    style.setProperty('--resume-accent',accent)
    for(const el of doc.querySelectorAll('[data-section-id]'))el.setAttribute('data-active',String(el.getAttribute('data-section-id')===(selected??active)))
    void doc.fonts?.ready.then(measure)
    measure()
  },[loaded,font,size,leading,accent,selected,active,html])
  const section=sections.find(s=>s.id===selected)
  return <div className="structured-resume">
    {header}
    <div className="structured-resume-controls">
      {onOriginal && <Button size="small" onClick={onOriginal}>查看原件</Button>}
      <Tag color="blue">行履模板 · 原文件保留</Tag>
      <Button size="small" type="primary" disabled={!loaded} onClick={()=>frame.current?.contentWindow?.print()}>导出 PDF</Button>
    </div>
    <div className="structured-resume-controls" aria-label="预览样式">
      <label>字体 <select value={font} onChange={e=>setFont(e.target.value)}><option>Noto Sans SC</option><option>Microsoft YaHei</option><option>Noto Serif CJK SC</option></select></label>
      <label>字号 <select value={size} onChange={e=>setSize(Number(e.target.value))}>{[9,10,10.5,11,12,13].map(n=><option key={n}>{n}</option>)}</select></label>
      <label>行高 <select value={leading} onChange={e=>setLeading(Number(e.target.value))}>{[1.2,1.35,1.5,1.65,1.8].map(n=><option key={n}>{n}</option>)}</select></label>
      <label>颜色 <input type="color" aria-label="主题颜色" value={accent} onChange={e=>setAccent(e.target.value)}/></label>
    </div>
    <p className="structured-resume-note">文本重新排版 · 原图形装饰不迁移。样式调整用于本次预览及导出，打印时自动分页。</p>
    {section && <div className="structured-resume-selection">
      <strong>{section.title}</strong>
      {section.rewrite_blocked ? <p>原文归属尚未确认，该模块仅预览。</p> : <>
        <div className="structured-resume-tags">{rewriteShortcuts.map(t=><Button key={t.id} size="small" type={tags.includes(t.id)?'primary':'default'} onClick={()=>setTags(old=>old.includes(t.id)?old.filter(id=>id!==t.id):[...old,t.id])}>{t.label}</Button>)}</div>
        <Input.TextArea value={instruction} onChange={e=>setInstruction(e.target.value)} placeholder="补充优化要求（选填）" autoSize={{minRows:1,maxRows:3}} />
        <div className="structured-resume-controls">
          <Button size="small" onClick={()=>select(section,'',true,[])}>引用</Button>
          <Button size="small" type="primary" disabled={!instruction.trim()&&!tags.length} onClick={()=>select(section,instruction,true,tags)}>引入对话</Button>
          <Button size="small" onClick={()=>setSelected(undefined)}>取消</Button>
        </div>
      </>}
    </div>}
    <div ref={host} className="structured-resume-page" style={{height:geometry.height*geometry.scale}}>
      <iframe ref={frame} srcDoc={html} title="结构化简历预览" sandbox="allow-same-origin allow-modals"
        onLoad={()=>{setLoaded(true);measure()}}
        style={{width:794,height:geometry.height,border:0,display:'block',transform:`scale(${geometry.scale})`,transformOrigin:'top left'}} />
    </div>
  </div>
}

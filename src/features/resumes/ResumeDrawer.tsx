import { useState } from 'react'
import { FileText } from 'lucide-react'
import { Card } from 'antd'
import { Button, Empty } from '../../components/ui'
import { ResumeEditor, type Resume } from './Resumes'

export type ImportedResume = { fileName: string; resume: Resume }

export function ImportedResumePreview({ draft, save, discard }: {
  draft: ImportedResume
  save: (resume: Resume) => void
  discard: () => void
}) {
  const [editing, setEditing] = useState<Resume>()
  return <section className="resume-preview mb-4">
    <p className="preserve-lines">{draft.fileName} · 未保存</p>
    {editing ? <ResumeEditor resume={editing} change={setEditing} cancel={() => setEditing(undefined)} save={save} /> : <>
      <h3>{draft.resume.title}</h3>
      <p className="preserve-lines">{draft.resume.body}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button onClick={() => setEditing(draft.resume)}>编辑简历</Button>
        <Button tone="primary" onClick={() => save(draft.resume)}>保存到我的简历库</Button>
        <Button tone="quiet" onClick={discard}>放弃导入</Button>
      </div>
    </>}
  </section>
}

export function ResumeDrawer({ resumes, openModule, importResume }: { resumes: Resume[]; openModule: () => void; importResume: () => void }) {
  const [preview, setPreview] = useState<string>()
  const resume = resumes.find(item => item.id === preview)
  return <>
    {!resumes.length && <Empty>暂无简历。</Empty>}
    <div className="resume-card-list">{resumes.map(item => <Card key={item.id} size="small" className={`resume-card ${preview === item.id ? 'resume-card-selected' : ''}`}>
      <button type="button" className="resume-card-main" aria-expanded={preview === item.id} onClick={() => setPreview(preview === item.id ? undefined : item.id)}>
        <span className="resume-card-icon"><FileText size={22} /></span><span><strong>{item.title}</strong><small>{preview === item.id ? '收起预览' : '打开预览'}</small></span>
      </button>
    </Card>)}</div>
    {resume && <article className="resume-preview"><h3>{resume.title}</h3><p className="preserve-lines">{resume.body}</p></article>}
    <Button className="drawer-action" onClick={importResume}>导入简历</Button>
    <Button className="drawer-action" onClick={openModule}>打开简历模块</Button>
  </>
}

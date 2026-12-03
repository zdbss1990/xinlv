import { useState } from 'react'
import { FileText } from 'lucide-react'
import { Card } from 'antd'
import { Button } from '../../components/ui'
import type { Resume } from './Resumes'

export function ResumeDrawer({ resumes, openModule, importResume }: { resumes: Resume[]; openModule: () => void; importResume: () => void }) {
  const [preview, setPreview] = useState<string>()
  const resume = resumes.find(item => item.id === preview)
  if (!resumes.length) return <div className="resume-preview-state">
    <FileText size={20} aria-hidden="true" />
    <p>上传简历后可在这里预览</p>
    <Button tone="primary" onClick={importResume}>导入简历</Button>
  </div>
  return <>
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

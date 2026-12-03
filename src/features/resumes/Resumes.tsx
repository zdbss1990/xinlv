import { useState, type ReactNode } from 'react'
import { FileText, Trash2 } from 'lucide-react'
import { Card } from 'antd'
import { Button, Empty, IconButton, Modal, PageTitle } from '../../components/ui'

export type Resume = { id: string; title: string; body: string }
export const exampleResumes: Resume[] = [
  { id: 'ai', title: 'AI 应用前端工程师', body: '个人简介\n专注 React、TypeScript 与 AI 应用交互。\n\n项目经历\n设计流式对话界面，处理 SSE 断线恢复与重复事件。' },
  { id: 'product', title: '产品经理简历', body: '求职方向 · AI 应用产品\n\n项目经历\n梳理客服场景需求，设计原型并参与上线验收。' },
]

export function Resumes({ resumes, save, remove, initialDraft, importResume, importStatus }: { resumes: Resume[]; save: (resume: Resume) => void; remove: (id: string) => void; initialDraft?: Resume; importResume: () => void; importStatus?: ReactNode }) {
  const [selected, setSelected] = useState(resumes[0]?.id)
  const [editing, setEditing] = useState<Resume | undefined>(initialDraft)
  const [pendingDelete, setPendingDelete] = useState<Resume>()
  const resume = resumes.find(item => item.id === selected)
  return <section className="page module-page">
    <PageTitle title="我的简历" actions={<div className="filters">
      <Button onClick={importResume}>导入简历</Button>
      <Button tone="primary" onClick={() => setEditing({ id: crypto.randomUUID(), title: '', body: '' })}>新建简历</Button>
    </div>} />
    {importStatus}
    <div className="module-columns narrow-first">
      <section className="resume-card-list" aria-label="简历列表">
        {resumes.length === 0 && <Empty>暂无简历，可新建或导入。</Empty>}
        {resumes.map(item => <Card key={item.id} size="small" className={`resume-card ${selected === item.id ? 'resume-card-selected' : ''}`}>
          <button type="button" className="resume-card-main" aria-pressed={selected === item.id} onClick={() => { setSelected(item.id); setEditing(undefined) }}>
            <span className="resume-card-icon"><FileText size={24} /></span><span><strong>{item.title}</strong><small>{item.body.split('\n').find(line => line.trim())}</small></span>
          </button>
          <IconButton label={`删除简历：${item.title}`} onClick={() => setPendingDelete(item)}><Trash2 size={15} /></IconButton>
        </Card>)}
      </section>
      <section className="module-panel resume-stage">
        {editing ? <ResumeEditor resume={editing} change={setEditing} cancel={() => setEditing(undefined)} save={item => {
          save(item)
          setSelected(item.id)
          setEditing(undefined)
        }} /> : resume ? <><header><h2>预览</h2><div className="filters"><Button onClick={() => setEditing(resume)}>编辑</Button><a className="button" download={`${resume.title}.txt`} href={`data:text/plain;charset=utf-8,${encodeURIComponent(resume.body)}`}>导出文本</a></div></header>
          <article className="resume-paper"><h2>{resume.title}</h2><p>{resume.body}</p></article></> : <Empty>{resumes.length ? '请选择简历。' : '新建或导入简历后可在这里预览。'}</Empty>}
      </section>
    </div>
    {pendingDelete && <Modal title="确认删除简历" description={`删除「${pendingDelete.title}」后无法恢复。`} close={() => setPendingDelete(undefined)}>
      <div className="resume-delete-actions">
        <Button autoFocus onClick={() => setPendingDelete(undefined)}>取消</Button>
        <Button className="button-danger" onClick={() => {
          remove(pendingDelete.id)
          if (editing?.id === pendingDelete.id) setEditing(undefined)
          if (selected === pendingDelete.id) {
            const index = resumes.findIndex(item => item.id === pendingDelete.id)
            setSelected((resumes[index + 1] ?? resumes[index - 1])?.id)
          }
          setPendingDelete(undefined)
        }}>确认删除</Button>
      </div>
    </Modal>}
  </section>
}

export function ResumeEditor({ resume, change, cancel, save }: {
  resume: Resume
  change: (resume: Resume) => void
  cancel: () => void
  save: (resume: Resume) => void
}) {
  return <form className="dialog-form" onSubmit={event => {
    event.preventDefault()
    const title = resume.title.trim()
    const body = resume.body.trim()
    if (title && body) save({ ...resume, title, body })
  }}>
    <h2>编辑简历</h2>
    <label>简历名称<input value={resume.title} onChange={event => change({ ...resume, title: event.target.value })} required /></label>
    <label>简历正文<textarea rows={12} value={resume.body} onChange={event => change({ ...resume, body: event.target.value })} required /></label>
    <footer><Button onClick={cancel}>取消</Button><Button tone="primary" type="submit">保存到我的简历库</Button></footer>
  </form>
}

import { useState } from 'react'
import { FileText, Trash2 } from 'lucide-react'
import { Card } from 'antd'
import { Button, Empty, IconButton, Modal, PageTitle } from '../../components/ui'

export type Resume = { id: string; title: string; body: string; version?: number }
export const exampleResumes: Resume[] = [
  { id: 'ai', title: 'AI 应用前端工程师', body: '个人简介\n专注 React、TypeScript 与 AI 应用交互。\n\n项目经历\n设计流式对话界面，处理 SSE 断线恢复与重复事件。' },
  { id: 'product', title: '产品经理简历', body: '求职方向 · AI 应用产品\n\n项目经历\n梳理客服场景需求，设计原型并参与上线验收。' },
]

export function Resumes({ resumes, save, remove, initialDraft, importResume }: { resumes: Resume[]; save: (resume: Resume) => Promise<void>; remove: (resume: Resume) => Promise<void>; initialDraft?: Resume; importResume: () => void }) {
  const [selected, setSelected] = useState(resumes[0]?.id)
  const [editing, setEditing] = useState<Resume | undefined>(initialDraft)
  const [pendingDelete, setPendingDelete] = useState<Resume>()
  const [mutationError, setMutationError] = useState('')
  const [pending, setPending] = useState(false)
  const resume = resumes.find(item => item.id === selected)
  return <section className="page module-page">
    <PageTitle title="我的简历" actions={<div className="filters">
      <Button onClick={importResume}>导入简历</Button>
      <Button tone="primary" onClick={() => setEditing({ id: crypto.randomUUID(), title: '', body: '' })}>新建简历</Button>
    </div>} />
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
        {mutationError && <p role="alert">{mutationError}</p>}
        {editing ? <form className="dialog-form" onSubmit={async event => {
          event.preventDefault()
          const title = editing.title.trim()
          const body = editing.body.trim()
          if (!title || !body || pending) return
          setPending(true)
          setMutationError('')
          try {
            await save({ ...editing, title, body })
            setSelected(editing.id)
            setEditing(undefined)
          } catch (error) { setMutationError(String(error)) }
          finally { setPending(false) }
        }}>
          <h2>编辑简历</h2>
          <label>简历名称<input value={editing.title} onChange={event => setEditing({ ...editing, title: event.target.value })} required /></label>
          <label>简历正文<textarea rows={12} value={editing.body} onChange={event => setEditing({ ...editing, body: event.target.value })} required /></label>
          <footer><Button onClick={() => setEditing(undefined)}>取消</Button><Button tone="primary" type="submit" disabled={pending}>保存到我的简历库</Button></footer>
        </form> : resume ? <><header><h2>预览</h2><div className="filters"><Button onClick={() => setEditing(resume)}>编辑</Button><a className="button" download={`${resume.title}.txt`} href={`data:text/plain;charset=utf-8,${encodeURIComponent(resume.body)}`}>导出文本</a></div></header>
          <article className="resume-paper"><h2>{resume.title}</h2><p>{resume.body}</p></article></> : <Empty>{resumes.length ? '请选择简历。' : '新建或导入简历后可在这里预览。'}</Empty>}
      </section>
    </div>
    {pendingDelete && <Modal title="确认删除简历" description={`删除「${pendingDelete.title}」后无法恢复。`} close={() => setPendingDelete(undefined)}>
      <div className="resume-delete-actions">
        {mutationError && <p role="alert">{mutationError}</p>}
        <Button autoFocus onClick={() => setPendingDelete(undefined)}>取消</Button>
        <Button className="button-danger" disabled={pending} onClick={async () => {
          setPending(true)
          setMutationError('')
          try { await remove(pendingDelete) }
          catch (error) { setMutationError(String(error)); return }
          finally { setPending(false) }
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

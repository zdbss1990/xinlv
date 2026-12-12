import { Button as AntButton, Tag } from 'antd'
import { ChevronRight, MapPin, TrainFront } from 'lucide-react'
import { Button, DataTable, Empty, ListRow, type Column } from '../../components/ui'
import { jobs, salary, type Application, type Job } from './data'

export function JobTable({ rows, open }: {
  rows: Job[]; open: (job: Job) => void
}) {
  const columns: Column<Job>[] = [
    {key: 'company', title: '公司', cell: job => job.company},
    {key: 'role', title: '职位', cell: job => <button className="text-button" onClick={() => open(job)}>{job.title}</button>},
    {key: 'salary', title: '月薪', cell: job => <span className="number">{salary(job)}</span>},
    {key: 'location', title: '工作地点', cell: job => `${job.city} · ${job.district}`},
    {key: 'travel', title: '通勤（参考）', cell: job => job.commute === null ? <span className="muted">待确认</span> : `约 ${job.commute} 分钟`},
    {key: 'updated', title: '更新时间', cell: job => job.updated},
  ]
  return <DataTable rows={rows} columns={columns} rowKey={job => job.id} empty="没有符合条件的职位。" />
}

export function Queue({ applications, open }: { applications: Application[]; open: (job: Job) => void }) {
  const rows = jobs.filter(job => applications.some(item => item.jobId === job.id && item.status === '待投递'))
  return rows.length ? <ul className="clean-list">{rows.map(job => <li key={job.id}>
    <ListRow onClick={() => open(job)}><span><strong>{job.title}</strong><small>{job.company} · {job.city}</small></span><span className="number">{salary(job)}</span></ListRow>
  </li>)}</ul> : <Empty>没有待投职位。</Empty>
}

export function JobResultCard({ job, open, commute }: { job: Job; open?: () => void; commute?: () => void }) {
  return <article className="job-result-card" aria-label="岗位结果卡片">
    <span className="muted">本地示例职位</span>
    <div className="job-result-title">{open ? <AntButton type="text" onClick={open}>{job.title}</AntButton> : <strong>{job.title}</strong>}</div>
    <strong className="job-result-salary">{job.min}–{job.max}K</strong>
    <p>{job.company}</p>
    <p className="job-result-location"><MapPin size={15}/>{job.city} · {job.district}</p>
    <div className="job-result-tags">{['React', 'TypeScript', 'RAG', 'Agent', 'SSE'].filter(tag => job.description.includes(tag)).map(tag => <Tag key={tag}>{tag}</Tag>)}</div>
    {commute && <div className="job-result-commute">
      <div className="job-result-commute-heading"><span>岗位匹配情况</span><Tag color="blue">待核对通勤</Tag></div>
      <AntButton block className="job-commute-entry" onClick={commute}>
        <span><strong><TrainFront size={16}/>核对通勤</strong><small>带入岗位地点，补充出发地及具体办公地址。</small></span><ChevronRight size={16}/>
      </AntButton>
    </div>}
  </article>
}

export function JobDetails({ job, discover, commute }: { job: Job; discover: () => void; commute?: () => void }) {
  return <div className="job-detail"><JobResultCard job={job} commute={commute}/>
    <h3>职位描述</h3><p>{job.description}</p>
    <Button onClick={discover}>在发现职位查看</Button>
  </div>
}

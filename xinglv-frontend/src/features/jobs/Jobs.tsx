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

export function JobDetails({ job, discover, commute }: { job: Job; discover: () => void; commute?: () => void }) {
  return <div className="job-detail"><h2>{job.title}</h2><p className="muted">{job.company} · {job.city} · {job.district}</p>
    <dl><dt>月薪</dt><dd>{salary(job)}</dd><dt>通勤参考</dt><dd>{job.commute === null ? '待确认' : `约 ${job.commute} 分钟`}</dd></dl>
    <h3>职位描述</h3><p>{job.description}</p><p className="muted">本地示例职位</p>
    <Button onClick={discover}>在发现职位查看</Button>
    {commute && <Button onClick={commute}>核对通勤</Button>}
  </div>
}

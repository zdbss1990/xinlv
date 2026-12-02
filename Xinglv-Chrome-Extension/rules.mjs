export function classify(job, filters) {
  const failures = []
  const unknown = []
  if (filters.salary !== null) {
    if (job.high !== null && job.high < filters.salary) failures.push('已知薪资上限低于要求')
    else if (job.low === null || job.low < filters.salary) unknown.push('薪资区间不足以确认')
  }
  if (filters.commute !== null) {
    if (job.commute === null) unknown.push('通勤待补')
    else if (job.commute > filters.commute) failures.push('已知通勤超出上限')
  }
  if (failures.length) return { state: '不符合', reason: failures.join('、') }
  if (unknown.length) return { state: '待确认', reason: unknown.join('、') }
  return { state: '符合', reason: '所填硬条件通过，匹配度仍需人工核对。' }
}

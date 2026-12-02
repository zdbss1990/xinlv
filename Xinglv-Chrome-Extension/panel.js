import { classify } from './rules.mjs'

const get = id => document.getElementById(id)
const storageKey = 'xinglv-extension-queue-v1'
let queue = []
try { queue = JSON.parse(localStorage.getItem(storageKey) ?? '[]') } catch {}
let candidates = []
let snapshot = []
let results = []
let timer
let run = 'idle'
let activeFilters
let pending

function renderList(id, items, renderItem) {
  const rows = items.map(item => {
    const row = document.createElement('li')
    renderItem(row, item)
    return row
  })
  get(id).replaceChildren(...rows)
}

function render() {
  const busy = run === 'running' || run === 'paused'
  for (const field of get('filters').querySelectorAll('input')) field.disabled = busy
  for (const id of ['add', 'sample']) get(id).disabled = busy
  get('start').disabled = busy || !candidates.length
  get('pause').disabled = !busy
  get('pause').textContent = run === 'paused' ? '继续' : '暂停'
  get('stop').disabled = !busy
  get('progress').max = snapshot.length || 1
  get('progress').value = results.length
  get('progress-text').textContent = ({ idle: '等待开始', running: '筛选中', paused: '已暂停', stopped: '已停止', complete: '筛选完成' })[run] + (snapshot.length ? ` · ${results.length}/${snapshot.length}` : '')
  get('totals').textContent = results.length ? ['符合', '待确认', '不符合'].map(state => `${state} ${results.filter(item => item.state === state).length}`).join(' · ') : ''
  renderList('candidates', candidates, (row, job) => { row.textContent = `${job.title} · ${job.company}` })
  renderList('queue', queue, (row, job) => { row.textContent = `${job.title} · ${job.company} · 待投` })
  renderList('results', results, (row, item) => {
    const label = document.createElement('span')
    label.textContent = `${item.job.title} · ${item.job.company}｜${item.state} · ${item.reason}`
    const button = document.createElement('button')
    button.textContent = '核对并加入待投'
    button.disabled = queue.some(job => job.key === item.job.key)
    button.onclick = () => {
      pending = item
      get('review-job').textContent = `${item.job.title} · ${item.job.company}`
      get('review-reason').textContent = `${item.state} · ${item.reason}`
      get('review').returnValue = ''
      get('review').showModal()
    }
    row.append(label, button)
  })
}

function advance() {
  if (run !== 'running') return
  const job = snapshot[results.length]
  if (!job) {
    run = 'complete'
    render()
    return
  }
  results.push({ job, ...classify(job, activeFilters) })
  if (results.length === snapshot.length) run = 'complete'
  render()
  if (run === 'running') timer = setTimeout(advance, 300)
}

const number = value => value === '' ? null : Number(value)
function addCandidate(fields) {
  const key = JSON.stringify([fields.title, fields.company])
  if (candidates.some(job => job.key === key)) return false
  candidates.push({ ...fields, key })
  return true
}

get('job-form').onsubmit = event => {
  event.preventDefault()
  const data = new FormData(event.currentTarget)
  const job = { title: data.get('title').trim(), company: data.get('company').trim(), low: number(data.get('low')), high: number(data.get('high')), commute: number(data.get('commute')) }
  if (!job.title || !job.company || (job.low !== null && job.high !== null && job.low > job.high)) {
    get('feedback').textContent = '请核对岗位、公司与薪资区间。'
    return
  }
  get('feedback').textContent = addCandidate(job) ? '候选已添加。' : '列表中已有同名同公司的候选。'
  event.currentTarget.reset()
  render()
}

get('sample').onclick = () => {
  addCandidate({ title: 'AI 应用前端工程师', company: '星河科技（示例）', low: 28, high: 40, commute: 35 })
  addCandidate({ title: 'Agent 前端开发', company: '智源云图（示例）', low: 16, high: 22, commute: null })
  addCandidate({ title: 'React 工程师', company: '云策科技（示例）', low: 12, high: 15, commute: 55 })
  render()
}

get('filters').onsubmit = event => {
  event.preventDefault()
  if (!candidates.length || run === 'running' || run === 'paused') return
  const data = new FormData(event.currentTarget)
  activeFilters = { salary: number(data.get('salary')), commute: number(data.get('commute')) }
  snapshot = candidates.slice()
  results = []
  run = 'running'
  advance()
}
get('pause').onclick = () => {
  if (run === 'running') { clearTimeout(timer); run = 'paused'; render() }
  else if (run === 'paused') { run = 'running'; advance() }
}
get('stop').onclick = () => { clearTimeout(timer); run = 'stopped'; render() }
get('review').onclose = event => {
  const shouldAdd = event.currentTarget.returnValue === 'confirm' && pending
  if (shouldAdd && !queue.some(job => job.key === pending.job.key)) {
    const next = [...queue, pending.job]
    try {
      localStorage.setItem(storageKey, JSON.stringify(next))
      queue = next
      get('feedback').textContent = '已加入本地待投清单。'
    } catch { get('feedback').textContent = '写入本地清单失败，可以重试。' }
  }
  pending = undefined
  render()
}
render()

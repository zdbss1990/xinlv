import { useEffect, useState } from 'react'
import { Button, Checkbox, Input, Select, Tag } from 'antd'
import { apiFetch } from '../../lib/api'

type Entry = { status: string; actual?: string; log?: string; run_id?: string; duration_ms?: number; fingerprint?: string }
type Case = { id: string; title: string; specs: string[]; modules: string[]; expected: string; files: string[]; group: string; environment: string; manual: boolean }
type Board = { cases: Case[]; groups: string[]; active: string | null; running: Record<string, Entry>; latest: Record<string, Entry> }
const labels: Record<string, string> = { queued: '待跑', running: '运行中', passed: '通过', failed: '失败', unverified: '未验证', stale: '需重测' }

const statusColors: Record<string, string> = { queued: 'default', running: 'processing', passed: 'success', failed: 'error', unverified: 'warning', stale: 'orange' }
const groupLabels: Record<string, string> = { quick: '快速检查', frontend: '前端', backend: '后端', accounts: '账号', http: 'HTTP', browser: '浏览器', external: '外部服务' }
const environmentLabels: Record<string, string> = { isolated_local: '隔离本地测试', local_browser: '隔离浏览器', model: '真实模型', chrome_extension: 'Chrome 实机' }
function StatusTag({ status = 'queued' }: { status?: string }) {
  return <Tag color={statusColors[status] ?? 'default'}>{labels[status] ?? status}</Tag>
}

const routeLabels: Record<string, string> = {
  free_chat: '自由对话', resume_optimize: '简历优化',
  job_search: '岗位筛选', interview_prep: '面试准备', outside_scope: '非求职问题',
}
const decisionLabels: Record<string, string> = {
  continue: '保留当前入口', suggest_switch: '建议切换', offer_free_chat: '建议切到自由对话', clarify: '需要澄清',
}
type RoutePreviewResult = {
  first_hop: string; decision: string; suggested_tag?: string; encoder: string; threshold: number; min_margin: number
  current_tag_score?: number | null; detected_tag?: string | null; score_gap?: number | null; continue_threshold: number
  candidates: { tag: string; score: number; example: string | null }[]
}

function RoutePreview() {
  const [tag, setTag] = useState('resume_optimize')
  const [text, setText] = useState('坐地铁到这家公司多久？')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<RoutePreviewResult>()
  const [error, setError] = useState('')
  const preview = async () => {
    setBusy(true)
    setError('')
    setResult(undefined)
    try {
      const response = await apiFetch('/api/_acceptance/route-preview', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tag_id: tag, text }),
      })
      if (response.status === 503) {
        const { detail } = await response.json()
        throw new Error(detail === 'ROUTING_PREVIEW_DEPENDENCY_MISSING'
          ? '需要在后端环境安装 backend/requirements-routing.txt。'
          : '本地分流编码器不可用，请检查模型目录和依赖。')
      }
      if (!response.ok) throw new Error('分流试跑失败，请确认场景和输入。')
      setResult(await response.json())
    } catch (cause) { setError(String(cause)) }
    finally { setBusy(false) }
  }
  return <section className="qa-detail qa-route-preview" aria-label="分流试跑">
    <h2>分流试跑</h2>
    <p>只检查入口与意图，使用本地文本相似度，不发送对话。</p>
    <form onSubmit={event => { event.preventDefault(); if (!busy && text.trim()) void preview() }}>
      <Select aria-label="已选场景" value={tag} onChange={value => { setTag(value); setResult(undefined) }}
        options={Object.entries(routeLabels).filter(([value]) => value !== 'outside_scope')
          .map(([value, label]) => ({ value, label }))} disabled={busy} />
      <Input aria-label="要试跑的原话" value={text} maxLength={500} disabled={busy}
        onChange={event => { setText(event.target.value); setResult(undefined) }} />
      <Button type="primary" htmlType="submit" loading={busy} disabled={!text.trim()}>试跑分流</Button>
    </form>
    {error && <p role="alert">{error}</p>}
    {result && <div aria-live="polite">
      <p>已选入口 · {routeLabels[result.first_hop]}　语义最高分 · {result.detected_tag ? routeLabels[result.detected_tag] : "—"}</p>
      <p>建议 · {decisionLabels[result.decision]}{result.suggested_tag ? ` · ${routeLabels[result.suggested_tag]}` : ''}</p>
      <p>{result.encoder === 'local-embedding' ? '本地语义向量' : '本地字符向量'} · 当前模式得分 {result.current_tag_score?.toFixed(3) ?? '—'} · 放行阈值 {result.continue_threshold} · 切换阈值 {result.threshold} · 最小分差 {result.min_margin} · 候选与当前分差 {result.score_gap?.toFixed(3) ?? "—"}</p>
      <ul>{result.candidates.map(candidate => <li key={candidate.tag}>
        {routeLabels[candidate.tag]} · {candidate.score.toFixed(3)}{candidate.example ? ` · ${candidate.example}` : ''}
      </li>)}</ul>
    </div>}
  </section>
}

export default function Acceptance() {
  const [board, setBoard] = useState<Board>()
  const [selected, setSelected] = useState('')
  const [group, setGroup] = useState('')
  const [error, setError] = useState('')
  const [starting, setStarting] = useState(false)
  const [watch, setWatch] = useState(false)
  const refresh = async (signal?: AbortSignal) => {
    const response = await fetch('/api/_acceptance', { signal, cache: 'no-store' })
    if (!response.ok) throw new Error('本地研发验收服务未启用。')
    setBoard(await response.json())
  }
  const run = async (target: string) => {
    setStarting(true)
    setError('')
    try {
      const response = await apiFetch('/api/_acceptance/runs', { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ target }) })
      if (!response.ok) throw new Error(response.status === 409 ? '另有一组检查正在运行。' : '无法启动验收。')
      await refresh()
    } catch (cause) { setError((cause as Error).message) }
    finally { setStarting(false) }
  }

  useEffect(() => {
    const controller = new AbortController()
    const poll = () => void refresh(controller.signal).catch(cause => {
      if (!controller.signal.aborted) setError(cause.message)
    })
    poll()
    const timer = window.setInterval(poll, 1200)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [])
  const latestFast = board?.latest['FRONTEND-FAST']
  useEffect(() => {
    if (!watch || !board || board.active || starting || (latestFast && latestFast.status !== 'stale')) return
    const timer = window.setTimeout(() => void run('quick'), 650)
    return () => window.clearTimeout(timer)
  }, [watch, board?.active, starting, latestFast?.status, Boolean(board)])

  const info = board?.cases.find(item => item.id === selected)
  const result = (board?.running[selected] ?? board?.latest[selected])
  const disabled = starting || Boolean(board?.active)
  return <main className="qa-board">
    <header><div><h1>研发验收</h1><p>本地测试</p></div><Button href={location.pathname}>返回工作台</Button></header>
    {error && <p role="alert">{error}</p>}
    {board && <>
      <RoutePreview />
      <section className="qa-summary" aria-label="验收状态总览">
        {Object.entries(labels).map(([status,label]) => <div key={status}><span>{label}</span><strong>{board.cases.filter(item => (board.running[item.id]?.status ?? board.latest[item.id]?.status ?? 'queued') === status).length}</strong></div>)}
      </section>
      <div className="qa-controls">
        <Button type="primary" disabled={disabled} onClick={() => void run('all')}>运行全量回归</Button>
        <Select aria-label="测试组" value={group} onChange={setGroup} options={[{value:'',label:'全部用例'},...board.groups.filter(key => key !== 'all').map(key => ({value:key,label:groupLabels[key] ?? key}))]} />
        <Button disabled={disabled || !group} onClick={() => void run(group)}>运行所选组</Button>
        <Checkbox checked={watch} onChange={event => setWatch(event.target.checked)}>改动后自动补跑前端快速检查</Checkbox>
      </div>
      <div className="qa-table-wrap"><table><thead><tr><th>用例 / 规格</th><th>模块</th><th>状态</th><th>耗时</th><th>操作</th></tr></thead>
        <tbody>{board.cases.filter(item => !group || item.group === group).map(item => {
          const latest = board.running[item.id] ?? board.latest[item.id]
          return <tr key={item.id} className={selected === item.id ? 'qa-selected' : undefined}><td><strong>{item.title}</strong><small>{item.id} · {item.specs.join(' / ')}</small></td>
            <td>{item.modules.join('、')}</td><td aria-live="polite"><StatusTag status={latest?.status} /></td>
            <td>{latest?.duration_ms == null ? '—' : `${(latest.duration_ms/1000).toFixed(2)} s`}</td>
            <td><div className="qa-row-actions"><Button size="small" aria-label="详情" onClick={() => setSelected(item.id)}>详情</Button><Button size="small" aria-label="运行" disabled={disabled} onClick={() => { setSelected(item.id); void run(item.id) }}>运行</Button></div></td></tr>
        })}</tbody></table></div>
      {info && <section className="qa-detail" aria-label="测试详情">
        <div className="qa-detail-heading"><h2>{info.title}</h2><StatusTag status={result?.status}/></div>
        <dl className="qa-metadata">
          <dt>用例 ID</dt><dd>{info.id}</dd><dt>关联规格</dt><dd>{info.specs.join('、')}</dd>
          <dt>环境</dt><dd>{environmentLabels[info.environment] ?? info.environment}{info.manual ? ' · 单独触发' : ''}</dd>
          <dt>预期</dt><dd>{info.expected}</dd><dt>实际</dt><dd>{result?.actual ?? '尚无执行结果'}</dd>
          <dt>测试文件</dt><dd>{info.files.join('、')}</dd>
          {result?.run_id && <><dt>运行 ID</dt><dd>{result.run_id}</dd></>}
          {result?.duration_ms != null && <><dt>耗时</dt><dd>{result.duration_ms} ms</dd></>}
        </dl>
        {result?.status === 'stale' && <p className="muted">以下是旧版本执行证据，代码已变化，不能作为当前版本通过依据。</p>}
        <h3>自动化测试输出</h3>
        {result?.log ? <pre aria-label="验收输出">{result.log}</pre> : <p className="qa-output-empty">{result?.status === 'running' ? '运行中，完成后显示真实输出。' : '暂无测试进程输出。'}</p>}
      </section>}
    </>}
  </main>
}

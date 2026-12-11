import { useEffect, useState } from 'react'
import { apiFetch } from '../../lib/api'

type Entry = { status: string; actual?: string; log?: string; run_id?: string }
type Case = { id: string; title: string; specs: string[]; modules: string[]; expected: string; files: string[]; group: string }
type Board = { cases: Case[]; groups: string[]; active: string | null; running: Record<string, Entry>; latest: Record<string, Entry> }
const labels: Record<string, string> = { queued: '待跑', running: '运行中', passed: '通过', failed: '失败', unverified: '未验证', stale: '需重测' }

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
    <header><div><h1>研发验收</h1><p>本地测试</p></div><a href={location.pathname}>返回工作台</a></header>
    {error && <p role="alert">{error}</p>}
    {board && <>
      <div className="qa-controls">
        <button disabled={disabled} onClick={() => void run('all')}>运行全量回归</button>
        <select aria-label="测试组" value={group} onChange={event => setGroup(event.target.value)}>
          <option value="">全部用例</option>{board.groups.filter(key => key !== 'all').map(key => <option key={key}>{key}</option>)}
        </select>
        <button disabled={disabled || !group} onClick={() => void run(group)}>运行所选组</button>
        <label><input type="checkbox" checked={watch} onChange={event => setWatch(event.target.checked)} />改动后自动补跑前端快速检查</label>
      </div>
      <table><thead><tr><th>用例</th><th>模块</th><th>状态</th><th>操作</th></tr></thead>
        <tbody>{board.cases.filter(item => !group || item.group === group).map(item => {
          const latest = board.running[item.id] ?? board.latest[item.id]
          return <tr key={item.id}><td><button onClick={() => setSelected(item.id)}>{item.title}</button><small>{item.id}</small></td>
            <td>{item.modules.join('、')}</td><td aria-live="polite">{labels[latest?.status ?? 'queued']}</td>
            <td><button disabled={disabled} onClick={() => { setSelected(item.id); void run(item.id) }}>运行</button></td></tr>
        })}</tbody></table>
      {info && <section className="qa-detail" aria-label="测试详情"><h2>{info.title}</h2>
        <p>规格　{info.specs.join('、')}</p><p>预期　{info.expected}</p>
        <p>实际　{result?.actual ?? labels[result?.status ?? 'queued']}</p><p>文件　{info.files.join('、')}</p>
        {result?.run_id && <p>运行　{result.run_id}</p>}
        {result?.log && <pre aria-label="验收输出">{result.log}</pre>}
      </section>}
    </>}
  </main>
}

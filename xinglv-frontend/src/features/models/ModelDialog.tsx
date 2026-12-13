import { apiFetch } from '../../lib/api'
import { useEffect, useState } from 'react'
import { Button, Modal } from '../../components/ui'

export type ModelProfile = { provider: string; endpoint: string; model: string }
export const defaultProfile: ModelProfile = {
  provider: 'DeepSeek', endpoint: 'https://api.deepseek.com', model: 'deepseek-chat',
}

type ModelStatus = { configured: boolean; connected: boolean; provider: string; model: string; base_url: string }
type TestResult = { success: boolean; provider: string; model: string; latency_ms: number | null; safe_error_code?: string | null; http_status?: number | null; message?: string }

export function ModelDialog({ profile, close, save }: {
  profile: ModelProfile; close: () => void; save: (profile: ModelProfile) => void
}) {
  const [draft, setDraft] = useState(profile)
  const [status, setStatus] = useState<ModelStatus>()
  const [feedback, setFeedback] = useState('正在读取服务端模型配置…')
  const [testing, setTesting] = useState(false)
  const [toolTesting, setToolTesting] = useState(false)

  useEffect(() => {
    const abort = new AbortController()
    void apiFetch('/api/models/status', { signal: abort.signal }).then(async response => {
      if (!response.ok) throw new Error('无法读取服务端模型状态')
      const value = await response.json() as ModelStatus
      if (abort.signal.aborted) return
      setStatus(value)
      setDraft({ provider: value.provider, endpoint: value.base_url, model: value.model })
      setFeedback(value.configured ? 'API Key 已在本机服务端配置；尚未验证实时连接。' : '尚未配置 API Key。请在 backend/.env 中配置后重启服务。')
    }).catch(error => { if (!abort.signal.aborted) setFeedback(String(error)) })
    return () => abort.abort()
  }, [])

  const test = async (tools = false) => {
    if (tools) setToolTesting(true)
    else setTesting(true)
    setFeedback(tools ? '正在验证 Function Calling…' : '正在向 DeepSeek 发起真实连接测试…')
    try {
      const response = await apiFetch(tools ? '/api/models/test-tools' : '/api/models/test', { method: 'POST' })
      const result = await response.json() as TestResult
      if (result.success) {
        setStatus(current => current ? { ...current, connected: true } : current)
        setFeedback(`连接成功 · ${result.model} · ${result.latency_ms ?? 0} ms${tools ? ' · Function Calling 正常' : ''}`)
      } else {
        setStatus(current => current ? { ...current, connected: false } : current)
        setFeedback(`${result.safe_error_code ?? 'MODEL_FAILED'}${result.http_status ? ' · HTTP ' + result.http_status : ''} · ${result.message ?? '模型连接失败'}`)
      }
    } catch {
      setFeedback('无法访问模型测试接口，请检查 Xinglv 后端服务。')
    } finally {
      if (tools) setToolTesting(false)
      else setTesting(false)
    }
  }

  return <Modal title="模型配置" close={close}
    description="DeepSeek 为默认模型。密钥只从本机 backend/.env 读取，不会保存到浏览器。">
    <form className="dialog-form" onSubmit={event => { event.preventDefault(); save(draft); close() }}>
      <label>服务商<input value={draft.provider} readOnly /></label>
      <label>API 地址<input value={draft.endpoint} readOnly /></label>
      <label>模型<input value={draft.model} readOnly /></label>
      <p className="muted" role="status">{feedback}</p>
      {status && <p className="muted">{status.configured ? '服务端密钥：已配置（不显示密钥内容）' : '服务端密钥：未配置'}</p>}
      <p className="muted">配置位置：backend/.env · XINGLV_MODEL_API_KEY</p>
      <footer>
        <Button onClick={close}>关闭</Button>
        <Button disabled={testing || !status?.configured} onClick={() => void test()}>测试连接</Button>
        <Button disabled={toolTesting || !status?.configured} onClick={() => void test(true)}>测试 Function Calling</Button>
        <Button tone="primary" type="submit">设为默认模型</Button>
      </footer>
    </form>
  </Modal>
}

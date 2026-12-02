import { useState } from 'react'
import { Button, Modal } from '../../components/ui'

export type ModelProfile = { provider: string; endpoint: string; model: string }
export const defaultProfile: ModelProfile = { provider: 'DeepSeek', endpoint: 'https://api.deepseek.com', model: 'deepseek-chat' }

export function ModelDialog({ profile, close, save }: { profile: ModelProfile; close: () => void; save: (profile: ModelProfile) => void }) {
  const [draft, setDraft] = useState(profile)
  const [key, setKey] = useState('')
  const [feedback, setFeedback] = useState('尚未检查')
  const update = (field: keyof ModelProfile, value: string) => {
    setDraft(current => ({ ...current, [field]: value }))
    setFeedback('尚未检查')
  }
  return <Modal title="模型配置" close={close} description="当前为本地演示，可检查配置格式。">
    <form className="dialog-form" onSubmit={event => { event.preventDefault(); save(draft) }}>
      <label>服务商<input required value={draft.provider} onChange={event => update('provider', event.target.value)} /></label>
      <label>API 地址<input type="url" required value={draft.endpoint} onChange={event => update('endpoint', event.target.value)} /></label>
      <label>模型<input required value={draft.model} onChange={event => update('model', event.target.value)} /></label>
      <label>API Key<input type="password" autoComplete="off" placeholder="仅用于本次格式检查" value={key} onChange={event => { setKey(event.target.value); setFeedback('尚未检查') }} /></label>
      <p className="muted" role="status">{feedback}</p>
      <footer>
        <Button onClick={close}>取消</Button>
        <Button onClick={() => {
          try {
            const url = new URL(draft.endpoint)
            if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || !draft.provider.trim() || !draft.model.trim() || !key.trim()) throw new Error()
            setFeedback('格式检查通过 · 真实连接待接入')
          } catch {
            setFeedback('请填写服务商、HTTP(S) 地址、模型和 API Key。')
          }
        }}>测试连接</Button>
        <Button tone="primary" type="submit">保存</Button>
      </footer>
    </form>
  </Modal>
}

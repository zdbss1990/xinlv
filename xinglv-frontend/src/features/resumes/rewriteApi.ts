import { apiFetch } from '../../lib/api'
import type { ShortcutId } from './rewriteShortcuts'
import type { ResumeChunk, ResumeSection } from './PdfPage'

export type RewriteDocument = { source_id: string; version: number; layout_mode?: "original" | "reflow" | "structured"; structured_html?: string | null; sections: ResumeSection[]; original_sections: ResumeSection[]; chunks: ResumeChunk[] }
export type RewriteSuggestion = {
  id: string; source_id: string; section_id: string; before_text: string; proposed: string
  instruction: string; shortcut_ids: ShortcutId[]; base_version: number; version: number; state: string
}
export type SuggestionAction = 'apply' | 'undo' | 'withdraw'
export type SuggestionResult = { id: string; state: 'applied' | 'undone' | 'withdrawn'; version: number }
export type RewriteRun = { run_id: string; status: string; generation: number; reason: string }

export function subscribeRewrite(
  session: string, run: string,
  receive: (event: RewriteRun & { delta?: string; jd_requested?: boolean }) => void,
  connection: (connected: boolean) => void,
) {
  const source = new EventSource('/api/rewrite/' + encodeURIComponent(session) + '/runs/' + encodeURIComponent(run) + '/events')
  // EventSource reconnects with Last-Event-ID and the server replays persisted events.
  source.onopen = () => connection(true)
  source.onerror = () => connection(false)
  source.onmessage = event => receive(JSON.parse(event.data))
  return () => source.close()
}


export async function rewriteRequest<T>(path: string, payload?: object, key?: string): Promise<T> {
  const response = await apiFetch(`/api/rewrite/${path}`, payload ? {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key ?? crypto.randomUUID() },
    body: JSON.stringify(payload),
  } : undefined)
  const raw = await response.text()
  let data: { detail?: unknown } & Record<string, unknown>
  try { data = JSON.parse(raw) as { detail?: unknown } & Record<string, unknown> }
  catch {
    const requestId = response.headers.get('X-Request-ID')
    throw new Error(`服务端返回非 JSON 响应（HTTP ${response.status}，Request ID: ${requestId ?? '未提供'}）。请检查对应后端日志。`)
  }
  if (!response.ok) {
    const messages: Record<string, string> = {
      INSTRUCTION_REQUIRED: '请选择至少一个快捷项或填写修改要求。',
      UNKNOWN_SHORTCUT: '快捷项已失效，请重新选择。',
      VERSION_CONFLICT: '简历版本已变化，请重新选择模块并生成建议。',
      SUGGESTION_STATE_CHANGED: '建议状态已变化，请刷新后重试。',
      PDF_LAYOUT_UNSAFE: '原版面无法直接替换，当前版本未修改。',
      PDF_REFLOW_FAILED: '重新排版完整性检查未通过，已保留候选与原简历。',
      STRUCTURED_IMPORT_UNSAFE: '原文结构无法可靠导入，已保留候选及原件。',
      STRUCTURED_EXPORT_UNAVAILABLE: '服务端 PDF 导出不可用，可在预览中使用浏览器导出。',
      FACT_CONFIRMATION_REQUIRED: '请先人工确认候选稿中的事实。',
      NO_TEXT_CHANGE: '建议与原文一致，简历版本未更新。',
      AMBIGUOUS_LAYOUT: '该区域的版面边界无法安全确认，当前仅支持预览。',
      SOURCE_UNAVAILABLE: '简历来源已失效。',
      MANUALLY_EDITED_VERSION: '简历已在完整编辑器修改，原版模块无法直接对应。',
    }
    const detail = typeof data.detail === 'string' ? data.detail : undefined
    throw new Error((detail ? messages[detail] : undefined) ?? '简历改写操作失败，请刷新后重试。')
  }
  return data as T
}

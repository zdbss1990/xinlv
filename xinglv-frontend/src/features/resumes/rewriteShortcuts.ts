export const rewriteShortcuts = [
  { id: 'concise', label: '更简洁' },
  { id: 'highlight_results', label: '突出成果' },
  { id: 'quantify', label: '补充量化依据' },
  { id: 'detailed', label: '写得更详细' },
  { id: 'rephrase', label: '换个说法' },
  { id: 'emphasize_contribution', label: '强调个人贡献' },
  { id: 'tailor_to_job', label: '贴合目标岗位' },
] as const

export type ShortcutId = typeof rewriteShortcuts[number]['id']

export function hasRewriteInstruction(text: string, ids: readonly ShortcutId[]) {
  return Boolean(text.trim()) || ids.some(id => rewriteShortcuts.some(shortcut => shortcut.id === id))
}

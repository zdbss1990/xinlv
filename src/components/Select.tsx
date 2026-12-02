import { Select } from 'antd'

export function Choice({ label, value, options, onChange, disabled, className }: {
  label: string
  value: string
  options: readonly (string | { value: string; label: string })[]
  onChange: (value: string) => void
  disabled?: boolean
  className?: string
}) {
  return <Select aria-label={label} value={value} onChange={onChange} disabled={disabled}
    className={className} popupMatchSelectWidth={false}
    options={options.map(item => typeof item === 'string' ? { value: item, label: item } : item)} />
}

import * as Dialog from '@radix-ui/react-dialog'
import { ChevronRight, X } from 'lucide-react'
import { forwardRef, type ButtonHTMLAttributes, type Key, type ReactNode } from 'react'

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { tone?: 'primary' | 'quiet' | 'default' }
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { tone = 'default', className = '', type = 'button', ...props }, ref,
) {
  return <button ref={ref} type={type} className={`button button-${tone} ${className}`} {...props} />
})

export const IconButton = forwardRef<HTMLButtonElement, ButtonProps & { label: string }>(function IconButton(
  { label, children, ...props }, ref,
) {
  return <Button ref={ref} tone="quiet" className="icon-button" title={label} aria-label={label} {...props}>{children}</Button>
})

export function Brand({ small = false }: { small?: boolean }) {
  return <span className={small ? 'brand brand-avatar' : 'brand'}>
    <span className="brand-mark" aria-hidden="true"><i /><i /></span>
    {!small && <strong>行履</strong>}
  </span>
}

export function Chip({ children, onClick, onRemove }: { children: ReactNode; onClick?: () => void; onRemove?: () => void }) {
  return <span className="chip">
    {onClick ? <button type="button" onClick={onClick}>{children}</button> : <span>{children}</span>}
    {onRemove && <button className="chip-remove" type="button" aria-label={`移除 ${children}`} onClick={onRemove}><X size={12} /></button>}
  </span>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

export function PageTitle({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return <div className="page-heading"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{actions}</div>
}

export type Column<T> = { key: string; title: string; cell: (row: T) => ReactNode }
export function DataTable<T>({ rows, columns, rowKey, empty = '暂无记录' }: {
  rows: readonly T[]; columns: readonly Column<T>[]; rowKey: (row: T) => Key; empty?: string
}) {
  if (!rows.length) return <Empty>{empty}</Empty>
  return <div className="table-wrap"><table>
    <thead><tr>{columns.map(column => <th key={column.key} scope="col">{column.title}</th>)}</tr></thead>
    <tbody>{rows.map(row => <tr key={rowKey(row)}>{columns.map(column => <td key={column.key}>{column.cell(row)}</td>)}</tr>)}</tbody>
  </table></div>
}

export function Drawer({ title, children, close }: { title: string; children: ReactNode; close: () => void }) {
  return <aside className="drawer" aria-label={title}>
    <header><h2>{title}</h2><IconButton label="关闭抽屉" onClick={close}><X size={17} /></IconButton></header>
    <div className="drawer-body">{children}</div>
  </aside>
}

export function Modal({ title, description, close, children }: { title: string; description?: string; close: () => void; children: ReactNode }) {
  return <Dialog.Root open onOpenChange={open => { if (!open) close() }}>
    <Dialog.Portal><Dialog.Overlay className="modal-overlay" />
      <Dialog.Content className="modal" {...(description ? {} : { 'aria-describedby': undefined })}>
        <header><Dialog.Title>{title}</Dialog.Title><Dialog.Close asChild><IconButton label="关闭弹窗"><X size={18} /></IconButton></Dialog.Close></header>
        {description && <Dialog.Description>{description}</Dialog.Description>}
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}

export function ListRow({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return <button type="button" className="list-row" onClick={onClick}>{children}<ChevronRight size={15} aria-hidden="true" /></button>
}

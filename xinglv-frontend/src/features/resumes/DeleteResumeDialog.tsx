import { Modal } from 'antd'

export function DeleteResumeDialog({ name, pending, error, close, confirm }: {
  name: string; pending: boolean; error: string; close: () => void; confirm: () => void
}) {
  return <Modal title="确认删除简历" open okText="确认删除" cancelText="取消"
    okButtonProps={{ danger: true }} cancelButtonProps={{ disabled: pending }} confirmLoading={pending}
    closable={!pending} maskClosable={!pending} keyboard={!pending}
    onOk={() => { if (!pending) confirm() }} onCancel={() => { if (!pending) close() }}>
    <p>删除「{name}」后无法恢复。</p>
    {error && <p role="alert">{error}</p>}
  </Modal>
}

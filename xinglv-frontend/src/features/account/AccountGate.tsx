import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { apiFetch, setApiSession } from '../../lib/api'
import { StorageAccount } from '../../lib/storage'

type Mode = 'login' | 'register'
type Session = { user: { id: string; username: string }; csrf_token: string }

const messages: Record<string, string> = {
  INVALID_CREDENTIALS: '用户名或密码有误。',
  INVALID_INPUT: '请检查用户名与密码格式。',
  RATE_LIMITED: '操作过于频繁，请稍后重试。',
}

export function AccountGate({ children }: { children: (session: Session, signOut: () => void) => ReactNode }) {
  const [session, setSession] = useState<Session | null>(null)
  const [loading, setLoading] = useState(true)
  const [networkError, setNetworkError] = useState(false)
  const [mode, setMode] = useState<Mode>('login')
  const [message, setMessage] = useState('')
  const [usernameTaken, setUsernameTaken] = useState(false)
  const [username, setUsername] = useState('')
  const [busy, setBusy] = useState(false)
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [show, setShow] = useState(false)

  const refresh = async (signal?: AbortSignal) => {
    setLoading(true)
    setNetworkError(false)
    try {
      const result = await fetch('/api/auth/me', { signal })
      if (result.status === 401) return
      if (!result.ok) throw new Error('SESSION_UNAVAILABLE')
      const current: Session = await result.json()
      if (signal?.aborted) return
      setApiSession(current.csrf_token)
      setSession(current)
    } catch {
      if (!signal?.aborted) setNetworkError(true)
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }

  useEffect(() => {
    const abort = new AbortController()
    void refresh(abort.signal)
    const expire = () => {
      setApiSession('')
      setSession(null)
      setMode('login')
    }
    const syncSession = (event: StorageEvent) => {
      if (event.key !== 'xinglv.auth.changed') return
      expire()
      void refresh(abort.signal)
    }
    window.addEventListener('xinglv-auth-expired', expire)
    window.addEventListener('storage', syncSession)
    return () => {
      abort.abort()
      window.removeEventListener('xinglv-auth-expired', expire)
      window.removeEventListener('storage', syncSession)
    }
  }, [])

  const broadcast = () => { try { localStorage.setItem('xinglv.auth.changed', crypto.randomUUID()) } catch { /* Server revocation remains authoritative. */ } }
  const change = (next: Mode) => {
    setMode(next)
    setMessage('')
    setUsernameTaken(false)
    setPassword('')
    setConfirmation('')
    setShow(false)
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    setMessage('')
    setUsernameTaken(false)
    const name = username.trim()
    if (!/^[a-zA-Z0-9_-]{3,32}$/.test(name)) {
      setMessage('用户名须为 3–32 位字母、数字、下划线或连字符。')
      return
    }
    if (mode === 'register' && password !== confirmation) {
      setMessage('两次输入的密码不一致。')
      return
    }
    setBusy(true)
    try {
      const response = await fetch('/api/auth/' + mode, {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Xinglv-Request': '1' },
        body: JSON.stringify({ username: name, password }),
      })
      const data = await response.json().catch(() => ({}))
      if (mode === 'register' && response.status === 409 && data.detail === 'USERNAME_TAKEN') {
        setUsernameTaken(true)
        return
      }
      if (!response.ok) throw new Error(messages[data.detail] ?? '请求未完成，请稍后重试。')
      setApiSession(data.csrf_token)
      setSession(data)
      setPassword('')
      setConfirmation('')
      broadcast()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '请求失败，请重试。')
    } finally { setBusy(false) }
  }

  if (session) return <StorageAccount.Provider key={session.user.id} value={session.user.id}>{children(session, () => {
    void (async () => {
      try {
        const result = await apiFetch('/api/auth/logout', { method: 'POST' })
        if (!result.ok) throw new Error('退出未完成，请重试。')
        setApiSession('')
        setSession(null)
        change('login')
        broadcast()
      } catch { window.alert('退出未完成，请重试。') }
    })()
  })}</StorageAccount.Provider>

  return <div className="account-screen">
    <header>行履</header>
    <section className="account-dialog" role="dialog" aria-modal="true" aria-labelledby="account-title">
      <h1 id="account-title">{loading ? '正在检查登录状态' : mode === 'login' ? '登录行履' : '注册行履'}</h1>
      {networkError ? <><p role="alert">无法检查登录状态，请检查连接。</p><button className="account-primary" onClick={() => void refresh()}>重试</button></>
        : !loading && <form onSubmit={submit}>
          <label htmlFor="account-username">用户名<input id="account-username" autoComplete="username" value={username}
            aria-invalid={usernameTaken} aria-describedby={usernameTaken ? 'account-username-error' : undefined}
            maxLength={64} disabled={busy} onChange={e => { setUsername(e.target.value); setUsernameTaken(false) }}
            placeholder="请输入用户名" required />
            {usernameTaken && <span className="account-field-error" id="account-username-error" role="alert">已注册</span>}
          </label>
          <label>密码<span className="account-password">
            <input aria-label="密码" type={show ? 'text' : 'password'} minLength={mode === 'login' ? 1 : 8} maxLength={256}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'} placeholder={mode === 'login' ? '请输入密码' : '请设置密码（至少 8 位）'}
              value={password} onChange={e => setPassword(e.target.value)} required />
            <button type="button" aria-label={show ? '隐藏密码' : '显示密码'} onClick={() => setShow(!show)}>{show ? '隐藏' : '显示'}</button>
          </span></label>
          {mode === 'register' && <label>确认密码<input type={show ? 'text' : 'password'} autoComplete="new-password"
            placeholder="请再次输入密码" value={confirmation} onChange={e => setConfirmation(e.target.value)} required /></label>}
          {message && <p role="alert" className="account-message">{message}</p>}
          <button className="account-primary" disabled={busy} type="submit">{busy ? '处理中…' : mode === 'login' ? '登录' : '注册'}</button>
          <p className="account-footer">{mode === 'login' ? <>还没有账号？ <button type="button" onClick={() => change('register')}>注册</button></>
            : <button type="button" onClick={() => change('login')}>返回登录</button>}</p>
        </form>}
    </section>
  </div>
}

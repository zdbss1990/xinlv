import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { apiFetch, setApiSession } from '../../lib/api'
import { StorageAccount } from '../../lib/storage'

type Mode = 'login' | 'register' | 'forgot' | 'verify' | 'reset' | 'check_email'
type Session = { user: { id: string; email: string }; csrf_token: string }

const messages: Record<string, string> = {
  INVALID_CREDENTIALS: '邮箱或密码有误。',
  EMAIL_UNVERIFIED: '请先验证邮箱。',
  SIGN_IN_RETRY: '账号状态刚刚变化，请重新登录。',
  INVALID_INPUT: '请检查邮箱与密码格式。',
  IDENTITY_NOT_CONFIGURED: '身份服务尚未配置。',
  AUTH_UNAVAILABLE: '身份服务暂时不可用，请稍后重试。',
  LINK_INVALID_OR_USED: '此链接已使用或失效，请重新发送邮件。',
  RESET_OUTCOME_UNKNOWN: '密码重置结果待确认，请稍后再试。',
  RESET_IN_PROGRESS: '该账号正在处理密码重置。',
  RATE_LIMITED: '操作过于频繁，请稍后重试。',
}

function takeMailEntry() {
  const url = new URL(location.href)
  const query = new URLSearchParams(url.hash.slice(1))
  const kind = url.searchParams.get('auth') ?? query.get('auth')
  const token = query.get('token_hash') ?? ''
  if (kind !== 'verify' && kind !== 'reset') return null
  url.searchParams.delete('auth')
  url.searchParams.delete('token_hash')
  url.hash = ''
  history.replaceState(null, '', url)
  return { kind, token } as const
}

const mailEntry = takeMailEntry()

async function request(path: string, body: object) {
  const result = await fetch('/api/auth/' + path, {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Xinglv-Request': '1' }, body: JSON.stringify(body),
  })
  const data = await result.json().catch(() => ({}))
  if (!result.ok) throw new Error(messages[data.detail] ?? '请求未完成，请稍后重试。')
  return data
}

export function AccountGate({ children }: { children: (session: Session, signOut: () => void) => ReactNode }) {
  const [session, setSession] = useState<Session | null>(null)
  const [loading, setLoading] = useState(!mailEntry)
  const [networkError, setNetworkError] = useState(false)
  const [mode, setMode] = useState<Mode>(mailEntry?.kind ?? 'login')
  const [message, setMessage] = useState('')
  const [resend, setResend] = useState(false)
  const [mailKind, setMailKind] = useState<'verification' | 'recovery'>('verification')
  const [email, setEmail] = useState('')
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
      const session: Session = await result.json()
      setApiSession(session.csrf_token)
      setSession(session)
    } catch {
      if (!signal?.aborted) setNetworkError(true)
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }
  useEffect(() => {
    const abort = new AbortController()
    if (!mailEntry) void refresh(abort.signal)
    const expire = () => {
      setApiSession('')
      setSession(null)
      setMode('login')
    }
    const syncSession = (event: StorageEvent) => {
      if (event.key !== 'xinglv.auth.changed') return
      expire()
      if (!mailEntry) void refresh()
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
  const change = (next: Mode) => { setMode(next); setMessage(''); setResend(false); setPassword(''); setConfirmation(''); setShow(false) }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    setMessage('')
    if ((mode === 'register' || mode === 'reset') && password !== confirmation) {
      setMessage('两次输入的密码不一致。')
      return
    }
    setBusy(true)
    try {
      if (mode === 'register' || mode === 'forgot' || mode === 'check_email') {
        await request(mode === 'register' ? 'register' : mode === 'forgot' || mailKind === 'recovery' ? 'password/forgot' : 'email/resend',
          mode === 'register' ? { email, password } : { email })
        if (mode !== 'check_email') setMailKind(mode === 'forgot' ? 'recovery' : 'verification')
        change('check_email')
        setMessage('请查收邮件，并按照邮件提示操作。')
        return
      }
      if (mode === 'reset') {
        await request('password/reset', { recovery_token: mailEntry?.token, new_password: password })
        change('login')
        setMessage('密码已更新，请重新登录。')
        return
      }
      const data = await request(mode === 'verify' ? 'email/verify' : 'login',
        mode === 'verify' ? { verification_token: mailEntry?.token } : { email, password })
      if (!data.user) {
        change('login')
        setMessage('邮箱已验证，请登录。')
        return
      }
      setApiSession(data.csrf_token)
      setSession(data)
      setPassword('')
      setConfirmation('')
      broadcast()
    } catch (error) {
      const text = error instanceof Error ? error.message : '请求失败，请重试。'
      setMessage(text)
      if (text === messages.EMAIL_UNVERIFIED) setResend(true)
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
  const titles = { login: '登录行履', register: '注册行履', forgot: '找回密码', check_email: '请查收邮件', verify: '验证邮箱', reset: '重置密码' }
  return <div className="account-screen">
    <header>行履</header>
    <section className="account-dialog" role="dialog" aria-modal="true" aria-labelledby="account-title">
      <h1 id="account-title">{loading ? '正在检查登录状态' : titles[mode]}</h1>
      {networkError ? <><p role="alert">无法检查登录状态，请检查连接。</p><button className="account-primary" onClick={() => void refresh()}>重试</button></>
        : !loading && <form onSubmit={submit}>
          {['login', 'register', 'forgot', 'check_email'].includes(mode) && <label>邮箱<input type="email" autoComplete="email" value={email}
            onChange={e => setEmail(e.target.value)} placeholder="请输入邮箱" required /></label>}
          {['login', 'register', 'reset'].includes(mode) && <label>密码<span className="account-password">
            <input aria-label="密码" type={show ? 'text' : 'password'} minLength={mode === 'login' ? 1 : 8} maxLength={256}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'} placeholder={mode === 'login' ? '请输入密码' : '请设置密码'}
              value={password} onChange={e => setPassword(e.target.value)} required />
            <button type="button" aria-label={show ? '隐藏密码' : '显示密码'} onClick={() => setShow(!show)}>{show ? '隐藏' : '显示'}</button>
          </span></label>}
          {['register', 'reset'].includes(mode) && <label>确认密码<input type={show ? 'text' : 'password'} autoComplete="new-password"
            placeholder="请再次输入密码" value={confirmation} onChange={e => setConfirmation(e.target.value)} required /></label>}
          {mode === 'login' && <button className="account-forgot" type="button" onClick={() => change('forgot')}>忘记密码</button>}
          {message && <p role="status" className="account-message">{message}</p>}
          {resend && <button type="button" onClick={() => { setMailKind('verification'); change('check_email') }}>重新发送验证邮件</button>}
          <button className="account-primary" disabled={busy} type="submit">{busy ? '处理中…' :
            { login: '登录', register: '注册', forgot: '发送重置邮件', check_email: mailKind === 'recovery' ? '重新发送重置邮件' : '重新发送验证邮件', verify: '确认邮箱', reset: '更新密码' }[mode]}</button>
          <p className="account-footer">{mode === 'login' ? <>还没有账号？ <button type="button" onClick={() => change('register')}>注册</button></>
            : <button type="button" onClick={() => change('login')}>返回登录</button>}</p>
        </form>}
    </section>
  </div>
}

import { ConfigProvider } from 'antd'
import { lazy, StrictMode, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { RecruitingPreview } from './features/jobs/RecruitingPreview'
import { App } from './app/App'
import { AccountGate } from './features/account/AccountGate'
import './styles/index.css'

const Acceptance = import.meta.env.DEV ? lazy(() => import('./features/account/Acceptance')) : null
const isAcceptance = Acceptance && new URLSearchParams(location.search).has('acceptance')

createRoot(document.getElementById('root')!).render(<StrictMode><ConfigProvider theme={{ token: { colorPrimary: "#1954ed", borderRadius: 6, fontSize: 12, controlHeightLG: 40, colorText: "#172333", colorBorder: "#cfd8e8", controlHeight: 36 } }}>{isAcceptance && Acceptance ? <Suspense fallback={null}><Acceptance /></Suspense> : <AccountGate>{(session, signOut) => new URLSearchParams(location.search).has('recruiting') ? <RecruitingPreview key={session.user.id} /> : <App key={session.user.id} signOut={signOut} />}</AccountGate>}</ConfigProvider></StrictMode>)

import { ConfigProvider } from 'antd'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RecruitingPreview } from './features/jobs/RecruitingPreview'
import { App } from './app/App'
import './styles/index.css'

createRoot(document.getElementById('root')!).render(<StrictMode><ConfigProvider theme={{ token: { colorPrimary: "#1954ed", borderRadius: 7, colorText: "#172333", colorBorder: "#cfd8e8", controlHeight: 36 } }}>{new URLSearchParams(location.search).has('recruiting') ? <RecruitingPreview /> : <App />}</ConfigProvider></StrictMode>)

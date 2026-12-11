import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const backendPort = loadEnv(mode, '.', 'XINGLV_DEV_').XINGLV_DEV_API_PORT || '8000'
  return {
    base: './',
    plugins: [react(), tailwindcss()],
    server: {
      proxy: { '/api': { target: `http://127.0.0.1:${backendPort}`, changeOrigin: false } },
    },
  }
})

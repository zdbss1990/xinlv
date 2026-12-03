import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const frontend = join(root, 'xinglv-frontend')
const vite = join(frontend, 'node_modules', 'vite', 'bin', 'vite.js')
const pythonPath = process.platform === 'win32' ? ['Scripts', 'python.exe'] : ['bin', 'python']
const python = [join(root, '.venv'), process.env.VIRTUAL_ENV]
  .filter(Boolean)
  .map(directory => join(directory, ...pythonPath))
  .find(existsSync)

if (!python || !existsSync(vite)) {
  console.error('缺少前端依赖或 Python 虚拟环境。请先按 README 的「首次安装依赖」操作。')
  process.exit(1)
}

const apiPort = process.env.XINGLV_DEV_API_PORT || '8000'
const webPort = process.env.XINGLV_DEV_WEB_PORT || '5173'
const [backend, web] = [
  {
    name: 'FastAPI',
    program: python,
    args: ['-m', 'uvicorn', '--app-dir', 'backend', 'app:app', '--host', '127.0.0.1', '--port', apiPort],
    cwd: root,
  },
  {
    name: 'Vite',
    program: process.execPath,
    args: [vite, '--host', '127.0.0.1', '--port', webPort, '--strictPort'],
    cwd: frontend,
  },
]

const children = []
let stopping = false

function stop(exitCode) {
  if (stopping) return
  stopping = true
  process.exitCode = exitCode
  for (const child of children) {
    if (child.exitCode === null && child.signalCode === null) child.kill()
  }
}

process.on('SIGINT', () => stop(0))
process.on('SIGTERM', () => stop(0))

function start({ name, program, args, cwd }) {
  const child = spawn(program, args, { cwd, stdio: 'inherit' })
  children.push(child)
  child.on('error', error => {
    console.error(`${name} 启动失败：${error.message}`)
    stop(1)
  })
  child.on('exit', (code, signal) => {
    if (stopping) return
    console.error(`${name} 已退出（${code ?? signal}），正在停止另一个服务。`)
    stop(code || 1)
  })
}

start(backend)
const deadline = Date.now() + 10_000
while (!stopping && Date.now() < deadline) {
  const ready = await fetch(`http://127.0.0.1:${apiPort}/openapi.json`, {
    signal: AbortSignal.timeout(500),
  }).then(response => response.ok, () => false)
  if (stopping) break
  if (ready) {
    start(web)
    break
  }
  await delay(100)
}
if (!stopping && children.length === 1) {
  console.error('FastAPI 启动超时，请查看后端日志。')
  stop(1)
}

import { spawn, spawnSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { get } from 'node:http'
import { join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { parseEnv } from 'node:util'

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

if (!existsSync(join(frontend, 'node_modules', 'china-area-data', 'data.json'))) {
  console.error('缺少新增行政区划依赖。请从项目根目录执行 npm --prefix xinglv-frontend install 后重试。')
  process.exit(1)
}

const dependencyProbe = spawnSync(python, ['-c', 'from langchain_openai import ChatOpenAI; from langchain_deepseek import ChatDeepSeek'], { encoding: 'utf8' })
if (dependencyProbe.status !== 0) {
  console.error('模型依赖缺失或安装损坏。请使用当前虚拟环境重新安装后端依赖：')
  console.error(`${process.platform === "win32" ? "& " : ""}"${python}" -m pip install -r backend/requirements.txt`)
  process.exit(1)
}

const backendEnvFile = join(root, 'backend', '.env')
const backendSettings = existsSync(backendEnvFile) ? parseEnv(readFileSync(backendEnvFile, 'utf8')) : {}
const backendEnv = { ...backendSettings, ...process.env }

const apiPort = process.env.XINGLV_DEV_API_PORT || '8000'
const webPort = process.env.XINGLV_DEV_WEB_PORT || '5173'
const [backend, web] = [
  {
    name: 'FastAPI',
    program: python,
    args: ['-u', '-m', 'uvicorn', '--app-dir', 'backend', 'app:app', '--host', '127.0.0.1', '--port', apiPort],
    cwd: root,
    env: { XINGLV_ENV: "development", XINGLV_ACCEPTANCE: "1", ...backendEnv },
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

function start({ name, program, args, cwd, env }) {
  const child = spawn(program, args, { cwd, env, stdio: 'inherit' })
  children.push(child)
  child.once('spawn', () => console.log(`正在启动 ${name}（PID ${child.pid}）`))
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

const healthUrl = `http://127.0.0.1:${apiPort}/openapi.json`
let lastProbe = ''

function backendReady() {
  return new Promise(resolve => {
    const request = get(healthUrl, { agent: false }, response => {
      response.resume()
      lastProbe = `HTTP ${response.statusCode}`
      resolve(response.statusCode === 200)
    })
    request.setTimeout(1000, () => request.destroy(new Error('请求超时')))
    request.on('error', error => {
      lastProbe = error.code || error.message
      resolve(false)
    })
  })
}

console.log(`Python: ${python}`)
console.log(`等待 FastAPI 就绪：${healthUrl}`)
start(backend)
const deadline = Date.now() + 45_000
while (!stopping && Date.now() < deadline) {
  const ready = await backendReady()
  if (stopping) break
  if (ready) {
    start(web)
    break
  }
  await delay(250)
}
if (!stopping && children.length === 1) {
  console.error(`FastAPI 在 45 秒内未就绪（${healthUrl}，最后一次检查：${lastProbe}）。请查看上面的 Python 日志。`)
  stop(1)
}

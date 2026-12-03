import { createServer } from 'node:http'
import { setTimeout as delay } from 'node:timers/promises'
createServer(async (request, response) => {
  if (request.method !== 'POST' || request.url !== '/chat/completions') {
    response.writeHead(404).end()
    return
  }
  let payload = ''
  for await (const part of request) payload += part
  const { messages } = JSON.parse(payload)
  const original = messages[0].content.split('简历资料：\n')[1]
  const result = original
    ? JSON.stringify({text:'React 项目交付。', evidence:[original.split('\n').find(line => line.includes('React'))], concerns:[]})
    : '普通问答测试回复。'
  await delay(Number(process.env.REWRITE_MODEL_DELAY_MS ?? 0))
  response.writeHead(200, {'Content-Type':'application/json'}).end(JSON.stringify({choices:[{message:{content:result}}]}))
}).listen(Number(process.env.REWRITE_MODEL_PORT ?? 18117), '127.0.0.1')

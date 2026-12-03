import { createServer } from 'node:http'
createServer(async (request, response) => {
  let payload = ''
  for await (const part of request) payload += part
  const { messages } = JSON.parse(payload)
  const original = messages[0].content.split('简历资料：\n')[1]
  const result = {text:'React 项目交付。', evidence:[original.split('\n').find(line => line.includes('React'))], concerns:[]}
  response.writeHead(200, {'Content-Type':'application/json'}).end(JSON.stringify({choices:[{message:{content:JSON.stringify(result)}}]}))
}).listen(Number(process.env.REWRITE_MODEL_PORT ?? 18117), '127.0.0.1')

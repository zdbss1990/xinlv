# DeepSeek 本机配置（Windows PowerShell）

1. 在仓库根目录执行：
   `Copy-Item backend/.env.example backend/.env`
2. 用本机编辑器打开 `backend/.env`，填入你在 DeepSeek 控制台新生成的 Key：
   `XINGLV_MODEL_API_KEY=在此处粘贴新Key`
3. 默认配置已指定：
   `XINGLV_MODEL_BASE_URL=https://api.deepseek.com`
   `XINGLV_MODEL_NAME=deepseek-chat`
4. 确认密钥文件不被 Git 跟踪：
   `git check-ignore backend/.env`
   该命令应输出 `backend/.env`。不要把密钥放进 PowerShell 命令参数、聊天、截图或 Git。
5. 重启 Xinglv 开发服务：
   `npm run dev`
6. 打开工作台的模型配置，点击“测试连接”；如需验证工具调用，再点击“测试 Function Calling”。
7. 在聊天框发送普通问题，确认收到真实回复；再上传简历并执行模块改写，确认生成建议且 evidence 能逐字对应原文。

故障排查：
- `MODEL_UNCONFIGURED`：backend/.env 未配置或服务未重启。
- `MODEL_AUTH_FAILED`：Key 无效、已撤销或复制错误，请在 DeepSeek 控制台重新生成。
- `MODEL_RATE_LIMITED`：请求频率或账户额度受限。
- `MODEL_TIMEOUT` / `MODEL_NETWORK_ERROR`：检查 DNS、防火墙和网络。
- `MODEL_REQUEST_REJECTED`：检查模型名称和 Base URL；默认使用 `deepseek-chat` 与 `https://api.deepseek.com`。

注意：测试按钮会向 DeepSeek 发出真实 API 请求并产生供应商调用；工具调用测试也会单独发起一次请求。密钥从不发送给前端。

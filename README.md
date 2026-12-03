# 行履总工程

把本目录作为一个 GitHub 仓库根目录。PC 在 `xinglv-frontend/`，FastAPI 和 SQLite 迁移在 `backend/`，可独立加载的 Chrome 扩展在 `Xinglv-Chrome-Extension/`。后续按统一仓库提交和拉取。当前交付范围与复测记录见 [验收报告](docs/Acceptance.md)。

[简历模块改写 Agent 技术方案](docs/BossHelp-Resume-Rewrite-Agent-Implementation.md) · [简历模块改写验收报告](docs/Resume-Rewrite-Acceptance.md)

## 本机启动

从仓库根目录运行。该目录同时有 `backend/` 和 `xinglv-frontend/`。需要 Python 3.12 和 Node.js 22 或以上。

### 首次安装依赖

Windows PowerShell：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm --prefix xinglv-frontend ci
```

macOS / Linux：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix xinglv-frontend ci
```

### 日常启动

```bash
npm run dev
```

这条命令会启动前端 Vite（5173）与 Python FastAPI（8000），在同一个终端显示日志。无需激活 `.venv`，按 Ctrl+C 可结束两个服务。端口冲突时会停止另一项服务并报错。可用 `XINGLV_DEV_WEB_PORT`、`XINGLV_DEV_API_PORT` 指定端口，前端代理会使用同一个后端端口设置。

可用 `XINGLV_DB` 指定数据库文件，默认在仓库根目录创建 `xinglv.sqlite3`。当前工程面向单用户本机联调，使用单进程和回环地址。公网部署需要先完成鉴权、资源归属校验和独立解析 worker。

打开 `http://127.0.0.1:5173` → 工作台输入框「导入简历」 → 上传 PDF → 查看处理状态 → 在右侧抽屉查看原版页面 → 刷新。上传文件卡显示字节上传进度。点击 PDF 上的可识别段落，可在弹框中引用到输入框；引用标签可以移除，也可以从文件菜单引用整份。PDF 在抽屉内按可用宽度连续显示。改写和版本状态可在主对话的建议卡查看。新工作台从空白对话开始。Chrome 扩展按 [安装步骤](Xinglv-Chrome-Extension/INSTALL.md) 选择独立目录。

## 复测命令

```bash
(cd backend && python -m unittest discover -s tests -v)
python backend/tests/http_smoke.py
npm --prefix xinglv-frontend run build
npm --prefix xinglv-frontend test
node --check Xinglv-Chrome-Extension/background.js
node --check Xinglv-Chrome-Extension/panel.js
```

查看运行轨迹时，在 SQLite 按服务日志中的 trace_id 查询：

```sql
SELECT r.trace_id,n.name,n.input_ref,n.generation,n.elapsed_ms,n.reason,n.status
FROM runs r JOIN nodes n ON n.run_id=r.id
WHERE r.trace_id=:trace_id ORDER BY n.id;

SELECT e.id,json_extract(e.payload,'$.status') AS status
FROM events e JOIN runs r ON r.id=e.run_id
WHERE r.trace_id=:trace_id ORDER BY e.id;
```

DOCX 预览使用本机 LibreOffice 的 `soffice`。启动前可设置 `XINGLV_SOFFICE` 指向可执行文件。转换不可用时会展示已提取的正文。TXT 和 Markdown 采用 UTF-8，预览将内容按纯文本显示。FastAPI 启动时会执行待应用的 SQLite 迁移。

## 模型服务

普通问答和简历改写共用 FastAPI 的 OpenAI 兼容 `POST /chat/completions` 调用。复制 `backend/.env.example` 为本机的 `backend/.env`，填写服务商提供的 `XINGLV_MODEL_BASE_URL`、`XINGLV_MODEL_NAME` 和 `XINGLV_MODEL_API_KEY`。Base URL 需包含服务商要求的版本路径，保留到 API 根路径即可。启动脚本仅把文件中的配置传给 Python，父进程已有的环境变量优先。`backend/.env` 由 Git 忽略。从终端直接启动 Uvicorn 时，先在该终端设置等价的环境变量。

在工作台导入简历后，可从文件菜单引用整份，也可以在预览中引用模块。新文件处理成功后会替换输入区的文件卡并清除旧简历引用，手写消息会保留。发送后，消息正文上方会保留对应的文件卡和已发送的 TAG，刷新后仍可查看。手动编辑的正式版本与当前检索索引写入 SQLite。

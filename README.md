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

打开 `http://127.0.0.1:5173` → 工作台输入框「导入简历」 → 上传 PDF → 查看处理状态 → 在右侧抽屉查看原版页面 → 刷新。上传文件卡显示字节上传进度。点击 PDF 上的可识别段落，可在弹框中引用到输入框；引用标签可以移除，也可以从文件菜单引用整份。可从预览进入「编辑提取文本」。新工作台从空白对话开始。Chrome 扩展按 [安装步骤](Xinglv-Chrome-Extension/INSTALL.md) 选择独立目录。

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

DOCX 预览使用本机 LibreOffice 的 `soffice`。启动前可设置 `XINGLV_SOFFICE` 指向可执行文件。转换不可用时会展示已提取的正文。TXT 和 Markdown 采用 UTF-8，预览将内容按纯文本显示。首次启动会将既有 SQLite 数据库迁移到第 2 版。

首页消息由 FastAPI 受理并落库。若需启用普通问答，启动前设置 `XINGLV_MODEL_BASE_URL`（包含服务 API 版本路径）、`XINGLV_MODEL_NAME` 及服务要求的 `XINGLV_MODEL_API_KEY`。当前本机只通过未配置分支的验收。需要随消息讨论某份导入简历时，先在工作台点击「用于下一条消息」。手动编辑的正式版本与当前检索索引写入 SQLite，旧浏览器本地简历在首次正式保存时进入后端版本库。

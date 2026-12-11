# 行履总工程

把本目录作为一个 GitHub 仓库根目录。PC 在 `xinglv-frontend/`，FastAPI 和 SQLite 迁移在 `backend/`，可独立加载的 Chrome 扩展在 `Xinglv-Chrome-Extension/`。后续按统一仓库提交和拉取。当前交付范围与复测记录见 [验收报告](docs/Acceptance.md)。

[AI 全栈与 Agent 系统工程学习路线](docs/AI-Agent-Learning-Roadmap.md) · [简历模块改写 Agent 技术方案](docs/BossHelp-Resume-Rewrite-Agent-Implementation.md) · [简历模块改写验收报告](docs/Resume-Rewrite-Acceptance.md)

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

## 强制质量门禁（每次提交前必须执行）

前端统一检查命令：

```powershell
npm --prefix xinglv-frontend ci
npm --prefix xinglv-frontend run check
```

`check` 会依次执行生产构建（其中包含 TypeScript `tsc --noEmit`）和前端自动化测试。任何一步失败，都必须先修复，不能把失败状态标记为完成。

仓库已配置 `.github/workflows/quality-gates.yml`。每次 Push、Pull Request 或手动触发时，GitHub Actions 会并行执行：

- 前端：Node.js 22、`npm ci`、`npm run check`。
- 后端：Python 3.12、安装 `backend/requirements.txt`、`compileall`、`unittest discover`。

### 分支保护（仓库管理员一次性设置）

在 GitHub 仓库 Settings → Branches → Add branch protection rule，为 `workspace-integration` 设置：

1. Require a pull request before merging。
2. Require status checks to pass before merging。
3. 选择 `Frontend typecheck, build and tests` 和 `Backend compile and unit tests` 两项检查。
4. 不允许管理员绕过检查（如仓库策略允许）。

启用后，日常开发先推送功能分支，再发起到 `workspace-integration` 的 Pull Request；检查全部通过后才能合并。若仍直接向该分支 Push，GitHub Actions 只能报告失败，不能阻止已经发生的 Push。

### 本地提交约定

每次准备提交前，从仓库根目录执行：

```powershell
npm --prefix xinglv-frontend run check
```

后端有改动时还必须执行：

```powershell
.\\.venv\\Scripts\\python.exe -m compileall -q backend
.\\.venv\\Scripts\\python.exe -m unittest discover -s backend\\tests -v
```

**交付汇报必须分开写明：代码修改、静态检查、自动化测试、GitHub Actions、真实浏览器验收。未执行的检查必须标记为“未验证”，不得写成通过。**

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

## PDF 语义切片改造状态与日常同步（重要）

### 当前真实实现状态（以代码为准）

本分支正在进行 PDF「页面解析 → 语义识别 → 业务单元 → 内部定位 → 引用与局部编辑」改造。请区分以下两种结构：

- `sections`：页面级视觉切片，保留单页的 `page`、`anchors`、`regions/bbox`，供 PDF 预览、高亮和现有局部改写接口使用。
- `chunks`：后端由页面切片聚合出的父级业务单元，包含 `chunk_id`、`title`、`content`、`source_pages` 和页面级 `segments`。

当前 `GET /api/rewrite/{session}/sources/{source}` 同时返回 `sections` 与 `chunks`。**目前前端 PDF 预览和选择仍主要消费 `sections`，局部改写接口也仍以 `section_id` 为目标；这表示父级 Chunk 数据已经开始提供，但前端的整体 Chunk 选择、Chunk/Segment 双层引用和跨页业务单元编辑尚未全部接通。不要把当前阶段描述为完整语义切片重构已经完成。**

当前跨页关联依赖页面块的阅读顺序、章节状态和标题规则；无法仅凭这套规则保证所有复杂模板都正确。双栏、扫描 OCR、同一公司多岗位、跨页项目等仍需使用 benchmark 样本做真实验收。低置信场景应标记待确认，不应强行合并。

### 数据库与原始简历安全规则

- **不要为了让新切片逻辑生效而删除 SQLite 数据库。**
- 本轮父级 Chunk 聚合是从已有页面切片计算返回的派生数据，没有新增数据库表，也没有新增 SQL 迁移文件；旧简历和历史版本不需要清空。
- FastAPI 启动时会自动按 `backend/app.py` 中的迁移流程应用仓库已有的 `001.sql` 至 `007.sql`。只有未来确实新增数据库结构时，才增加新的顺序迁移并在启动流程注册。
- Pull 后必须重启 FastAPI，运行中的 Python 进程不会自动加载新代码。仓库根目录的 `npm run dev` 会同时启动前端和 FastAPI；先用 Ctrl+C 停止旧进程，再重新运行。
- PDF 原件不得被解析、切片或编辑操作覆盖。编辑后的简历版本应独立保存。

### 每次开始开发 / Pull 后的标准检查

Windows PowerShell 从仓库根目录执行（不要复制提示符 `PS F:\\bosshelp\\xinlv>`）：

```powershell
cd F:\\bosshelp\\xinlv
git branch --show-current
git status --short
git pull origin workspace-integration
git log -1 --oneline
.\\.venv\\Scripts\\python.exe -m py_compile backend\\rewrite.py
.\\.venv\\Scripts\\python.exe -m py_compile backend\\rewrite_sections.py
```

预期分支为 `workspace-integration`。如果 `git status --short` 显示本地修改，先不要盲目 Pull、Reset 或覆盖；先检查并保存本地修改。编译命令无输出表示语法编译通过。

启动前端和后端：

```powershell
npm run dev
```

启动成功后访问 `http://127.0.0.1:5173`。退出时按 Ctrl+C。**不要每次启动前删除 `xinglv.sqlite3`，也不要重新创建 `.venv`。**

### 如何确认代码是否真的提交 / Pull

- GitHub 分支页面：<https://github.com/zdbss1990/xinlv/tree/workspace-integration>
- 本地最新提交：`git log -1 --oneline`
- 本地是否有未提交修改：`git status --short`
- 本地与远端是否同步：`git fetch origin` 后执行 `git status -sb`。若显示 `behind`，需要 Pull；若显示 `ahead`，本地有尚未推送的提交；若显示 ` M` 或 `??`，存在未提交修改。

每次代码交付必须在本节或对应变更记录中明确写出：Commit SHA、修改文件、是否已推送、实际执行过的测试、尚未验证的项目。**“方案已写”“代码已修改”“已提交”“已推送”“测试通过”是不同状态，不得混写。**


## 简历工作台 UI 交互验收（2026-12-04）

本轮 UI 调整以 Library 中的「行履简历智能编辑界面规范.png」「行履 AI 简历优化工作台.png」「行履简历优化对比界面.png」为视觉依据。

- **Hover** 只作用于单个页面 Segment：浅蓝背景与实线边框。
- **Selected** 作用于完整父级 Chunk：所有关联页面同时显示浅蓝背景与蓝色虚线框；选中状态不再叠加 Hover。
- 选中 Chunk 后，在其首个来源页显示「编辑 / 引用 / 改写」工具栏；编辑打开片段修改入口，引用带入简历引用，改写带入默认优化要求。
- PDF 页面间保留「第 N 页」分隔标识，不把页码作为简历正文内容；Chunk 的跨页选中范围仍按原始 regions 定位。
- AI 回复按段落、标题、编号列表、项目列表和引用块分组显示。已识别的「优化建议 / 改写示例 / 原文引用」等标题会以独立内容区呈现。**当前仍是对模型文本的轻量结构化展示，不代表后端已经改为严格 JSON 输出协议。**
- 对比面板显示建议状态，并保留「确认替换 / 继续调整 / 撤回建议」等原有状态约束；待核对内容不能直接应用。

### 代码交付记录

- UI 实现代码已推送至 `workspace-integration`，本轮最后一个功能代码提交：`7cb2187fa69a4c08d736e547468a195fd8be5e9e`。
- 修改文件：`xinglv-frontend/src/features/resumes/PdfPage.tsx`、`xinglv-frontend/src/features/chat/Chat.tsx`、`xinglv-frontend/src/features/resumes/UploadPreview.tsx`、`xinglv-frontend/src/styles/index.css`。
- 设计与复测说明写入本 README。远端仓库当前没有配置 GitHub Actions 工作流；本轮尚未执行本地 TypeScript 构建和浏览器交互测试，因此不能标记为测试通过。

### 本轮复测状态

代码已提交后，仍需在本机执行以下检查，并在真实 PDF 上验证跨页 Chunk、浮动工具栏定位、Hover/Selected 互斥和应用/撤销闭环：

```powershell
npm --prefix xinglv-frontend run build
npm --prefix xinglv-frontend test
```

不要删除 SQLite 数据库来验证 UI 改动。前端 UI 变更不需要数据库重建。

## 本地数据库安全清理（Windows）

当需要从空数据库重新测试时，先在运行 `npm run dev` 的终端按 Ctrl+C 停止前后端，再从仓库根目录执行：

```powershell
npm run db:reset
```

也可以直接执行：

```powershell
.\\scripts\\reset-db.ps1
```

脚本会显示当前数据库路径，并要求输入 `RESET` 二次确认。确认后先使用 Python SQLite Backup API 生成一致性备份，再执行完整性检查；只有备份成功且校验通过后，才删除当前数据库文件及其 `-wal`、`-shm` 临时文件。备份保存在仓库根目录的 `backups/`，该目录已加入 Git 忽略，不会上传到 GitHub。

**重要：当前上传的 PDF 原件保存在 SQLite 的 `artifacts.original` 中。清理后应用里的简历和历史记录会消失，但备份数据库仍保留这些原件和数据。此命令不会把 PDF 自动导出为可直接重新上传的文件，也不会删除备份。** 如需恢复旧数据，应先停止服务，再将备份文件恢复为当前 `XINGLV_DB` 指向的数据库文件；不要把备份文件放入 Git。

取消操作：在确认提示输入除 `RESET` 以外的任何内容即可。没有数据库时脚本会直接退出，不会创建或删除文件。

## 个人账号与研发验收

用户体系技术规格见 [账号需求与 API 设计](docs/Account-Requirements-and-API-Design.md)。
从 `backend/.env.example` 配置 Supabase 项目 URL 与 publishable/anon key 后，开发工作台可使用邮箱密码注册、登录和找回。正式部署先配置自定义发信并验证送达。生产环境配置自己的 `XINGLV_PUBLIC_ORIGIN` 与 `XINGLV_ALLOWED_HOSTS`，使用 HTTPS，代理保留原始站点 Host，可信反向代理配置才可提供客户端 IP。

Supabase 邮件模板需指向行履站内入口，示例：

- 验证邮箱：`{{ .SiteURL }}/?auth=verify#token_hash={{ .TokenHash }}`
- 找回密码：`{{ .SiteURL }}/?auth=reset#token_hash={{ .TokenHash }}`

邮件链接消费和密码更改只在用户提交后执行。密码重置结果不确定时保留未决状态，须与身份服务核对后再解除；首次真实上线前演练该恢复路径。不要把身份服务管理密钥或邮件凭据写进仓库。

`npm run dev` 启动后，从工作台顶栏进入「研发验收」，也可在本地开发地址加 `?acceptance`。面板自带临时测试库，未配置真实外部依赖的用例显示未验证。命令行复用同一目录：

```powershell
.\.venv\Scripts\python.exe backend/acceptance_catalog.py accounts
.\.venv\Scripts\python.exe backend/acceptance_catalog.py OWN-PDF
.\.venv\Scripts\python.exe backend/acceptance_catalog.py all
```

浏览器检查需安装 Playwright 和 Chromium，或指定 `CHROMIUM_PATH`，然后运行 `BROWSER-ACCOUNT`。真实模型验证仅手动运行 `LIVE-MODEL`，使用临时账号、合成简历与实际配置的模型。生产运行不要设置开发验收开关。

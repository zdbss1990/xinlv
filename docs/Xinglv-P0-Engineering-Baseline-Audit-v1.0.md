# Xinglv P0 工程基线审计报告

| 项目 | 结果 |
|---|---|
| 审计分支 | `workspace-integration` |
| 审计基线 Commit | `09d98f5d96413eeec1eee8e0592d1535ddfb414f` |
| 审计日期 | 2026-12-04 |
| 审计方式 | GitHub 仓库源码、迁移、测试文件和现有验收文档静态检查 |
| 本机执行 | 未执行；本次环境只能读取/写入 GitHub 仓库，不能在用户 Windows 工作区运行 Python、npm、Chrome 或真实 DeepSeek 请求 |
| 总体结论 | 代码基线可继续演进，但 P0 尚未通过；不得启动 P1 实施，先完成本机真实回归和缺陷修复 |

> 本报告严格区分源码可见、历史验收文档记录和本轮实际执行证据。读取代码不等于运行代码；Mock/patch 测试不等于真实模型联通。本轮没有运行任何项目测试命令，也没有调用真实 DeepSeek API。

## 1. 总体结论

### 已完成（源码可确认）

- 仓库结构为 `backend/`、`xinglv-frontend/`、`Xinglv-Chrome-Extension/`。
- FastAPI + SQLite 已有上传、会话消息、运行、节点、事件、命令幂等和 checkpoint 基础表。
- SQLite 迁移脚本已到 `007.sql`，包含简历改写运行、建议、版本、消息附件和 JD 等字段。
- 上传处理使用 PyMuPDF 提取 PDF 页级 blocks；PDF.js 前端连续分页渲染。
- PDF 前端模型中存在 `ResumeSection.regions[]`，绘制时按 `region.page === page` 过滤；本轮静态代码可确认页面绘制按页筛选。
- DeepSeek Model Gateway 存在，默认 Base URL 为 `https://api.deepseek.com`、默认模型为 `deepseek-chat`；Key 从环境变量或 `backend/.env` 加载。
- 模型状态接口将 `connected` 固定返回 false，避免仅凭配置宣称连接成功。
- 模型真实连接和 Function Calling 分别有测试接口；普通聊天使用统一 gateway。
- README 定义了后端单测、HTTP smoke、前端 build/test、扩展脚本语法检查命令。

### 部分完成（源码或验收文档明确）

- Run/Node/Event/Command/Checkpoint 是上传和当前对话的基础持久化结构，但不是目标中的通用 Run/Task/Attempt/NodeExecution/Lease Runtime。
- 当前上传流程使用 FastAPI `BackgroundTasks`，单进程本机部署；尚无可确认的通用 Worker 队列、lease/heartbeat 和崩溃回收实现。
- 上传 SSE 有独立实现；普通聊天请求仍在 HTTP 请求中同步执行，尚未证明统一 Run SSE 实时流。
- 简历改写有迁移、数据表和较完整的技术规格，但验收文档仍将 H06/H07 等关键交互链路标为未实现或待接。
- 当前 FTS5 已用于简历版本检索；RAG 的向量召回、Hybrid、Reranker、Evidence/Citation 验证并未接入。
- Chrome 扩展是本地手工录入/筛选侧栏；不是 BOSS 页面采集、账户授权或 PC 实时回传连接器。

### 未完成（依据当前验收记录）

- 对话 RAG 知识库检索。
- 真实招聘平台连接器和岗位数据回传。
- 完整的简历模块选区→改写→对比→应用闭环。
- 通用 Worker 租约和进程崩溃恢复。
- 对话执行的持久化异步受理、SSE 实时消费和断线重放闭环。
- Intent Router、Context/Resource Resolver、Goal Planner、DAG Builder、Plan Validator 的通用架构。
- 统一 Human-in-the-Loop 交互引擎和跨场景审批策略。

## 2. 分项审计

### 2.1 后端与 API

检查文件：`backend/app.py`、`backend/chat.py`、`backend/models.py`、`backend/model_gateway.py`。

| 项目 | 状态 | 代码依据 / 风险 |
|---|---|---|
| FastAPI 服务 | 已存在 | `app.py` 注册上传、简历、聊天、改写、模型路由 |
| SQLite 连接与事务 | 已存在 | `db()` 使用 sqlite3、外键、事务上下文 |
| 上传后台执行 | 部分完成 | 使用 `BackgroundTasks` 执行 `process(run_id,generation)`，不等于独立 Worker |
| 普通聊天 | 部分完成 | `chat.py` 中 `send()` 同步调用 `respond()` 和 `model_reply()` |
| 意图识别 | 部分完成 | 正则分支覆盖岗位搜索、简历生成、知识库等少量模式；不是通用模型/规则融合 Intent Router |
| 附件绑定 | 部分完成 | 校验附件 run 与 session 归属、ready 状态和 anchors；没有完整历史资源解析与版本冻结 |
| 工具执行 | 未证实 | Model Gateway 接受 tools 并解析 tool_calls，但当前检查未发现普通聊天工具执行/授权循环 |
| API 兼容 | 待回归 | 后续 Runtime 改造必须保持现有上传/聊天/简历 API 兼容 |

### 2.2 SQLite 与任务运行模型

检查文件：`backend/001.sql` 至 `backend/007.sql`。

现有表包括 `sessions`、`messages`、`runs`、`artifacts`、`nodes`、`checkpoints`、`commands`、`events`、`audit`、简历库及改写相关表。

| 目标概念 | 当前状态 | 缺口 |
|---|---|---|
| Run | 已存在 | 当前字段围绕上传/聊天/改写，缺少统一目标和计划版本等通用契约 |
| Task | 未见通用实体 | 不能将现有 run 直接等同于 DAG 中每个可独立调度任务 |
| Attempt | 未见独立实体 | 现有 generation 是代次控制，不是完整 attempt 历史 |
| NodeExecution | 部分实现 | `nodes` 有节点名、代次、状态、耗时和原因；缺少完整执行输入输出引用和 attempt 关联 |
| Checkpoint | 部分实现 | 现有 checkpoints 是简化记录，不等同于图状态快照/恢复 |
| Execution Lease | 未见 | 无 worker_id、lease expiry、heartbeat、generation fencing 完整模型 |
| Interaction/Approval | 未见通用表 | 不能支持跨业务的澄清、资源选择、授权、审批、确认、纠正 |
| Event Store | 部分实现 | `events` 自增 ID 可排序；统一事件 schema、state_version 和对话 SSE 重放仍需验证 |
| Artifact | 部分实现 | 上传工件和改写建议分别持久化；通用 Artifact Registry 尚未形成 |

### 2.3 PDF 与简历预览

检查文件：`backend/app.py`、`backend/pdf_blocks.py`（目录中需复核）、`xinglv-frontend/src/features/resumes/PdfPage.tsx`、`backend/tests/test_pdf_project_boundaries.py`。

- 后端上传处理使用 PyMuPDF 按页提取 blocks，blocks 带页码和 bbox。
- 前端 `ResumeSection` 包含逻辑 ID、slice ID、页码和 regions。
- `Sheet` 对 regions 进行当前 page 过滤后绘制 hitbox，因此绘制层有按页隔离的实现。
- 但仅凭该文件不能证明所有上游模块识别、选区序列化、跨页章节关联、保存与重新加载路径均保持 page-scoped。
- 必须用真实多页 PDF 验证 bbox 坐标、页面旋转、跨页逻辑章节、刷新后选区、点击与快捷 TAG 的完整交互。
- 历史跨页数据迁移策略需要单独验证，不能只验证新数据。

结论：源码可见的前端绘制按页筛选，端到端 PDF P0 验收仍未通过。

### 2.4 DeepSeek 模型接入

检查文件：`backend/model_gateway.py`、`backend/models.py`、`backend/chat.py`、`backend/tests/test_model_gateway.py`、`backend/.env.example`。

| 验收层级 | 本轮结论 |
|---|---|
| 默认配置代码 | 已存在：DeepSeek URL 和 `deepseek-chat` |
| Key 安全读取 | 源码读取服务端环境变量/本机 `.env`；需在本机确认忽略规则与 Git 工作区无泄露 |
| API 可连接 | 未测 |
| 真实聊天请求 | 未测 |
| 真实 Function Calling | 未测 |
| 真实简历改写流程 | 未测 |

重要说明：

- `test_model_gateway.py` 使用 `unittest.mock.patch` 替换 `httpx.post`，只能验证请求构造和返回解析。
- `status()` 返回 `connected: false` 是合理的安全语义，不代表连接失败；真实连接必须调用 `POST /api/models/test`。
- `POST /api/models/test-tools` 必须实际对 DeepSeek 发出工具调用请求才算真实 Function Calling 验收。
- 当前 `chat.py` 的模型调用是同步调用；必须验证网络超时不会阻塞服务过久。
- 之前用户在聊天中暴露过 API Key。必须使用已经轮换的新 Key；不要把旧 Key 复制进仓库、终端日志或报告。

### 2.5 前端

检查文件：`xinglv-frontend/package.json`。

已定义脚本：

- `npm --prefix xinglv-frontend run build`
- `npm --prefix xinglv-frontend test`

当前 package scripts 包含 Vite build（先执行 TypeScript）和 Node 原生测试。源码静态检查不替代实际构建与交互回归。

### 2.6 Chrome 扩展

检查文件：`Xinglv-Chrome-Extension/manifest.json`、`INSTALL.md`、`panel.js`、`background.js`。

- Manifest V3，仅申请 `sidePanel` 权限，未声明招聘站点 host permissions 或内容脚本。
- 安装说明明确当前支持手工录入和本地筛选。
- 安装说明明确 BOSS 页面读取、PC 同步、上传简历和招聘沟通尚未接入。
- 因此本轮扩展语法检查可列入 P0，但不能将其标记为招聘平台连接器已完成。

## 3. P0 命令与测试执行记录

README 定义的命令如下。本次由于没有访问用户本机文件系统和执行环境，**全部未执行**：

| 命令 | 目的 | 本轮结果 |
|---|---|---|
| `cd backend && python -m unittest discover -s tests -v` | 后端单元测试 | 未执行 |
| `python backend/tests/http_smoke.py` | 两次 Uvicorn 进程、SSE 重放、PDF 持久化 | 未执行 |
| `npm --prefix xinglv-frontend run build` | TypeScript + Vite 构建 | 未执行 |
| `npm --prefix xinglv-frontend test` | 前端测试 | 未执行 |
| `node --check Xinglv-Chrome-Extension/background.js` | 扩展后台脚本语法 | 未执行 |
| `node --check Xinglv-Chrome-Extension/panel.js` | 扩展侧栏脚本语法 | 未执行 |
| `POST /api/models/test` | 真实 DeepSeek 连接 | 未执行 |
| `POST /api/models/test-tools` | 真实 DeepSeek Function Calling | 未执行 |
| 真实 PDF 浏览器操作 | 跨页选区/模块/刷新回归 | 未执行 |

GitHub Actions：审计基线 Commit `09d98f5d96413eeec1eee8e0592d1535ddfb414f` 没有关联的 push workflow run；仓库根目录未发现 `.github/workflows` 目录。因此不能用 CI 结果替代本机测试。

## 4. 风险清单（按优先级）

| 优先级 | 风险 | 影响 | 处理建议 |
|---|---|---|---|
| P0-1 | 本轮没有运行测试，缺少最新基线实测 | 不知道当前分支是否可构建、可启动 | 用户本机按第 3 节命令执行并回传完整输出 |
| P0-2 | PDF 跨页切片端到端未验 | 可能出现页面 bbox 错位或历史数据异常 | 三页真实 PDF 测试，覆盖旋转、跨页章节、刷新和编辑入口 |
| P0-3 | DeepSeek 未真实连通 | 模型功能可能无法工作或 Key 配置不正确 | 新 Key 配置后真实连接、聊天、工具调用、改写逐层验收 |
| P0-4 | `chat.py` 同步执行模型调用 | 请求耗时、超时和并发体验受限 | 先保留兼容 API，P1 设计持久化异步 Run |
| P0-5 | 单进程 BackgroundTasks 无通用 lease | 进程崩溃无法安全恢复，扩展多 Worker 风险高 | P1 增加 Worker lease/heartbeat/attempt/generation |
| P0-6 | Function Calling 没有证明真实工具授权执行闭环 | 模型可能请求工具但没有安全执行层 | P2 建 Tool Registry/Policy Executor，真实工具调用与权限测试 |
| P0-7 | 业务功能缺口仍大 | RAG、岗位连接器、简历 Agent 等不能宣称已上线 | 按 P2/P3 分场景实施，不提前宣称完成 |
| P0-8 | 当前仓库面向单用户本机 | 不满足公网多用户安全部署 | 公网部署前补认证、用户归属、资源隔离、速率限制和 Worker 隔离 |

## 5. 建议修复顺序

1. **先执行全部基线命令**：确定依赖、单测、HTTP smoke、前端构建、扩展语法真实结果。
2. **PDF 端到端**：三页样本验证 page-scoped region，确认旧数据行为；失败先修，不叠加新功能。
3. **DeepSeek 真实联调**：使用新 Key，分别记录连接、聊天、Function Calling、简历改写四个结果；Key 不进入 Git。
4. **修复 P0 回归缺陷**：每个缺陷单独提交，提交说明附实际测试结果。
5. 只有以上门槛通过后，才启动 P1 Runtime 详细设计与实施。

## 6. P0 通过标准

以下条件全部满足前，P0 状态保持 **未通过/待实测**：

- 后端 unittest 全通过。
- HTTP smoke 在真实两个服务进程间通过。
- 前端 TypeScript/Vite build 成功，前端 tests 全通过。
- 扩展两个脚本语法检查通过。
- 三页 PDF 跨页切片验收通过，刷新和旧数据行为可解释。
- DeepSeek 真实连接成功。
- DeepSeek 普通聊天真实回复成功。
- DeepSeek Function Calling 真实 tool_calls 成功。
- 至少一条真实简历改写端到端成功，并确认未经用户确认不写入正式简历版本。
- Key 未出现在 Git、日志、前端 bundle 或 API 响应中。

**当前最终结论：P0 静态审计已形成；P0 运行验收尚未完成。不得据此启动 P1 代码重构。**

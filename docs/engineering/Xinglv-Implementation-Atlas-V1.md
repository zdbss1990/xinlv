# 行履 · 从上传简历到 Agent Runtime 的技术实现总册 V1

基线：workspace-integration@5f772dedb4500a892baa4b033d61a722d937a278。2026-12-12。
保留此前会话 1–19 的章节顺序、架构观点和示例参数；图为可独立维护的 SVG 静态归档，交互滑块/按钮转为示例状态，不是原交互界面的像素截图。未来功能修改在对应章节及图片更新，保留基线和变更记录。
【现状】以基线代码为依据；【拟议】温度、优先级及后续节点；【本轮变更】见末尾。

## 目录

- 01 整体技术架构
- 02 上传简历和文档解析
- 03 业务分段与切片
- 04 PDF 上传 Checkpoint
- 05 发送后的第一跳
- 06 Harness 前置门禁
- 07 Semantic Router 双指针分流
- 08 业务 Router
- 09 上下文装配与记忆
- 10 Agent Runtime 与 LangGraph
- 11 优化标签与 Prompt Engineering
- 12 模型调用与温度
- 13 模型输出审核
- 14 双段 SSE 流式通信
- 15 人工审核与版本控制
- 16 数据库核心对象
- 17 已实现与待实现盘点
- 18 面试口述架构
- 19 后续架构优先级

## 01 · 整体技术架构

![整体技术架构](../images/architecture/implementation-v1/01.svg)

当前两条执行链不是统一 LangGraph。普通聊天走 Chat Runtime，选区优化走独立的 Resume Graph。前置检查与业务门禁分布在各接口和节点，不是单一 Harness SDK。技术栈：React+TS、Ant Design、Vite、PDF.js；FastAPI 0.141.1、PyMuPDF 1.26.6、HTTPX 0.28.1、SQLite、Semantic Router 1.4.0、LangGraph 1.3.3。

| 阶段 | 执行内容 |
|---|---|
| 1 | L0 用户交互｜React / TypeScript / Ant Design / PDF.js |
| 2 | L1 Harness｜FastAPI / Pydantic / 权限 / 幂等 / 版本 |
| 3 | 普通对话：Semantic Router → 业务 Router → Chat Runtime |
| 4 | 精准选区：确定性业务入口 → LangGraph Resume Workflow |
| 5 | L2 上下文装配｜历史 · 档案 · 选区 · Prompt |
| 6 | L3 Model Gateway｜HTTPX / DeepSeek / JSON / SSE |
| 7 | L4 结果审核｜证据 · 结构 · PDF · 人工确认 · 版本 |
| 8 | SQLite｜会话 · Run · Event · Checkpoint · 版本 · 审计 |

## 02 · 上传简历和文档解析

![上传简历和文档解析](../images/architecture/implementation-v1/02.svg)

上传 PDF、DOCX、TXT、Markdown；PDF 页数 1–200，受密码保护时失败。BackgroundTasks 后台处理；DOCX 可转换 PDF 或正文降级；TXT/MD UTF-8 行解析。PDF 不是仅转字符串：每条包含 anchor、page、text、bbox、font、font_size、bold、spans。BBox 使原地替换、字体及越界校验成为可能。代码：backend/app.py、pdf_blocks.py、documents.py、UploadPreview.tsx、PdfPage.tsx。

| 阶段 | 执行内容 |
|---|---|
| 1 | 浏览器选择文件｜XHR 字节进度 |
| 2 | POST /api/uploads｜文件验证 · 15 MB · 鉴权 · 幂等 |
| 3 | PyMuPDF 分页｜文字 · BBox · 字体 · 表格 · 矢量圆点 |
| 4 | SQLite artifacts / upload_page_checkpoints｜原始 BLOB + 行元数据 |
| 5 | SSE 上传事件｜解析页数 + 终态 |
| 6 | PDF.js 预览｜Ready 后允许引用 |


### 解析数据示例（教学数据）
```json
{"anchor":"page:2:line:15","page":2,"text":"负责 FastAPI 接口开发与联调","bbox":[45,120,480,136],"font":"Arial","font_size":10,"bold":false,"spans":[]}
```
原始 PDF 与派生预览分开；上传传输进度是 XHR 字节数，解析进度来自 SSE 页数。用户切换模块不取消上传，返回恢复卡片；同会话刷新可找回持久化待处理任务。

## 03 · 业务分段与切片

![业务分段与切片](../images/architecture/implementation-v1/03.svg)

不是固定 500 字切片，不是 RecursiveCharacterTextSplitter，也不是已经实现的向量 RAG。物理页、业务语义、逻辑折行和跨页同一经历分开处理；不同公司和项目不得无条件合并。源码 backend/rewrite_sections.py、pdf_blocks.py、rewrite.py。

| 阶段 | 执行内容 |
|---|---|
| 1 | 原始文档｜按物理页提取文字与坐标 |
| 2 | layout_tracks / group_blocks｜同列、标题、区段 |
| 3 | 公司 A 父业务块｜第1页职责 → 第2页业绩 |
| 4 | 项目 DataV 父业务块｜第2页描述 → 第3页业绩续文 |
| 5 | logical_id / anchor / regions｜保留溯源 |
| 6 | 边界不确定｜人工确认或阻止原位替换 |

## 04 · PDF 上传 Checkpoint

![PDF 上传 Checkpoint](../images/architecture/implementation-v1/04.svg)

SQLite upload_page_checkpoints 主键 (run_id,page)，字段 total、blocks、has_text；page=0 记录总页数。每页和事件同事务提交；generation 隔离旧执行，暂停和重启保留，完成/失败/删除/停止清理。PDF 分页断点不是 HTTP 字节级续传，也不是 LangGraph Checkpointer。

| 阶段 | 执行内容 |
|---|---|
| 1 | 第1页已提交｜1 / 3 |
| 2 | 暂停｜保留 page=1、blocks、generation |
| 3 | 恢复｜从第2页开始，中断当前页可重做 |
| 4 | 第2页完成｜2 / 3 |
| 5 | 第3页完成｜3 / 3 → Ready |
| 6 | 终态清理临时分页断点 |

## 05 · 发送后的第一跳

![发送后的第一跳](../images/architecture/implementation-v1/05.svg)

普通请求：text、tag_id、conditions、attachment、attachment_version、anchors。精准改写：source_id、section_id、version、shortcut_ids、confirmed、text、parent_suggestion、fit_to_pdf。精准入口绕过首页 Semantic Router；若选了选区却问无关问题，冲突处理仍待完善。代码 xinglv-frontend/src/app/App.tsx、backend/chat.py、rewrite.py。

| 阶段 | 执行内容 |
|---|---|
| 1 | 用户点击发送｜Tag、原话、附件、条件 |
| 2 | 明确选区且自由对话/简历优化？ |
| 3 | 是｜POST /api/rewrite/{session}/runs → Resume Graph |
| 4 | 否｜POST /api/chat/{session}/messages?stream=true → Chat Runtime |
| 5 | 两条路径均需鉴权、幂等及资源校验 |


### 接口请求示例
普通对话 POST /api/chat/{session_id}/messages?stream=true：
```json
{"text":"帮我筛选北京的前端岗位","tag_id":"job_search","conditions":{"city":"北京","salary_min_k":20,"salary_max_k":30},"attachment":null,"anchors":[]}
```
精准优化 POST /api/rewrite/{session_id}/runs：
```json
{"source_id":"resume_001","section_id":"section_002","version":0,"shortcut_ids":["highlight_results","quantify","detailed"],"confirmed":true,"text":"突出这个项目的架构设计"}
```
前端发送请求前检查正在运行的任务、附件解析状态、条件完整性；服务端独立再校验。

## 06 · Harness 前置门禁

![Harness 前置门禁](../images/architecture/implementation-v1/06.svg)

Harness 不是单一库也不只是权限。幂等指纹与同键响应保存在 commands，服务端事务而非仅禁用按钮；同键不同请求拒绝；旧版本或过期运行不允许覆盖。代码 backend/access.py、accounts.py、app.py、chat_runtime.py、rewrite.py。

| 阶段 | 执行内容 |
|---|---|
| 1 | Cookie / auth_sessions｜401 未登录 |
| 2 | Origin / CSRF｜403 请求来源 |
| 3 | Pydantic｜422 参数格式、范围 |
| 4 | owner_user_id / 资源 JOIN｜404 越权 |
| 5 | Idempotency-Key + SHA-256｜重复返回、冲突 409 |
| 6 | version + section_hash｜409 版本冲突 |
| 7 | status + generation｜拒绝过期写入 |

## 07 · Semantic Router 双指针分流

![Semantic Router 双指针分流](../images/architecture/implementation-v1/07.svg)

Semantic Router 1.4.0；默认字符级相似度，不是神经语义 Embedding；可配置 XINGLV_ROUTE_MODEL_DIR 本地模型；没有独立粗召回。阈值 current=0.32、switch=0.32、margin=0.12；比较最强替代、当前及其他候选。outside_scope 建议自由对话；自由对话实际跳过语义冲突检测。示例得分非真实测量。源码 workspace_route_preview.py、workspace_routing.py。

| 阶段 | 执行内容 |
|---|---|
| 1 | 用户 Tag + 文本｜默认本地字符编码 |
| 2 | NFKC → 2/3 字符 N-gram → BLAKE2s → 2048 维 |
| 3 | IndexedRouter｜全样例匹配 max 聚合 |
| 4 | 当前 Tag 0.18｜候选 0.73｜次候选 0.15（示例） |
| 5 | 候选 ≥0.32 且分差 ≥0.12 → 建议切换 |
| 6 | 当前 ≥0.32 → 放行；其余 → 澄清 |


### 双指针实验（教学数值，非实测）
| 项 | 得分 |
|---|---:|
| 当前简历优化 | 0.18 |
| 最强替代岗位筛选 | 0.73 |
| 其他候选 | 0.15 |

候选与当前分差 0.55；候选与其他分差 0.58。两者均达 0.12 且候选达 0.32，因此建议切换岗位筛选，不自动执行。若最强替代是 outside_scope，建议自由对话；当前通过阈值且无明确冲突则继续；其余澄清。最高分不等于正确意图。

## 08 · 业务 Router

![业务 Router](../images/architecture/implementation-v1/08.svg)

语义 Router 判断用户想做什么，业务 Router 确定如何执行；当前是 Python 分支与部分 regex，不是通用动态能力中心。独立核对通勤已取消，通勤属于岗位筛选选填条件。

| 阶段 | 执行内容 |
|---|---|
| 1 | 已确认 Tag / 意图 |
| 2 | 岗位筛选｜连接器未配置，不伪造岗位 |
| 3 | 简历优化｜附件问答；精准选区另走 Graph |
| 4 | 面试准备｜通用模型 / 部分计划装配 |
| 5 | 自由对话｜通用问答 / 规则识别 |
| 6 | 知识库问答｜检索服务尚未接通 |

## 09 · 上下文装配与记忆

![上下文装配与记忆](../images/architecture/implementation-v1/09.svg)

不是 LangChain Memory；按会话查历史并从最近开始加至预算，非 10000 Token。超出裁剪早期历史；明确本轮偏好优先；面试计划读取主目标岗位与语言。普通问答不自动读取全部档案、历史 JD；无摘要、历史语义召回。源码 chat.py、chat_runtime.py、profiles.py。

| 阶段 | 执行内容 |
|---|---|
| 1 | 短期｜messages 最近20条成功通用问答 |
| 2 | 长期｜结构化 Profile 主目标、语言、通勤 |
| 3 | 本轮｜Source / Version / Anchor 精确绑定 |
| 4 | 知识库｜RAG、重排和版本治理待实现 |
| 5 | 按任务装配 Context｜10000 UTF-8 字节默认预算 |
| 6 | 必需资料超限 → CONTEXT_LIMIT |

## 10 · Agent Runtime 与 LangGraph

![Agent Runtime 与 LangGraph](../images/architecture/implementation-v1/10.svg)

真实 StateGraph、TypedDict、Node、Conditional Edges、compile/invoke。State: run_id、prepared、generated；业务状态存在 SQLite；没有 LangGraph 持久 Checkpointer、interrupt/Command、Send 动态并行、多领域 Subgraph 或任务规划器。三个节点分别 _prepare_rewrite、_generate_rewrite、_publish_rewrite；源码 agent_runtime.py / rewrite.py。

| 阶段 | 执行内容 |
|---|---|
| 1 | START｜run_id |
| 2 | prepare｜归属、选区、版本、标签、JD；缺失则停止 |
| 3 | generate｜Prompt、DeepSeek SSE、解析、审核、有限重试 |
| 4 | validate_publish｜二次核版、PDF 校验、持久化候选 |
| 5 | END｜终态 |
| 6 | Graph 外人工审核｜确认、撤回、撤销 |


### 实际 State
```python
class RewriteState(TypedDict):
    run_id: str
    prepared: NotRequired[dict[str, Any]]
    generated: NotRequired[dict[str, Any]]
```
Graph 编译一次，按 Run invoke；缺 JD 时业务 waiting_input，图结束，补充后重新执行；用户人工审核在 Graph 外提交事务，不是 LangGraph interrupt。

## 11 · 优化标签与 Prompt Engineering

![优化标签与 Prompt Engineering](../images/architecture/implementation-v1/11.svg)

前端 shortcut_ids：concise、highlight_results、quantify、detailed、rephrase、emphasize_contribution、tailor_to_job；不是三个 Agent 或三次模型调用。多选指令组合；JD 不是个人经历。V5 多行和列表保留结构，V7 部分单行。基线 V5 使用 text+unit_ids；本轮更新为逐对象 ID 对应正文，旧协议仍兼容。

| 阶段 | 执行内容 |
|---|---|
| 1 | 更简洁 / 突出成果 / 补充量化依据 |
| 2 | 写得更详细 / 换个说法 / 强调个人贡献 / 贴合目标岗位 |
| 3 | System｜原文是数据，禁止编造事实 |
| 4 | 组合业务指令｜标签 ID 对应后端模板 + 用户要求 + JD |
| 5 | V5 严格结构 / V6 历史自由稿 / V7 可恢复 |
| 6 | 输出契约｜正文、ID、证据、concerns、metric_hints |


### 标签与指令
| 标签 | ID | 指令约束 |
|---|---|---|
| 更简洁 | concise | 减少赘词、保留事实及技术 |
| 突出成果 | highlight_results | 优先表达真实成果 |
| 补充量化依据 | quantify | 原文有数字就使用；无数字则补证提示 |
| 写得更详细 | detailed | 写清动作、对象、技术及使用场景 |
| 换个说法 | rephrase | 重组句式和信息顺序 |
| 强调个人贡献 | emphasize_contribution | 区分本人和团队 |
| 贴合目标岗位 | tailor_to_job | JD 不作为个人经历 |
多选示例：突出成果 + 补充量化依据 + 写得更详细 → 拼接三条指令，单次生成；失败有限重试，不创建三个 Agent。

## 12 · 模型调用与温度

![模型调用与温度](../images/architecture/implementation-v1/12.svg)

低温度一般集中高概率候选，高温度增加采样变化，但不保证事实及 JSON 正确。建议实验起点：抽取0.1、严格改写0.3、审核0.1、面试生成0.5、自由对话0.6；这些不是当前参数，未经过实测。源码 model_gateway.py、chat.py。

| 阶段 | 执行内容 |
|---|---|
| 1 | HTTPX → OpenAI-compatible /chat/completions |
| 2 | DeepSeek 默认 deepseek-chat｜环境变量可配置 |
| 3 | 普通问答 max_tokens=512｜简历=8192｜连接测试=32 |
| 4 | Temperature / top_p / seed 未显式配置 |
| 5 | SSE stream=true｜简历 json_object / 问答 text |
| 6 | 流式120秒总超时｜HTTP35秒｜连接8秒 |


### 当前模型请求与建议实验参数
| 场景 | 当前 max_tokens | 温度建议（未实现） |
|---|---:|---:|
| 结构化抽取 | — | 0.1 |
| 简历严格改写 | 8192 | 0.3 |
| 简历事实审核 | 无第二模型 | 0.1 |
| 面试生成 | 512（通用问答） | 0.5 |
| 自由对话 | 512 | 0.6 |
| 连接测试 | 32 | — |
Temperature/top_p/seed 未显式设置，由服务端默认值决定。采样教学示例：低温0.2的四个候选示意概率75/15/7/3%；高温0.9的示意42/28/18/12%（不是模型真实分布）。

## 13 · 模型输出审核

![模型输出审核](../images/architecture/implementation-v1/13.svg)

确定性校验不等于完整语义事实审核。当前技术词、数字、职责关键词与相似度辅助，未接第二模型语义审核。基线失败 OUTPUT_UNIT_MISMATCH；本轮缺失明确 ID 的项保留原文并提示待核对，不自动应用。模型多返回、不明映射、重复或未知 ID 仍为错误。

| 阶段 | 执行内容 |
|---|---|
| 1 | 01 SSE 完整终止 |
| 2 | 02 Pydantic JSON Schema |
| 3 | 03 条目 ID、结构、编号、缩进 |
| 4 | 04 证据 ID → 精确原文 |
| 5 | 05 技术词、数字、职责、改写幅度启发式审核 |
| 6 | 06 PDF 字体、位置、区域安全 |
| 7 | 通过 → 待确认；不安全 → 待核对 / 失败 |


### 错误定位
| 失败码 | 排查点 |
|---|---|
| MODEL_AUTH_FAILED / MODEL_RATE_LIMITED | 网关鉴权、限流或额度 |
| MODEL_OUTPUT_TRUNCATED / MODEL_STREAM_INCOMPLETE | 生成长度和 SSE 结束协议 |
| OUTPUT_SCHEMA_INVALID | JSON 与 Pydantic |
| OUTPUT_UNIT_MISMATCH | 条目映射、ID 与正文 |
| OUTPUT_EVIDENCE_MISMATCH | 证据原文或 ID |
| UNVERIFIED_FACTS / INSUFFICIENT_REWRITE | 事实及目标启发式 |
| PDF_LAYOUT_UNSAFE | 字体、位置、可用区域 |
| VERSION_CONFLICT | 正式版本或选区变化 |
运行诊断按 session/run 获取；包含实际输入、模型原始响应（限长）、失败原因；普通对话不显示内部诊断面板。

## 14 · 双段 SSE 流式通信

![双段 SSE 流式通信](../images/architecture/implementation-v1/14.svg)

模型流不直接透传：事件持久化、状态、终态、连接重放。普通 Chat Runtime async supervise 每0.12s轮询，最多4个任务；generation 拒绝旧运行。SSE Last-Event-ID 恢复已提交事件，不能恢复模型提供方生成位置。

| 阶段 | 执行内容 |
|---|---|
| 1 | DeepSeek SSE Token → HTTPX |
| 2 | FastAPI Runtime 解码、检查代次及事件 |
| 3 | SQLite events｜Event ID / Run ID / generation |
| 4 | React EventSource｜按事件序号恢复 |
| 5 | 普通生成暂停 → 重新生成新一代，不是 token 断点 |
| 6 | PDF 按页恢复是独立业务机制 |

## 15 · 人工审核与版本控制

![人工审核与版本控制](../images/architecture/implementation-v1/15.svg)

候选—确认两阶段业务提交，不是分布式 2PC。needs_review 不可直接应用；可以复制、继续优化、撤回。正式确认重新校验输入版本、证据和渲染计划。源码 rewrite.py、rewrite_pdf.py、resumes.py。

| 阶段 | 执行内容 |
|---|---|
| 1 | V0 原始 PDF｜不可变 |
| 2 | AI 原文 / 建议对比｜候选非正式数据 |
| 3 | 确认替换｜事务 + expected_version + section_hash |
| 4 | PDF 计划二次校验｜新版本内容与选区 |
| 5 | V1 正式版本｜原文件仍保留 |
| 6 | 撤销 → V2 新版本｜不是删除历史 |


### 业务示例
原文 V0：

1. 使用 FastAPI 开发接口。
2. 使用 SSE 进行消息传输。

候选：

1. 基于 FastAPI 完成接口开发。
2. 基于 SSE 实现消息传输。

确认 V1，撤销 V2；原始文件不变。

## 16 · 数据库核心对象

![数据库核心对象](../images/architecture/implementation-v1/16.svg)

sessions 是对话、runs 是独立业务执行；多任务可属于同一会话。artifacts 保存原始 BLOB、预览、blocks；nodes 记录诊断；commands 幂等；checkpoints 业务状态；events SSE；rewrite_runs 绑定选区、base_version、hash、指令；rewrite_suggestions 候选；resume_library 正式主体和当前版本；rewrite_versions 布局/选区快照，resume_versions 正文。

| 阶段 | 执行内容 |
|---|---|
| 1 | users → auth_sessions / local_credentials |
| 2 | users → sessions → messages / runs |
| 3 | runs → artifacts / upload_page_checkpoints |
| 4 | runs → nodes / checkpoints / events / commands / audit |
| 5 | rewrite_runs → rewrite_suggestions |
| 6 | rewrite_documents → resume_library → resume_versions / rewrite_versions |

## 17 · 已实现与待实现盘点

![已实现与待实现盘点](../images/architecture/implementation-v1/17.svg)

真实模型改写稳定性须独立实测，自动化夹具不代表模型效果。研发验收案例 RT-SCENE-01、RT-SCENE-BROWSER、RES-EVIDENCE-03、HOME-UPLOAD-BROWSER、UPLOAD-CHECKPOINT；本轮 RES-UNIT-04。

| 阶段 | 执行内容 |
|---|---|
| 1 | 已实现｜文档解析、用户隔离、PDF 分页断点 |
| 2 | 基础/部分｜Semantic Router、短期与长期记忆 |
| 3 | 已实现｜三节点 Graph、Prompt、SSE、人工确认、版本 |
| 4 | 待实现｜场景化模型参数、统一 Runtime、摘要压缩 |
| 5 | 待实现｜私有知识库、向量 RAG、MCP 中心 |
| 6 | 待实现｜多 Agent 协作与动态规划 |

## 18 · 面试口述架构

![面试口述架构](../images/architecture/implementation-v1/18.svg)

两分钟表达：行履是我独立开发的 AI 求职工作台，前端采用 React、TypeScript 和 Ant Design，后端采用 Python、FastAPI 和 SQLite。在文档层使用 PyMuPDF 分页解析，保留文本、字体、坐标和来源 ID，构建公司和项目业务切片。入口层通过结构化 Tag 和 Semantic Router 进行冲突检测，结合权限、幂等和资料版本绑定。运行时简历优化接入 LangGraph StateGraph，拆为准备、生成、校验发布三节点。使用版本化 Prompt、结构化 JSON、证据定位和事实审核约束生成；HTTPX 对接 DeepSeek，并持久化 SSE 事件。AI 只生成候选，人工确认才创建正式版本，支持冲突检查和撤销。模型负责语义与生成，程序负责边界、状态、校验与提交。

| 阶段 | 执行内容 |
|---|---|
| 1 | 项目背景｜AI 求职工作台，React + FastAPI + SQLite |
| 2 | 文档层｜PyMuPDF 位置溯源与业务切片 |
| 3 | 入口层｜Tag、语义冲突检测、幂等与版本 |
| 4 | 运行层｜LangGraph 三节点、Prompt 与证据审核 |
| 5 | 模型层｜HTTPX / DeepSeek / SSE 持久化 |
| 6 | 交付层｜候选 → 人工确认 → 版本及撤销 |

## 19 · 后续架构优先级

![后续架构优先级](../images/architecture/implementation-v1/19.svg)

投入权重为建议，不是开发完成百分比。先稳住现有链路，不急于新增 Node；每个节点说明输入、输出、状态、表、异常和为什么使用模型。

| 阶段 | 执行内容 |
|---|---|
| 1 | P0 25%｜真实模型稳定性与 Prompt / 审核 |
| 2 | P0 20%｜Agent Runtime 状态与恢复 |
| 3 | P0 20%｜Context Engineering / 资料与版本 |
| 4 | P1 15%｜Semantic Router 准确率评估 |
| 5 | P1 10%｜私有知识库与 RAG |
| 6 | P2 10%｜MCP Server 工具注册中心 |

## 变更记录

- 基线 5f772de：原文证据 ID 解析；模型温度未配置。
- 本轮 RES-UNIT-04：严格模式采用 unit_texts 对象数组，每项绑定 id 与 text；兼容旧 text+unit_ids。缺失明确 ID 保留原文、有限重试，仍需核对；未知/重复 ID 不放行。
- 本轮 HOME-ATTACHMENT-03：就绪附件整卡预览热区，删除为右上角外悬圆形按钮，更多操作独立；不改变数据库或鉴权。

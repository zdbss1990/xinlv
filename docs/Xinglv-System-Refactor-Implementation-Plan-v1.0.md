# Xinglv 现有系统与新架构重构总实施方案

| 项目 | 内容 |
|---|---|
| 文档版本 | v1.0 |
| 基线分支 | `workspace-integration` |
| 基线核对 | 2026-12-04 |
| 文档性质 | 现状盘点、目标边界、实施路线与验收门槛 |
| 适用对象 | PC 工作台、FastAPI 后端、SQLite、Chrome 扩展、Agent Runtime、RAG 与 SSE |
| 原则 | 保留可用业务能力；先补控制面和执行闭环，再扩展业务能力 |

> 本文是新的实施总控文档。它不把规划描述成实现，不以引入框架为目标，也不把既有 PRD 的业务边界改写成 Agent 自主决策。凡文档之间存在差异，先列为待决策项，由产品确认后更新契约。

---

## 0. 执行摘要

行履当前不是空项目。仓库已有可继续演进的本机单用户工作台、FastAPI 服务、SQLite 事务与持久化、上传处理、任务和节点记录、事件表、命令幂等、任务代次、SSE 相关实现、简历版本与 FTS5、PDF.js 预览，以及统一模型调用网关的初步代码。

但现有代码还不是完整的全场景 Agent Runtime。当前普通聊天仍是请求内同步执行的轻量路由和模型调用；简历选区改写、RAG、岗位连接器、对话任务实时 SSE 消费、通用 Worker 租约和崩溃恢复等能力，在验收记录中仍有未实现或待实测项。

因此重构策略是：

1. **不重写首页，不重写简历库，不推翻现有 SQLite 业务数据。**
2. 先把任务运行从请求内同步调用升级为持久化、可恢复、可观测的后端执行。
3. 将意图识别、资源解析、任务计划、能力权限和业务写入拆成清晰边界。
4. 先交付一个可靠的单 Agent + 固定工作流 + 受控工具体系；暂不引入 Supervisor/多 Agent 网络。
5. RAG 独立建设质量链路，不以“向量检索接通”作为完成标准。
6. 用户可见进度只由后端持久化事件和 SSE 投影驱动，禁止前端定时器伪造任务进度。
7. DeepSeek 作为当前默认模型配置目标，但连接是否成功必须以真实 API 请求结果为准。

## 1. 盘点依据与可信度

本次核对以 `workspace-integration` 分支的以下文件和代码为依据：

- `README.md`：工程目录、安装启动方式、测试命令、当前本机单进程部署假设。
- `docs/Acceptance.md`：H01–H08、F01–F19 验收状态及当前实施取舍。
- `docs/BossHelp-Agent-Engineering-Plan-v2.0.md`：产品业务边界、Agent/RAG 节点规划、任务状态、日志与 SSE 目标规格。
- `docs/BossHelp-Resume-Rewrite-Agent-Implementation.md`：简历改写 UI 四状态、模块绑定、建议应用、版本与幂等设计。
- `backend/app.py`、`backend/001.sql`、`backend/chat.py`、`backend/resumes.py`、`backend/model_gateway.py`、`backend/models.py`：后端实际代码入口。
- `xinglv-frontend/package.json`：前端技术栈与构建、测试命令。

状态标记：

- **已存在（代码）**：在当前分支可定位到代码，不代表所有边界都已生产验收。
- **已设计（文档）**：文档给出了规格，但当前实现尚未证明。
- **部分实现**：存在基础实现，但缺少闭环、并发、恢复、权限或真实外部联调。
- **未实现/待验证**：验收文档明确标注未实现，或没有真实验收证据。
- **本轮未核实**：当前检查未获得足够证据，不作推断。

## 2. 当前系统现状

### 2.1 已有技术底座

| 层 | 已有内容 | 判断 |
|---|---|---|
| PC 前端 | Vite、React 18、TypeScript、Tailwind；Ant Design、Radix UI；PDF.js；feature 目录结构 | 保留，不重做首页 |
| API | FastAPI 路由，上传、会话消息、模型状态与测试、简历保存等接口 | 保留，逐步收敛 API 契约 |
| 持久化 | SQLite、迁移脚本、事务、外键相关结构；会话、消息、运行、节点、事件、命令、检查点、审计、简历版本和索引 | 作为当前单机阶段权威存储 |
| 运行记录 | `runs`、`nodes`、`events`、`commands`、`checkpoints`；上传任务代次和命令幂等 | 已有基础，不等同于完整 Runtime |
| 文件与简历 | PDF/DOCX/TXT/Markdown 上传处理；PyMuPDF 文本块；PDF.js 预览；简历版本保存；FTS5 | 保留，补齐资源版本和模块级操作 |
| SSE | 验收文档记录了上传 SSE、跨进程真实 SSE 重放及部分任务事件基础 | 对话执行实时订阅与统一运行协议仍待补齐 |
| 模型 | OpenAI 兼容 Model Gateway；DeepSeek 默认 URL/模型配置；服务端本机环境变量读取；聊天与工具调用测试端点 | 接入代码存在；真实连通与业务功能仍须实测 |
| Chrome 扩展 | 独立 MV3 扩展目录 | 当前验收记录为本地侧栏/本地功能基线，真实招聘平台连接器未完成 |
| 测试 | Python unittest、HTTP smoke、前端 TypeScript build、前端 node test、扩展脚本语法检查 | 命令已在 README 定义；本轮未运行，不宣称通过 |

### 2.2 按产品场景划分的现状

| 场景 | 当前证据 | 目标处理 |
|---|---|---|
| 上传简历、预览、解析 | 已有上传、工件持久化、文本块和 PDF 预览；复杂扫描件/OCR仍待验证 | 保留现有链路，补资源版本、解析质量和页面级锚点 |
| 独立简历优化、分析看板 | 文档有产品设计；验收表中多项简历 Agent 链路待接 | 作为独立简历任务，不自动触发岗位搜索 |
| 对话引用本轮简历 | 当前聊天可绑定显式附件和 anchors，服务端校验会话归属及就绪状态 | 保留，升级为 Resource Resolver 与冻结版本引用 |
| 对话引用历史简历 | 当前证据不足以证明完整历史资源检索与多候选选择 | 新增历史资源解析、候选确认和版本绑定 |
| 简历模块改写与审核 | 有四状态 UI 设计和专门技术方案；验收记录显示链路待补 | 先实现单模块建议、验证、人工应用和版本冲突处理 |
| 最新岗位搜索 | 当前 `chat.py` 对岗位搜索返回连接器不可用；验收记录连接器未接 | 单独建设授权连接器和采集任务，不从上传简历隐式启动 |
| 插件安装与连接验证 | 扩展目录存在；真实招聘站点授权、数据回传尚未验收 | 设计连接器能力、授权状态和用户点击验证流程 |
| RAG 知识问答 | 当前聊天对知识库请求返回服务未接入；验收表标注未实现 | 单独建设检索、重排、证据、引用和评测链路 |
| SSE 运行展示 | 有运行事件和上传事件基础；对话同步等待响应、实时消费和恢复仍待做 | 建立统一 Run Event API 与 SSE 快照/重放协议 |
| 暂停、继续、停止 | 上传任务存在控制命令与代次机制；继续路径按验收记录仍可能从解析入口重跑 | 抽象通用任务控制，明确每种任务的可恢复边界 |
| Worker 崩溃恢复 | 验收记录指出租约和运行中进程崩溃恢复未验 | 新增 lease、heartbeat、回收、attempt 隔离 |
| 运行日志排障 | SQLite 已存部分节点和事件信息，README 提供 trace_id SQL 查询 | 扩展结构化诊断日志、节点执行明细、脱敏和查询入口 |

### 2.3 当前不可误判的事实

- 当前仓库 README 仍描述本机单用户、单进程、回环地址；公网部署前必须补鉴权、资源归属校验和独立 Worker。
- `chat.py` 中的路由仍有正则规则，模型调用仍在 HTTP 请求路径中同步发生；它不是完整的 Intent Router + Planner + Worker。
- `ModelGateway.status()` 中的 `connected` 不应被理解为已验证连通；状态接口与真实连接测试必须分开看。
- `test_model_gateway.py` 中的受控 HTTP 响应测试只能证明适配器请求/解析逻辑，不等于真实 DeepSeek 账号、额度、网络或 Function Calling 已验收。
- 当前普通聊天没有证据证明已经支持模型工具调用后的真实工具执行闭环。提供 tools 参数或解析 tool_calls 不等于工具执行安全体系完成。
- 文档中出现的租约、LangGraph checkpointer、RAG 指标、岗位连接器等内容，有一部分是目标设计，不得当作现有实现。

## 3. 目标架构与系统边界

### 3.1 目标分层图

```mermaid
flowchart TB
  U["用户 · PC 工作台 / Chrome 扩展"] --> API["API 接入层 · 会话 / 命令 / 权限"]
  API --> INT["意图理解与澄清 · Intent Router"]
  INT --> CTX["上下文与资源解析 · Context Resolver"]
  CTX --> PLAN["目标规划与计划验证 · Goal / Task Planner"]
  PLAN --> REG["能力注册表 · Capability / Tool Registry"]
  REG --> RT["Agent Runtime · Run / Task / Attempt / State"]
  RT --> DAG["固定工作流 / DAG 调度器"]
  DAG --> N["Node 执行 · Observe / Act / Verify"]
  N --> H["Harness · Schema / Policy / Evidence / Budget"]
  H --> MG["Model Gateway · 工作台配置模型 / DeepSeek"]
  H --> TOOLS["受控工具 · 文件 / RAG / Chrome 连接器"]
  N --> DOM["领域服务 · 简历 / 岗位 / 面试 / 学习"]
  DOM --> DB[("SQLite · 业务数据 / Event Store / Checkpoint")]
  RT --> DB
  API --> SSE["Run Snapshot + SSE Event Stream"]
  DB --> SSE
  SSE --> U
```

### 3.2 各层职责边界

| 层 | 负责 | 不负责 | 权威结果 |
|---|---|---|---|
| UI | 输入、附件选择、任务状态呈现、人工确认和结果查看 | 推断任务状态、模拟进度、决定权限 | 用户交互命令与展示状态 |
| API | 身份/会话校验、参数验证、幂等受理、返回快照和 SSE | 自主规划任务、直接拼接业务写入 | 已受理命令及运行查询 |
| Intent Router | 识别显式操作、主/次目标、是否需澄清 | 选择资源真实 ID、授权或写库 | 结构化意图候选 |
| Context Resolver | 解析当前附件、历史资源、版本和权限 | 让模型猜文件 ID 或绕过归属 | 已验证 Resource Binding |
| Planner | 提出任务 DAG、依赖、可并行节点和完成条件 | 自行授予工具权限、修改领域数据 | 待验证 Plan |
| Plan Validator / Policy | 检查任务能力、依赖、风险、预算和允许的工具 | 生成用户目标或伪造授权 | 可执行计划或拒绝原因 |
| Runtime / Scheduler | 持久化状态、分配 attempt、租约、checkpoint、恢复、取消 | 理解领域规则、直接决定简历事实 | Run/Task/Attempt/Node 状态 |
| Node / Harness | 调用模型或工具、校验 schema/证据/规则、预算 | 绕过领域服务写业务表 | 经过验证的候选产物 |
| Tool / Connector | 执行明确授权的窄能力 | 自主扩大权限、隐式操作外部账户 | 工具回执和证据引用 |
| Domain Service | 版本、业务约束、幂等写入、审批和审计 | 自由规划 Agent 任务 | 业务权威数据 |
| RAG | 召回、排序、证据提取、引用验证 | 用模型常识伪装检索结果 | 带来源和版本的证据集合 |
| Event/SSE | 持久事件投影、快照、重放、脱敏 | 把模型内部思考全文推给用户 | 单调事件序列与可见状态 |

### 3.3 资源解析原则

资源真实身份必须由数据库和服务端解析，模型只提供指代候选。

优先级：

1. 本轮用户显式选择的附件/简历版本。
2. 当前消息明确引用且会话归属校验通过的资源。
3. 用户明确要求的历史资源，经会话/用户范围检索后给出候选。
4. 仍有多个候选时发出 `resource_selection`，等待用户选择。
5. 不得用摘要、长期记忆或模型推测直接替用户选择某个历史版本。

每次 Run 冻结 `resource_id + version + content_hash + owner_scope + permission_revision`。恢复时重新检查权限和删除状态。历史会话资源读取需显式用户意图和访问策略，不允许跨用户或跨会话泄漏。

## 4. 意图分类和路由规则

| 用户动作/表达 | 主意图 | 是否启动 Agent Run | 关键边界 |
|---|---|---|---|
| 只上传简历 | `resume_import` | 启动导入处理，不启动岗位搜索 Agent | 上传不是搜索授权 |
| 优化已上传简历 | `resume_optimize` | 是 | 仅针对指定简历/模块；不自动保存正式版本 |
| 简历分析与评分 | `resume_analyze` | 是 | 生成分析产物，标明证据和评分口径 |
| “根据我之前的简历找最新岗位” | `job_discovery` | 是 | 先解析历史简历候选；有歧义先选择；岗位连接器另行授权 |
| 只问一个知识问题 | `knowledge_qa` 或 `general_qa` | 轻量问答任务 | 不创建多阶段业务 DAG，除非问题明确需要 |
| 简历找相关学习资料 | `learning_resource_search` | 是 | 简历作为背景证据；搜索范围和外部来源规则单独控制 |
| 简历与已选岗位匹配 | `job_match` | 是 | 必须绑定用户确认的岗位版本和简历版本 |
| 安装/连接 BOSS 插件 | `connector_setup` | 交互任务 | 提示用户安装；不能声称已安装，必须通过连接状态验证 |
| 多目标请求 | 多个 Goal | 计划组合 | 拆成独立 Task，依赖显式建图，能并行则并行 |
| “不要继续了” | `cancel_run` | 不创建新业务 Run | 发送控制命令，使当前执行代次失效 |

### 4.1 意图识别输出契约

```json
{
  "primary_intent": "job_discovery",
  "secondary_intents": [],
  "explicit_action": true,
  "confidence": 0.93,
  "ambiguities": [],
  "resource_mentions": [{"kind": "resume", "reference": "历史简历"}],
  "required_capabilities": ["resume.read", "job.search"],
  "needs_clarification": false
}
```

该结构是模型/规则的候选输出，不是授权。服务端必须验证 schema、允许的意图枚举、当前入口、资源引用和 capability policy。低置信、意图冲突或资源多候选进入人工澄清。显式页面操作优先于模型对自然语言的猜测。

## 5. 规划、DAG 与执行规则

### 5.1 规划流程

```mermaid
flowchart TD
  A["消息 / 显式页面操作"] --> B["意图候选 Intent Router"]
  B --> C{"目标明确？"}
  C -->|"否"| Q["澄清交互 · 不执行副作用"]
  C -->|"是"| D["Context Resolver 绑定资源和版本"]
  D --> E{"资源唯一且可访问？"}
  E -->|"否"| R["资源选择 / 访问拒绝"]
  E -->|"是"| F["Planner 生成 Goal 与 DAG"]
  F --> G["Plan Validator · 权限 / 依赖 / 风险 / 预算"]
  G -->|"拒绝"| X["返回原因与安全替代计划"]
  G -->|"通过"| H["Runtime 持久化计划并调度"]
  H --> I["执行 Node · 工具 / 模型"]
  I --> J["Verifier · 证据 / 业务规则 / 完成条件"]
  J -->|"可修复"| I
  J -->|"需人工"| K["持久化 Interaction · 释放 Worker"]
  J -->|"通过"| L["提交产物 / Event / END"]
  K -->|"用户响应"| H
```

### 5.2 计划和 DAG 约束

- 模型提出计划，服务端 Plan Validator 决定是否可执行。
- 每个 Task 必须绑定 capability、输入引用、版本、权限、预算、超时、重试策略和完成条件。
- 依赖图必须无环；每个依赖引用必须指向已定义 Task 输出。
- 只有输入资源互不冲突、工具限额允许、没有前置人工确认依赖的任务才可并行。
- 模型不得将“用户可能希望”转化为工具授权或写入命令。
- 计划版本冻结后，执行期间目标变化需生成新计划修订；已经产生副作用的 Task 不可简单删除，必须执行补偿或标记部分完成。
- MVP 不使用开放式多 Agent 自由委派。先用单 Runtime、固定图和受控节点；只有实测证明某类任务需要独立上下文/专业工具隔离时再引入子 Agent。

## 6. Agent 自检与验证层

Pydantic/JSON Schema 只验证数据形状，不代表 Agent 自检。每个节点按风险选择必要检查，避免无意义地重复调用模型。

| 检查 | 输入 | 执行者 | 失败处理 |
|---|---|---|---|
| Schema Validation | 模型/工具输出 | Pydantic / JSON Schema | 格式修复一次或失败 |
| Evidence Validation | 输出声明、证据引用、资源版本 | 确定性验证器 | 移除无依据声明、补检索或 needs_review |
| Business Rule Validation | 候选业务结果 | 领域服务规则 | 拒绝业务写入并返回原因码 |
| Critic / Self-Reflection | 高风险或复杂候选、原任务约束 | 同模型二次检查或独立 verifier | 定向修订一次；仍不通过转人工核对 |
| Completion Validation | Task 的完成条件、必需产物 | Runtime + 规则验证 | 不能因模型说“完成”就终止 |
| Run Completion | 全部必需 Task、失败/部分状态、产物引用 | Runtime | succeeded / partial / failed / cancelled |

推荐首版策略：

- 普通知识问答：schema + 引用验证；无证据则说明无法确认。
- 简历改写：结构验证 + 原文事实对照 + 目标模块/版本校验 + 用户确认应用。
- 岗位匹配：逐项证据验证 + 固定规则算分；不让模型直接决定最终数值。
- 外部平台动作：权限/授权/用户确认优先，模型自检不能替代人工授权。
- 独立 Critic 模型不是默认要求。先用规则、证据验证和同模型定向复核，评测证明有收益再加模型调用。

## 7. RAG 与检索质量路线

RAG 不是单一 Tool。至少分成四种调用方式：

1. 用户直接知识问答。
2. Agent 执行任务时的内部证据检索。
3. 简历、岗位、面试记录和知识资料的跨来源综合分析。
4. 历史资源与会话的资源检索（先解析资源身份，再按权限读取内容）。

目标链路：

```mermaid
flowchart LR
  Q["用户问题 / 子任务"] --> QU["查询理解与改写"]
  QU --> ACL["知识库路由 + 权限过滤"]
  ACL --> BM["BM25 关键词召回"]
  ACL --> VE["向量语义召回"]
  BM --> FU["融合 / 去重"]
  VE --> FU
  FU --> RR["Reranker 重排"]
  RR --> EV["证据抽取与覆盖判断"]
  EV -->|"证据不足"| AB["补充检索 / 澄清 / 正确拒答"]
  EV -->|"证据充分"| GEN["Grounded Generation"]
  GEN --> CV["引用验证与 Faithfulness 检查"]
  CV --> OUT["回答 + 来源引用"]
```

质量指标必须建立真实标注集后计算：Recall@K、Precision@K、MRR、NDCG、Faithfulness、Citation Precision、正确拒答率、延迟和 token 成本。先建问题—相关段落—证据标签评测集，再对比 FTS-only、BM25、向量、Hybrid、Reranker 各阶段收益。权限过滤必须在召回前生效。检索失败、索引过期、权限不符、证据不足分别返回不同原因码，不得把模型常识包装成检索结论。

初期不强制购买向量数据库或重排服务。先复用 SQLite FTS5 建基线；评估本地向量方案的召回提升和运维成本，再决定是否增加向量索引。

## 8. Human-in-the-Loop 与权限矩阵

| 交互类型 | 用途 | 典型场景 | 等待期间 |
|---|---|---|---|
| `clarification` 澄清 | 目标不清或多意图冲突 | “帮我处理简历”但不清楚优化还是分析 | 保存交互，释放 Worker |
| `resource_selection` 资源选择 | 历史资源存在多个候选 | 多份历史简历 | 保存候选引用，等待选择 |
| `authorization` 授权 | 连接外部平台或访问受限资源 | 安装并连接招聘插件 | 不执行连接器动作，等待授权回执 |
| `approval` 审批 | 高风险业务决策 | 发布、删除或正式应用特定业务变更 | 保存审批摘要、版本和过期时间 |
| `confirmation` 确认 | 用户明确同意一次操作 | 应用简历改写、加入待投 | 写入前再次校验版本 |
| `correction` 纠正 | 用户修正识别/证据错误 | 简历章节识别错误、职位匹配证据不符 | 记录修正并重新验证 |

低风险只读任务可自动执行；中风险数据加工可生成草稿但不能自动发布；资源歧义必须用户选择；高风险写入必须独立业务命令和确认；外部账户操作必须用户授权且遵循站点规则。模型置信度再高也不能代替权限和用户确认。

等待状态不占 Worker。用户响应需绑定 interaction_id、state_version、idempotency_key；拒绝后重新规划或终止。审批过期、资源版本变化、重复点击都必须被服务端拒绝或幂等回放。

## 9. Runtime、State 与状态机

### 9.1 核心实体

| 实体 | 职责 | 最小关键字段 |
|---|---|---|
| Run | 用户目标的一次执行 | run_id、session_id、goal、status、plan_version、state_version、trace_id |
| Task | 可独立调度的工作单元 | task_id、run_id、capability、depends_on、required、status |
| Attempt | 一次具体执行尝试 | attempt_id、task_id、attempt_no、lease_generation、started_at、ended_at |
| NodeExecution | 节点执行明细 | node_execution_id、node_key、input_ref、output_ref、status、reason_code、duration |
| Checkpoint | 可恢复状态快照 | run_id、graph_version、node_key、state_ref、state_version、created_at |
| Interaction | 等待用户的持久交互 | interaction_id、kind、payload_ref、status、expires_at |
| Approval | 对具体业务动作的批准 | approval_id、action_digest、resource_version、actor_ref、expires_at |
| Event | 可回放运行事件 | event_id、run_id、seq、event_type、payload_ref、created_at |
| Artifact | 任务产物 | artifact_id、run_id、type、resource_version、content_ref、verification_status |
| ExecutionLease | Worker 执行权 | task_id、worker_id、lease_generation、heartbeat_at、expires_at |

### 9.2 状态机

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running: Worker 领取并校验
  running --> waiting_input: 缺资料/需人工
  waiting_input --> queued: 用户响应已验证
  running --> paused: 安全检查点暂停
  paused --> queued: 用户继续
  running --> succeeded: 必需产物验证通过
  running --> partial: 部分目标完成且可交付
  running --> failed: 不可恢复失败
  queued --> cancelled: 执行前取消
  running --> cancelled: 代次失效并停止发布
  waiting_input --> cancelled: 用户取消/超时策略
  succeeded --> [*]
  partial --> [*]
  failed --> [*]
  cancelled --> [*]
```

终态只能由 Runtime 事务提交；模型不能直接写 status。所有状态迁移带 expected state_version。每个 Run 只能有一个终态。迟到 attempt 的写入由 lease_generation 和 state_version 拦截。Checkpoint 保存引用、版本和控制状态，不保存 API Key、原始 Cookie 或模型隐藏思考过程。

### 9.3 LangGraph 的位置

当前建议采用“行履 Runtime 拥有运行生命周期，LangGraph（如采用）负责固定图内节点编排”的边界：

- 行履 Runtime：Run/Task/Attempt、队列、Worker lease、预算、权限、业务状态、SSE、幂等、最终状态。
- LangGraph：State、Node、Edge、固定子图、Interrupt/Resume 和图内 checkpoint。
- Domain Service：资源权限、版本检查、人工确认、正式业务写入和审计。
- Harness：模型/工具调用前后的策略检查、Schema、Evidence、Budget 和输出验证。

是否正式引入 LangGraph，必须先做小型技术验证：同一 SQLite 部署下的重启恢复、节点重放、interrupt/resume、依赖兼容、checkpoint 清理、可观测性。验证不通过则使用自研固定 DAG 执行器；不得为了框架迁移改写现有业务服务。

## 10. 失败、恢复、停止和成本治理

### 10.1 错误分类

| 类别 | 示例 | 处理 |
|---|---|---|
| 模型 | 认证失败、限流、超时、空响应、工具调用格式错误 | 安全原因码；限次重试；未知计费结果不盲目重发 |
| 工具/连接器 | 断线、授权过期、目标站点拒绝 | 查回执；需重新授权时等待用户 |
| 资源 | 文件删除、版本变化、附件未就绪 | 重新解析资源；必要时用户选择，不自动换版本 |
| 证据 | 召回不足、引用不存在、来源过期 | 补检索、降级、needs_review 或 abstain |
| 业务 | 乐观锁冲突、重复写、状态不允许 | 事务拒绝，返回当前权威版本 |
| Runtime | Worker 崩溃、租约过期、事件发布失败 | 回收 lease、推进代次、从安全 checkpoint 恢复 |
| 用户控制 | 暂停、停止、拒绝、审批超时 | 释放 Worker、使旧代次失效、保存部分产物 |

### 10.2 重试规则

- 只读且幂等的请求可指数退避重试，设最大次数和总时限。
- 业务写入必须先用 operation_key/幂等键查回执，不得盲重放。
- 外部平台操作超时且结果未知，先查询状态或让用户确认，不重复执行。
- 模型请求结果未知时记录 `MODEL_OUTCOME_UNKNOWN`；根据服务商能力与预算决定是否重试。
- 资源版本、权限、审批过期等确定性失败不可自动重试。
- 每次重试产生新 attempt，保留前次节点记录和错误原因。

### 10.3 每 Run 的硬预算

首版默认值作为配置初值，需通过实际运行数据调整：

| 限制 | 初始上限 |
|---|---:|
| 规划迭代 | 2 |
| 模型调用 | 8 |
| 工具调用 | 20 |
| 自我修订 | 1 |
| 最大运行时长 | 10 分钟（等待用户时间不占 Worker 执行时长） |
| 最大并行 Task | 3 |
| 单 Task 重试 | 2 |
| token/费用预算 | 按工作台模型配置计量；不可计量时设置保守请求上限 |

结束条件：目标完成、可交付部分完成、用户停止、预算耗尽、安全阻断或不可恢复失败。任何循环都必须消耗规划/调用预算，不允许无限搜索、反思和重试。

## 11. 日志、事件和 SSE

### 11.1 三类数据分开存

1. **业务审计**：谁在何时确认/修改了哪个业务对象、期望版本和结果。
2. **运行事件与状态**：Run/Task/Attempt/Node 的状态变更、事件序号和可回放引用。
3. **诊断日志**：耗时、错误栈摘要、工具/模型耗时、输入输出引用、验证结果。敏感正文、Key、Cookie、模型隐藏思考不写入日志。

日志可以同时进入结构化 stdout（便于本机实时排查）和 SQLite（便于按 trace_id/run_id 查询）；数据库只保存必要字段、摘要和引用，不把整段简历或所有 prompt 原文复制进日志表。

### 11.2 SSE 事件建议

```json
{
  "event_id": "evt_000042",
  "run_id": "run_123",
  "seq": 42,
  "state_version": 7,
  "event_type": "node.finished",
  "node_key": "verify_resume_facts",
  "status": "ok",
  "reason_code": "EVIDENCE_VALIDATED",
  "message": "简历事实核对完成",
  "artifact_ref": null,
  "interaction_ref": null,
  "created_at": "2026-12-04T12:00:00Z"
}
```

建议接口：

- `POST /api/runs`：受理命令，返回 202 和 run_id/trace_id。
- `GET /api/runs/{run_id}`：读取权威快照。
- `GET /api/runs/{run_id}/events`：SSE 订阅，支持 Last-Event-ID/seq 重放。
- `POST /api/runs/{run_id}/commands`：pause/resume/stop/respond。
- `GET /api/interactions/{interaction_id}`：获取待处理交互。
- `POST /api/interactions/{interaction_id}/respond`：幂等提交人工响应。

具体路径需与现有上传 API 兼容评审，不能直接替换已有客户端仍在使用的路径。SSE 只投影持久化事件；前端刷新先取快照，再按 seq 补事件。断线重连不得重新触发模型调用。

## 12. 技术选型

| 技术 | 主要职责 | 当前建议 | 原因 |
|---|---|---|---|
| FastAPI | API 和领域服务入口 | 保留 | 已有实现，足以支撑当前单机阶段 |
| SQLite + FTS5 | 业务数据、事件、任务记录、关键词检索 | 保留并完善迁移/事务 | 当前单用户本机低成本；先补并发与恢复测试 |
| 自研 Runtime | Run/Task/Attempt/Lease/预算/事件 | 必须建设 | 这些是产品控制边界，不应交给模型或第三方托管 |
| LangGraph | 固定图的 State/Node/Edge/Interrupt/Checkpoint | 先 PoC，再决定 | 对复杂多阶段图有价值；不能取代 Runtime 和领域服务 |
| LangChain | 模型/工具适配便利层 | 非必需 | 现有 Model Gateway 已能统一 OpenAI 兼容调用；避免重复抽象 |
| Deep Agents | 开放式长程自主 Agent/子 Agent | 暂不引入 | 当前优先确定性、可审计和成本上限；自由委派增加控制复杂度 |
| MCP | 外部工具标准化接入 | 按需 Adapter | 不是 Agent Runtime；仅在多工具/外部系统互操作确有收益时使用 |
| Pydantic | 输入输出结构校验 | 保留/扩展 | 形状校验必需，但不等于事实或业务自检 |
| 本地向量检索 | 语义召回 | 先与 FTS5 做离线评测 | 不先引入托管服务；召回收益证明后再部署 |
| 独立队列/数据库 | 多 Worker、多设备、多用户 | 后续评估 | 当前 README 明确本机单进程；达到并发和部署需求再迁移 |

## 13. 分阶段实施顺序

### P0：稳定基线与真实联调

目标：明确当前代码可运行、测试可重复、模型真实可用。

1. 在 `workspace-integration` 运行 README 中全部后端、HTTP smoke、前端 build/test、扩展语法命令。
2. 修复现有失败，不叠加新 Agent 功能掩盖基础问题。
3. PDF 三页真实样本验收：每个视觉切片单页 bbox；跨页章节可逻辑关联但不可混合页面坐标；历史跨页数据有安全迁移路径。
4. DeepSeek 使用本机新 Key 做真实连通、普通聊天、简历改写链路和 Function Calling 真实请求；测试 Key 不进仓库、日志或截图。
5. 确认当前 UI 与业务功能回归，无全页重设计。

验收门槛：真实命令有输出记录；真实模型调用有脱敏 trace；PDF 选区跨页用例通过；未通过项明确阻塞，不标绿。

### P1：Runtime 控制面与 SSE 闭环

1. 定义统一 Run/Task/Attempt/NodeExecution/Interaction/Event 数据模型与迁移。
2. 将普通聊天和简历任务从请求内同步执行改为持久化受理 + Worker 执行。
3. 实现 lease、heartbeat、回收、attempt 隔离、generation/state_version。
4. 实现 checkpoint、安全恢复、暂停/继续/停止、迟到事件隔离。
5. 统一快照和 SSE Last-Event-ID 重放。
6. 建立 trace_id 查询、结构化日志、错误原因码和运行详情排障视图。

验收门槛：断线只重放不重跑；进程崩溃后可恢复；双击命令不重复副作用；停止后旧 attempt 不能发布；用户等待期间不占 Worker。

### P2：意图、资源、计划和人机交互

1. 建 Intent Router，显式操作优先；输出主/次意图、歧义、置信和澄清建议。
2. 建 Context Resolver，支持当前附件、当前会话和授权历史资源；冻结版本引用。
3. 建 Capability Registry 与 Tool Registry；每个能力声明权限、输入输出、风险、预算和超时。
4. 建 Planner/DAG Builder/Plan Validator；检查依赖无环、权限和并发上限。
5. 建 Interaction/Approval/Confirmation；用户选择与批准有过期、幂等和版本绑定。
6. 先落地单 Agent + 固定子图，不急于多 Agent。

验收门槛：只上传简历不触发岗位搜索；历史简历多候选必须选择；纯知识问题不启动岗位/简历工作流；多目标任务依赖正确；模型计划不能越权。

### P3：RAG 与业务能力逐步接入

推荐顺序：

1. RAG 基准集、权限过滤、FTS5 关键词召回、证据引用和正确拒答。
2. Hybrid Retrieval、Reranker、向量索引（由评测收益决定）。
3. 简历模块改写完整闭环：选区→引用→生成→验证→建议→人工应用→新版本。
4. 招聘插件连接验证、用户授权、岗位采集、去重与来源快照。
5. 岗位匹配、技能差距、学习资料、学习计划。
6. 面试准备、模拟面试、复盘和学习清单。
7. 多目标并行和更多子图；依据并发、上下文隔离和工具权限需求决定是否拆子 Agent。

验收门槛：每个场景均有端到端夹具、成功/部分/失败/取消路径、权限测试、重放测试、真实来源证据和 UI 回归。

## 14. P0 测试与验收清单

| 编号 | 测试 | 必须断言 |
|---|---|---|
| T01 | 后端单元测试 | 全量 unittest 通过，失败有明确用例 |
| T02 | HTTP Smoke | 上传、预览、消息、模型状态、事件查询符合契约 |
| T03 | 前端构建 | TypeScript 无错误，Vite build 成功 |
| T04 | 前端测试 | node test 全量通过 |
| T05 | 扩展语法 | background/panel 脚本可通过 node --check |
| T06 | PDF 三页切片 | 每个 regions 的 page 唯一；页面切换不会沿用错误 bbox；逻辑章节关联不合并视觉框 |
| T07 | PDF 历史数据 | 旧跨页 sections 不静默误用；迁移或重建后每个切片单页 |
| T08 | DeepSeek 真实连接 | 服务端实际收到并返回模型结果；记录模型、耗时、脱敏错误 |
| T09 | DeepSeek 普通聊天 | 从前端发起，消息持久化，后端真实模型回复可刷新恢复 |
| T10 | DeepSeek 简历改写 | 选中模块的原文/版本准确，模型只返回建议，不越权保存 |
| T11 | Function Calling | 真实返回 tool_calls；参数通过 schema；工具执行由服务端授权器决定 |
| T12 | Key 安全 | backend/.env 被忽略；Key 不出现在 API、日志、Git diff 和前端 bundle |
| T13 | SSE 重放 | Last-Event-ID 后只补缺失事件，不重新运行节点 |
| T14 | 命令幂等 | 重复请求只返回同一结果，不重复保存/发布 |
| T15 | 崩溃恢复 | Worker 中断后回收租约；迟到旧代次不能提交 |

## 15. 与现有文档的关系及冲突登记

本文件作为**实施总控文档**，不取代细节规格：

- `BossHelp-Agent-Engineering-Plan-v2.0.md`：保留为全场景业务与 Agent/RAG 详细设计来源。
- `BossHelp-Resume-Rewrite-Agent-Implementation.md`：保留为简历改写 UI、版本、建议和 API 细化规格。
- `Acceptance.md`：保留为已做/未做/阻塞的事实记录；每次实施后更新实际结果。
- 本文件：定义当前基线、重构边界、依赖顺序和验收门槛。

需要产品/架构确认的差异，不在本次静默裁决：

| 编号 | 差异 | 影响 | 处理要求 |
|---|---|---|---|
| C01 | 旧 Agent 方案提出 LangGraph SQLite checkpointer；当前仓库已有自建 checkpoints/events 表 | 两套状态可能重复，恢复责任不清 | P1 PoC 后决定 LangGraph checkpoint 与业务事件的映射，禁止双重权威 |
| C02 | 文档规划了单独 Worker/租约；README 当前声明单进程 BackgroundTasks | 当前实现无法直接宣称支持多 Worker/生产并发 | P1 先引入可控 Worker，按本机部署验收；扩容单独评估 |
| C03 | 旧文档的 RAG、向量索引、重排和指标是目标规格；验收表标注 RAG 未接 | 不能将文档设计当成已有能力 | P3 从标注集和 FTS 基线开始 |
| C04 | 旧简历改写文档允许跨页逻辑 section_id；PDF 视觉切片必须 page-scoped | 逻辑章节与 bbox 可能被混为一体 | API 明确分离 logical_section_id 与 page_slice_id；任何视觉 region 只属于一个 page |
| C05 | 首页/PRD 业务入口与 Agent 自然语言路由可能被混用 | 上传简历可能错误触发岗位搜索、简历优化可能自动保存 | 显式页面动作和业务领域命令优先；模型只提议意图，不能扩大动作 |
| C06 | Model Gateway 接入代码已存在，但真实 DeepSeek 验收未完成 | UI 状态可能被误读为连接成功 | 只有真实连接接口成功返回才标记 connected；测试结果需有时间戳与脱敏原因码 |

## 16. 交付和 Git 工作流

- 本项目当前实施基线和后续代码交付分支统一为 `workspace-integration`。
- 需求涉及的多个独立工作项仍可分多个 Commit，但未经用户明确要求，不擅自创建功能分支、PR 或更改目标分支。
- 文档变更独立 Commit；代码变更按可回滚、可验收的功能边界提交。
- 每次提交必须附：改动范围、未改范围、测试命令、实际结果、未完成项和风险。
- 不得将 Mock/patch 测试描述成真实模型或真实招聘平台验收。
- 不得提交 `.env`、API Key、Cookie、简历正文或用户隐私数据。
- 若当前分支在提交前发生变化，先重新读取最新 HEAD 并基于最新版本提交，不能覆盖用户更新。

---

**最终工程原则：先稳住已有业务，再建立统一 Runtime；先冻结资源和权限，再让模型规划；先验证证据，再允许交付；先有真实运行与恢复证据，再宣称 Agent 闭环完成。**

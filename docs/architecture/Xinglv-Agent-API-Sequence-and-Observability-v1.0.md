# Xinglv Agent API 接口、执行时序与运行日志体系设计

> 版本：v1.0  
> 上位文档：Xinglv-Agent-Architecture-Blueprint-v1.0.md  
> 数据模型依据：Xinglv-Agent-Runtime-ER-and-State-Model-v1.0.md  
> 状态：接口与可观测性设计稿 / 待 API 评审与技术验证  
> 核心原则：中文优先、英文术语辅助；后端状态为准；事件可回放；日志可排障；权限可审计。

---

## 阅读方式：中文优先，英文术语辅助

本文面向产品、前端、后端、Agent 工程和测试人员。接口字段与枚举保留英文，方便直接落地到代码；字段含义、时序、错误处理和排障方法均用中文解释。

### 本文要解决的问题

1. 前端如何创建、查看、暂停、恢复和停止一次 Agent 任务。
2. Runtime、Planner、Worker、Graph、Tool、领域服务之间如何协作。
3. 用户澄清、资源选择、授权和审批后，任务如何安全恢复。
4. SSE 如何推送后端真实执行状态，而不是前端定时器模拟进度。
5. 一次任务失败时，如何通过 Run ID、Task ID、Attempt ID、Trace ID 和结构化日志定位问题。
6. 如何把模型调用、工具调用、RAG 检索、Node 执行、人工交互和业务写入串成完整证据链。

### 常用术语对照

| 中文 | 英文 | 解释 |
|---|---|---|
| 接口契约 | API Contract | 前后端及服务之间约定的请求、响应和错误格式 |
| 执行时序 | Sequence | 一次操作中各服务发生调用的先后顺序 |
| 运行实例 | Run | 一次用户目标的完整执行生命周期 |
| 子任务 | Task | Run 内可独立调度和验收的工作单元 |
| 执行尝试 | Attempt | Task 的一次具体执行 |
| 节点执行 | Node Execution | Graph 内一个 Node 的运行记录 |
| 关联 ID | Correlation ID | 把同一次业务请求的相关日志关联起来 |
| 链路追踪 | Distributed Tracing | 跨服务追踪一次请求的调用链 |
| 结构化日志 | Structured Logging | 使用固定字段记录日志，便于检索和统计 |
| 事件回放 | Event Replay | 根据持久化事件恢复前端任务视图 |
| 服务端事件推送 | SSE | 后端向浏览器持续推送事件 |
| 脱敏 | Redaction | 防止日志泄露简历、令牌、密钥等敏感信息 |

---

# 1. 系统边界与调用关系

## 1.1 服务职责图

~~~mermaid
flowchart TB
  UI["前端工作台<br/>任务看板 / 对话 / 审批卡片"]
  API["API 接入层<br/>身份认证 / 参数校验 / 限流"]
  RUN["运行管理器<br/>创建 Run / 状态命令 / 查询"]
  PLAN["意图与规划服务<br/>意图识别 / 计划生成 / 计划校验"]
  SCHED["任务调度器<br/>依赖解析 / 并发控制 / Worker 分配"]
  WORKER["Worker 执行进程<br/>领取任务 / 心跳 / 执行"]
  GRAPH["Graph 执行适配器<br/>Node / Edge / Checkpoint"]
  MODEL["模型网关<br/>复用工作台模型配置"]
  TOOL["工具网关<br/>Schema / 权限 / 幂等 / 超时"]
  DOMAIN["领域服务<br/>简历 / 岗位 / 投递等业务规则"]
  HUMAN["人工决策服务<br/>澄清 / 选择 / 授权 / 审批"]
  DB["Runtime 数据库<br/>Run / Task / Attempt / 状态"]
  EVENT["事件存储与 Outbox<br/>状态事件 / 顺序号"]
  OBS["日志与追踪<br/>Logs / Metrics / Traces"]
  SSE["SSE 推送服务<br/>事件推送 / 断线续传"]

  UI --> API --> RUN
  RUN --> PLAN
  PLAN --> SCHED
  SCHED --> WORKER --> GRAPH
  GRAPH --> MODEL
  GRAPH --> TOOL --> DOMAIN
  GRAPH --> HUMAN
  RUN --> DB
  SCHED --> DB
  WORKER --> DB
  GRAPH --> DB
  RUN --> EVENT
  WORKER --> EVENT
  HUMAN --> EVENT
  EVENT --> SSE --> UI
  API --> OBS
  RUN --> OBS
  PLAN --> OBS
  WORKER --> OBS
  GRAPH --> OBS
  TOOL --> OBS
  DOMAIN --> OBS
  HUMAN --> OBS
~~~

### 职责边界

| 组件 | 负责 | 不负责 |
|---|---|---|
| 前端工作台 | 展示状态、提交命令、显示交互卡片和产物 | 不推断任务真实进度，不自行决定 Run 成功 |
| API 接入层 | 身份认证、租户隔离、输入校验、限流 | 不执行长时间 Agent 任务 |
| Run Manager | Run 生命周期、命令校验、状态汇总 | 不替代领域服务写业务数据 |
| Planner | 识别目标、提出候选计划 | 不拥有最终调度权和权限裁决权 |
| Plan Validator | 校验能力、依赖、风险、预算和权限前置条件 | 不执行 Task |
| Scheduler | 按依赖和并发策略分配 Task | 不生成业务结论 |
| Worker | 执行已领取 Task、续租、上报结果 | 不越权执行未授权动作 |
| Graph Adapter | 管理 Node / Edge / Graph Checkpoint | 不管理 Run 的完整生命周期 |
| Tool Gateway | 工具参数、权限、幂等、超时、调用记录 | 不绕过领域规则直接写业务库 |
| Domain Service | 执行受控业务规则和业务数据变更 | 不负责模型推理 |
| Event Store | 保存有序、可回放的运行事件 | 不承载任意调试文本日志 |
| Observability | 日志、指标、调用链和排障信息 | 不作为业务状态权威来源 |
| SSE Service | 把持久化事件推送给客户端 | 不生成或伪造任务状态 |

---

# 2. API 设计约定

## 2.1 基础规范

- 基础路径建议：/api/v1/agent
- 数据格式：JSON，字符集 UTF-8。
- 时间格式：ISO 8601 UTC，例如 2026-12-04T08:30:00Z。
- ID：UUID 或系统统一的不可预测 ID。
- 所有用户可见资源必须校验 tenant_id 与 owner_user_id。
- 所有状态变更使用命令接口，不允许客户端任意 PATCH 状态字段。
- 创建 Run、用户响应、审批和外部副作用命令必须支持幂等键。
- 所有写接口返回 request_id，响应头返回 X-Request-ID。
- API 版本通过路径管理；事件 Schema 单独带 event_version。
- 大文件通过文件服务上传，Run API 只接收已授权的 resource_ref，不直接接收超大文件正文。

## 2.2 通用请求头

| Header | 必需 | 用途 |
|---|---:|---|
| Authorization | 是 | 用户或服务身份凭证 |
| X-Request-ID | 建议 | 客户端请求唯一标识；未提供时服务端生成 |
| Idempotency-Key | 写操作必需 | 防止重试造成重复创建或重复副作用 |
| X-Client-Version | 建议 | 记录前端版本，辅助兼容性排查 |
| Traceparent | 可选 | W3C Trace Context，跨服务传递追踪上下文 |
| X-Correlation-ID | 可选 | 业务关联 ID；服务端校验格式后接受或重新生成 |

不要把 access token、API Key、Cookie 或完整 Authorization Header 写入日志。

## 2.3 通用响应格式

成功响应：

~~~json
{
  "request_id": "req_01J...",
  "data": {},
  "meta": {
    "timestamp": "2026-12-04T08:30:00Z",
    "api_version": "v1"
  }
}
~~~

错误响应：

~~~json
{
  "request_id": "req_01J...",
  "error": {
    "code": "AGENT_RESOURCE_AMBIGUOUS",
    "message": "找到多份可能匹配的简历，请选择一份。",
    "retryable": false,
    "details": {
      "interaction_id": "int_01J..."
    }
  },
  "meta": {
    "timestamp": "2026-12-04T08:30:00Z"
  }
}
~~~

错误 message 面向用户；details 面向前端或开发排查。不得把堆栈、SQL、密钥或内部提示词返回给浏览器。

## 2.4 分页与游标

普通列表使用 cursor 分页：

~~~json
{
  "data": [],
  "page": {
    "next_cursor": "eyJ...",
    "has_more": true
  }
}
~~~

事件列表使用单调递增的 Run 内 sequence 游标，不使用时间戳作为唯一游标。时间戳可能相同，且不同机器时钟可能存在偏差。

---

# 3. 核心 API 清单

以下是建议接口契约，不代表当前仓库已经实现。最终 URL、鉴权中间件和字段必须经过接口评审后冻结。

## 3.1 Run 与任务

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | /runs | 创建一次 Agent 运行 |
| GET | /runs/{run_id} | 查询 Run 汇总状态 |
| GET | /runs/{run_id}/tasks | 查询任务树、依赖和状态 |
| GET | /runs/{run_id}/artifacts | 查询已交付产物 |
| POST | /runs/{run_id}/pause | 请求暂停 |
| POST | /runs/{run_id}/resume | 请求恢复 |
| POST | /runs/{run_id}/cancel | 请求停止 |
| POST | /runs/{run_id}/replan | 用户改变目标后请求重新规划 |
| GET | /runs/{run_id}/events | 按 sequence 查询事件 |
| GET | /runs/{run_id}/stream | SSE 实时事件流 |
| GET | /runs/{run_id}/debug-bundle | 导出排障摘要，受权限控制 |

## 3.2 人机交互

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | /runs/{run_id}/interactions | 查询待处理交互 |
| POST | /interactions/{interaction_id}/respond | 回答澄清、资源选择或补充资料 |
| GET | /runs/{run_id}/approvals | 查询审批记录 |
| POST | /approvals/{approval_id}/decide | 批准或拒绝明确动作 |

## 3.3 诊断与观测

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | /runs/{run_id}/timeline | 按时间和因果关系查看执行时间线 |
| GET | /runs/{run_id}/logs | 查询该 Run 的结构化日志 |
| GET | /runs/{run_id}/traces | 查询关联 Trace 摘要 |
| GET | /tasks/{task_id}/attempts | 查看 Task 的所有执行尝试 |
| GET | /attempts/{attempt_id}/nodes | 查看该次 Attempt 的 Node 执行记录 |

诊断接口必须执行与 Run 查询相同的租户和所有权检查。开发人员排障权限应通过独立的运维角色授权并记录审计，不允许通过猜测 ID 访问其他用户日志。

---

# 4. 创建 Run 接口契约

## 4.1 请求示例

~~~json
{
  "session_id": "ses_01J...",
  "user_message": "根据我之前的简历找最新岗位，并分析技能差距，最后制定学习计划。",
  "input_resources": [
    {
      "resource_ref": "resume_01J...",
      "resource_type": "resume",
      "version": "v7"
    }
  ],
  "execution_options": {
    "allow_parallel": true,
    "require_confirmation_for_external_actions": true
  },
  "budget": {
    "max_model_calls": 24,
    "max_tool_calls": 30,
    "max_planning_iterations": 4,
    "max_reflection_calls": 3,
    "max_duration_seconds": 1800,
    "max_concurrency": 3
  },
  "client_context": {
    "source": "chat",
    "client_version": "web-1.0.0"
  }
}
~~~

说明：

- user_message 是本次用户明确提出的目标。
- input_resources 只传资源引用和版本，不相信模型自行提供的资源 ID。
- 服务端必须重新校验资源归属、权限、存在性和版本。
- 预算是用户或产品允许的上限；服务端可以按策略进一步收紧，不允许客户端扩大系统硬上限。
- 用户只是上传简历而没有提出处理目标时，不应由此请求自动创建岗位搜索目标。

## 4.2 响应示例

~~~json
{
  "request_id": "req_01J...",
  "data": {
    "run_id": "run_01J...",
    "status": "QUEUED",
    "plan_status": "PENDING_VALIDATION",
    "event_cursor": 1,
    "created_at": "2026-12-04T08:30:00Z",
    "links": {
      "self": "/api/v1/agent/runs/run_01J...",
      "events": "/api/v1/agent/runs/run_01J.../events",
      "stream": "/api/v1/agent/runs/run_01J.../stream"
    }
  }
}
~~~

创建接口只表示 Run 已被接收，不表示规划或执行已经成功。前端应先显示“已接收 / 正在规划”，随后依据后端事件更新状态。

---

# 5. 六条关键执行时序

## 时序一：创建 Run、识别意图并启动 DAG

~~~mermaid
sequenceDiagram
  autonumber
  participant U as 用户
  participant FE as 前端工作台
  participant API as API 接入层
  participant RM as 运行管理器
  participant IR as 意图与上下文服务
  participant PV as 计划校验器
  participant DB as Runtime 数据库
  participant SCH as 调度器
  participant W as Worker
  participant ES as 事件存储

  U->>FE: 提交目标和附件引用
  FE->>API: POST /runs + 幂等键
  API->>RM: 身份 / 租户 / 参数校验
  RM->>DB: 创建 Run 初始记录
  RM->>ES: 写入 RUN_CREATED 事件
  RM-->>FE: 返回 run_id 和事件游标
  RM->>IR: 识别意图并解析资源
  IR-->>RM: 主目标 / 次目标 / 资源绑定候选
  RM->>PV: 提交候选计划
  PV-->>RM: 通过 / 拒绝 / 需要澄清
  RM->>DB: 保存计划版本和 Task
  RM->>ES: 写入 PLAN_VALIDATED
  RM->>SCH: 提交可调度任务
  SCH->>W: 领取 READY Task
  W->>DB: 创建 Attempt 和执行租约
  W->>ES: 写入 TASK_STARTED
  ES-->>FE: SSE 推送真实事件
~~~

关键规则：

1. Run 创建成功和 Task 执行成功是两个不同结果。
2. 计划未通过校验不得进入调度。
3. 事件写入与状态更新应在同一事务内通过 Outbox 保证一致。
4. Worker 必须领取带租约的 Task，不能由前端直接启动 Worker。
5. 同一 Idempotency-Key + 相同请求摘要返回原 Run；同键不同请求摘要返回冲突错误。

## 时序二：Worker 执行 Node、调用模型和工具

~~~mermaid
sequenceDiagram
  autonumber
  participant W as Worker
  participant GA as Graph 执行适配器
  participant MG as 模型网关
  participant TG as 工具网关
  participant DS as 领域服务
  participant DB as Runtime 数据库
  participant LOG as 日志与追踪
  participant ES as 事件存储

  W->>GA: 执行 Task / Graph
  GA->>DB: 读取 State 与 Checkpoint
  GA->>LOG: 记录 Node 开始与 Trace Span
  GA->>MG: 模型请求 + 结构化输出约束
  MG-->>GA: 模型响应 / Tool Call
  GA->>TG: 提交 Tool 请求
  TG->>TG: Schema / 权限 / 风险 / 幂等检查
  TG->>DS: 调用领域服务
  DS-->>TG: 业务结果 / 业务错误
  TG-->>GA: Tool 结果与执行回执
  GA->>GA: Schema / Evidence / Business 验证
  GA->>DB: 保存 Node 结果与 Checkpoint
  GA->>ES: 写入 NODE_SUCCEEDED 或 NODE_FAILED
  GA->>LOG: 记录结束耗时 / Token / 错误分类
  GA-->>W: 返回 Task 阶段结果
~~~

关键规则：

- 模型响应不能直接作为业务写入结果。
- Tool Gateway 必须在调用前执行权限和风险检查。
- 领域服务负责最终业务规则校验。
- 每个模型和工具调用都应有独立 call_id，并关联 run_id、task_id、attempt_id、node_execution_id、trace_id。
- 记录输入输出摘要和内容哈希；默认不记录完整简历、提示词、密钥或个人隐私全文。

## 时序三：等待用户澄清、资源选择或审批后恢复

~~~mermaid
sequenceDiagram
  autonumber
  participant W as Worker
  participant RM as 运行管理器
  participant HG as 人工决策服务
  participant DB as Runtime 数据库
  participant ES as 事件存储
  participant FE as 前端工作台
  participant SCH as 调度器

  W->>RM: 报告需要用户决策
  RM->>HG: 创建 Interaction / Approval
  HG->>DB: 持久化问题、选项、动作摘要和过期时间
  RM->>DB: Run 转为 WAITING_INPUT 或 WAITING_APPROVAL
  RM->>ES: 写入 HUMAN_INPUT_REQUIRED
  ES-->>FE: SSE 推送交互卡片
  Note over W: Worker 释放执行槽位，不占用线程等待用户
  FE->>HG: 用户提交选择 / 批准 / 拒绝
  HG->>HG: 校验用户身份、交互状态和有效期
  HG->>DB: 原子记录用户决策
  HG->>RM: 通知 Run 可恢复
  RM->>RM: 重新检查权限、资源版本和风险策略
  RM->>DB: 写入恢复命令和新事件
  RM->>SCH: 重新排队
  SCH->>W: 新 Worker 领取任务
~~~

关键规则：

- 人工等待期间释放 Worker，不允许一个 Worker 长时间阻塞等待用户。
- 用户重复点击只能有一次成功状态转换。
- 审批批准不等于永久授权；恢复时必须再次检查权限、资源版本和动作摘要。
- 用户拒绝后，Runtime 按策略终止该动作、重新规划或交付部分结果。
- 交互过期后不得接受迟到批准。

## 时序四：暂停、继续和停止任务

~~~mermaid
sequenceDiagram
  autonumber
  participant U as 用户
  participant FE as 前端
  participant API as API
  participant RM as 运行管理器
  participant SCH as 调度器
  participant W as Worker
  participant DB as 数据库
  participant ES as 事件存储

  U->>FE: 点击暂停 / 继续 / 停止
  FE->>API: POST 对应 Run 命令
  API->>RM: 校验权限 / 当前状态 / 幂等键
  RM->>DB: 记录命令和状态版本
  RM->>ES: 写入 RUN_PAUSE_REQUESTED / RUN_CANCEL_REQUESTED
  RM->>SCH: 阻止新 Task 领取或恢复调度
  SCH->>W: 发送协作式取消 / 暂停信号
  W->>W: 在安全检查点停止推进
  W->>DB: 保存结果、Checkpoint 或取消结果
  W->>ES: 写入 TASK_PAUSED / TASK_CANCELLED
  RM->>DB: 汇总 Run 最终状态
  RM->>ES: 写入 RUN_PAUSED / RUN_CANCELLED
  ES-->>FE: SSE 推送最终状态
~~~

停止语义：

- 暂停：保留任务，可在校验后恢复。
- 停止：请求终止 Run，阻止新任务；正在执行的外部操作需要查询回执或补偿。
- 浏览器关闭、SSE 断开、页面切换不等于暂停或停止。
- 不能保证所有外部系统都支持即时取消；必须显示“停止请求中”，直到后端确认收敛。

## 时序五：SSE 断线重连与事件补齐

~~~mermaid
sequenceDiagram
  autonumber
  participant FE as 前端工作台
  participant SSE as SSE 服务
  participant ES as 事件存储
  participant DB as Runtime 数据库

  FE->>SSE: GET /stream + Last-Event-ID
  SSE->>ES: 查询 sequence 大于游标的事件
  ES-->>SSE: 按 sequence 排序的事件批次
  SSE-->>FE: 依次推送事件
  Note over FE,SSE: 网络中断
  FE->>SSE: 自动重连 + Last-Event-ID
  SSE->>ES: 再次查询游标之后的事件
  ES-->>SSE: 返回缺失事件
  SSE-->>FE: 补发事件
  FE->>FE: 按 event_id 去重并按 sequence 更新视图
  FE->>DB: 必要时重新查询 Run 快照
~~~

建议事件格式：

~~~text
id: 104
event: task.progress
data: {"event_id":"evt_01J","event_version":1,"run_id":"run_01J","task_id":"task_01J","sequence":104,"occurred_at":"2026-12-04T08:31:00Z","payload":{"stage":"VERIFY","message":"正在验证岗位匹配结果"}}

~~~

SSE 规则：

1. 每个 Run 的 sequence 单调递增。
2. event_id 全局唯一，sequence 在 Run 内有序。
3. 客户端用 Last-Event-ID 或显式 cursor 续传。
4. 客户端按 event_id 去重，按 sequence 检测缺口。
5. 事件过期或游标过旧时，服务端返回 snapshot_required，前端重新拉取 Run / Task 快照。
6. SSE 是事件投影，不是唯一状态存储；真实状态始终在后端数据库。
7. 心跳只用于维持连接，不得作为任务进度事件。

## 时序六：Worker 崩溃、租约过期与安全恢复

~~~mermaid
sequenceDiagram
  autonumber
  participant W1 as 原 Worker
  participant DB as Runtime 数据库
  participant RP as 租约回收器
  participant SCH as 调度器
  participant W2 as 新 Worker
  participant TOOL as 工具 / 外部平台
  participant ES as 事件存储

  W1->>DB: 领取 Task，获得 Attempt 和 Lease
  W1->>TOOL: 发起外部动作
  Note over W1: Worker 崩溃或网络中断
  RP->>DB: 检测 Lease 过期
  RP->>DB: 将旧 Attempt 标记 ABANDONED
  RP->>ES: 写入 WORKER_LEASE_EXPIRED
  SCH->>DB: 检查幂等记录与外部回执
  SCH->>TOOL: 查询动作是否已成功（若支持）
  TOOL-->>SCH: 已成功 / 未执行 / 结果未知
  alt 已成功
    SCH->>DB: 记录回执并完成幂等结果
  else 确认未执行
    SCH->>W2: 创建新 Attempt 并重新调度
  else 结果未知
    SCH->>DB: 标记 UNKNOWN，阻断自动重放
    SCH->>ES: 写入 MANUAL_RECONCILIATION_REQUIRED
  end
~~~

核心原则：租约过期只证明旧 Worker 不再拥有执行权，不证明外部动作没有发生。结果未知时先查回执，不得盲目重试。

---

# 6. SSE 事件协议

## 6.1 事件信封（Event Envelope）

每条事件使用统一信封：

~~~json
{
  "event_id": "evt_01J...",
  "event_version": 1,
  "event_type": "task.started",
  "run_id": "run_01J...",
  "goal_id": "goal_01J...",
  "task_id": "task_01J...",
  "attempt_id": "att_01J...",
  "node_execution_id": null,
  "sequence": 104,
  "occurred_at": "2026-12-04T08:31:00Z",
  "producer": "runtime.scheduler",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "payload": {
    "task_name": "岗位搜索",
    "status": "RUNNING"
  }
}
~~~

字段说明：

| 字段 | 中文含义 | 规则 |
|---|---|---|
| event_id | 事件唯一 ID | 全局唯一，客户端去重 |
| event_version | 事件结构版本 | 用于协议演进 |
| event_type | 事件类型 | 使用稳定的命名空间 |
| run_id | 运行实例 ID | 必填 |
| goal_id | 目标 ID | 可选 |
| task_id | 子任务 ID | 可选 |
| attempt_id | 执行尝试 ID | 可选 |
| node_execution_id | 节点执行 ID | 可选 |
| sequence | Run 内事件序号 | 单调递增 |
| occurred_at | 事件发生时间 | UTC |
| producer | 事件生产者 | 服务或组件标识 |
| trace_id | 链路追踪 ID | 关联日志和 Trace |
| payload | 事件业务内容 | 按 event_type 定义 Schema |

## 6.2 事件分类

| 事件类型 | 中文说明 | 前端行为 |
|---|---|---|
| run.created | 任务已创建 | 创建任务卡片 |
| run.planning_started | 开始理解目标和规划 | 显示“正在规划” |
| run.plan_validated | 计划校验完成 | 展示任务计划 |
| run.waiting_input | 等待用户补充信息 | 展示澄清卡片 |
| run.waiting_approval | 等待用户审批 | 展示审批卡片 |
| run.paused | 任务已暂停 | 显示暂停状态 |
| run.resumed | 任务已恢复 | 恢复任务展示 |
| run.succeeded | 任务成功 | 展示最终结果 |
| run.partial | 部分完成 | 展示成功与未完成部分 |
| run.failed | 任务失败 | 展示可理解错误和排障入口 |
| run.cancelled | 任务已取消 | 显示已停止 |
| task.ready | 子任务已满足依赖 | 更新任务树 |
| task.started | 子任务开始执行 | 显示真实开始状态 |
| task.progress | 阶段性进展 | 更新当前阶段说明 |
| task.waiting | 子任务等待用户或外部条件 | 展示等待原因 |
| task.succeeded | 子任务完成 | 标记完成 |
| task.failed | 子任务失败 | 展示错误摘要 |
| node.started | 工作流节点开始 | 可选展开执行详情 |
| node.completed | 工作流节点完成 | 可选展示输出摘要 |
| tool.started | 工具调用开始 | 展示工具名称和状态 |
| tool.completed | 工具调用完成 | 展示安全摘要 |
| tool.failed | 工具调用失败 | 展示错误分类 |
| artifact.created | 产物已生成 | 展示产物入口 |
| artifact.verified | 产物验证通过 | 标记可交付 |
| artifact.published | 产物已交付 | 展示最终产物 |
| budget.warning | 预算接近上限 | 展示成本提醒 |
| budget.exhausted | 预算耗尽 | 展示停止原因 |
| recovery.started | 开始故障恢复 | 展示恢复状态 |
| recovery.completed | 恢复完成 | 更新任务状态 |

事件必须描述已发生且已持久化的事实。模型“准备调用工具”的意向不能伪装成 tool.started；只有工具网关真正接受调用后才发布该事件。

## 6.3 前端如何显示 Agent 过程

建议将展示内容分为四层：

1. Run 总状态：规划中、执行中、等待用户、部分完成、成功、失败、已取消。
2. Task 任务树：每个子任务的状态、依赖和执行顺序。
3. 当前执行阶段：理解、检索、工具执行、验证、等待人工决策等。
4. 可展开的诊断详情：Node、Tool、错误摘要、耗时和关联 ID。

不要把模型内部思维链（Chain of Thought）当作过程日志展示。前端应显示可审计的执行摘要、工具动作、证据引用、状态变化和验证结论，不暴露模型私有推理内容。

---

# 7. 运行日志体系：让每次任务都能定位问题

## 7.1 日志体系设计目标

日志不是把所有文本打印出来，而是要回答以下排障问题：

- 用户当时提交了什么目标？（敏感内容只保留受控摘要或哈希）
- 系统识别成了什么意图？
- 绑定了哪份简历、岗位或知识资源的哪个版本？
- Planner 生成了哪个计划版本？计划校验为什么通过或失败？
- 哪个 Worker 执行了哪个 Task / Attempt？
- 执行到了哪个 Node？
- 调用了哪个模型、哪个 Tool、哪个 RAG 检索器？
- 模型和工具耗时多少、Token 使用多少、是否超时？
- 哪一步失败、错误码是什么、是否可重试？
- 是否发生人工确认？用户作出了什么决策？
- Checkpoint 保存在哪里？恢复从哪个版本开始？
- 最终产物由哪些证据支持？为什么判定完成或部分完成？

## 7.2 必须区分的四类数据

| 类型 | 主要用途 | 是否作为业务事实 | 示例 |
|---|---|---:|---|
| 业务状态（State） | 当前 Run / Task 状态 | 是，权威数据 | Run = RUNNING |
| 运行事件（Event） | 状态变化、前端回放、审计 | 是，已发生的业务事件 | task.started |
| 诊断日志（Log） | 排查组件内部发生了什么 | 否，辅助诊断 | 模型请求超时 12 秒 |
| 链路追踪（Trace） | 跨服务调用耗时和父子关系 | 否，性能诊断 | API → Planner → Model Gateway |

指标（Metrics）是第五类：用于统计数量、成功率、延迟和资源消耗，不存放每次调用的完整细节。

**禁止把日志当状态库，也禁止把 SSE 事件当完整调试日志。**

## 7.3 统一日志字段规范

所有服务的日志采用 JSON 结构化输出。建议公共字段：

| 字段 | 中文说明 | 示例 |
|---|---|---|
| timestamp | 日志时间 | 2026-12-04T08:31:00.123Z |
| level | 日志等级 | INFO / WARN / ERROR |
| service | 服务名称 | agent-worker |
| environment | 环境 | dev / staging / prod |
| version | 服务版本 | 1.3.0 |
| message | 简短说明 | tool execution failed |
| request_id | API 请求 ID | req_01J |
| correlation_id | 业务关联 ID | corr_01J |
| trace_id | 链路追踪 ID | 4bf92f... |
| span_id | 当前调用片段 ID | 00f067... |
| session_id | 会话 ID | ses_01J |
| run_id | 运行实例 ID | run_01J |
| goal_id | 目标 ID | goal_01J |
| task_id | 子任务 ID | task_01J |
| attempt_id | 执行尝试 ID | att_01J |
| node_execution_id | 节点执行 ID | node_01J |
| call_id | 模型 / 工具调用 ID | call_01J |
| component | 组件 | planner / rag / tool_gateway |
| operation | 操作 | retrieve_documents |
| status | 操作结果 | started / succeeded / failed |
| duration_ms | 耗时毫秒 | 1240 |
| error_code | 稳定错误码 | MODEL_TIMEOUT |
| retryable | 是否可重试 | true |
| attempt_no | 当前尝试次数 | 2 |

每条日志至少包含 timestamp、level、service、environment、message、request_id 或 trace_id。执行链路日志必须尽可能带 run_id、task_id、attempt_id 和 node_execution_id。

## 7.4 日志等级

| 等级 | 使用场景 | 示例 |
|---|---|---|
| DEBUG | 开发环境的细节诊断 | DAG 节点入参字段结构（不含敏感正文） |
| INFO | 正常生命周期节点 | Run 创建、Task 开始、Checkpoint 保存 |
| WARN | 可恢复异常或策略提醒 | 模型重试、RAG 召回偏低、预算接近上限 |
| ERROR | 单次操作失败，需要排查 | Tool 调用失败、Node 验证未通过 |
| FATAL | 服务或关键一致性机制无法继续工作 | 数据库不可用、事件序号一致性故障 |

生产环境默认 INFO；DEBUG 通过受控采样或短时诊断开关启用，必须设置过期时间和访问权限。

## 7.5 必须记录的生命周期日志点

| 阶段 | 关键日志事件 | 必须记录的字段 |
|---|---|---|
| 请求入口 | request.received | request_id、user_id 的内部不可逆标识、session_id |
| 意图识别 | intent.completed | 主意图、次意图、路由类型、置信度区间、耗时 |
| 资源解析 | context.resolved | resource_ref、resource_type、version、解析结果 |
| 计划生成 | planner.completed | plan_version、goal_count、task_count、规划耗时 |
| 计划校验 | plan.validation | 校验通过与否、规则 ID、拒绝原因 |
| 任务调度 | task.claimed | task_id、worker_id、lease_id、queue_wait_ms |
| Node 执行 | node.started / node.completed | node_name、node_version、输入输出摘要哈希、duration_ms |
| 模型调用 | model.call | provider、model、operation、latency、token_usage、finish_reason |
| Tool 调用 | tool.call | tool_name、tool_version、参数摘要哈希、幂等键摘要、外部回执引用 |
| RAG 检索 | rag.retrieve | query_hash、知识库、过滤条件摘要、候选数、top_k、rerank 耗时 |
| 验证 | verifier.completed | verifier_type、pass/fail、证据数量、失败规则 |
| 人工交互 | interaction.created / responded | interaction_id、类型、等待时长、决策结果 |
| Checkpoint | checkpoint.saved / restored | checkpoint_id、graph_version、state_schema_version、checksum |
| 恢复 | recovery.started / completed | 原 Attempt、新 Attempt、恢复原因、幂等核验结果 |
| 产物 | artifact.created / verified | artifact_id、version、hash、evidence_count |
| 结束 | run.completed | 最终状态、总耗时、Task 汇总、预算汇总 |

## 7.6 模型调用日志

每次模型调用记录：

- provider_id、model_id、model_route（模型用途路由）。
- call_id、run_id、task_id、attempt_id、node_execution_id。
- operation：intent_parse / planning / generation / reflection / rerank 等。
- request_schema_version、response_schema_version。
- latency_ms、time_to_first_token_ms（流式场景适用）。
- prompt_tokens、completion_tokens、total_tokens（供应商提供时）。
- finish_reason、tool_call_count。
- retry_count、error_code、retryable。
- request_hash、response_hash。

默认不记录完整 Prompt、完整模型响应或简历正文。确需采样内容用于调试时，必须经过隐私策略批准、字段脱敏、访问审计和自动过期。

## 7.7 Tool 调用日志

每次 Tool 调用记录：

- tool_name、tool_version、capability_id。
- 调用前的权限决策结果和 policy_id。
- 输入 Schema 校验结果。
- 参数摘要哈希，不记录密码、Cookie、Token 或完整个人资料。
- idempotency_key 的安全摘要。
- started_at、completed_at、duration_ms。
- 外部平台 request_id / receipt_id（若存在）。
- 结果状态：SUCCEEDED / FAILED / UNKNOWN。
- 失败分类和 retryable。
- 副作用风险等级及人工审批引用。

外部动作结果未知时记录 UNKNOWN，并触发回执核验流程，不可将其简单记为失败后直接重试。

## 7.8 RAG 检索日志

每次检索记录：

- query_hash 和 query_classification。
- rewrite_count、query_strategy。
- knowledge_base_id、索引版本、权限过滤结果。
- BM25 候选数、向量候选数、融合后候选数。
- reranker_model、rerank_latency_ms。
- top_k、最终证据数量、去重数量。
- 证据来源 ID、版本和定位信息（受访问权限控制）。
- evidence_coverage、citation_validation_result。
- 检索耗时、Token 消耗、失败原因。

日志不应直接记录完整私有知识文档内容。需要核查具体证据时，通过有权限的 Evidence / Artifact 详情接口查看原始来源。

## 7.9 日志脱敏与安全规则

严禁写入普通日志：

- API Key、模型密钥、OAuth Token、Cookie、Authorization Header。
- 用户密码、验证码、私钥。
- 完整简历、身份证件、手机号、邮箱等不必要的个人信息。
- 完整招聘平台会话内容和浏览器存储数据。
- 未经批准的完整 Prompt / 模型思维链。

建议策略：

1. 日志默认只存资源 ID、版本、哈希、长度、字段名和脱敏摘要。
2. 对 user_id 等标识使用内部 ID 或不可逆映射，不暴露外部敏感标识。
3. 访问诊断日志必须鉴权并记录审计事件。
4. 生产日志设置保留期限、自动删除和导出审批。
5. 对日志平台配置租户隔离和最小权限。
6. Trace、Metrics 标签禁止使用简历全文、用户输入全文等高基数或敏感数据。

---

# 8. 日志、事件、Trace 与 Metrics 的关联设计

## 8.1 一条任务的完整关联链

~~~mermaid
flowchart TD
  REQ["API 请求<br/>request_id"]
  RUN["运行实例<br/>run_id"]
  GOAL["用户目标<br/>goal_id"]
  TASK["子任务<br/>task_id"]
  ATT["执行尝试<br/>attempt_id"]
  NODE["工作流节点<br/>node_execution_id"]
  CALL["模型 / 工具调用<br/>call_id"]
  TRACE["链路追踪<br/>trace_id / span_id"]
  LOG["结构化日志<br/>logs"]
  EVENT["运行事件<br/>event_id / sequence"]
  ART["交付产物与证据<br/>artifact_id / evidence_id"]

  REQ --> RUN --> GOAL --> TASK --> ATT --> NODE --> CALL
  REQ -.关联.-> TRACE
  RUN -.关联.-> TRACE
  TASK -.关联.-> LOG
  NODE -.关联.-> LOG
  CALL -.关联.-> LOG
  RUN --> EVENT
  TASK --> EVENT
  NODE --> EVENT
  EVENT --> ART
  CALL -.父子 Span.-> TRACE
~~~

## 8.2 排障时的查询顺序

开发人员拿到用户反馈后：

1. 用 run_id 找到 Run 总状态和事件时间线。
2. 找到失败的 task_id，确认依赖是否满足。
3. 查看 task_id 下所有 Attempt，识别是否发生重试或 Worker 崩溃。
4. 进入失败 Attempt，定位 node_execution_id。
5. 用 trace_id 查看跨服务调用链和耗时瓶颈。
6. 用 call_id 找到模型、Tool 或 RAG 的具体调用记录。
7. 查看 error_code、retryable、错误分类和错误摘要。
8. 核对 Checkpoint、资源版本、权限决策和幂等回执。
9. 最后查看 Artifact / Evidence，判断是否有可交付的部分结果。

不能只看最后一条 ERROR 日志。必须结合前序事件、状态变化、调用链和 Attempt 历史判断根因。

## 8.3 示例：一条可检索的结构化错误日志

~~~json
{
  "timestamp": "2026-12-04T08:31:12.430Z",
  "level": "ERROR",
  "service": "agent-worker",
  "environment": "production",
  "version": "1.3.0",
  "message": "tool execution failed",
  "request_id": "req_01JABC",
  "correlation_id": "corr_01JABC",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "span_id": "00f067aa0ba902b7",
  "run_id": "run_01JABC",
  "task_id": "task_job_search",
  "attempt_id": "att_02",
  "node_execution_id": "node_collect_jobs",
  "call_id": "call_01JABC",
  "component": "tool_gateway",
  "operation": "browser_collect_jobs",
  "status": "failed",
  "duration_ms": 12000,
  "error_code": "EXTENSION_CONNECTION_TIMEOUT",
  "retryable": true,
  "attempt_no": 2,
  "safe_details": {
    "extension_status": "disconnected",
    "timeout_ms": 12000
  }
}
~~~

这条日志能回答：哪个任务、哪个 Attempt、哪个 Node、哪个 Tool 失败，错误是什么、耗时多久、是否允许重试。它不需要记录用户简历或招聘网站的敏感页面正文。

---

# 9. Trace 与 Metrics 指标体系

## 9.1 Trace Span 建议

一次 Run 至少形成如下 Span 层级：

- api.create_run
- intent.parse
- context.resolve
- planner.generate
- plan.validate
- scheduler.claim_task
- worker.execute_task
- graph.execute_node
- model.invoke
- rag.retrieve
- tool.execute
- domain.apply
- verifier.check
- checkpoint.save
- artifact.publish

跨服务必须传递 W3C Trace Context。异步任务不能假设原 HTTP 请求 Span 一直存活；应通过 Span Link 或新的 Consumer Span 关联原始 Trace。

## 9.2 核心 Metrics

| 指标 | 含义 | 用途 |
|---|---|---|
| agent_run_total | Run 总数，按终态分类 | 业务量和成功率 |
| agent_run_duration_seconds | Run 总耗时 | 端到端体验 |
| agent_task_queue_wait_seconds | Task 排队时长 | 判断调度拥堵 |
| agent_task_duration_seconds | Task 执行耗时 | 定位慢任务 |
| agent_task_retry_total | Task 重试次数 | 发现不稳定工具或模型 |
| agent_worker_active | 活跃 Worker 数 | 容量管理 |
| agent_worker_lease_expired_total | Worker 租约过期次数 | 发现 Worker 崩溃 |
| agent_model_call_total | 模型调用数 | 成本和调用稳定性 |
| agent_model_latency_seconds | 模型响应耗时 | 模型性能 |
| agent_model_token_total | Token 消耗 | 成本控制 |
| agent_tool_call_total | Tool 调用数和结果 | 工具稳定性 |
| agent_tool_unknown_total | 外部副作用结果未知数 | 风险监控 |
| agent_rag_recall_candidates | 检索候选数量 | 召回质量分析 |
| agent_rag_latency_seconds | RAG 耗时 | 检索性能 |
| agent_verification_failure_total | 验证失败次数 | 结果质量 |
| agent_interaction_wait_seconds | 等待用户决策时长 | 人机流程体验 |
| agent_sse_reconnect_total | SSE 重连次数 | 前端连接稳定性 |
| agent_event_lag_seconds | 事件产生到推送的延迟 | 事件链路健康度 |
| agent_budget_exhausted_total | 预算耗尽次数 | 成本治理 |

Metrics 标签只使用低基数维度，例如 environment、provider、model_family、tool_name、status、error_code。禁止把 run_id、user_id、完整 query 等作为 Prometheus 标签。

## 9.3 告警建议

| 告警 | 触发条件示例 | 处理动作 |
|---|---|---|
| Run 失败率升高 | 5 分钟窗口失败率超过阈值 | 按 error_code 和版本聚合 |
| Worker 租约异常 | 租约过期持续高于基线 | 检查进程、队列、数据库连接 |
| 模型超时激增 | 模型超时率超过阈值 | 检查供应商、限流和超时设置 |
| Tool UNKNOWN 堆积 | 未知外部结果超过阈值 | 暂停相关自动重放并人工核对 |
| Event Outbox 积压 | 最老待发布事件超过阈值 | 检查发布器和消息通道 |
| SSE 延迟升高 | 事件产生到客户端推送延迟升高 | 检查事件查询、连接数和代理层 |
| 预算异常 | 单 Run 或全局成本异常 | 限制并发或触发预算保护 |
| RAG 质量下降 | 评测集 Recall / Citation Precision 低于基线 | 检查索引、过滤、重排和数据新鲜度 |

具体阈值必须依据压测基线和生产数据设定，不在没有容量数据时随意固定。

---

# 10. 面向开发人员的排障入口

## 10.1 Run 诊断页面建议

每个 Run 增加“执行诊断”入口，包含：

1. **任务概览**：Run 状态、创建时间、总耗时、最终结果。
2. **任务依赖图**：Task 状态、前置依赖、失败节点。
3. **执行时间线**：按 sequence 显示状态事件和人工交互。
4. **Attempt 历史**：每次 Worker 尝试、重试原因、租约情况。
5. **Node 明细**：节点开始结束时间、输入输出摘要、验证结果。
6. **模型调用**：模型、耗时、Token、错误码。
7. **Tool 调用**：工具、权限检查、幂等状态、外部回执。
8. **RAG 检索**：知识库、召回数、重排结果、证据引用。
9. **Checkpoint**：保存时间、Graph 版本、恢复位置。
10. **日志与 Trace**：按 run_id / trace_id 一键关联。
11. **预算统计**：模型、工具、Token、重试和运行时间。
12. **产物与证据**：最终结果及其来源。

## 10.2 Debug Bundle 排障包

GET /runs/{run_id}/debug-bundle 返回一个受控的诊断包，建议包含：

- Run / Goal / Task 状态快照。
- Task 依赖关系和 Plan Version。
- Attempt 历史与 Worker 租约摘要。
- Node 执行时间线。
- Event sequence 清单。
- 结构化日志摘要。
- Trace ID 和 Span 摘要。
- 模型调用用量与错误码。
- Tool 调用状态和幂等回执引用。
- RAG 召回统计与 Evidence ID。
- Checkpoint 元数据和版本兼容状态。
- 预算消耗和停止原因。

默认不包含完整简历、私有文档全文、Cookie、Token、API Key、原始 Prompt 或模型思维链。需要导出敏感内容时，必须走额外授权和审计。

## 10.3 开发人员最小排障命令思路

不绑定某一种日志平台，所有系统至少要支持以下逻辑查询：

~~~text
按 run_id 查询所有关联日志
按 task_id 查看所有 Attempt
按 attempt_id 查看 Node 执行记录
按 trace_id 查看跨服务调用链
按 call_id 查看单次模型或工具调用
按 error_code 聚合最近失败
按 resource_ref 查询资源版本校验失败
按 checkpoint_id 查询恢复记录
按 idempotency_key 摘要查询外部动作结果
~~~

---

# 11. 错误码规范

错误码稳定、可检索、可统计。message 可以本地化，code 不随语言改变。

| 错误码 | 中文含义 | 默认可重试 | 处理策略 |
|---|---|---:|---|
| AGENT_INVALID_REQUEST | 请求格式不合法 | 否 | 修正请求 |
| AGENT_UNAUTHORIZED | 未登录或身份无效 | 否 | 重新认证 |
| AGENT_FORBIDDEN | 无权访问资源或执行动作 | 否 | 拒绝并记录审计 |
| AGENT_RESOURCE_NOT_FOUND | 资源不存在 | 否 | 重新选择资源 |
| AGENT_RESOURCE_VERSION_CONFLICT | 资源版本冲突 | 条件性 | 重新解析或请求用户确认 |
| AGENT_RESOURCE_AMBIGUOUS | 资源指代不明确 | 否 | 创建资源选择交互 |
| AGENT_PLAN_INVALID | 计划未通过校验 | 条件性 | 定向修正或澄清 |
| AGENT_CAPABILITY_NOT_ALLOWED | 计划调用未授权能力 | 否 | 阻断计划 |
| AGENT_DEPENDENCY_CYCLE | DAG 存在循环依赖 | 否 | 拒绝计划并记录 Planner 缺陷 |
| AGENT_BUDGET_EXHAUSTED | 运行预算耗尽 | 否 | 停止新增调用并汇总部分结果 |
| AGENT_MODEL_TIMEOUT | 模型调用超时 | 是 | 有限退避重试 |
| AGENT_MODEL_RATE_LIMITED | 模型供应商限流 | 是 | 按 Retry-After 退避 |
| AGENT_MODEL_INVALID_OUTPUT | 模型输出不符合契约 | 条件性 | 修复提示或有限重试 |
| AGENT_TOOL_TIMEOUT | 工具调用超时 | 条件性 | 先确认是否产生副作用 |
| AGENT_TOOL_RESULT_UNKNOWN | 外部动作结果未知 | 否，禁止盲重试 | 查询回执或人工核验 |
| AGENT_TOOL_PERMISSION_DENIED | 工具权限不足 | 否 | 请求授权或拒绝 |
| AGENT_VERIFICATION_FAILED | 结果验证未通过 | 条件性 | 定向修复或部分完成 |
| AGENT_EVIDENCE_INSUFFICIENT | 证据不足 | 否，不能伪造证据 | 补充检索或正确拒答 |
| AGENT_CHECKPOINT_INCOMPATIBLE | 检查点版本不兼容 | 否 | 迁移或回退安全版本 |
| AGENT_LEASE_LOST | Worker 执行租约失效 | 条件性 | fencing 旧 Worker 后恢复 |
| AGENT_IDEMPOTENCY_CONFLICT | 幂等键对应不同请求 | 否 | 返回冲突，要求新键 |
| AGENT_INTERACTION_EXPIRED | 用户交互已过期 | 否 | 重新发起交互 |
| AGENT_RUN_NOT_RESUMABLE | Run 当前不可恢复 | 否 | 创建新 Run 或分支任务 |
| AGENT_INTERNAL_ERROR | 未分类内部错误 | 视根因 | 记录 Trace 并告警 |

HTTP 状态码建议：

- 400：请求格式错误。
- 401：未认证。
- 403：无权限。
- 404：资源不存在或不可见。
- 409：状态冲突、幂等冲突、资源版本冲突。
- 422：请求语义不合法或计划无法通过验证。
- 429：限流。
- 500：未预期内部错误。
- 503：依赖服务暂时不可用。

异步任务执行失败应写入 Run / Task 事件与诊断记录；不能因为创建 Run 的 HTTP 请求已经返回 202，就把后续失败伪装成 HTTP 500。

---

# 12. 数据库与日志平台的存储边界

| 数据 | 推荐存储 | 原因 |
|---|---|---|
| Run / Task / Attempt 状态 | PostgreSQL | 事务、约束、并发控制 |
| Event Store / Outbox | PostgreSQL 起步 | 与状态事务一致，支持有序回放 |
| Checkpoint 元数据 | PostgreSQL | 查询、版本和恢复管理 |
| 大型 Checkpoint Blob | 对象存储或受控 Blob 存储 | 避免大对象拖慢事务库 |
| Artifact 正文 | 对象存储 / 业务文件服务 | 大文件和版本管理 |
| 结构化日志 | 标准输出 JSON + 日志采集器 | 服务无状态化、便于集中检索 |
| Trace | OpenTelemetry 兼容后端 | 跨服务调用链 |
| Metrics | Prometheus 兼容时序存储 | 聚合、告警和容量观察 |
| 审计记录 | 独立审计表或审计服务 | 防篡改、权限追踪和保留策略 |

低成本演进建议：

**第一阶段：** PostgreSQL + JSON 结构化 stdout 日志 + OpenTelemetry SDK。开发环境可用本地文件或 Docker 日志查看。

**第二阶段：** 引入轻量集中式日志和 Trace 后端，例如 Loki + Grafana、Tempo 或 Jaeger；Metrics 使用 Prometheus。部署组件前先确认团队运维能力和机器资源。

**第三阶段：** 根据日志量、查询性能、保留要求和多租户规模再决定是否拆分 Event Store、日志存储和消息系统。不要在业务量尚未验证前堆叠基础设施。

---

# 13. 安全、权限和隐私

1. 所有 Run、Task、Artifact、Log、Trace 查询都必须做租户与资源所有权校验。
2. 运维人员查看用户任务日志必须有独立权限、操作原因和审计记录。
3. 用户只能看到对其开放的任务摘要和安全诊断信息，不能看到内部密钥、服务堆栈或其他租户信息。
4. 生产环境日志按数据分类设置保留期，支持删除、脱敏和审计。
5. 日志导出必须重新执行权限检查，不能因为已生成 Debug Bundle 就永久公开。
6. Prompt、简历、招聘平台页面和用户附件都可能包含敏感信息，默认只记录摘要、哈希和引用。
7. 不记录模型私有思维链；只记录可审计的计划摘要、工具调用、证据、验证结果和决策理由。
8. 诊断系统不可成为绕过业务权限读取原始资源的后门。

---

# 14. 测试与验收标准

## 14.1 API 契约测试

| ID | 测试场景 | 预期结果 |
|---|---|---|
| API-001 | 创建 Run | 返回 Run ID、状态和事件游标 |
| API-002 | 同一幂等键重复创建 | 返回同一 Run，不重复创建 |
| API-003 | 同键不同请求体 | 返回幂等冲突 |
| API-004 | 使用其他用户资源引用 | 权限拒绝，不泄露资源信息 |
| API-005 | 查询不存在 Run | 返回规范错误码 |
| API-006 | 非法状态下暂停或恢复 | 返回状态冲突 |
| API-007 | 重复提交人工决策 | 仅一次状态转换成功 |
| API-008 | 过期审批提交 | 拒绝迟到决策 |
| API-009 | 资源版本变化后恢复 | 重新校验并阻断不安全动作 |
| API-010 | 用户取消正在运行任务 | 发出取消信号并等待执行收敛 |

## 14.2 SSE 测试

| ID | 测试场景 | 预期结果 |
|---|---|---|
| SSE-001 | 正常事件推送 | 按 sequence 顺序收到事件 |
| SSE-002 | 客户端断线重连 | 根据游标补齐缺失事件 |
| SSE-003 | 重复事件 | 前端按 event_id 去重 |
| SSE-004 | sequence 出现缺口 | 触发补拉或快照刷新 |
| SSE-005 | 事件游标过期 | 返回 snapshot_required |
| SSE-006 | 浏览器关闭 | 后台 Run 继续按策略执行 |
| SSE-007 | 心跳发送 | 不改变任务进度或状态 |
| SSE-008 | 非授权用户订阅 | 拒绝访问事件流 |

## 14.3 日志与可观测性测试

| ID | 测试场景 | 预期结果 |
|---|---|---|
| OBS-001 | 创建 Run | request_id、run_id 可关联 |
| OBS-002 | 多 Worker 执行 | task_id、attempt_id、worker_id 可关联 |
| OBS-003 | 模型调用失败 | 有 call_id、provider、错误码、耗时 |
| OBS-004 | Tool 产生 UNKNOWN | 日志和状态明确记录，禁止盲目重试 |
| OBS-005 | RAG 召回不足 | 有候选数量、过滤、重排和证据统计 |
| OBS-006 | Checkpoint 恢复 | 可定位保存与恢复版本 |
| OBS-007 | 跨服务调用 | trace_id 能串联关键 Span |
| OBS-008 | 日志敏感字段扫描 | 不出现 Token、Cookie、密钥和简历全文 |
| OBS-009 | Debug Bundle 导出 | 权限校验、脱敏和审计完整 |
| OBS-010 | 生产 DEBUG 开关 | 有权限、有过期时间、有采样上限 |
| OBS-011 | Outbox 发布失败 | 可观察积压、重试和最终告警 |
| OBS-012 | Run 失败排查演练 | 工程师可仅凭 run_id 找到根因链路 |

## 14.4 关键验收演练

**演练 A：招聘插件断开**

- 用户请求搜索岗位。
- 插件未连接，Runtime 进入等待授权 / 安装状态。
- 前端收到真实 SSE 交互事件。
- Worker 释放执行槽位。
- 用户安装并确认后，系统重新验证连接。
- 新 Attempt 恢复执行。
- 如果插件仍不可用，日志能定位连接检查失败原因。

**演练 B：模型输出结构错误**

- 模型返回不符合 Schema 的结果。
- Schema Validator 记录失败规则和 call_id。
- 按有限重试策略尝试修复。
- 超出上限后 Task 失败或部分完成。
- 日志能看到每次模型调用和验证结果，不记录敏感 Prompt。

**演练 C：Worker 在外部操作后崩溃**

- Tool 调用可能已经成功，但 Worker 未保存结果。
- Lease 过期，旧 Attempt 被 fencing。
- 新 Worker 检查幂等记录和外部回执。
- 确认成功则对账完成；结果未知则阻断自动重放。
- 整条过程通过 run_id、attempt_id、call_id 和 trace_id 可追踪。

**演练 D：SSE 断线**

- Worker 继续执行并向 Event Store 写事件。
- 浏览器断开 SSE。
- 浏览器重连携带 Last-Event-ID。
- 服务端补发遗漏事件，前端去重并恢复正确视图。
- 不出现进度回退、事件丢失或重复创建任务。

---

# 15. 分阶段实施顺序

## P0：先建立可控、可追踪的最小闭环

1. 冻结 Run / Task / Attempt API 契约。
2. 建立统一错误码和响应格式。
3. 建立 request_id、run_id、task_id、attempt_id、trace_id 贯穿机制。
4. 建立 JSON 结构化日志规范。
5. 建立 Event Store + Outbox + SSE 游标回放。
6. 建立创建、查询、暂停、恢复、停止和人工响应接口。
7. 建立模型、工具、Node 的基础调用日志。
8. 建立 Run 诊断时间线和最小 Debug Bundle。
9. 完成 API / SSE / 日志脱敏验收测试。

**P0 验收：** 任意一个失败 Run，只提供 run_id，工程师就能定位失败 Task、Attempt、Node、Tool 或模型调用，并知道失败原因、是否重试、是否产生未知外部副作用。

## P1：完善质量、性能和恢复能力

1. 建立 OpenTelemetry Trace。
2. 建立 Metrics 和告警。
3. 建立 RAG 召回、重排、证据质量日志。
4. 建立 Worker Lease / Fencing 诊断视图。
5. 建立 Checkpoint 兼容性与恢复审计。
6. 建立插件连接健康检查和工具回执查询。
7. 建立完整任务依赖图和 Attempt 对比视图。

**P1 验收：** 能够定位慢调用、错误来源、检索质量退化、Worker 崩溃和恢复失败。

## P2：规模化与智能化运维

1. 根据容量决定日志、Trace、Event 的分离存储。
2. 增加错误聚类和异常趋势分析。
3. 建立模型、工具、RAG 的自动回归看板。
4. 建立基于历史故障的诊断建议，但建议不能自动越权修复。
5. 建立租户级成本和资源配额看板。
6. 建立日志保留、归档、删除和合规审计自动化。

**P2 验收：** 能够从单 Run 排障扩展到系统级稳定性分析，并能基于证据提出修复建议。

---

# 16. 设计自审：避免日志系统反而制造新问题

## 第一轮：需求覆盖审查

- [x] 创建 Run 与多任务调度 API
- [x] 意图解析与资源绑定时序
- [x] Worker / Node / Model / Tool 调用链
- [x] 人工澄清、资源选择、授权和审批
- [x] 暂停、继续、停止
- [x] SSE 实时推送和断线补偿
- [x] Worker 崩溃和安全恢复
- [x] Checkpoint / 幂等 / 外部回执
- [x] 结构化日志、Trace、Metrics
- [x] RAG 检索日志和证据追踪
- [x] 错误码、告警、Debug Bundle
- [x] 隐私脱敏与日志访问审计
- [x] 测试、验收和分阶段实施

## 第二轮：架构反证审查

| 潜在问题 | 防护设计 |
|---|---|
| 把日志当作真实状态 | Run / Task 状态只以 Runtime 数据库为准 |
| SSE 断开造成任务丢失 | Event Store 持久化 + sequence 游标补发 |
| Worker 崩溃后重复外部操作 | Lease / Fencing + Idempotency + 外部回执核验 |
| 日志泄露简历和令牌 | 默认摘要 / 哈希 / 脱敏，敏感数据受控访问 |
| Trace 标签爆炸 | 只使用低基数 Metrics 标签，ID 放入 Trace / Log 字段 |
| 人工等待占用 Worker | 持久化 Interaction 后释放 Worker |
| 模型输出伪造进度 | 只有 Runtime / Tool Gateway 的真实状态变化才能发事件 |
| Debug Bundle 越权 | 与 Run 相同权限校验，导出操作审计 |
| 日志量过大 | 分级、采样、保留期和短时诊断开关 |
| 重试掩盖根因 | 每次 Attempt 独立保留，不覆盖历史失败记录 |
| 外部动作超时被当成失败 | UNKNOWN 状态先查回执，禁止盲重试 |
| 模型思维链泄露 | 只记录可审计摘要、证据和工具动作，不记录私有思维链 |

---

# 17. 本文结论

Xinglv 的 API、SSE、Runtime 和日志体系必须共同构成一条可追踪执行链：

**用户请求 → Run → Goal → Task → Attempt → Node → Model / RAG / Tool → Verifier → Artifact → Event → SSE。**

每一个关键节点都必须能回答：

- 谁发起了操作？
- 哪个 Run / Task / Attempt 正在执行？
- 执行了哪个 Node？
- 调用了哪个模型或工具？
- 使用了哪个资源版本？
- 是否经过权限和人工审批？
- 结果是否验证通过？
- 失败是否可重试？
- 是否产生外部副作用？
- 从哪个 Checkpoint 恢复？
- 最终结果由哪些证据支持？

**最终目标不是“日志越多越好”，而是工程师拿到一个 run_id，就能沿着真实状态、事件、日志和 Trace 找到问题发生的位置、原因和安全恢复方式。**

本文为新架构设计文档，不代表上述 API、日志平台或诊断页面已经在当前仓库实现。实际开发前需结合服务语言、部署方式、现有模型网关和数据库做接口评审与概念验证。

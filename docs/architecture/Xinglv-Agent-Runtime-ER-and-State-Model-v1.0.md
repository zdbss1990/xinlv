# Xinglv Agent Runtime 数据库 ER 与状态模型设计

> 版本：v1.0  
> 设计方式：Greenfield（独立新设计）  
> 上位文档：Xinglv-Agent-Architecture-Blueprint-v1.0.md  
> 状态：逻辑数据模型 / 待结合具体基础设施做物理设计  
> 数据库建议：PostgreSQL 作为 Runtime 事务数据主库；大体积 Artifact、附件和 Checkpoint Blob 可存对象存储，数据库保存元数据与引用。

---

## 阅读方式：中文优先，英文术语辅助

本文件中的实体表名、字段名和状态枚举保留英文，以便直接映射到数据库和代码；所有实体含义、字段用途、状态说明和关系解释均以中文为主。ER 图中的英文实体名对应下方的中文实体对照表。

### 核心实体中英文对照

| 数据库实体 / 英文名称 | 中文名称 | 作用 |
|---|---|---|
| agent_session | 智能体会话 | 关联用户会话，一个会话可以包含多个运行实例 |
| agent_run | 任务运行实例 | 一次用户目标的完整执行生命周期 |
| agent_goal | 目标 | Run 中可单独验收的业务目标 |
| agent_task | 子任务 | 可独立调度、执行和验收的工作单元 |
| task_dependency | 任务依赖关系 | 记录子任务之间的先后依赖 |
| agent_attempt | 执行尝试 | 一个子任务的一次执行过程 |
| node_execution | 工作流节点执行记录 | 记录某次执行中的节点状态和输入输出 |
| run_checkpoint | 运行检查点 | 保存任务恢复所需的状态快照 |
| resource_binding | 资源绑定 | 固定本次任务使用的简历、岗位或文档版本 |
| agent_interaction | 人机交互 | 保存澄清、选择、授权、审批等待用户响应事项 |
| agent_approval | 人工审批记录 | 保存对具体业务动作的批准或拒绝 |
| agent_event | 运行事件 | 记录任务状态变化，支持审计和事件回放 |
| event_outbox | 事件待发布队列 | 确保已提交的事件最终可以被发布 |
| agent_artifact | 交付产物 | 保存报告、简历草稿、学习计划等产物元数据 |
| artifact_evidence | 产物证据 | 记录产物中的结论由什么来源支持 |
| idempotency_record | 幂等记录 | 防止重试或重复点击导致副作用重复执行 |
| run_budget_ledger | 运行预算流水 | 记录模型、工具、Token 和反思等消耗 |

### 状态枚举阅读说明

状态值保留英文大写，方便代码直接使用；每个状态首次出现时都应同时给出中文解释。例如，WAITING_APPROVAL 表示“等待人工审批”，RETRY_WAIT 表示“等待重试”，ABANDONED 表示“执行尝试已废弃 / 失去租约”。

## 1. 设计目标与边界

本文定义 Xinglv Agent Runtime 的核心持久化模型，重点解决：

1. 一次用户目标如何形成 Run，并拆分为 Goal、Task 和 Node 执行。
2. 每次执行尝试如何隔离、记录和重试。
3. Runtime 状态、Graph 状态和业务领域状态如何分权。
4. 人工澄清、资源选择、授权、审批、确认和纠正如何持久化。
5. Checkpoint 如何恢复，如何避免恢复后重复执行外部副作用。
6. Event 如何保证可回放，并通过 Outbox 安全发布 SSE。
7. Artifact、Evidence 和 Resource 如何建立可追溯关系。
8. 多 Worker 并发下如何通过 Lease、版本号和幂等键避免竞态。

本文是逻辑数据模型，不意味着全部表必须在首个版本一次性实现。物理分区、索引参数、JSONB 使用比例、对象存储供应商和队列技术应在容量评估后确定。

### 1.1 不在 Runtime 重复建设的业务数据

简历、岗位、投递、面试、学习计划等属于 Xinglv 领域业务实体。Runtime 不应复制一套可独立修改的简历或岗位主数据。

Runtime 只保存：

- 对领域资源的稳定引用（resource_ref / domain_ref）。
- 执行时使用的资源版本快照（resource_version）。
- 必要的不可变输入快照或摘要（input_snapshot_ref）。
- 生成的 Artifact 元数据和来源 Evidence。

所有业务写入通过领域服务完成，并由领域服务校验业务规则和资源版本。

### 1.2 核心数据分层

| 数据类别 | 内容 | 一致性要求 |
|---|---|---|
| Runtime 主数据 | Run、Goal、Task、Attempt、Interaction、Approval | 强一致事务 |
| Graph 执行数据 | Node Execution、Checkpoint 元数据 | 与执行版本关联 |
| 控制与审计数据 | Event、Outbox、Idempotency Record | 可追踪、不可静默覆盖 |
| 资源引用数据 | Resource Binding、版本快照 | 执行期间版本冻结 |
| 结果数据 | Artifact、Evidence | 不可变版本、来源可追溯 |
| 大对象 | Graph Checkpoint Blob、附件快照、产物文件 | 对象存储，数据库保存引用和校验值 |

---

# 2. 核心 ER 图

~~~mermaid
erDiagram
    AGENT_SESSION ||--o{ AGENT_RUN : contains
    AGENT_RUN ||--|{ AGENT_GOAL : defines
    AGENT_RUN ||--o{ AGENT_TASK : schedules
    AGENT_GOAL ||--o{ AGENT_TASK : decomposes
    AGENT_TASK ||--o{ TASK_DEPENDENCY : predecessor
    AGENT_TASK ||--o{ AGENT_ATTEMPT : has
    AGENT_ATTEMPT ||--o{ NODE_EXECUTION : executes
    AGENT_RUN ||--o{ RUN_CHECKPOINT : snapshots
    AGENT_TASK ||--o{ RUN_CHECKPOINT : task_snapshot
    AGENT_RUN ||--o{ AGENT_INTERACTION : pauses_for
    AGENT_INTERACTION ||--o| AGENT_APPROVAL : may_create
    AGENT_RUN ||--o{ AGENT_EVENT : emits
    AGENT_EVENT ||--o| EVENT_OUTBOX : publishes
    AGENT_RUN ||--o{ RESOURCE_BINDING : binds
    AGENT_RUN ||--o{ AGENT_ARTIFACT : produces
    AGENT_TASK ||--o{ AGENT_ARTIFACT : produces
    AGENT_ARTIFACT ||--o{ ARTIFACT_EVIDENCE : supported_by
    RESOURCE_BINDING ||--o{ ARTIFACT_EVIDENCE : cites
    AGENT_RUN ||--o{ IDEMPOTENCY_RECORD : protects
    AGENT_TASK ||--o{ IDEMPOTENCY_RECORD : protects
    AGENT_RUN ||--o{ RUN_BUDGET_LEDGER : consumes
~~~

> 图中为逻辑关系。部分表通过 polymorphic reference 或 JSONB 保存跨领域引用，物理外键只用于 Runtime 自有实体；禁止为了建立外键而复制领域业务表。

## 2.1 实体目录

| 实体 | 主键 | 用途 | 生命周期 |
|---|---|---|---|
| agent_session | session_id | Agent 任务所属会话与用户边界 | 跨多个 Run |
| agent_run | run_id | 一次用户目标的执行总账 | 一次目标 |
| agent_goal | goal_id | Run 中可验收目标 | Run 内 |
| agent_task | task_id | 可调度子任务 | Run 内 |
| task_dependency | dependency_id | Task DAG 依赖边 | Task 规划版本内 |
| agent_attempt | attempt_id | Task 的一次执行尝试 | 每次尝试 |
| node_execution | node_execution_id | Graph Node 单次执行记录 | Attempt 内 |
| run_checkpoint | checkpoint_id | 可恢复状态快照元数据 | Run / Task 执行期间 |
| resource_binding | binding_id | Run 使用的资源及冻结版本 | Run 内 |
| agent_interaction | interaction_id | 用户输入或决策等待 | 交互周期 |
| agent_approval | approval_id | 对具体动作的批准记录 | 单个审批动作 |
| agent_event | event_id | Runtime 状态事件账本 | 长期审计 |
| event_outbox | outbox_id | 事件可靠发布队列 | 发布后保留策略 |
| agent_artifact | artifact_id | Run 产生的结果产物 | 版本化保存 |
| artifact_evidence | evidence_id | Artifact 主张的来源证据 | 随产物版本 |
| idempotency_record | idempotency_id | 防止重复副作用 | 幂等窗口及审计期 |
| run_budget_ledger | ledger_id | 预算消耗流水 | Run 生命周期 |

---

# 3. 核心表字段设计

以下为逻辑字段建议。类型为 PostgreSQL 风格，最终需按团队编码规范调整。

## 3.1 agent_session

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| session_id | UUID | PK | Agent Session |
| tenant_id | UUID | NOT NULL | 租户 / 用户组织边界 |
| owner_user_id | UUID | NOT NULL | 所属用户 |
| conversation_ref | VARCHAR(255) | NULL | 对话系统引用，不复制对话内容 |
| status | VARCHAR(24) | NOT NULL | ACTIVE / ARCHIVED |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |
| updated_at | TIMESTAMPTZ | NOT NULL | 更新时间 |

Session 是会话范围，不是 Run。一个 Session 可有多个 Run；Run 的目标和生命周期彼此独立。

## 3.2 agent_run

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| run_id | UUID | PK | Run 唯一标识 |
| session_id | UUID | FK | 所属 Session |
| tenant_id | UUID | NOT NULL | 权限隔离键 |
| owner_user_id | UUID | NOT NULL | 发起用户 |
| parent_run_id | UUID | NULL | 用户显式创建的衍生 Run |
| run_type | VARCHAR(40) | NOT NULL | qa / single_task / multi_goal / explicit_action |
| status | VARCHAR(32) | NOT NULL | Run 状态 |
| goal_summary | TEXT | NOT NULL | 用户目标摘要 |
| request_snapshot | JSONB | NOT NULL | 原始请求的受控快照 / 引用 |
| plan_version | INT | NOT NULL DEFAULT 1 | 当前计划版本 |
| active_checkpoint_id | UUID | NULL | 最近可恢复 Checkpoint |
| budget_policy | JSONB | NOT NULL | 预算上限快照 |
| budget_consumed | JSONB | NOT NULL | 预算累计值快照 |
| stop_reason | VARCHAR(64) | NULL | 停止原因 |
| cancel_requested_at | TIMESTAMPTZ | NULL | 取消请求时间 |
| started_at | TIMESTAMPTZ | NULL | 首次启动时间 |
| finished_at | TIMESTAMPTZ | NULL | 终态时间 |
| version | BIGINT | NOT NULL DEFAULT 0 | 乐观锁版本 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |
| updated_at | TIMESTAMPTZ | NOT NULL | 更新时间 |

关键约束：

- 一个 Run 只能有一个当前 plan_version。
- 终态 Run 不允许回到 RUNNING；用户继续工作应创建新 Run 或显式 fork。
- status 更新必须通过状态转换服务，禁止业务代码任意 set。
- request_snapshot 应做敏感字段脱敏，附件正文保存引用，不默认复制全部原文。

## 3.3 agent_goal

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| goal_id | UUID | PK | Goal 标识 |
| run_id | UUID | FK | 所属 Run |
| goal_key | VARCHAR(100) | NOT NULL | 计划内稳定键 |
| description | TEXT | NOT NULL | 目标描述 |
| expected_outcome | JSONB | NOT NULL | 预期产物 / 结果 |
| completion_criteria | JSONB | NOT NULL | 可验收条件 |
| required | BOOLEAN | NOT NULL DEFAULT TRUE | 是否必需目标 |
| status | VARCHAR(24) | NOT NULL | PENDING / IN_PROGRESS / COMPLETED / PARTIAL / BLOCKED / FAILED |
| completed_at | TIMESTAMPTZ | NULL | 完成时间 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |

## 3.4 agent_task

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| task_id | UUID | PK | Task 标识 |
| run_id | UUID | FK | 所属 Run |
| goal_id | UUID | FK | 所属 Goal |
| task_key | VARCHAR(120) | NOT NULL | 当前计划内稳定键 |
| capability_id | VARCHAR(160) | NOT NULL | Registry 能力 ID |
| capability_version | VARCHAR(80) | NOT NULL | 能力版本冻结 |
| task_type | VARCHAR(40) | NOT NULL | 任务类型 |
| status | VARCHAR(32) | NOT NULL | Task 状态 |
| input_refs | JSONB | NOT NULL | 输入资源 / 上游产物引用 |
| input_snapshot_ref | TEXT | NULL | 不可变输入快照引用 |
| output_schema | VARCHAR(160) | NOT NULL | 输出契约版本 |
| output_ref | TEXT | NULL | 最终输出引用 |
| completion_criteria | JSONB | NOT NULL | 完成条件 |
| risk_level | VARCHAR(24) | NOT NULL | LOW / MEDIUM / HIGH / RESTRICTED |
| retry_policy | JSONB | NOT NULL | 最大尝试和可重试错误 |
| max_attempts | INT | NOT NULL | 尝试上限 |
| attempt_count | INT | NOT NULL DEFAULT 0 | 已创建尝试数 |
| priority | INT | NOT NULL DEFAULT 100 | 调度优先级 |
| plan_version | INT | NOT NULL | 所属计划版本 |
| resource_lock_keys | JSONB | NOT NULL DEFAULT '[]' | 资源冲突键 |
| version | BIGINT | NOT NULL DEFAULT 0 | 乐观锁版本 |
| started_at | TIMESTAMPTZ | NULL | 开始时间 |
| finished_at | TIMESTAMPTZ | NULL | 结束时间 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |
| updated_at | TIMESTAMPTZ | NOT NULL | 更新时间 |

唯一约束建议：UNIQUE(run_id, plan_version, task_key)。

Task 的输入必须指向冻结的 Resource Binding 或上游 Artifact 版本，不能在重试时悄悄解析为“最新版本”。

## 3.5 task_dependency

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| dependency_id | UUID | PK | 依赖边 ID |
| run_id | UUID | FK | 所属 Run |
| plan_version | INT | NOT NULL | 计划版本 |
| predecessor_task_id | UUID | FK | 前置 Task |
| successor_task_id | UUID | FK | 后继 Task |
| dependency_type | VARCHAR(24) | NOT NULL | SUCCESS_REQUIRED / COMPLETION_REQUIRED / OPTIONAL |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |

约束：

- predecessor_task_id != successor_task_id。
- UNIQUE(plan_version, predecessor_task_id, successor_task_id)。
- 插入依赖边时必须由 Plan Validator 检测有向环。
- SUCCESS_REQUIRED 表示前置 Task 必须成功；COMPLETION_REQUIRED 表示前置 Task 终结即可继续；OPTIONAL 表示结果可用则消费，否则按降级策略执行。

## 3.6 agent_attempt

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| attempt_id | UUID | PK | Attempt 标识 |
| task_id | UUID | FK | 所属 Task |
| attempt_no | INT | NOT NULL | Task 内尝试序号 |
| status | VARCHAR(24) | NOT NULL | CLAIMED / RUNNING / SUCCEEDED / FAILED / ABANDONED |
| worker_id | VARCHAR(160) | NULL | 当前 Worker |
| lease_token_hash | VARCHAR(255) | NULL | 租约令牌哈希 |
| lease_expires_at | TIMESTAMPTZ | NULL | 租约过期时间 |
| heartbeat_at | TIMESTAMPTZ | NULL | 最近心跳 |
| graph_id | VARCHAR(160) | NULL | Graph 标识 |
| graph_version | VARCHAR(80) | NULL | Graph 版本 |
| graph_thread_ref | VARCHAR(255) | NULL | Graph Engine thread 引用 |
| input_hash | VARCHAR(128) | NOT NULL | 输入摘要 |
| output_ref | TEXT | NULL | 输出引用 |
| error_code | VARCHAR(100) | NULL | 规范化错误码 |
| error_detail | JSONB | NULL | 脱敏错误详情 |
| started_at | TIMESTAMPTZ | NULL | 开始时间 |
| finished_at | TIMESTAMPTZ | NULL | 结束时间 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |

唯一约束：UNIQUE(task_id, attempt_no)。

Worker 只能在持有当前 lease_token 且租约未过期时提交结果。旧 Worker 的迟到写入必须被 fencing token / attempt 状态校验拒绝。

## 3.7 node_execution

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| node_execution_id | UUID | PK | Node 执行记录 |
| attempt_id | UUID | FK | 所属 Attempt |
| node_key | VARCHAR(160) | NOT NULL | Graph 内 Node 名 |
| node_run_no | INT | NOT NULL | Node 执行序号 |
| status | VARCHAR(24) | NOT NULL | PENDING / RUNNING / SUCCEEDED / FAILED / SKIPPED |
| input_ref | TEXT | NULL | 输入快照引用 |
| output_ref | TEXT | NULL | 输出快照引用 |
| schema_version | VARCHAR(80) | NULL | Node 契约版本 |
| started_at | TIMESTAMPTZ | NULL | 开始时间 |
| finished_at | TIMESTAMPTZ | NULL | 结束时间 |
| error_code | VARCHAR(100) | NULL | 错误码 |
| trace_id | VARCHAR(128) | NULL | Trace 关联 |

Node Execution 是执行观测记录，不应取代 Task 状态。Node 的重试、跳过和恢复必须映射到所属 Attempt 的控制策略。

## 3.8 run_checkpoint

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| checkpoint_id | UUID | PK | Checkpoint 标识 |
| run_id | UUID | FK | 所属 Run |
| task_id | UUID | FK NULL | 可选 Task 范围 |
| attempt_id | UUID | FK NULL | 可选 Attempt 范围 |
| checkpoint_seq | BIGINT | NOT NULL | 单 Run 单调序号 |
| checkpoint_type | VARCHAR(32) | NOT NULL | NODE_BOUNDARY / TASK_BOUNDARY / INTERRUPT / PERIODIC |
| graph_id | VARCHAR(160) | NULL | Graph 标识 |
| graph_version | VARCHAR(80) | NULL | Graph 版本 |
| state_schema_version | VARCHAR(80) | NOT NULL | 状态结构版本 |
| state_blob_ref | TEXT | NOT NULL | 状态快照对象引用 |
| state_checksum | VARCHAR(128) | NOT NULL | 内容校验和 |
| resume_token_ref | TEXT | NULL | 恢复定位信息引用 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |

Checkpoint 必须具备 Graph / State Schema 版本。版本不兼容时走显式迁移或从安全边界重新规划，不允许无校验反序列化。

## 3.9 resource_binding

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| binding_id | UUID | PK | 绑定 ID |
| run_id | UUID | FK | 所属 Run |
| resource_type | VARCHAR(64) | NOT NULL | resume / job / document / interview / attachment 等 |
| domain_ref | VARCHAR(255) | NOT NULL | 领域资源稳定引用 |
| resource_version | VARCHAR(128) | NOT NULL | 执行时冻结版本 |
| source_type | VARCHAR(32) | NOT NULL | CURRENT_ATTACHMENT / SESSION / HISTORY / USER_SELECTED |
| selection_status | VARCHAR(24) | NOT NULL | RESOLVED / AMBIGUOUS / INVALIDATED |
| snapshot_ref | TEXT | NULL | 可选不可变快照 |
| metadata_snapshot | JSONB | NOT NULL | 必要的非敏感元数据快照 |
| resolved_by | VARCHAR(24) | NOT NULL | SYSTEM / USER |
| created_at | TIMESTAMPTZ | NOT NULL | 绑定时间 |

同一 Run 可绑定多个版本的同类型资源，但 Planner 必须明确选择具体 binding_id。Resource Resolver 不得仅依赖模型返回的自然语言名称来确定 domain_ref。

## 3.10 agent_interaction

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| interaction_id | UUID | PK | 交互 ID |
| run_id | UUID | FK | 所属 Run |
| task_id | UUID | FK NULL | 可选 Task |
| interaction_type | VARCHAR(32) | NOT NULL | CLARIFICATION / RESOURCE_SELECTION / AUTHORIZATION / APPROVAL / CONFIRMATION / CORRECTION |
| status | VARCHAR(24) | NOT NULL | OPEN / RESPONDED / EXPIRED / CANCELLED |
| prompt_payload | JSONB | NOT NULL | 问题、选项和动作摘要 |
| response_payload | JSONB | NULL | 用户响应 |
| requested_user_id | UUID | NOT NULL | 需要响应的用户 |
| expires_at | TIMESTAMPTZ | NULL | 过期时间 |
| responded_at | TIMESTAMPTZ | NULL | 响应时间 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |

等待 Interaction 时，Run 可进入 WAITING_INPUT 或 WAITING_APPROVAL，Worker Lease 应释放。响应必须经过类型校验、权限检查和资源版本复核。

## 3.11 agent_approval

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| approval_id | UUID | PK | 审批 ID |
| interaction_id | UUID | FK | 对应人工交互 |
| run_id | UUID | FK | 所属 Run |
| action_type | VARCHAR(100) | NOT NULL | 待执行动作类型 |
| action_digest | VARCHAR(128) | NOT NULL | 动作摘要哈希 |
| target_resource_ref | VARCHAR(255) | NULL | 目标资源 |
| target_resource_version | VARCHAR(128) | NULL | 审批时资源版本 |
| requested_by | UUID | NOT NULL | 发起者 |
| decided_by | UUID | NULL | 决策用户 |
| decision | VARCHAR(24) | NOT NULL | PENDING / APPROVED / REJECTED / EXPIRED / REVOKED |
| decision_reason | TEXT | NULL | 决策原因 |
| expires_at | TIMESTAMPTZ | NOT NULL | 审批有效期 |
| decided_at | TIMESTAMPTZ | NULL | 决策时间 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |

批准不是永久授权。执行前必须重新检查 action_digest、资源版本、当前权限、审批有效期和幂等状态。

## 3.12 agent_event

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| event_id | UUID | PK | 事件 ID |
| run_id | UUID | FK | 所属 Run |
| sequence | BIGINT | NOT NULL | Run 内单调序号 |
| task_id | UUID | NULL | 关联 Task |
| attempt_id | UUID | NULL | 关联 Attempt |
| node_execution_id | UUID | NULL | 关联 Node |
| event_type | VARCHAR(120) | NOT NULL | 事件类型 |
| payload_version | INT | NOT NULL | Payload Schema 版本 |
| payload | JSONB | NOT NULL | 事件内容 |
| correlation_id | VARCHAR(128) | NULL | 跨服务关联 |
| causation_id | UUID | NULL | 触发此事件的事件 |
| occurred_at | TIMESTAMPTZ | NOT NULL | 业务发生时间 |
| recorded_at | TIMESTAMPTZ | NOT NULL | 数据库记录时间 |

唯一约束：UNIQUE(run_id, sequence)。

事件应 append-only。纠正错误状态通过新事件表达，不修改旧事件。若采用分区表，主键和唯一索引策略需结合分区键重新验证。

## 3.13 event_outbox

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| outbox_id | UUID | PK | Outbox ID |
| event_id | UUID | FK UNIQUE | 对应事件 |
| status | VARCHAR(24) | NOT NULL | PENDING / PUBLISHING / PUBLISHED / DEAD |
| publish_attempts | INT | NOT NULL DEFAULT 0 | 发布次数 |
| next_attempt_at | TIMESTAMPTZ | NULL | 下次重试 |
| published_at | TIMESTAMPTZ | NULL | 发布成功时间 |
| last_error | JSONB | NULL | 最近错误 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |

状态更新与 agent_event 插入必须在同一数据库事务中完成 Outbox 记录，避免“状态已提交但事件丢失”。

## 3.14 agent_artifact

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| artifact_id | UUID | PK | Artifact ID |
| run_id | UUID | FK | 所属 Run |
| task_id | UUID | FK NULL | 产出 Task |
| artifact_key | VARCHAR(160) | NOT NULL | 产物稳定键 |
| artifact_type | VARCHAR(80) | NOT NULL | report / resume_draft / learning_plan 等 |
| version | INT | NOT NULL | 产物版本 |
| status | VARCHAR(24) | NOT NULL | DRAFT / VERIFIED / PUBLISHED / SUPERSEDED |
| content_ref | TEXT | NOT NULL | 内容或文件引用 |
| content_hash | VARCHAR(128) | NOT NULL | 内容校验 |
| schema_version | VARCHAR(80) | NULL | 结构化产物契约版本 |
| metadata | JSONB | NOT NULL | 标题、摘要、展示信息 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |

唯一约束建议：UNIQUE(run_id, artifact_key, version)。新版本不覆盖旧版本。

## 3.15 artifact_evidence

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| evidence_id | UUID | PK | Evidence ID |
| artifact_id | UUID | FK | 所属 Artifact 版本 |
| binding_id | UUID | FK NULL | 对应 Run 资源绑定 |
| claim_key | VARCHAR(160) | NOT NULL | 被支持的主张键 |
| source_ref | TEXT | NOT NULL | 文档 / 网页 / 业务记录定位 |
| source_version | VARCHAR(128) | NULL | 来源版本 |
| locator | JSONB | NOT NULL | 页码、段落、字段、URL 等定位 |
| quote_or_excerpt_hash | VARCHAR(128) | NULL | 摘录哈希 |
| support_type | VARCHAR(24) | NOT NULL | DIRECT / INFERRED / CONTRADICTED |
| verification_status | VARCHAR(24) | NOT NULL | PENDING / VERIFIED / REJECTED |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |

Evidence 必须区分来源原文与模型推断。不能把模型常识包装成已检索证据。

## 3.16 idempotency_record

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| idempotency_id | UUID | PK | 幂等记录 |
| scope | VARCHAR(80) | NOT NULL | tool / domain_action / task 等 |
| idempotency_key | VARCHAR(255) | NOT NULL | 幂等键 |
| request_hash | VARCHAR(128) | NOT NULL | 请求摘要 |
| status | VARCHAR(24) | NOT NULL | IN_PROGRESS / SUCCEEDED / FAILED / UNKNOWN |
| external_receipt_ref | TEXT | NULL | 外部执行回执引用 |
| result_ref | TEXT | NULL | 已有结果引用 |
| lease_expires_at | TIMESTAMPTZ | NULL | 处理中租约 |
| created_at | TIMESTAMPTZ | NOT NULL | 创建时间 |
| updated_at | TIMESTAMPTZ | NOT NULL | 更新时间 |

唯一约束：UNIQUE(scope, idempotency_key)。

UNKNOWN 表示外部副作用结果不确定。此时必须先查询外部回执或状态，不可盲目再次执行。

## 3.17 run_budget_ledger

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| ledger_id | UUID | PK | 消耗流水 |
| run_id | UUID | FK | 所属 Run |
| task_id | UUID | FK NULL | 可选 Task |
| attempt_id | UUID | FK NULL | 可选 Attempt |
| budget_type | VARCHAR(32) | NOT NULL | MODEL_CALL / TOKEN / TOOL_CALL / DURATION / REFLECTION |
| amount | NUMERIC(20,6) | NOT NULL | 本次增量 |
| unit | VARCHAR(24) | NOT NULL | calls / tokens / ms |
| provider | VARCHAR(80) | NULL | 模型或工具供应商 |
| usage_ref | VARCHAR(255) | NULL | 外部用量记录引用 |
| recorded_at | TIMESTAMPTZ | NOT NULL | 记录时间 |

预算上限由 Run 创建时冻结，预算消耗采用增量流水；并发 Worker 申请预算时必须原子扣减或预留，不能只在内存中检查。

---

# 4. 关键关系与约束

## 4.1 Run、Goal、Task、Attempt、Node 的层级

- Run：用户目标的生命周期和预算边界。
- Goal：Run 的业务验收目标，可有多个。
- Task：为实现 Goal 拆分的可调度工作单元。
- Attempt：Task 的一次执行尝试，重试产生新 Attempt，不覆盖旧记录。
- Node Execution：Attempt 内 Graph 节点执行记录，可多次执行。

Node 不是独立业务任务；Task 不是 Graph Node 的简单别名。

## 4.2 计划版本

用户改变目标或 Planner 重规划时：

1. Run.plan_version 递增。
2. 新 Task 和 Dependency 写入新 plan_version。
3. 已完成 Task 只有在输入引用、能力版本和完成条件均兼容时才允许复用。
4. 旧计划保留用于审计，不删除历史 Task。
5. 旧计划中尚未开始且不再需要的 Task 标记 SUPERSEDED / CANCELLED。
6. 正在运行的 Attempt 必须先发出取消请求并等待 Worker fencing，不能仅修改数据库状态就认为执行已停止。

## 4.3 Resource 版本冻结

- Resource Binding 在 Run 执行计划通过后冻结。
- 资源更新不自动改变现有 Binding。
- 如果业务目标要求最新版本，显式触发资源重解析并创建新的 plan_version。
- 资源被删除或权限撤销时，将 Binding 标记 INVALIDATED，并阻断使用它的后续 Task。
- 历史资源检索必须在用户权限范围内进行，模型不能自行扩大搜索范围。

## 4.4 外部副作用与幂等

外部插件操作、正式投递等副作用必须：

1. 先创建 Idempotency Record。
2. 写入待执行意图和 request_hash。
3. 在 Tool Gateway / Domain Service 中检查当前授权与风险策略。
4. 执行后记录外部 receipt。
5. 将结果和状态变更持久化。
6. 超时且无法确认结果时进入 UNKNOWN，先查回执，不自动重复提交。

---

# 5. Runtime 状态模型

## 5.1 Run 状态

| 状态 | 含义 | 允许的后继状态 |
|---|---|---|
| CREATED | Run 已创建，尚未入队 | QUEUED / CANCELLED |
| QUEUED | 等待调度 | RUNNING / CANCELLED |
| RUNNING | 至少一个 Task 正在执行或可推进 | WAITING_INPUT / WAITING_APPROVAL / PAUSED / RETRY_WAIT / SUCCEEDED / PARTIAL / FAILED / CANCELLED |
| WAITING_INPUT | 等待澄清、资源选择或补充资料 | QUEUED / CANCELLED / EXPIRED |
| WAITING_APPROVAL | 等待授权、审批或确认 | QUEUED / CANCELLED / EXPIRED |
| PAUSED | 用户或策略暂停 | QUEUED / CANCELLED |
| RETRY_WAIT | 等待退避或恢复条件 | QUEUED / FAILED / CANCELLED |
| SUCCEEDED | 所有必需 Goal 达成 | 终态 |
| PARTIAL | 必需目标部分达成，且按策略允许交付部分结果 | 终态 |
| FAILED | 不可恢复失败或预算策略要求终止 | 终态 |
| CANCELLED | 用户或系统取消 | 终态 |
| EXPIRED | 等待交互超时并按策略终止 | 终态 |

EXPIRED 可以实现为独立终态，也可以通过 FAILED + reason 表达；全系统必须选定一种规范，禁止两种语义混用。

## 5.2 Task 状态

| 状态 | 含义 |
|---|---|
| PENDING | 已创建，尚未满足依赖 |
| BLOCKED | 依赖未满足或等待资源 |
| READY | 依赖满足，可以调度 |
| CLAIMED | Worker 已领取，尚未开始有效执行 |
| RUNNING | 正在执行 |
| WAITING_INPUT | 等待用户输入 |
| WAITING_APPROVAL | 等待人工决策 |
| RETRY_WAIT | 等待重试 |
| SUCCEEDED | Task 验收通过 |
| PARTIAL | 输出不完整但允许下游降级使用 |
| FAILED | 不可恢复失败 |
| CANCELLED | 被取消 |
| SKIPPED | 按计划条件跳过 |
| SUPERSEDED | 已被新计划取代 |

## 5.3 Attempt 状态

| 状态 | 含义 |
|---|---|
| CLAIMED | Worker 领取租约 |
| RUNNING | 执行中 |
| SUCCEEDED | 输出验证通过 |
| FAILED | 本次尝试失败 |
| ABANDONED | Worker 租约失效或执行被 fencing |

Attempt 失败不等于 Task 失败。Task 是否重试由 Retry Policy、错误类型、预算和剩余期限决定。

## 5.4 状态转换流程图

~~~mermaid
stateDiagram-v2
    [*] --> 已创建（CREATED）
    已创建（CREATED） --> 排队中（QUEUED）
    排队中（QUEUED） --> 执行中（RUNNING）

    执行中（RUNNING） --> 等待用户补充信息（WAITING_INPUT）
    执行中（RUNNING） --> 等待人工审批（WAITING_APPROVAL）
    执行中（RUNNING） --> 已暂停（PAUSED）
    执行中（RUNNING） --> 等待重试（RETRY_WAIT）
    执行中（RUNNING） --> 成功完成（SUCCEEDED）
    执行中（RUNNING） --> 部分完成（PARTIAL）
    执行中（RUNNING） --> 执行失败（FAILED）
    执行中（RUNNING） --> 已取消（CANCELLED）

    等待用户补充信息（WAITING_INPUT） --> 排队中（QUEUED）: 用户响应有效
    等待用户补充信息（WAITING_INPUT） --> 已过期（EXPIRED）: 超时策略
    等待用户补充信息（WAITING_INPUT） --> 已取消（CANCELLED）: 用户取消

    等待人工审批（WAITING_APPROVAL） --> 排队中（QUEUED）: 批准且复核通过
    等待人工审批（WAITING_APPROVAL） --> 已取消（CANCELLED）: 拒绝
    等待人工审批（WAITING_APPROVAL） --> 已过期（EXPIRED）: 审批过期

    已暂停（PAUSED） --> 排队中（QUEUED）: 用户恢复
    等待重试（RETRY_WAIT） --> 排队中（QUEUED）: 退避结束且可重试

    排队中（QUEUED） --> 已取消（CANCELLED）
    成功完成（SUCCEEDED） --> [*]
    部分完成（PARTIAL） --> [*]
    执行失败（FAILED） --> [*]
    已取消（CANCELLED） --> [*]
    已过期（EXPIRED） --> [*]
~~~

---

# 6. 状态所有权与事务边界

| 状态 / 数据 | 唯一权威所有者 | 其他组件的权限 |
|---|---|---|
| Run 状态 | Runtime Run Manager | 只能发命令或读状态 |
| Task 状态 | Runtime Task Scheduler / State Manager | Planner 只能提交候选计划 |
| Attempt / Lease | Worker Coordinator | Worker 只能用当前租约更新 |
| Node 状态 | Graph Executor Adapter | Runtime 读取汇总状态 |
| Checkpoint | Checkpoint Manager / Graph Adapter | Worker 请求保存，不直接改元数据 |
| Approval | Human Governance Service | 模型只能提出审批请求 |
| Resource Binding | Context Resolver | Planner 只能消费已解析引用 |
| Business Entity | 对应领域服务 | Agent 不直接写业务表 |
| Event Sequence | Event Store Writer | 发布器只读取 Outbox |
| Artifact | Artifact Service | Agent 产出候选，Verifier 标记可交付 |

### 6.1 事务边界

**事务 A：创建 Run**

- 插入 agent_run。
- 插入 agent_goal。
- 插入初始 agent_event。
- 插入 event_outbox。
- 提交后由调度器发现 QUEUED Run。

**事务 B：领取 Task**

- 通过条件更新领取 READY Task。
- 创建 agent_attempt。
- 写入 worker_id、lease_token_hash、lease_expires_at。
- 更新 Task 为 CLAIMED。
- 所有写入在同一事务内完成。

**事务 C：状态转换 + 事件**

- 检查当前状态和 version。
- 执行合法状态转换。
- version 递增。
- 分配 Run 内 event sequence。
- 插入 agent_event 和 event_outbox。
- 同一事务提交。

**事务 D：用户审批**

- 锁定 Interaction / Approval 记录。
- 校验响应用户、状态和 expires_at。
- 写入决策。
- 记录事件。
- 将 Run / Task 转入待恢复状态。
- 事务提交后由调度器恢复。

**事务 E：外部副作用结果**

- 外部调用前持久化幂等意图。
- 外部调用完成后写入 receipt / result。
- 更新幂等记录和业务动作状态。
- 如果领域服务与 Runtime 不共享事务，使用 Outbox / Inbox 或 Saga 语义，禁止假设跨服务 ACID。

---

# 7. 并发控制、Lease 与 fencing

## 7.1 Worker Lease

Worker 领取 Task 后获得租约：

- lease_token 只在 Worker 内存短暂持有，数据库保存其哈希或不可逆摘要。
- Worker 周期性 heartbeat 延长 lease_expires_at。
- 租约过期后，Reaper 将 Attempt 标记 ABANDONED，并在策略允许时重新排队。
- 旧 Worker 即使恢复，也不能提交状态或 Artifact。
- 每次领取都生成新的 fencing token / attempt_id；所有提交检查当前 Attempt 是否仍为 Task 的 active attempt。

## 7.2 乐观并发控制

agent_run.version、agent_task.version 用于 CAS 更新：

- UPDATE ... WHERE id = ? AND version = expected_version。
- 影响行数为 0 表示状态已被并发修改，调用方必须重新读取并决定是否重试。
- 禁止无条件覆盖状态。

## 7.3 资源互斥

Task.resource_lock_keys 用于描述资源冲突域。调度器必须避免两个非兼容写 Task 同时修改同一业务资源。锁租约必须有超时和 fencing，不能依赖进程内 Mutex。

---

# 8. 索引与查询模式建议

| 表 | 建议索引 | 支持查询 |
|---|---|---|
| agent_session | (tenant_id, owner_user_id, updated_at DESC) | 用户会话列表 |
| agent_run | (tenant_id, owner_user_id, created_at DESC), (status, updated_at) | Run 列表、恢复扫描 |
| agent_goal | (run_id, status) | Goal 汇总 |
| agent_task | (run_id, status), (status, priority, created_at), UNIQUE(run_id, plan_version, task_key) | 调度、任务树 |
| task_dependency | (successor_task_id), (predecessor_task_id) | 依赖解析 |
| agent_attempt | UNIQUE(task_id, attempt_no), (status, lease_expires_at) | Attempt 历史、过期租约 |
| node_execution | (attempt_id, started_at) | Graph 节点追踪 |
| run_checkpoint | UNIQUE(run_id, checkpoint_seq), (run_id, created_at DESC) | 最新 Checkpoint |
| resource_binding | (run_id, resource_type), (domain_ref, resource_version) | Run 资源解析 |
| agent_interaction | (run_id, status), (status, expires_at) | 待用户响应、过期扫描 |
| agent_approval | (run_id, decision), (decision, expires_at) | 待审批 |
| agent_event | UNIQUE(run_id, sequence), (run_id, occurred_at) | 事件回放 |
| event_outbox | (status, next_attempt_at, created_at) | 发布器拉取 |
| agent_artifact | UNIQUE(run_id, artifact_key, version) | 产物列表 |
| artifact_evidence | (artifact_id, claim_key), (verification_status) | 证据校验 |
| idempotency_record | UNIQUE(scope, idempotency_key), (status, updated_at) | 幂等查询、未知结果恢复 |
| run_budget_ledger | (run_id, budget_type, recorded_at) | 预算统计 |

索引必须以真实查询计划和数据规模验证；事件表增长后评估按时间或 tenant 分区、归档和保留策略。

---

# 9. API 契约边界（供下一份 API 设计承接）

本节仅定义资源和命令边界，不在本文冻结 URL、HTTP 方法或完整请求体。

| 操作 | 资源边界 | 关键校验 |
|---|---|---|
| 创建 Run | Run + Goal + 初始计划 | 用户身份、输入资源权限、幂等键 |
| 查询 Run | Run / Goal / Task / Artifact | tenant 和 owner 权限 |
| 查询 Task | Task / Attempt / Node | Run 访问权限 |
| 暂停 Run | Run command | 当前状态、Worker 取消协作 |
| 恢复 Run | Run command | Checkpoint 兼容、资源版本、授权 |
| 停止 Run | Run command | 取消令牌、外部副作用收敛 |
| 响应 Interaction | Interaction command | 响应用户、有效期、状态 |
| 审批动作 | Approval command | 动作摘要、资源版本、审批权限 |
| 查询事件 | Event cursor | Run 权限、sequence 游标 |
| 查询 Artifact | Artifact / Evidence | Artifact 访问权限、版本 |

命令接口应采用命令语义，而不是允许客户端直接 PATCH 任意状态字段。

---

# 10. 恢复与故障场景

| 故障 | 数据层处理 | Runtime 后续动作 |
|---|---|---|
| Worker 心跳丢失 | Lease 到期，Attempt 标记 ABANDONED | 检查外部副作用后重试或转 UNKNOWN |
| 模型调用超时 | 保存错误类别和预算消耗 | 有限重试或降级 |
| Tool 超时且结果未知 | Idempotency 置 UNKNOWN | 查询外部回执，禁止盲目重发 |
| Graph Checkpoint 损坏 | 校验和失败 | 回退到上一个有效 Checkpoint 或安全失败 |
| 用户审批过期 | Approval 标记 EXPIRED | 重新请求决策或取消 |
| 资源版本改变 | Binding 保持旧版本或 INVALIDATED | 询问用户或生成新计划 |
| 权限被撤销 | 阻断后续 Tool 调用 | 等待重新授权或取消 |
| SSE 连接断开 | Event Store 不受影响 | 客户端按 sequence 恢复 |
| 事件发布失败 | Outbox 保持待发布并退避 | 重试，超过上限进入 DEAD 并告警 |
| 用户停止时 Worker 迟到 | fencing 拒绝旧 Attempt 写入 | 对可补偿动作执行补偿或标记结果未知 |

---

# 11. 安全、隐私与数据保留

- tenant_id 和 owner_user_id 必须参与所有用户可见查询的权限条件。
- Resource Binding 不等于授权；每次执行外部工具前仍需检查实时权限。
- request_snapshot、input_snapshot 和 Artifact 可能包含个人资料，应按数据分类加密和设置保留期。
- 日志和 Event payload 不应存储 API Key、访问令牌或不必要的简历全文。
- 对象存储引用应采用不可猜测标识，访问通过短时授权 URL 或受控下载 API。
- 用户删除资源时，按数据保留策略删除或脱敏快照，并使关联 Binding 失效。
- 审计事件应保留足以说明谁在何时批准了什么动作的信息，但避免过度保存敏感内容。

---

# 12. 验收测试清单

| ID | 测试场景 | 预期结果 |
|---|---|---|
| DB-001 | 创建 Run | Run、Goal、Event、Outbox 同事务提交 |
| DB-002 | 创建循环 DAG | Plan Validator 拒绝计划，不进入调度 |
| DB-003 | Task 重试 | 创建新 Attempt，旧 Attempt 历史保留 |
| DB-004 | Worker 租约过期 | 旧 Worker 无法提交成功结果 |
| DB-005 | 并发更新 Run | CAS 只允许一个版本更新成功 |
| DB-006 | 同一幂等键重复调用 | 不重复产生外部副作用 |
| DB-007 | Tool 超时且回执未知 | 状态进入 UNKNOWN，先查回执 |
| DB-008 | 用户批准后资源版本变化 | 执行前复核失败，重新询问或重规划 |
| DB-009 | Interaction 重复提交 | 只有一次状态转换成功 |
| DB-010 | SSE 断线重连 | 按 sequence 无丢失、可去重回放 |
| DB-011 | Outbox 发布失败 | 事件仍持久化，后台可重试 |
| DB-012 | Checkpoint Schema 不兼容 | 不盲目恢复，走迁移或安全失败 |
| DB-013 | 用户删除资源 | Binding 失效，后续节点被阻断 |
| DB-014 | 多 Task 争用同一资源 | 锁 / fencing 阻止不安全并发写 |
| DB-015 | 预算并发扣减 | 不超过 Run 预算上限 |
| DB-016 | 终态 Run 恢复命令 | 拒绝恢复，要求新建 Run / fork |

---

# 13. 待决策项

以下项目不在逻辑 ER 阶段擅自冻结：

1. PostgreSQL 是否承担 Event Store 主存储，还是后续迁移到独立事件基础设施。
2. Graph Checkpoint 是完全由 LangGraph Saver 管理，还是统一由 Runtime Checkpoint Adapter 管理。
3. 对象存储选型与 Artifact 内容保留周期。
4. Event 是否按 tenant / 时间分区，以及保留与归档期限。
5. 是否需要独立 Approval 表，还是首期仅用 Interaction 承载；若有审批审计要求，建议保留独立表。
6. Run 是否允许并行的多个 active plan；默认建议单个 active plan，旧版本保留。
7. EXPIRED 是否作为 Run 终态，还是统一映射为 FAILED + reason。
8. Resource Binding 是否需要跨 Run 复用；默认不复用绑定记录，只复用领域资源本身。

---

## 14. 本阶段结论

推荐以 PostgreSQL 事务模型承载 Runtime 核心实体，以对象存储承载大体积 Checkpoint / Artifact 内容；采用 append-only Event + Transactional Outbox 保证状态变化可回放；采用 Attempt + Lease + fencing + Idempotency Record 保护分布式执行；采用 Resource Binding 固定执行输入版本；采用 Interaction / Approval 显式管理人机决策。

**最重要的边界：Run / Task 状态由 Runtime 管，Node 状态由 Graph Executor 管，业务实体由领域服务管，事件由 Event Store 管，用户决策由 Human Governance 管。**

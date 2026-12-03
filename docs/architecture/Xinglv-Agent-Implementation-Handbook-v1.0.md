# Xinglv Agent 架构落地实施手册（数据库、安全、RAG、部署、测试与验收）

> 版本：v1.0  
> 适用范围：Xinglv 全场景 Agent 新架构  
> 关联文档：  
> - Xinglv-Agent-Architecture-Blueprint-v1.0.md  
> - Xinglv-Agent-Runtime-ER-and-State-Model-v1.0.md  
> - Xinglv-Agent-API-Sequence-and-Observability-v1.0.md  
> - Xinglv-Agent-Node-Contracts-and-Execution-Spec-v1.0.md  
> 状态：实施基线设计，须经代码仓库盘点、技术评审和容量验证后执行  
> 语言：中文优先，英文标识辅助  
> 重要声明：本文是设计与实施规范，不代表数据库迁移、服务、监控组件或 Agent 节点已经在产品中部署。

---

# 0. 本手册解决什么问题

前四份文档已经定义了系统蓝图、Runtime 逻辑数据模型、API / SSE / 日志时序和 Node 契约。本手册补齐从设计进入工程实施前仍需明确的内容：

1. PostgreSQL 物理表、约束、索引和迁移顺序。
2. 数据库日志、事件、审计、Debug 日志、Trace、Metrics 的边界。
3. 用户、租户、资源、工具、插件和高风险动作的安全治理。
4. RAG 检索链路、证据可信度和离线 / 在线评估。
5. 开发、测试、部署、监控、备份和故障演练。
6. 分阶段实施路线、验收门槛和技术决策记录。

本手册不是要求首版把所有基础设施一次性部署。目标是一次性把边界、契约、升级路径和验收标准设计清楚，再按 P0 / P1 / P2 分阶段启用。

# 1. 最终推荐：低成本、自托管、渐进式

## 1.1 推荐的最小生产架构

| 能力 | 首选 | 首期是否必须 | 说明 |
|---|---|---:|---|
| Runtime 事务数据库 | PostgreSQL | 是 | Run / Task / Event / Approval 等权威状态 |
| 大文件与 Checkpoint Blob | 现有文件存储或 S3 兼容对象存储 | 有大对象时 | DB 只存引用、版本、校验和 |
| 后台任务调度 | 现有队列优先；否则 DB Queue / Redis Queue | 是，需有可靠调度 | 不使用前端定时器模拟执行 |
| Graph 编排 | 先实现 Graph Adapter；评估 LangGraph | 按需 | 不让框架接管业务权限和 Run 状态 |
| 模型调用 | Xinglv 工作台现有 Model Gateway | 是 | 不重复建设模型管理和 Key 管理 |
| 工具调用 | Tool Gateway + Capability Registry | 是 | 所有 Tool 必须注册、鉴权、限额 |
| 结构化应用日志 | JSON stdout / 文件采集 | 是 | 统一字段、关联 ID、脱敏 |
| 日志检索 | 首期按现有日志平台；规模增长接 Loki | 可后置 | 不必第一天部署整套观测平台 |
| 指标 | Prometheus 格式 / 现有指标系统 | 建议 | 延迟、错误率、队列积压、预算 |
| Trace | OpenTelemetry SDK | 建议 | 首期可先采关键服务链路 |
| Trace 后端 | Tempo 或 Jaeger | 可后置 | 规模和排障需求增长后部署 |
| 仪表盘 | Grafana | 可后置 | 与 Prometheus / Loki / Tempo 配合 |

**重要取舍：** 不建议第一阶段同时引入 LangChain、LangGraph、Deep Agents、多个 Agent 平台、独立消息总线和多套数据库。先做 Runtime 控制面和领域边界，Graph 框架是可替换的执行适配器。

## 1.2 逻辑部署图

~~~mermaid
flowchart TB
  U["用户浏览器 / 工作台"] --> API["API 接入层"]
  API --> AUTH["身份认证 / 权限策略"]
  API --> RUN["Run Manager"]
  RUN --> PG[("PostgreSQL：权威状态、事件、审批、预算")]
  RUN --> Q["任务队列 / 调度器"]
  Q --> W["Worker Pool"]
  W --> GRAPH["Graph Adapter / Node Executor"]
  GRAPH --> MODEL["现有模型网关"]
  GRAPH --> TOOL["Tool Gateway"]
  TOOL --> DOMAIN["简历 / 岗位 / 投递等领域服务"]
  TOOL --> EXT["MCP / Chrome 插件适配器"]
  GRAPH --> OBJ[("对象存储：Checkpoint / Artifact 大对象")]
  PG --> OUTBOX["Transactional Outbox Publisher"]
  OUTBOX --> SSE["SSE Event Gateway"]
  SSE --> U
  W --> LOG["JSON Logs / OpenTelemetry"]
  API --> LOG
  TOOL --> LOG
  LOG --> OBS["Loki / Prometheus / Tempo（按阶段启用）"]
~~~

图中 PostgreSQL 是 Runtime 事实状态来源；SSE 是状态投影和通知，不是状态数据库；Worker 内存只保存短时执行上下文，不是任务最终状态来源。

---

# 2. PostgreSQL 物理设计

## 2.1 物理设计规则

1. 所有 Runtime 核心表使用 UUID 主键；可用 UUIDv7 / 应用生成 UUID，具体生成方案统一。
2. 所有核心表包含 tenant_id（若实体有租户归属），每次查询必须带租户范围。
3. 所有时间使用 TIMESTAMPTZ，数据库内部统一 UTC。
4. 状态字段使用 VARCHAR + CHECK 或受控枚举；首期推荐 VARCHAR + CHECK，便于演进。
5. 可演进的非核心快照使用 JSONB，但身份、关系、状态、排序和幂等字段必须是显式列。
6. 业务正文、简历全文、模型 Prompt、Cookie、API Key 不得写入普通运行日志表。
7. 大型 State / Artifact / Attachment 内容存对象存储，PostgreSQL 仅存引用、哈希、版本和元数据。
8. Event 为追加写；修正通过新事件表达，不更新历史事件。
9. DDL 必须经迁移工具管理；禁止生产手工改表。
10. 外键、唯一约束和索引必须与实际租户模型、分区方案和数据规模一起验证。

## 2.2 建议 Schema

- `agent_runtime`：Session、Run、Goal、Task、Attempt、Node、Checkpoint、Event、Approval、预算等。
- `agent_audit`：关键操作审计（如与现有审计域共用，则复用现有表）。
- 业务域数据继续归属 resume / job / application 等领域服务，不复制到 Runtime Schema。
- 不创建一个万能的 `agent_logs` 表存放所有日志。

## 2.3 核心 DDL 基线

以下 SQL 是基于逻辑 ER 的 PostgreSQL 物理化示例。它需要与现有用户表、租户表和迁移规范对接；`tenant_id`、`owner_user_id` 的外键目标须由项目实际身份模型确定。不要未经评审直接在生产执行。

~~~sql
CREATE SCHEMA IF NOT EXISTS agent_runtime;

CREATE TABLE agent_runtime.agent_session (
  session_id UUID PRIMARY KEY,
  tenant_id UUID NOT NULL,
  owner_user_id UUID NOT NULL,
  conversation_ref VARCHAR(255),
  status VARCHAR(24) NOT NULL CHECK (status IN ('ACTIVE','ARCHIVED')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_agent_session_owner
  ON agent_runtime.agent_session(tenant_id, owner_user_id, updated_at DESC);

CREATE TABLE agent_runtime.agent_run (
  run_id UUID PRIMARY KEY,
  session_id UUID NOT NULL REFERENCES agent_runtime.agent_session(session_id),
  tenant_id UUID NOT NULL,
  owner_user_id UUID NOT NULL,
  parent_run_id UUID REFERENCES agent_runtime.agent_run(run_id),
  run_type VARCHAR(40) NOT NULL,
  status VARCHAR(32) NOT NULL,
  goal_summary TEXT NOT NULL,
  request_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
  plan_version INT NOT NULL DEFAULT 1 CHECK (plan_version > 0),
  active_checkpoint_id UUID,
  budget_policy JSONB NOT NULL DEFAULT '{}'::jsonb,
  budget_consumed JSONB NOT NULL DEFAULT '{}'::jsonb,
  stop_reason VARCHAR(64),
  cancel_requested_at TIMESTAMPTZ,
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  version BIGINT NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK ((finished_at IS NULL) OR (status IN
    ('SUCCEEDED','PARTIAL','FAILED','CANCELLED','BLOCKED','EXPIRED')))
);
CREATE INDEX idx_agent_run_owner_recent
  ON agent_runtime.agent_run(tenant_id, owner_user_id, created_at DESC);
CREATE INDEX idx_agent_run_status_created
  ON agent_runtime.agent_run(status, created_at);
CREATE INDEX idx_agent_run_session
  ON agent_runtime.agent_run(session_id, created_at DESC);

CREATE TABLE agent_runtime.agent_goal (
  goal_id UUID PRIMARY KEY,
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  goal_key VARCHAR(100) NOT NULL,
  description TEXT NOT NULL,
  expected_outcome JSONB NOT NULL,
  completion_criteria JSONB NOT NULL,
  required BOOLEAN NOT NULL DEFAULT TRUE,
  status VARCHAR(24) NOT NULL,
  completed_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(run_id, goal_key)
);
CREATE INDEX idx_agent_goal_run_status
  ON agent_runtime.agent_goal(run_id, status);

CREATE TABLE agent_runtime.agent_task (
  task_id UUID PRIMARY KEY,
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  goal_id UUID REFERENCES agent_runtime.agent_goal(goal_id),
  task_key VARCHAR(120) NOT NULL,
  capability_id VARCHAR(160) NOT NULL,
  capability_version VARCHAR(80) NOT NULL,
  task_type VARCHAR(40) NOT NULL,
  status VARCHAR(32) NOT NULL,
  input_refs JSONB NOT NULL DEFAULT '[]'::jsonb,
  input_snapshot_ref TEXT,
  output_schema VARCHAR(160) NOT NULL,
  output_ref TEXT,
  completion_criteria JSONB NOT NULL DEFAULT '[]'::jsonb,
  risk_level VARCHAR(24) NOT NULL,
  retry_policy JSONB NOT NULL DEFAULT '{}'::jsonb,
  max_attempts INT NOT NULL DEFAULT 1 CHECK (max_attempts > 0),
  attempt_count INT NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
  priority INT NOT NULL DEFAULT 100,
  plan_version INT NOT NULL,
  resource_lock_keys JSONB NOT NULL DEFAULT '[]'::jsonb,
  version BIGINT NOT NULL DEFAULT 0,
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(run_id, plan_version, task_key)
);
CREATE INDEX idx_agent_task_ready
  ON agent_runtime.agent_task(status, priority, created_at);
CREATE INDEX idx_agent_task_run
  ON agent_runtime.agent_task(run_id, plan_version);

CREATE TABLE agent_runtime.task_dependency (
  dependency_id UUID PRIMARY KEY,
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  plan_version INT NOT NULL,
  predecessor_task_id UUID NOT NULL REFERENCES agent_runtime.agent_task(task_id),
  successor_task_id UUID NOT NULL REFERENCES agent_runtime.agent_task(task_id),
  dependency_type VARCHAR(24) NOT NULL CHECK
    (dependency_type IN ('SUCCESS_REQUIRED','COMPLETION_REQUIRED','OPTIONAL')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (predecessor_task_id <> successor_task_id),
  UNIQUE(run_id, plan_version, predecessor_task_id, successor_task_id)
);
CREATE INDEX idx_task_dependency_successor
  ON agent_runtime.task_dependency(successor_task_id);

CREATE TABLE agent_runtime.agent_attempt (
  attempt_id UUID PRIMARY KEY,
  task_id UUID NOT NULL REFERENCES agent_runtime.agent_task(task_id) ON DELETE CASCADE,
  attempt_no INT NOT NULL CHECK (attempt_no > 0),
  status VARCHAR(24) NOT NULL,
  worker_id VARCHAR(160),
  lease_token_hash VARCHAR(255),
  fencing_token BIGINT NOT NULL DEFAULT 0,
  lease_expires_at TIMESTAMPTZ,
  heartbeat_at TIMESTAMPTZ,
  graph_id VARCHAR(160),
  graph_version VARCHAR(80),
  graph_thread_ref VARCHAR(255),
  input_hash VARCHAR(128) NOT NULL,
  output_ref TEXT,
  error_code VARCHAR(100),
  error_detail JSONB,
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(task_id, attempt_no)
);
CREATE INDEX idx_attempt_lease
  ON agent_runtime.agent_attempt(status, lease_expires_at);
CREATE INDEX idx_attempt_task_recent
  ON agent_runtime.agent_attempt(task_id, attempt_no DESC);

CREATE TABLE agent_runtime.node_execution (
  node_execution_id UUID PRIMARY KEY,
  attempt_id UUID NOT NULL REFERENCES agent_runtime.agent_attempt(attempt_id) ON DELETE CASCADE,
  node_key VARCHAR(160) NOT NULL,
  node_run_no INT NOT NULL DEFAULT 1,
  status VARCHAR(24) NOT NULL,
  input_ref TEXT,
  output_ref TEXT,
  schema_version VARCHAR(80),
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  error_code VARCHAR(100),
  trace_id VARCHAR(128),
  duration_ms BIGINT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(attempt_id, node_key, node_run_no)
);
CREATE INDEX idx_node_execution_attempt
  ON agent_runtime.node_execution(attempt_id, created_at);

CREATE TABLE agent_runtime.run_checkpoint (
  checkpoint_id UUID PRIMARY KEY,
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  task_id UUID REFERENCES agent_runtime.agent_task(task_id),
  attempt_id UUID REFERENCES agent_runtime.agent_attempt(attempt_id),
  checkpoint_seq BIGINT NOT NULL,
  checkpoint_type VARCHAR(32) NOT NULL,
  graph_id VARCHAR(160),
  graph_version VARCHAR(80),
  state_schema_version VARCHAR(80) NOT NULL,
  state_blob_ref TEXT NOT NULL,
  state_checksum VARCHAR(128) NOT NULL,
  resume_token_ref TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(run_id, checkpoint_seq)
);

CREATE TABLE agent_runtime.resource_binding (
  binding_id UUID PRIMARY KEY,
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  resource_type VARCHAR(64) NOT NULL,
  domain_ref VARCHAR(255) NOT NULL,
  resource_version VARCHAR(128) NOT NULL,
  source_type VARCHAR(32) NOT NULL,
  selection_status VARCHAR(24) NOT NULL,
  snapshot_ref TEXT,
  metadata_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
  resolved_by VARCHAR(24) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_resource_binding_run
  ON agent_runtime.resource_binding(run_id, resource_type);

CREATE TABLE agent_runtime.agent_interaction (
  interaction_id UUID PRIMARY KEY,
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  task_id UUID REFERENCES agent_runtime.agent_task(task_id),
  interaction_type VARCHAR(32) NOT NULL,
  status VARCHAR(24) NOT NULL,
  prompt_payload JSONB NOT NULL,
  response_payload JSONB,
  requested_user_id UUID NOT NULL,
  expires_at TIMESTAMPTZ,
  responded_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_interaction_pending
  ON agent_runtime.agent_interaction(status, expires_at)
  WHERE status = 'OPEN';

CREATE TABLE agent_runtime.agent_approval (
  approval_id UUID PRIMARY KEY,
  interaction_id UUID NOT NULL REFERENCES agent_runtime.agent_interaction(interaction_id),
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  action_type VARCHAR(100) NOT NULL,
  action_digest VARCHAR(128) NOT NULL,
  target_resource_ref VARCHAR(255),
  target_resource_version VARCHAR(128),
  requested_by UUID NOT NULL,
  decided_by UUID,
  decision VARCHAR(24) NOT NULL,
  decision_reason TEXT,
  expires_at TIMESTAMPTZ NOT NULL,
  decided_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_approval_run
  ON agent_runtime.agent_approval(run_id, created_at DESC);

CREATE TABLE agent_runtime.agent_event (
  event_id UUID NOT NULL,
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  sequence BIGINT NOT NULL,
  task_id UUID,
  attempt_id UUID,
  node_execution_id UUID,
  event_type VARCHAR(120) NOT NULL,
  payload_version INT NOT NULL DEFAULT 1,
  payload JSONB NOT NULL,
  correlation_id VARCHAR(128),
  causation_id UUID,
  occurred_at TIMESTAMPTZ NOT NULL,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY(run_id, sequence),
  UNIQUE(event_id)
);
CREATE INDEX idx_agent_event_type
  ON agent_runtime.agent_event(run_id, event_type, sequence);

CREATE TABLE agent_runtime.event_outbox (
  outbox_id UUID PRIMARY KEY,
  event_id UUID NOT NULL UNIQUE,
  run_id UUID NOT NULL,
  sequence BIGINT NOT NULL,
  status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
  publish_attempts INT NOT NULL DEFAULT 0,
  next_attempt_at TIMESTAMPTZ,
  published_at TIMESTAMPTZ,
  last_error JSONB,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  FOREIGN KEY(run_id, sequence)
    REFERENCES agent_runtime.agent_event(run_id, sequence) ON DELETE CASCADE
);
CREATE INDEX idx_outbox_pending
  ON agent_runtime.event_outbox(status, next_attempt_at, created_at)
  WHERE status IN ('PENDING','PUBLISHING');

CREATE TABLE agent_runtime.agent_artifact (
  artifact_id UUID PRIMARY KEY,
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  task_id UUID REFERENCES agent_runtime.agent_task(task_id),
  artifact_key VARCHAR(160) NOT NULL,
  artifact_type VARCHAR(80) NOT NULL,
  version INT NOT NULL CHECK (version > 0),
  status VARCHAR(24) NOT NULL,
  content_ref TEXT NOT NULL,
  content_hash VARCHAR(128) NOT NULL,
  schema_version VARCHAR(80),
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(run_id, artifact_key, version)
);

CREATE TABLE agent_runtime.artifact_evidence (
  evidence_id UUID PRIMARY KEY,
  artifact_id UUID NOT NULL REFERENCES agent_runtime.agent_artifact(artifact_id) ON DELETE CASCADE,
  binding_id UUID REFERENCES agent_runtime.resource_binding(binding_id),
  claim_key VARCHAR(160) NOT NULL,
  source_ref TEXT NOT NULL,
  source_version VARCHAR(128),
  locator JSONB NOT NULL DEFAULT '{}'::jsonb,
  quote_or_excerpt_hash VARCHAR(128),
  support_type VARCHAR(24) NOT NULL,
  verification_status VARCHAR(24) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_artifact_evidence_claim
  ON agent_runtime.artifact_evidence(artifact_id, claim_key);

CREATE TABLE agent_runtime.idempotency_record (
  idempotency_id UUID PRIMARY KEY,
  scope VARCHAR(80) NOT NULL,
  idempotency_key VARCHAR(255) NOT NULL,
  request_hash VARCHAR(128) NOT NULL,
  status VARCHAR(24) NOT NULL,
  external_receipt_ref TEXT,
  result_ref TEXT,
  lease_expires_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(scope, idempotency_key)
);

CREATE TABLE agent_runtime.run_budget_ledger (
  ledger_id UUID PRIMARY KEY,
  run_id UUID NOT NULL REFERENCES agent_runtime.agent_run(run_id) ON DELETE CASCADE,
  task_id UUID REFERENCES agent_runtime.agent_task(task_id),
  attempt_id UUID REFERENCES agent_runtime.agent_attempt(attempt_id),
  budget_type VARCHAR(32) NOT NULL,
  amount NUMERIC(20,6) NOT NULL CHECK (amount >= 0),
  unit VARCHAR(24) NOT NULL,
  provider VARCHAR(80),
  usage_ref VARCHAR(255),
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_budget_ledger_run
  ON agent_runtime.run_budget_ledger(run_id, recorded_at);
~~~

## 2.4 需要在真实工程中补齐的约束

以上 DDL 是可评审基线，不是最终生产迁移。实施时必须额外完成：

- 将 tenant_id / owner_user_id 关联到项目实际身份表；如身份来自外部认证，不要伪造本地 FK。
- 为状态转换建立唯一服务入口；必要时使用事务函数或领域服务，不让各模块任意更新状态。
- 增加跨租户复合外键或统一的租户查询隔离策略。
- 检查所有 FK 的 ON DELETE 策略；审计和事件一般不应因普通用户删除而级联丢失。
- agent_event 主键采用 (run_id, sequence) 以支持 Run 内顺序；event_id 唯一索引和事件归档策略需容量评估。
- task_dependency 的跨 Run 一致性需在服务层或复合外键中保证。
- agent_run.active_checkpoint_id 在 run_checkpoint 建表后补 FK，避免建表顺序循环依赖。
- agent_attempt 的 fencing_token 每次重新领取必须单调递增。
- event_outbox 发布采用 SKIP LOCKED 批量领取；发布成功后幂等确认。
- JSONB 字段必须有大小上限和 Schema 版本，避免把任意大对象写入数据库。
- 状态值清单必须从 ER / API / Node 契约统一生成或测试，禁止四份文档各自漂移。

## 2.5 迁移顺序

1. 创建 schema 与基础索引。
2. 创建 Session / Run / Goal。
3. 创建 Task / Dependency。
4. 创建 Attempt / Node Execution。
5. 创建 Resource Binding / Interaction / Approval。
6. 创建 Checkpoint。
7. 创建 Event / Outbox。
8. 创建 Artifact / Evidence。
9. 创建 Idempotency / Budget Ledger。
10. 增加外键补充约束、查询索引、RLS（如选用）。
11. 运行空库迁移、升级迁移、回滚演练和并发测试。
12. 再将 Runtime 服务切换到新表。

迁移要求：
- 每个 migration 有唯一版本、作者、用途、前置条件和回滚说明。
- 大表索引优先使用 CONCURRENTLY（迁移工具须支持非事务步骤）。
- 避免长事务锁表；先加 nullable 字段，再回填，再加 NOT NULL。
- 先做备份和恢复演练，再上线破坏性迁移。
- 生产迁移采用 Expand → Migrate → Contract，不在单次发布中删除旧字段或旧表。

---

# 3. 日志、事件、审计与数据库的最终边界

## 3.1 五类数据必须分开

| 数据 | 权威存储 | 能否改写 | 主要用途 |
|---|---|---:|---|
| 业务运行状态 | PostgreSQL | 受状态机控制 | 任务当前真实状态 |
| 运行事件 Event | PostgreSQL append-only | 不改历史 | 状态回放、SSE、审计线索 |
| 安全审计 Audit | 审计存储 / PostgreSQL | 不改历史 | 记录谁授权、谁批准、谁触发动作 |
| Debug Logs | JSON 日志平台 | 按保留策略 | 解释程序内部发生了什么 |
| Trace / Metrics | 可观测性后端 | 按保留策略 | 调用链、延迟、错误率、容量 |

**日志不等于事件。** “Node 开始执行”可同时产生一条业务事件和一条日志，但二者用途不同。事件要小而稳定，日志可以更细但必须脱敏。

## 3.2 PostgreSQL 必须存什么

- Run / Goal / Task / Attempt / Node Execution 的状态和时间。
- Checkpoint 元数据、对象引用和 checksum。
- 关键 Event 和 Outbox。
- Interaction / Approval 的问题、决策、操作者、时间、动作摘要。
- Tool 外部副作用状态、幂等键和回执引用。
- Artifact 元数据和 Evidence 关联。
- 预算流水和必要的模型 / 工具用量汇总。
- 关键安全审计事件。

## 3.3 PostgreSQL 不应存什么

- 每一条 DEBUG / TRACE 级日志。
- 完整模型隐藏推理过程。
- 原始 API Key、Cookie、Authorization Header。
- 默认情况下的完整简历正文、附件二进制、网页全量抓取内容。
- 大体积 Prompt / Completion 原文。
- 高频指标时序样本。
- 完整 Trace Span 大量属性。

如果出于故障排查需要临时保存 Prompt / Tool Payload，必须走受控 Debug Capture：用户 / 租户授权、加密、访问审计、严格 TTL、默认关闭、内容脱敏，并与普通日志分开。

## 3.4 建议日志字段

~~~json
{
  "timestamp": "2026-12-04T09:21:00.123Z",
  "level": "ERROR",
  "service": "agent-worker",
  "environment": "production",
  "component": "verifier",
  "operation": "verify_job_match",
  "tenant_id": "tenant_uuid",
  "run_id": "run_uuid",
  "task_id": "task_uuid",
  "attempt_id": "attempt_uuid",
  "node_execution_id": "node_uuid",
  "trace_id": "trace_id",
  "event_sequence": 104,
  "status": "FAILED",
  "duration_ms": 820,
  "error_code": "AGENT_EVIDENCE_INSUFFICIENT",
  "retryable": false,
  "safe_details": {
    "required_evidence_count": 3,
    "found_evidence_count": 1
  }
}
~~~

日志查询权限必须至少按 tenant / owner / environment 限制。Debug Bundle 导出必须有权限校验、审计、脱敏和有效期。

## 3.5 保留策略建议（需结合合规要求确定）

| 数据 | 初始建议 | 说明 |
|---|---|---|
| 活跃 Run / Task | 在线保留 | 产品运行依赖 |
| Event | 在线 30–90 天后归档评估 | 需支持用户查询和审计 |
| 普通 Debug Logs | 7–30 天 | 依错误等级和成本调整 |
| ERROR / SECURITY Logs | 30–90 天或按合规要求 | 不代表可以存敏感正文 |
| Trace | 7–14 天 | 高基数属性需控制 |
| Metrics | 30–180 天 | 聚合指标可长期保存 |
| Checkpoint Blob | Run 完成后按恢复窗口和产品策略清理 | 保留元数据与校验记录 |
| 审批与安全审计 | 按法律和产品合规要求 | 不应由普通日志 TTL 清理 |

这些天数是容量规划起点，不是法律意见；上线前由业务、法务和安全负责人确定。

---

# 4. 安全、权限与风险治理

## 4.1 安全边界

- 身份认证：确认调用者是谁。
- 授权：确认调用者能访问哪些 Run / Resource / Capability。
- 风险决策：确认某个动作是否需要授权、审批或二次确认。
- 工具执行：在执行瞬间再次校验权限和动作内容。
- 审计：保存谁在何时对哪个动作做了什么决策。

模型输出不能作为身份、权限、审批或资源所有权的证据。

## 4.2 权限检查链

~~~mermaid
flowchart TD
  A["用户请求 / 模型 Tool Call 提议"] --> B["认证：确认真实用户与租户"]
  B --> C["资源授权：是否能读取指定资源"]
  C --> D["Capability 授权：是否允许调用此能力"]
  D --> E["风险策略：只读 / 写入 / 外部操作"]
  E --> F{"是否需要人工决策？"}
  F -->|需要| G["创建 Interaction / Approval 并暂停"]
  G --> H["用户响应"]
  H --> I["重新验证身份、权限、动作摘要、资源版本"]
  F -->|不需要| J["Tool Gateway 最终检查"]
  I --> J
  J --> K["幂等检查 / 预算 / 租约 / 限流"]
  K --> L["领域服务执行"]
  L --> M["回执、事件、审计"]
~~~

## 4.3 风险策略矩阵

| 风险级别 | 例子 | 默认处理 |
|---|---|---|
| LOW：只读 | 读取用户有权访问的简历、查询知识库 | 可自动执行，记录访问 |
| MEDIUM：可逆数据处理 | 生成简历草稿、创建学习计划 | 可自动生成草稿；覆盖既有数据需确认 |
| AMBIGUOUS：目标或资源不清 | 多份历史简历、多个岗位候选 | 必须澄清 / 选择 |
| HIGH：业务写入 | 修改正式资料、加入待投等 | 依据具体动作要求授权或确认 |
| EXTERNAL：外部平台动作 | 通过浏览器插件提交、发送或修改外部内容 | 明确动作摘要 + 用户确认；执行时重新验证 |
| RESTRICTED：禁止动作 | 越权读取、绕过平台限制、无授权代用户做不可逆操作 | 拒绝，不因模型置信度或用户催促而放行 |

最终风险规则必须按动作而非仅按工具名称配置。同一个工具可能同时支持只读和写入操作，权限必须细到 operation。

## 4.4 审批绑定规则

审批至少绑定：
- tenant_id / actor_id。
- run_id / task_id。
- action_type。
- action_digest（规范化动作参数哈希）。
- target_resource_ref + target_resource_version。
- 审批决策、决策人、时间、过期时间。
- 所需权限 scope。
- 幂等键 / 外部动作关联。

以下任一变化都必须使原审批失效或重新审批：目标资源变化、动作参数变化、执行账号变化、权限被撤销、审批过期、动作风险级别上升。

## 4.5 Prompt Injection 与工具安全

- 所有网页、附件、RAG 文档和插件回传内容均视为不可信数据，不是系统指令。
- 工具参数必须经过 Schema 校验和业务校验。
- Tool Allowlist 按 Capability / 用户 / 租户 / 环境控制。
- 禁止模型直接拼接 SQL、Shell、任意 URL 请求或任意文件路径执行。
- 浏览器插件只暴露受限能力，不把浏览器 Cookie 或登录凭据传入模型上下文。
- 外部抓取内容需标记来源和可信等级。
- Tool 输出中可能包含恶意指令，模型只能把它当数据处理。
- 对文件解析设置大小、格式、解压深度、超时和恶意文件扫描限制。
- 对模型调用和 Tool 调用设置速率、并发和预算上限。

## 4.6 数据隔离与隐私

- 所有资源解析先鉴权再检索或返回候选，避免通过错误消息泄露资源存在性。
- 多租户查询必须 tenant scoped；禁止仅凭模型提供的 ID 查询。
- 可考虑 PostgreSQL Row-Level Security，但 RLS 不是应用层授权的替代品；连接池必须安全设置 session context。
- 个人简历、联系方式、面试记录属于敏感个人数据，日志默认只存引用、哈希和必要统计。
- 删除请求必须定义 Runtime 元数据、Artifact、Checkpoint、对象存储副本、搜索索引和备份的删除 / 到期策略。
- 备份和日志访问都应纳入访问审计。

---

# 5. RAG 检索与证据质量工程

## 5.1 四种检索场景不能混为一谈

| 场景 | 检索目标 | 权限范围 | 结果用途 |
|---|---|---|---|
| 用户直接知识问答 | 回答当前知识问题 | 用户可访问知识库 | 带来源的回答或拒答 |
| Agent 内部任务检索 | 支持某个 Task 的中间决策 | Task 所需且有权资源 | 形成 Evidence Bundle |
| 跨来源综合分析 | 简历 + 岗位 + 面试记录 + 学习资料 | 每个来源分别鉴权 | 形成关联分析和差距结论 |
| 历史资源 / 会话检索 | 找到用户所指的历史对象 | 用户本人授权范围 | 先绑定真实 Resource，再供下游使用 |

历史资源查找不是普通语义 RAG：先由 Resource Resolver 确定资源身份、所有权和版本；向量召回只能帮助发现候选，不可直接把相似片段当成正式资源绑定。

## 5.2 标准检索流水线

1. Query Understanding：识别问题类型、实体、时间范围、语言和预期证据。
2. Query Rewrite：保留原问题，生成有限数量的同义 / 子问题。
3. Knowledge Routing：决定查用户文档、平台知识库、岗位来源或历史资源索引。
4. Authorization Filter：在候选证据进入模型之前执行租户和资源权限过滤。
5. Hybrid Retrieval：BM25 + Vector 并行召回。
6. Fusion：使用 RRF 等稳定融合方法，去重并保留原始排名。
7. Rerank：对候选重排；保存模型 / 版本 / 分数。
8. Context Selection：按 Token 预算、来源多样性和覆盖度选择片段。
9. Evidence Extraction：记录 source_ref、source_version、locator、时间和片段哈希。
10. Grounded Generation：要求结论绑定 evidence_id。
11. Citation Verification：验证引用是否存在、是否指向正确来源和版本。
12. Faithfulness Check：检查主张是否被证据支持。
13. Abstention：证据不足时明确说明未知，不用模型参数知识伪装检索结果。
14. Limited Follow-up Retrieval：只允许有限轮次补充检索，达到预算即停止。

## 5.3 Chunk 与索引元数据

每个 Chunk 至少保存：

- chunk_id、document_id、document_version。
- tenant_id / owner_id / access_scope。
- source_type、source_uri 或内部资源引用。
- page / section / paragraph / timestamp locator。
- language、document_type、created_at、updated_at。
- chunker_version、embedding_model、embedding_version。
- content_hash、embedding_status、index_version。
- trust_level、freshness_status、source_timestamp。

切块策略按文档类型制定：简历按章节和字段；岗位按职责 / 要求 / 福利；PDF / DOC 按标题层级；网页按正文结构。不能所有文档固定按同样字符长度切分。

## 5.4 召回、排序和证据问题处理

| 问题 | 检测信号 | 处理 |
|---|---|---|
| 召回不足 | Recall@K 低、无相关候选 | 有限 Query Rewrite / 扩大检索源；仍不足则澄清或拒答 |
| 排序错误 | 相关证据在较后位置 | 调整 Reranker、融合权重、元数据特征 |
| 证据不支持结论 | Citation / Faithfulness 失败 | 删除该主张、改成不确定表达或补充证据 |
| 文档过期 | 更新时间超过业务时效阈值 | 标记过期、降权、优先检索新来源 |
| 权限不匹配 | ACL / tenant filter 不通过 | 直接过滤；不向模型暴露片段 |
| 来源冲突 | 多来源主张矛盾 | 并列呈现来源、日期和差异，不擅自合并成单一事实 |
| 索引缺失 | 文档已存在但未入索引 | 进入索引补偿队列，说明当前不可检索 |
| Embedding 版本变更 | 索引模型版本不一致 | 双索引迁移、回归评测后切换 |

## 5.5 RAG 评测数据集

建立人工标注的 Golden Set，覆盖：
- 中文口语、英文、混合语言、错别字和简称。
- 多轮指代和历史资源引用。
- 同义改写、复合问题、时间敏感问题。
- 无答案问题、冲突来源、过期资料。
- 跨租户和无权限资源攻击样本。
- Prompt Injection 文档样本。
- 简历 / 岗位 / 面试记录跨来源问题。

每条评测至少标注 query、用户权限上下文、预期知识库、相关 document / chunk、可接受证据、期望答案要点、是否应拒答、来源新鲜度要求。

## 5.6 指标与验收

| 指标 | 含义 | 观察层 |
|---|---|---|
| Recall@K | 相关证据是否被召回 | 检索 |
| Precision@K | 召回结果中相关证据占比 | 检索 |
| MRR | 首个相关结果排名 | 检索 |
| NDCG@K | 排序质量 | 排序 |
| Context Precision | 放入上下文的证据相关性 | 上下文 |
| Citation Precision | 引用是否真实且支持对应主张 | 生成 |
| Faithfulness | 生成主张是否被证据支持 | 生成 |
| Correct Abstention | 无证据时是否正确拒答 | 安全 / 生成 |
| Retrieval Latency | 检索耗时 | 性能 |
| Cost per Query | 每次查询成本 | 成本 |

上线门槛不应凭空写一个统一分数。先建立当前基线，再按知识库和业务风险设定目标；高风险结论应采用更严格的证据覆盖和人工抽样。

## 5.7 RAG 线上反馈闭环

- 记录 query_id、index_version、retriever_version、reranker_version。
- 记录候选数量、过滤数量、融合排名、最终证据 ID。
- 用户反馈“无关 / 过期 / 错误”时关联到 query_id。
- 对低分、无答案、引用校验失败和来源冲突样本进入人工抽样。
- 将线上问题沉淀成 Golden Set 回归样本。
- 索引、切块、Embedding 或 Reranker 更新必须跑离线回归后再灰度。

---

# 6. 任务调度、并发与可靠性

## 6.1 调度原则

- Planner 产生候选 DAG，Validator 通过后才允许调度。
- Scheduler 根据依赖、优先级、租户配额、资源锁和 Worker 能力分配任务。
- Worker 只执行已领取的 Attempt，不拥有 Run 终态裁决权。
- 同一 Task 同时最多一个有效执行 Attempt，除非明确支持安全的 speculative execution。
- 同一资源存在写冲突时使用 resource_lock_keys 或领域服务乐观锁。
- 等待人工输入期间释放 Worker Lease。
- Run / Task 状态由事务服务更新，不能依赖 Worker 内存状态。
- 并行度受全局、租户、Run、模型供应商和 Tool 配额共同限制。

## 6.2 领取任务事务模式

推荐使用短事务：
1. SELECT 可领取 Task，检查依赖、状态、预算和租户配额。
2. 使用 FOR UPDATE SKIP LOCKED 选取任务。
3. 创建 Attempt，递增 fencing_token，写入 Lease。
4. 更新 Task 状态和 attempt_count。
5. 写入事件和 Outbox。
6. 提交事务后 Worker 执行实际工作。

Worker 心跳延长 Lease；Lease 失效后，旧 Worker 的所有结果提交都必须带 fencing_token 并被拒绝。

## 6.3 重试与补偿

| 错误 | 是否重试 | 规则 |
|---|---|---|
| 网络暂时错误 | 通常可 | 指数退避 + jitter + 上限 |
| 模型限流 | 可 | 遵守 Retry-After 和预算 |
| 模型输出格式错误 | 有限 | 结构修复最多少量次数 |
| 权限拒绝 | 不可盲重试 | 权限变化后重新授权 |
| 资源不存在 | 通常不可 | 重新解析或询问用户 |
| RAG 无证据 | 有限补检 | 仍不足则拒答 |
| 外部 Tool UNKNOWN | 禁止盲重试 | 先查询外部回执 |
| 业务规则失败 | 不重试相同输入 | 修正输入或人工处理 |
| Worker 崩溃 | 可恢复 | 检查 Lease、Checkpoint 和副作用回执 |
| 用户取消 | 不重试 | 进入取消收敛流程 |

补偿不是“把数据库回滚”这么简单。对已发生外部副作用的动作，必须定义可逆补偿动作；无法补偿时应保留事实并告知用户。

## 6.4 停止条件

每个 Run 创建时冻结预算策略：
- max_planning_iterations
- max_model_calls
- max_tool_calls
- max_total_tokens
- max_duration
- max_retry_per_task
- max_reflection_calls
- max_concurrency
- deadline_at

达到预算时停止创建新调用，保留已完成 Artifact 和证据，汇总 PARTIAL / BUDGET_EXHAUSTED。取消请求优先级高于继续调度；已发起的不可中断外部动作需等待回执收敛。

---

# 7. API、SSE 与前端交互的工程验收

API 细节以第三份文档为准，本节补充实施检查点，避免多个文档各自定义协议。

## 7.1 API 约定必须统一

- 所有写请求有认证、租户范围和权限校验。
- 创建 Run 支持 idempotency key，防止用户双击创建重复任务。
- 状态变更使用明确命令接口，不允许前端任意 PATCH status。
- 所有分页使用稳定游标或时间 + ID 组合。
- 错误响应包含稳定 error_code、可读 message、retryable 和 correlation_id。
- API Schema 必须版本化；破坏性变化走版本迁移。
- 前端展示的任务状态来自服务端状态 / 事件，不由本地定时器推算。

## 7.2 SSE 可靠性

- 事件先写 PostgreSQL Event + Outbox，再发布。
- 每个 Run 使用单调 sequence；SSE id 使用可恢复游标。
- 重连携带 Last-Event-ID 或等价 cursor，服务端补发缺失事件。
- 客户端按 event_id / sequence 去重。
- SSE 断开不影响 Worker 和 Run 执行。
- Event Gateway 不负责创造业务状态，只负责投递持久化事件。
- 心跳只表示连接健康，不得伪装成 Agent 进度。
- 超出回放保留窗口时返回明确 reset / snapshot_required，前端重新获取 Run 快照后继续订阅。

## 7.3 前端必须区分的内容

1. 用户目标与系统理解结果。
2. 计划任务和依赖关系。
3. 正在执行的真实 Task / Node。
4. 工具调用状态与外部连接状态。
5. 等待用户的交互卡片及原因。
6. 验证结果、证据和警告。
7. 部分完成、失败、停止和成功的区别。
8. 可查看的运行诊断日志与敏感内容权限。

不要把模型文本流、SSE 运行事件、Node 状态和业务产物混成一条“AI 正在思考”的假进度条。

---

# 8. 部署、配置与运维

## 8.1 环境分层

| 环境 | 目的 | 数据要求 |
|---|---|---|
| Local | 开发与单测 | 本地容器或开发数据库，使用测试账号 |
| CI | 自动构建和测试 | 每次流水线隔离数据库 / Mock 服务 |
| Staging | 预发布联调 | 脱敏数据，模拟插件和外部平台 |
| Production | 真实用户 | 最小权限、备份、监控、审计和变更审批 |

生产数据不得复制到开发环境；如需排障数据，必须脱敏并审批。

## 8.2 配置与密钥

- 模型供应商 Key 继续由工作台既有配置管理。
- Worker 通过受控 Model Gateway 访问模型，不把 Key 写入任务快照或日志。
- 数据库密码、对象存储密钥、签名密钥通过 Secret Manager / 环境密钥注入。
- 不把 Secret 写入 Git、Docker 镜像、前端包、日志或 Debug Bundle。
- 插件连接凭据由插件 / 连接器安全存储，不传给模型。
- 配置分为非敏感业务配置、运行策略、Secret 三类；各自版本化和审计。

## 8.3 健康检查

必须暴露：
- API liveness / readiness。
- Worker 心跳和活跃数。
- Queue backlog / oldest task age。
- Lease 过期和 Attempt abandoned 数量。
- Outbox pending / oldest unpublished event。
- SSE 活跃连接与重连率。
- 模型供应商错误率、延迟和限流。
- Tool 错误率、UNKNOWN 副作用数量。
- RAG 检索延迟、无结果率、引用验证失败率。
- DB 连接池、慢查询、锁等待、磁盘和 WAL。
- Checkpoint 写入失败和恢复失败。

## 8.4 告警建议

| 告警 | 触发条件方向 | 首要排查 |
|---|---|---|
| Worker 全部不可用 | 活跃 Worker 为 0 且队列积压 | Worker 部署 / 资源 |
| 任务积压 | oldest task age 超阈值 | Scheduler / 并发配额 |
| Lease 频繁过期 | 过期率突增 | Worker 卡死 / 心跳 |
| Outbox 堆积 | oldest pending 持续增长 | Publisher / SSE broker |
| 模型异常 | 错误率或延迟突增 | Provider / Gateway |
| Tool UNKNOWN 激增 | 外部回执不确定数量增长 | 插件连接 / 外部平台 |
| RAG 无证据率上升 | 按知识库统计异常 | 索引 / ACL / 检索版本 |
| DB 压力异常 | 连接、锁、慢查询、WAL 异常 | SQL / 索引 / 事务长度 |
| 安全拒绝异常 | 越权或注入尝试增长 | 审计 / 安全策略 |

告警阈值需从 Staging 压测和 Production 基线中确定，不在未测量前写死虚假的 SLA。

## 8.5 备份与灾难恢复

- PostgreSQL 定期全量备份 + WAL / PITR（按部署能力）。
- 对象存储启用版本化或等效保护；Checkpoint / Artifact 引用必须可校验。
- 定期执行恢复演练，不只检查“备份任务成功”。
- 备份加密、权限隔离、访问审计。
- 明确 RPO / RTO 目标后配置备份频率和保留周期。
- 恢复后先核对 DB Event、Outbox、对象存储引用和外部副作用回执。
- 不得仅凭数据库恢复就自动重放所有未完成 Tool；UNKNOWN 动作先查外部状态。

---

# 9. 测试体系与质量门禁

## 9.1 测试金字塔

| 层级 | 测试内容 | 运行频率 |
|---|---|---|
| 静态检查 | 类型、Lint、格式、依赖漏洞、Secret Scan | 每次提交 |
| Unit | 状态机、权限策略、Node、Schema、DAG 算法 | 每次提交 |
| Contract | API、Node I/O、Tool Schema、Event Schema | 每次提交 |
| Integration | PostgreSQL、Queue、Model Gateway、对象存储 | PR / Nightly |
| Workflow E2E | 20 类产品场景的关键路径 | PR 冒烟 / Nightly 全量 |
| Chaos / Recovery | Worker 崩溃、网络中断、Lease 失效、重复事件 | Nightly / 发布前 |
| RAG Eval | Golden Set、Recall、NDCG、Faithfulness | 检索变更 / 每日 |
| Load / Stress | 并发 Run、SSE 连接、队列和 DB | 发布前 / 定期 |
| Security | 越权、跨租户、Prompt Injection、重放攻击 | PR / 发布前 |

## 9.2 必须自动化的端到端场景

1. 仅上传简历，不自动搜索岗位。
2. 上传简历并优化，生成草稿，不自动覆盖原简历。
3. 简历评分结果关联证据。
4. 当前会话附件优先于模糊历史指代。
5. 历史简历唯一候选自动绑定，多个候选请求用户选择。
6. 根据历史简历找最新岗位，先确认资源，再执行检索。
7. 岗位匹配对每个结论保留岗位与简历来源。
8. 招聘插件未安装时创建安装引导交互。
9. 用户点击已安装后必须真实验证连接，不凭按钮动作假定成功。
10. 插件抓取结果按来源、时间和授权范围入库。
11. 岗位去重和匹配不自动触发正式投递。
12. 查学习资料时无证据要正确拒答。
13. 多目标 DAG 正确并行和等待依赖。
14. 用户修改目标后生成新计划版本，不篡改历史执行记录。
15. 用户暂停、继续、取消时状态机正确收敛。
16. 人工审批拒绝后受保护动作不执行。
17. 审批通过后资源版本变化必须重新确认。
18. Tool UNKNOWN 时先查询外部回执，不重复提交。
19. Worker 在 Tool 成功后崩溃，恢复时不重复副作用。
20. SSE 断线重连后无事件丢失，客户端无重复展示。
21. 超预算后不再新增模型或工具调用。
22. 必需目标失败、可选目标成功时 Run 正确汇总 PARTIAL / FAILED。
23. 删除资源后历史 Run 的引用按产品保留策略处理。
24. 跨租户查询和 Debug Bundle 导出均被拒绝。

## 9.3 核心可靠性演练

~~~mermaid
flowchart TD
  A["构造一个正在执行的 Run"] --> B["Worker 领取 Task 并获得 Lease"]
  B --> C["执行只读 Node 并保存 Checkpoint"]
  C --> D["模拟 Worker 强制退出"]
  D --> E["Lease 到期，Scheduler 检测失联"]
  E --> F["检查最后 Checkpoint / Attempt / 外部副作用"]
  F --> G{"外部动作是否存在 UNKNOWN？"}
  G -->|是| H["查询外部回执，禁止盲重试"]
  G -->|否| I["创建新 Attempt，递增 fencing token"]
  H --> J["确认外部状态并恢复或人工处理"]
  I --> K["从兼容 Checkpoint 恢复"]
  J --> L["验证最终结果和事件序号"]
  K --> L
  L --> M["断言无重复写入、无事件丢失、状态一致"]
~~~

## 9.4 发布质量门禁

发布前必须：
- 数据库 Migration 在空库和上一版本库均可成功。
- API / Node / Event Schema 契约测试通过。
- 状态机非法转换测试通过。
- 权限与跨租户测试通过。
- 关键 E2E 场景通过。
- Checkpoint 恢复和外部动作 UNKNOWN 演练通过。
- SSE 重连与事件补齐测试通过。
- RAG 回归无不可接受退化。
- 日志无 Secret / 简历正文泄露。
- 回滚步骤、备份和监控面板可用。

---

# 10. 技术选型决策记录（ADR）

## ADR-001：PostgreSQL 作为 Runtime 权威状态库

**决定：推荐。**  
理由：事务、约束、JSONB、索引、Outbox 和团队可维护性较好。  
不负责：大体积附件、日志全文检索和高频指标时序。  
替代：已有强一致关系型数据库可复用，但需验证事务和查询能力。

## ADR-002：模型管理复用工作台

**决定：必须复用。**  
理由：避免重复建设模型配置、供应商和密钥管理。  
Runtime 只通过 Model Adapter / Gateway 使用模型，不保存模型密钥。

## ADR-003：Graph 框架不是 Runtime

**决定：Runtime 与 Graph Adapter 分层。**  
LangGraph 可作为有状态图执行器候选；它不负责租户权限、领域业务规则、全局预算、外部副作用幂等、最终 Run 终态和产品审批记录。  
首期可以用原生执行器实现最小 Node / DAG；当需要复杂条件边、Interrupt / Resume、子图和 checkpoint 时，再通过概念验证引入 LangGraph。

## ADR-004：不默认采用多 Agent

**决定：单 Runtime + 单 Graph / 多 Node + 多 Tool 优先。**  
只有任务边界、上下文、权限或并行收益足够清楚时才拆子 Agent。不要为每个业务场景创建独立 Agent。

## ADR-005：MCP 作为工具互操作协议，而非权限系统

**决定：按需采用 MCP Adapter。**  
MCP 统一工具发现 / 调用协议，但权限、用户授权、审批、审计、幂等和业务校验仍由 Xinglv 控制。

## ADR-006：日志平台渐进部署

**决定：先结构化 JSON + 核心数据库记录，再按规模接 Loki / Tempo / Prometheus。**  
不要把所有 Debug 日志写入 PostgreSQL；也不要把任务状态只写日志平台。

## ADR-007：Chrome 插件是外部能力适配器

**决定：插件只负责经用户授权的浏览器侧采集 / 操作能力。**  
安装、连接验证、授权、采集和外部提交是不同状态。插件 UI 返回“已安装”不等于后端已连接；必须完成握手、权限和能力验证。

---

# 11. 实施路线与验收门槛

## P0：可靠的最小 Runtime 闭环

范围：
1. Run / Task / Attempt / Node Execution 状态持久化。
2. PostgreSQL 事务和 Outbox。
3. Scheduler + Worker Lease + Fencing。
4. 通用 Node Envelope / Schema Validation。
5. Tool Gateway + Permission Check + Idempotency。
6. SSE 从真实 Event Store 推送和重连。
7. 基础结构化日志、错误码、Run 诊断查询。
8. 取消、暂停、等待用户、恢复的状态机。
9. 复用现有模型网关。

P0 验收：
- 一个简单任务真实运行并通过 SSE 回显。
- Worker 崩溃可恢复。
- 重复点击不会重复创建 Run。
- Tool UNKNOWN 不盲重试。
- 人工等待不占用 Worker。
- run_id 可以定位状态、事件、Node 和错误日志。
- 用户只上传简历不会触发未请求的岗位搜索。

## P1：动态规划、证据和业务闭环

范围：
1. Intent / Context / Goal / Task Planner。
2. DAG Validator / Capability Registry。
3. RAG Hybrid Retrieval / Reranker / Evidence Bundle。
4. Verifier 和 Artifact Publish。
5. 人工授权、审批和资源版本冻结。
6. 多目标并行、部分成功和计划版本变更。
7. RAG Golden Set 和质量看板。

P1 验收：
- 多目标任务形成合法 DAG。
- 歧义资源必须澄清。
- 所有事实性结论可回溯证据。
- 无证据时正确拒答。
- 审批绑定具体动作和资源版本。
- 简历优化、岗位发现、待投、正式投递边界独立。

## P2：规模化和智能质量提升

范围：
1. LangGraph 或等价 Graph Adapter 的规模化验证。
2. Loki / Tempo / Prometheus / Grafana 完整观测。
3. 多模型用途路由和降级策略。
4. 高级 RAG 评测、索引版本治理。
5. 容量压测、混沌演练和灾备。
6. Node 契约兼容测试和版本迁移工具。
7. 运营反馈闭环和成本优化。

P2 验收：
- 可观测到服务级、Run 级和 Node 级性能。
- 容量、延迟、恢复目标通过压测和演练验证。
- 模型、检索和工具升级不会破坏已验证业务路径。
- 新业务主要通过 Capability / Skill / Node 组合扩展。

---

# 12. 实施前必须完成的工程盘点

虽然本架构采用 Greenfield 设计，但真正开始改代码前，必须对仓库做一次只读盘点，形成《现状—目标差距矩阵》。不得假设现有模块不存在，也不得假设本设计已实现。

盘点范围：
- 后端语言、框架、服务边界和部署方式。
- 数据库类型、迁移工具、用户 / 租户表。
- 现有工作台模型配置、Model Gateway 和 Function Calling。
- 现有 SSE 事件结构、连接鉴权、断线恢复。
- 现有 Worker / Queue / 定时器 / 任务状态实现。
- Chrome 扩展安装、连接握手、消息协议、权限范围。
- 简历、岗位、待投、投递等领域服务和状态边界。
- 文件存储、附件解析、资源版本和权限。
- 日志、异常追踪、审计和监控现状。
- 测试、CI、部署、备份和环境配置。

差距分类：
- A：已实现且可复用。
- B：部分实现，需要补齐。
- C：有设计无实现。
- D：尚未设计。
- X：与新架构冲突，需要迁移或废弃。

每项必须有代码路径、接口 / 表名、证据、风险、建议动作和验收测试。没有代码证据的内容标记“未知”，不能写成“已实现”。

---

# 13. 最终架构自审

## 第一轮：完整性

- [x] 意图、上下文和资源身份分离。
- [x] Goal、Task、DAG、Capability 和 Scheduler 分离。
- [x] Schema、Evidence、Business Rule、Self-Reflection 和 Completion Validation 分离。
- [x] RAG 从查询理解到拒答和评测闭环完整。
- [x] 六类人工交互和风险审批明确。
- [x] Run / Task / Attempt / Node / Checkpoint / Event 状态分权。
- [x] Lease、Fencing、幂等、UNKNOWN 外部副作用和补偿。
- [x] SSE 事件持久化、回放和断线恢复。
- [x] 日志、事件、审计、Trace、Metrics 分开。
- [x] 成本、并发、停止和预算有上限。
- [x] 数据库、部署、测试、灾备和运维补齐。

## 第二轮：反证

| 失败场景 | 防护机制 | 验收证据 |
|---|---|---|
| 仅上传简历却启动岗位搜索 | 显式意图规则 | NODE-001 |
| 历史资源串租户 | 资源授权先于检索 | 安全集成测试 |
| Planner 生成环 | DAG Validator | DAG 单测 |
| 模型绕过审批调用工具 | Tool Gateway 强制策略 | Tool 安全测试 |
| Worker 迟到写入 | Lease + Fencing | 崩溃演练 |
| 外部动作结果未知 | UNKNOWN + Receipt 查询 | 外部动作恢复测试 |
| SSE 事件丢失 | Event + Outbox + Cursor | SSE 重连测试 |
| RAG 引用不存在 | Citation Verification | RAG Golden Set |
| Prompt Injection 控制工具 | 不可信内容隔离 + Allowlist | 注入测试 |
| 日志泄露简历或密钥 | 脱敏 + 权限 + TTL | 日志扫描 |
| 用户取消后仍继续排队 | Runtime Cancel + Scheduler 检查 | 取消竞态测试 |
| 预算并发超发 | 原子预算预留 | 并发预算测试 |
| 迁移导致数据损坏 | Expand / Migrate / Contract + 备份 | Migration / Restore 演练 |

## 结论

Xinglv 的最终系统边界是：

- **模型：** 理解意图、提出计划、生成候选内容。
- **Runtime：** 负责真实状态、调度、预算、租约、停止和恢复。
- **Graph / Node：** 执行可组合的任务步骤。
- **Tool Gateway：** 负责工具调用的 Schema、权限、幂等和审计。
- **领域服务：** 负责简历、岗位、待投和正式投递等业务规则与写入。
- **RAG / Evidence：** 负责召回、来源定位、证据校验和正确拒答。
- **Human Governance：** 负责澄清、资源选择、授权、审批、确认和纠正。
- **Event / SSE：** 负责把后端真实状态可靠呈现给用户。
- **Observability：** 负责从 Run ID 追踪到 Task、Attempt、Node、Model、Tool 和错误原因。

**不要先堆框架。先建立可信的状态、权限、证据、执行和恢复闭环；再逐步增加模型自主规划能力。**

# Xinglv 全场景 Agent 系统架构蓝图

> 版本：v1.0  
> 设计方式：Greenfield（从零设计）  
> 状态：总体架构蓝图 / 待详细设计与技术验证  
> 目标：建立 Goal-Driven、Evidence-Grounded、Human-Governed、Self-Reflective、Durable 的 Agent 系统。

---

## 阅读方式：中文优先，英文术语辅助

本文件中的架构图统一采用**中文说明在前、英文技术术语在后**的标注方式。英文保留是为了方便查阅框架文档、代码和接口；理解业务流程时优先阅读中文。

### 常用术语对照

| 中文名称 | 英文术语 | 简单解释 |
|---|---|---|
| 用户意图理解 | Intent Understanding | 判断用户真正想完成什么 |
| 上下文与资源解析 | Context Resolver | 找到当前会话、附件或历史资源 |
| 目标规划器 | Goal Planner | 把用户目标拆成可验收的小目标 |
| 任务依赖图 | DAG（Directed Acyclic Graph） | 表示任务先后依赖关系的无环图 |
| 能力注册中心 | Capability Registry | 登记系统允许调用的能力 |
| 运行时 | Runtime | 管理任务生命周期和执行控制 |
| 检查点 | Checkpoint | 保存可恢复的执行状态 |
| 人在回路 | Human-in-the-Loop | 需要用户参与决策的机制 |
| 结果验证器 | Verifier | 检查结果、证据和业务规则 |
| 证据约束生成 | Evidence-Grounded Generation | 只根据可核验来源生成结论 |
| 服务端事件推送 | SSE（Server-Sent Events） | 后端把真实任务事件推送给前端 |

**读图原则：** 每张图先看中文节点，再看箭头方向；英文只作为术语索引，不要求读者先掌握英文。

## 1. 文档目的与边界

本文是 Xinglv 全场景 Agent 系统的新架构蓝图，不以既有仓库实现、旧 PRD 或旧技术决策作为设计前提。本文先定义系统职责、控制边界和关键执行链路，再选择具体技术。

本文给出六张核心架构图：

1. 全局分层架构图
2. 用户意图识别与路由图
3. Agent 自主执行与自检闭环图
4. 多任务 DAG 动态编排图
5. Runtime、Checkpoint、恢复与停止状态图
6. 技术组件职责定位图

本文不把框架名称当作架构本身。LangGraph、LangChain、Deep Agents、MCP 等均是候选实现技术，是否引入必须由职责匹配、可靠性、成本和维护复杂度决定。

### 1.1 核心设计原则

- 用户目标优先：从用户要完成的结果出发，不从 Agent 数量或框架出发。
- 模型提出、系统裁决：模型可以理解意图、提出计划和工具调用，但权限、调度、审批、预算和最终状态由确定性系统控制。
- 简单任务走短路径：明确的单一任务不必强制经过动态 Planner。
- 复杂任务动态编排：跨领域、多目标、存在依赖的任务才构建 DAG。
- 证据约束输出：事实性结论必须关联可追溯证据；证据不足时明确未知或拒答。
- 人工决策显式化：澄清、资源选择、授权、审批、确认和纠正是不同交互类型。
- 状态持久化：长任务具备暂停、恢复、取消、重试、部分完成和崩溃恢复能力。
- 业务写入受控：Agent 通过领域服务执行受授权的业务动作，不直接绕过业务规则写核心数据。
- 成本有上限：规划、模型调用、工具调用、反思、重试、并发和运行时间均有预算。
- 可评测：意图、检索、执行、证据、完成度和用户体验均有独立评测指标。

### 1.2 术语约定

| 术语 | 定义 |
|---|---|
| Intent | 从用户输入解析出的目标、动作、对象和约束 |
| Goal | 用户希望最终实现的可验收结果 |
| Capability | 系统允许被规划和执行的能力单元 |
| Skill | 可复用的任务方法、指令和资源组合 |
| Tool | 具有明确输入输出的外部或内部操作接口 |
| Node | 工作流图中的执行节点 |
| Subgraph | 可组合、可复用的子工作流 |
| Run | 一次用户目标的完整执行实例 |
| Task | Run 中可独立跟踪和验收的子目标 |
| Attempt | Task 的一次执行尝试 |
| Interaction | 执行过程中等待用户提供信息或决策的交互 |
| Artifact | 最终生成或更新的结构化业务产物 |
| Evidence | 支持某个结论或动作的来源材料及定位信息 |

---

# 2. 六张核心架构图

## 图 1：Xinglv 全场景 Agent 总体架构

~~~mermaid
flowchart TB
    USER["用户入口（User Entry）<br/>对话 / 简历 / 附件 / 插件 / 页面操作"]

    subgraph INT["① 意图与上下文智能层"]
      INPUT["输入标准化（Input Normalizer）"]
      INTENT["用户意图理解（Intent Intelligence）<br/>意图识别 / 多目标识别"]
      CONTEXT["上下文理解（Context Intelligence）<br/>Session / Memory / Resource"]
      ROUTER["意图路由器（Intent Router）"]
      INPUT --> INTENT --> CONTEXT --> ROUTER
    end

    subgraph PLAN["② 目标规划与能力层"]
      GOAL["目标规划器（Goal Planner）"]
      DAG["任务规划器 / 动态任务依赖图（Task Planner / Dynamic DAG）"]
      CAP["能力注册中心（Capability Registry）<br/>Agent / Skill / Tool / Subgraph"]
      VALID["计划校验器（Plan Validator）<br/>权限 / 依赖 / 风险 / 预算"]
      GOAL --> DAG --> CAP --> VALID
    end

    subgraph RUNTIME["③ Agent Harness / Runtime"]
      RUN["运行管理器（Run Manager）"]
      SCHED["任务调度器（Task Scheduler）"]
      WORKER["工作进程池（Worker Pool）"]
      GRAPH["工作流图执行器（Graph Executor）"]
      STATE["状态管理器（State Manager）"]
      CHECK["检查点 / 故障恢复（Checkpoint / Recovery）"]
      STOP["重试 / 预算 / 停止策略（Retry / Budget / Stop Policy）"]
      RUN --> SCHED --> WORKER --> GRAPH
      GRAPH <--> STATE
      STATE <--> CHECK
      GRAPH <--> STOP
    end

    subgraph COG["④ Agent 认知与执行层"]
      MODEL["模型统一网关（Model Gateway）"]
      AGENT["智能体推理（Agent Reasoning）"]
      TOOLS["工具执行（Tool Execution）"]
      RAG["知识检索与增强生成（Knowledge / RAG）"]
      DOMAIN["业务领域服务（Domain Services）"]
      VERIFY["自我反思 / 评审器 / 验证器（Self-Reflection / Critic / Verifier）"]
      AGENT <--> MODEL
      AGENT --> TOOLS
      AGENT --> RAG
      AGENT --> DOMAIN
      TOOLS --> VERIFY
      RAG --> VERIFY
      DOMAIN --> VERIFY
      VERIFY --> AGENT
    end

    subgraph GOVERN["⑤ 人工决策与安全治理"]
      POLICY["风险与权限策略（Risk / Permission Policy）"]
      HITL["人在回路 / 人工参与（Human-in-the-Loop）"]
      APPROVAL["意图澄清 / 权限授权 / 人工审批（Clarification / Authorization / Approval）"]
      POLICY --> HITL --> APPROVAL
    end

    subgraph DATA["⑥ 数据与结果交付层"]
      DB["业务数据库（Business Database）"]
      EVENT["事件存储（Event Store）"]
      ARTIFACT["交付产物 / 证据（Artifact / Evidence）"]
      SSE["服务端事件推送 / 事件回放（SSE / Event Replay）"]
      OBS["链路追踪 / 质量评测（Tracing / Evaluation）"]
      DB --> ARTIFACT
      EVENT --> SSE
      EVENT --> OBS
    end

    USER --> INT
    ROUTER --> PLAN
    VALID --> POLICY
    VALID --> RUN
    APPROVAL --> RUN
    GRAPH --> COG
    VERIFY --> EVENT
    DOMAIN --> DB
    CHECK --> EVENT
    EVENT --> SSE
    SSE --> USER
~~~

### 2.1 分层职责

| 层 | 核心职责 | 不负责 |
|---|---|---|
| 用户交互层 | 接收消息、附件、显式操作；呈现状态与交互卡片 | 不决定后台任务是否成功 |
| 意图与上下文层 | 识别用户目标、解析指代、绑定会话和资源 | 不直接执行业务写入 |
| 规划与能力层 | 生成任务计划、组合能力、校验 DAG 和权限要求 | 不代替 Runtime 调度 |
| Harness / Runtime 层 | 管理 Run、Task、Attempt、调度、状态、预算、恢复和停止 | 不伪造领域业务结果 |
| 认知与执行层 | 模型推理、RAG、工具调用、领域服务调用、验证 | 不绕过权限和审批 |
| 数据与交付层 | 持久化业务数据、事件、证据和 Artifact；向前端回放事件 | 不以客户端状态作为权威事实 |

### 2.2 关键控制边界

1. Model Gateway 统一模型供应商、凭证、模型参数和调用观测；业务 Agent 不自行管理 API Key。
2. Intent Router 决定进入 QA、单任务固定工作流或复杂任务规划路径。
3. Planner 产生候选计划；Plan Validator 对能力、依赖、参数、权限、风险和预算进行校验。
4. Runtime 是 Run / Task 生命周期的权威控制者。
5. Graph Executor 管图内 Node、Edge 和局部状态；不单独承担完整业务生命周期。
6. Tool Execution 对工具调用进行参数校验、权限检查、限流、超时和幂等控制。
7. Domain Services 是核心业务数据写入的唯一受控入口。
8. Event Store 记录真实状态变化；SSE 只负责将持久化事件推送给客户端。

---

## 图 2：用户意图识别与任务路由

~~~mermaid
flowchart TD
    A["用户输入（User Input）"] --> B["输入类型识别（Input Classification）"]
    B --> C{"是否为明确的业务操作？（Explicit Action?）"}
    C -->|是| D["映射到固定业务能力（Map to Fixed Capability）"]
    C -->|否| E["模型辅助理解用户意图（Model-assisted Intent Recognition）"]
    E --> F["提取主要意图 / 次要意图 / 对象 / 约束（Extract Intent / Entities / Constraints）"]
    F --> G["上下文与资源解析器（Context Resolver）"]
    G --> H["绑定当前附件 / 会话 / 历史资源（Bind Current / Session / Historical Resources）"]
    H --> I{"意图和资源是否明确？（Intent & Resource Clear?）"}
    I -->|否| J["意图澄清 / 资源选择（Clarification / Resource Selection）"]
    J --> G
    I -->|是| K{"请求属于哪种类型？（Request Type?）"}
    K -->|知识问答（Knowledge Q&A）| L["知识检索问答流程（RAG QA Pipeline）"]
    K -->|单一业务任务（Single Business Task）| M["固定子工作流（Fixed Subgraph）"]
    K -->|跨领域 / 多目标任务（Cross-domain / Multi-goal）| N["目标规划器（Goal Planner）"]
    N --> O["生成候选任务依赖图（Build Candidate DAG）"]
    O --> P["能力注册中心（Capability Registry）"]
    P --> Q["计划校验器（Plan Validator）"]
    Q --> R{"计划校验通过？（Plan Valid?）"}
    R -->|否| S["修正计划 / 请求澄清 / 拒绝（Revise / Clarify / Reject）"]
    S --> N
    R -->|是| T["创建运行实例 / 任务（Create Run / Task）"]
    D --> T
    M --> T
    L --> U["证据校验 / 基于证据的回答（Evidence Check / Grounded Answer）"]
~~~

### 2.3 意图解析结果契约（概念级）

~~~typescript
type RequestMode = "qa" | "single_task" | "multi_goal" | "explicit_action";

interface IntentResult {
  requestId: string;
  mode: RequestMode;
  primaryIntent: string;
  secondaryIntents: string[];
  goals: Array<{
    goalId: string;
    description: string;
    expectedOutcome: string;
  }>;
  entities: Array<{
    type: "resume" | "job" | "document" | "interview" | "other";
    referenceHints: string[];
  }>;
  constraints: Record<string, unknown>;
  missingInputs: string[];
  ambiguity: {
    detected: boolean;
    reason?: string;
    candidates?: string[];
  };
  confidence: number;
  requiresPlanning: boolean;
}
~~~

说明：

- confidence 是语义路由信号，不是权限或审批凭证。
- 资源引用提示不是资源身份；资源必须由 Context Resolver 解析并校验。
- 显式业务操作优先映射到固定 Capability，但仍然经过权限和业务规则校验。
- 普通知识问答不创建多任务 Run，除非用户明确要求执行持续性任务。

### 2.4 路由硬规则

| 用户输入 | 正确路由 | 禁止的隐式动作 |
|---|---|---|
| 仅上传简历 | 文件接收 / 用户指定的处理流程 | 自动搜索岗位 |
| “优化这份简历” | Resume Optimization | 自动投递或加入待投 |
| “根据历史简历找岗位” | 历史资源解析 → Job Search | 猜测历史简历身份 |
| “什么是 RAG？” | RAG QA | 创建复杂任务 DAG |
| “找岗位并分析差距、制定学习计划” | Multi-goal Planner | 将所有步骤塞进一个无边界 Agent |
| “把这个岗位加入待投” | 明确业务动作 + 权限 / 确认策略 | 自动正式投递 |

---

## 图 3：Agent 自主执行与自检闭环

~~~mermaid
flowchart TD
    A["观察：读取目标 / 状态 / 执行环境（Observe）"] --> B["思考：分析问题与约束（Think）"]
    B --> C["规划：选择下一步能力（Plan）"]
    C --> D["策略守卫：检查权限 / 风险 / 预算（Policy Guard）"]
    D --> E{"是否允许执行？（Allowed?）"}
    E -->|否| H["请求人工决策 / 安全拒绝（Human Decision / Block）"]
    E -->|是| F["执行：调用模型 / 工具 / 知识检索 / 业务服务（Act）"]
    F --> G["验证：结构 / 证据 / 业务规则（Verify）"]
    G --> I{"验证是否通过？（Verified?）"}
    I -->|否| K["错误分类与原因诊断（Error Classification & Diagnosis）"]
    K --> L{"是否允许修复且预算充足？（Repair Allowed & Budget Available?）"}
    L -->|是| M["针对性修复 / 有次数限制的重试（Targeted Repair / Bounded Retry）"]
    M --> F
    L -->|否| N["部分完成 / 执行失败（Partial / Failed）"]
    I -->|是| J["反思：检查目标覆盖、遗漏与矛盾（Reflect）"]
    J --> O{"用户目标（User Goal）是否完成？（Goal Complete?）"}
    O -->|否| C
    O -->|是| P["保存检查点 / 交付产物（Persist Checkpoint / Artifact）"]
    P --> Q["任务 / 运行实例验收（Task / Run Acceptance）"]
    H --> R["等待用户作出决定（Wait for User Decision）"]
    R --> S["重新检查授权 / 资源版本（Revalidate Permission / Resource Version）"]
    S --> C
~~~

### 2.5 验证机制分工

| 验证机制 | 检查对象 | 主要方式 | 不能替代 |
|---|---|---|---|
| Schema Validation | 输入输出字段、类型、格式 | Pydantic / JSON Schema / 规则 | 事实正确性 |
| Self-Reflection | 目标偏差、遗漏、逻辑矛盾 | 模型反思 | 独立事实验证 |
| Critic / Verifier | 结论质量、推理缺陷、证据支持 | 规则或独立模型 | 业务权限 |
| Evidence Validation | 主张与来源是否对应 | 引用定位、证据规则、模型辅助 | 用户审批 |
| Business Validation | 业务状态、版本、约束、幂等 | 领域服务 | 模型自检 |
| Completion Validation | 用户目标是否达到 | 完成条件 + 证据 | 单纯模型自评 |

### 2.6 自检触发策略

- 确定性查询、简单格式转换：程序校验即可。
- 模型生成内容：结构校验 + 目标覆盖检查。
- 简历改写、岗位匹配、面试评价：增加事实和证据验证。
- RAG 回答：检索质量、引用支持度和 Faithfulness 验证。
- 高风险业务动作：独立权限检查和人工审批。
- 复杂多步骤任务：在关键阶段进行 Reflection，不要求每个 Node 都调用 Critic。

每个 Attempt 必须受 max_model_calls、max_reflection_calls、max_retries 和 deadline 限制。

---

## 图 4：多任务 DAG 动态编排

示例目标：

“根据历史简历找最新岗位，分析技能差距，推荐学习资料，并制定学习计划。”

~~~mermaid
flowchart TD
    GOAL["用户目标（User Goal）"]
    GOAL --> RESOLVE["解析历史简历（Resolve Historical Resume）"]
    GOAL --> SEARCH["搜索岗位（Job Search）"]
    GOAL --> KNOWLEDGE["检索相关学习资料（Retrieve Learning Materials）"]

    RESOLVE --> PROFILE["提取简历能力画像（Structure Resume Profile）"]
    SEARCH --> JD["解析岗位描述（Parse Job Description）"]

    PROFILE --> MATCH["简历与岗位匹配（Resume-Job Matching）"]
    JD --> MATCH

    MATCH --> GAP["分析技能差距（Skill Gap Analysis）"]
    KNOWLEDGE --> GAP

    GAP --> LEARNING["生成学习计划（Generate Learning Plan）"]
    LEARNING --> VERIFY["检查质量 / 证据 / 目标覆盖（Quality / Evidence / Goal Coverage）"]
    VERIFY --> ARTIFACT["学习计划 + 简历与岗位匹配（Resume-Job Matching）看板（Learning Plan + Job Match Dashboard）"]

    SEARCH -.插件未连接.-> HUMAN["用户安装 / 授权招聘插件（Install / Authorize Recruitment Extension）"]
    HUMAN -.插件连接验证通过（Connection Verified）.-> SEARCH
~~~

### 2.7 DAG 规则

1. 每个 Task 必须有唯一 ID、Capability、输入引用、输出契约和完成条件。
2. 依赖关系必须无环；DAG 构建后执行拓扑校验。
3. 无依赖且资源互不冲突的 Task 可以并行。
4. 依赖未满足的 Task 保持 BLOCKED，不允许提前执行。
5. 共享同一可变资源的写任务必须串行化，或使用版本锁与乐观并发控制。
6. Task 失败时，只重规划受影响的下游任务；已验证且输入版本未变化的结果可以复用。
7. 用户改变目标时，先计算可复用结果、需取消任务和失效依赖，再生成新计划。
8. Planner 不能创建 Registry 中不存在的 Capability。
9. Scheduler 根据 DAG 和运行策略决定 READY Task 的执行顺序，不依赖模型逐步调度。
10. 并发度由 Runtime 配置、工具限流和资源冲突共同决定。

### 2.8 Task 最小契约（概念级）

~~~typescript
interface TaskSpec {
  taskId: string;
  goalId: string;
  capabilityId: string;
  capabilityVersion: string;
  dependsOn: string[];
  inputRefs: string[];
  expectedOutputSchema: string;
  completionCriteria: string[];
  riskLevel: "low" | "medium" | "high" | "restricted";
  idempotencyKey: string;
  retryPolicy: {
    maxAttempts: number;
    retryableErrorCodes: string[];
  };
}
~~~

---

## 图 5：Runtime、Checkpoint、恢复与停止状态

~~~mermaid
stateDiagram-v2
    [*] --> 已创建（CREATED）
    已创建（CREATED） --> 排队中（QUEUED）
    排队中（QUEUED） --> 执行中（RUNNING）

    执行中（RUNNING） --> 已保存检查点（CHECKPOINTED）
    已保存检查点（CHECKPOINTED） --> 执行中（RUNNING）

    执行中（RUNNING） --> 等待用户补充信息（WAITING_INPUT）
    执行中（RUNNING） --> 等待人工审批（WAITING_APPROVAL）
    执行中（RUNNING） --> 等待重试（RETRY_WAIT）
    执行中（RUNNING） --> 已暂停（PAUSED）

    等待用户补充信息（WAITING_INPUT） --> 排队中（QUEUED）: 用户补充并校验
    等待人工审批（WAITING_APPROVAL） --> 排队中（QUEUED）: 批准并重新校验
    等待人工审批（WAITING_APPROVAL） --> 已取消（CANCELLED）: 用户拒绝
    等待重试（RETRY_WAIT） --> 排队中（QUEUED）: 重试条件满足
    已暂停（PAUSED） --> 排队中（QUEUED）: 用户继续

    执行中（RUNNING） --> 成功完成（SUCCEEDED）: 全部必需目标完成
    执行中（RUNNING） --> 部分完成（PARTIAL）: 允许部分完成
    执行中（RUNNING） --> 执行失败（FAILED）: 不可恢复错误
    执行中（RUNNING） --> 已取消（CANCELLED）: 用户停止

    排队中（QUEUED） --> 已取消（CANCELLED）
    成功完成（SUCCEEDED） --> [*]
    部分完成（PARTIAL） --> [*]
    执行失败（FAILED） --> [*]
    已取消（CANCELLED） --> [*]
~~~

### 2.9 核心运行对象

| 对象 | 作用 | 权威数据 |
|---|---|---|
| Run | 一次用户目标的生命周期 | 总目标、Run 状态、预算、Task 集合 |
| Goal | 可验收的目标 | 预期结果、完成条件 |
| Task | 可独立调度的子目标 | 依赖、输入、输出、Task 状态 |
| Attempt | 一次执行尝试 | Worker、租约、错误、重试次数 |
| Node | Graph 内执行单元 | 节点输入输出与局部状态 |
| Checkpoint | 可恢复快照 | Graph 状态和 Runtime 恢复引用 |
| Interaction | 等待用户输入或决策 | 类型、问题、有效期、响应 |
| Approval | 对明确业务动作的批准 | 动作摘要、资源版本、审批人、结果 |
| Event | 状态变化记录 | 单调序号、事件类型、时间和关联对象 |
| Artifact | 最终业务产物 | 版本、来源、证据和业务引用 |

### 2.10 恢复必须检查

- Run / Task 是否仍允许执行。
- Attempt 租约是否过期，旧 Worker 是否已失去写权限。
- Checkpoint 是否与 Graph 版本兼容。
- 输入资源版本是否仍然有效。
- 权限和外部连接是否仍然有效。
- 外部副作用是否已经成功执行。
- 幂等键是否已被消费。
- 已发布事件序号和已提交业务结果是否一致。

禁止仅凭“有 Checkpoint”就盲目重放外部写操作。

### 2.11 停止条件

每个 Run 至少设置：

- 必需目标完成条件
- 可选目标完成条件
- 最大规划轮数
- 最大模型调用数
- 最大工具调用数
- 最大反思次数
- 最大 Token 预算
- 最大运行时长
- 单 Task 最大重试次数
- 最大并发数
- 安全停止条件

SSE 断开、浏览器刷新和切换页面不得自动改变后台 Run 状态。用户停止、系统取消、Worker 崩溃和任务超时必须是不同事件。

---

## 图 6：技术组件职责定位

~~~mermaid
flowchart TB
    X["行履 Agent 系统（Xinglv Agent System）"]

    X --> A["智能与知识层（Intelligence & Knowledge）"]
    X --> B["规划与任务编排层（Planning & Orchestration）"]
    X --> C["执行与系统集成层（Execution & Integration）"]
    X --> D["治理与可靠性层（Governance & Reliability）"]

    A --> A1["模型统一网关（Model Gateway）"]
    A --> A2["检索增强生成 / 知识检索（RAG / Retrieval）"]
    A --> A3["自我反思 / 结果验证（Reflection / Verifier）"]

    B --> B1["目标 / 任务依赖图规划器（Goal / DAG Planner）"]
    B --> B2["能力注册中心（Capability Registry）"]
    B --> B3["LangGraph 候选工作流图引擎（Candidate Graph Engine）"]

    C --> C1["工具执行（Tool Execution）"]
    C --> C2["业务领域服务（Domain Services）"]
    C --> C3["MCP 工具连接适配器（按需）（MCP Adapter）"]

    D --> D1["运行时 / 任务调度器（Runtime / Scheduler）"]
    D --> D2["人工决策与权限治理（Human Governance）"]
    D --> D3["检查点 / 事件存储（Checkpoint / 事件存储（Event Store））"]
    D --> D4["预算 / 停止 / 恢复（Budget / Stop / Recovery）"]

    B3 -.只负责工作流图执行，不负责完整业务生命周期（Graph Execution Only）.-> D1
~~~

### 2.12 技术候选与初步定位

| 技术 | 适合职责 | 是否首发必需 | 备注 |
|---|---|---|---|
| 自研 Runtime | Run、Task、权限、调度、审批、预算、事件 | 是，核心控制面 | 业务控制权必须清晰 |
| LangGraph | 有状态 Graph、Node、Edge、Checkpoint、Interrupt | 候选核心执行引擎 | 需验证持久化和恢复边界 |
| LangChain | 模型与工具适配、集成生态 | 按需 | 不要求所有工具都经其封装 |
| Deep Agents | 更高层规划、子 Agent、文件/上下文工作流 | 可选 | 先验证是否减少自研复杂度 |
| MCP | 外部工具标准化连接 | 按需 | 不作为所有 Tool 的强制协议 |
| Pydantic | Python 输入输出结构验证 | 推荐 | 不等于 Agent 自检 |
| RAG 框架 / 检索组件 | 文档解析、索引、召回、重排 | 按实际选型 | 检索质量需独立评测 |
| Temporal 等工作流引擎 | 持久化任务编排和长流程恢复 | 备选 | 与 LangGraph / 自研 Runtime 的职责需比较，避免双重调度 |

最终技术栈应通过概念验证后冻结，不在总体蓝图阶段提前锁定所有框架。

---

# 3. 全场景业务路由矩阵

| 场景 | 意图类型 | 主要能力 | 是否需要动态 DAG | 人工决策点 |
|---|---|---|---|---|
| 上传简历 | 文件事件 | 文件解析、资源登记 | 否 | 视用户后续要求 |
| 简历优化 | 单业务目标 | 简历解析、分析、建议 | 通常否 | 正式应用修改前 |
| 简历评分 | 单业务目标 | 维度分析、评分、证据 | 通常否 | 争议或缺资料时 |
| 引用本轮简历 | 上下文引用 | 当前附件解析 | 否 | 多附件歧义 |
| 引用历史简历 | 历史资源引用 | Resource Resolver | 否 | 多版本选择 |
| 根据简历找岗位 | 多领域任务 | 简历、岗位搜索、匹配 | 是 | 插件授权等 |
| 岗位技能差距 | 分析任务 | JD、简历、技能分析 | 可作为子图 | 证据不足时 |
| 招聘插件安装 | 交互任务 | 安装引导、连接检测 | 否 | 用户安装与授权 |
| 岗位采集 | 外部工具任务 | 插件、采集、解析、去重 | 可作为子图 | 插件连接异常 |
| 学习资料检索 | 知识任务 | Query、RAG、排序 | 通常否 | 资料范围歧义 |
| 学习计划 | 生成任务 | 差距、资料、计划 | 可与其他任务组合 | 正式创建计划时按策略 |
| 面试准备 | 复合任务 | 岗位、简历、题库 | 视目标复杂度 | 资源歧义 |
| 模拟面试 | 交互任务 | 对话、评分、反馈 | 固定交互图 | 用户主动开始 |
| 面试复盘 | 分析任务 | 记录、证据、评分 | 视多来源情况 | 事实纠正 |
| 知识问答 | QA | RAG、证据、回答 | 否 | 证据不足时说明 |
| 多轮目标变更 | 控制事件 | Run 变更、重规划 | 可能 | 变更影响重大时 |
| 多目标并行 | 复合任务 | Planner、DAG、Scheduler | 是 | 受权限策略控制 |
| 暂停 / 恢复 | Runtime 控制 | State、Checkpoint | 不重新规划 | 用户操作 |
| 停止 / 取消 | Runtime 控制 | Cancel、补偿、清理 | 不重新规划 | 用户操作 |
| 审批 / 补充资料 | Human Interaction | Interaction Manager | 恢复原任务或重规划 | 用户决策 |

---

# 4. 人工确认与风险策略

| 类型 | 触发条件 | 系统行为 |
|---|---|---|
| Clarification | 意图或约束不明确 | 提出最小必要问题 |
| Resource Selection | 多个资源候选无法确定 | 展示候选及版本 |
| Authorization | 工具或外部平台未授权 | 请求明确授权 |
| Approval | 受控业务写入或高影响动作 | 展示具体动作和影响，等待批准 |
| Confirmation | 不可逆或高影响操作 | 执行前二次确认 |
| Correction | 用户纠正模型理解或事实 | 更新上下文并重新验证 |

高风险动作不能因为模型置信度高而自动放行。审批必须绑定动作摘要、资源版本、有效期和幂等键；批准后重新检查资源和权限，防止过期审批或重复提交。

人工等待期间 Worker 不应持续占用执行槽位；Interaction 持久化后释放 Worker，用户响应通过事件唤醒对应 Run / Task。

---

# 5. RAG 质量与证据体系

## 5.1 检索流水线

~~~mermaid
flowchart TD
    Q["用户问题 / Agent 查询"] --> QU["Query Understanding"]
    QU --> QC["Query Classification / Rewrite"]
    QC --> ROUTE["Knowledge Base Routing"]
    ROUTE --> ACL["权限与 Metadata Filter"]
    ACL --> HYBRID["Hybrid Retrieval"]
    HYBRID --> FUSION["Fusion / Deduplication"]
    FUSION --> RERANK["Reranker"]
    RERANK --> SELECT["Context / Evidence Selection"]
    SELECT --> THRESHOLD{"证据质量达标？"}
    THRESHOLD -->|是| GEN["Grounded Generation"]
    THRESHOLD -->|不足但可补检| RETRY["Query Expansion / Iterative Retrieval"]
    RETRY --> HYBRID
    THRESHOLD -->|仍不足| ABSTAIN["说明未知 / 请求补充"]
    GEN --> CITE["Citation Verification"]
    CITE --> FAITH["Faithfulness Validation"]
    FAITH --> OUT["最终回答 / 结构化证据"]
~~~

## 5.2 质量指标

| 指标 | 含义 |
|---|---|
| Recall@K | 相关证据是否被召回 |
| Precision@K | 召回结果的相关性 |
| MRR | 首个正确结果的排名 |
| NDCG | 排序整体质量 |
| Faithfulness | 回答是否忠实于证据 |
| Citation Precision | 引用是否支持对应主张 |
| Correct Abstention | 证据不足时是否正确拒答 |
| P95 Latency | 检索耗时 |
| Token Cost | 检索上下文与生成成本 |

评测集必须按知识问答、历史资源、业务上下文和跨来源分析分组。训练/调参集与最终留出评测集必须隔离。还需测试权限隔离、文档删除、版本更新、过期资料、同名实体和否定信息。

---

# 6. 事件与前端交付原则

事件至少包含：

- event_id
- run_id
- task_id（可选）
- attempt_id（可选）
- sequence
- event_type
- occurred_at
- payload_version
- payload
- correlation_id

建议事件族：

| 事件族 | 示例 |
|---|---|
| Run 生命周期 | run.created / run.started / run.completed |
| Task 生命周期 | task.ready / task.started / task.completed |
| Node 执行 | node.started / node.completed / node.failed |
| 模型过程 | model.requested / model.completed |
| Tool 执行 | tool.started / tool.completed / tool.failed |
| RAG | retrieval.started / retrieval.completed |
| 验证 | validation.passed / validation.failed |
| 人工交互 | interaction.required / interaction.resolved |
| Checkpoint | checkpoint.saved / checkpoint.restored |
| 恢复与重试 | attempt.retrying / run.recovered |
| 预算与停止 | budget.warning / run.stop_requested |
| Artifact | artifact.created / artifact.updated |

SSE 是 Event Store 的实时传输与回放视图，不是状态数据库。客户端应通过 sequence / cursor 恢复订阅，重复事件需可去重，迟到事件不得覆盖更高版本的状态。

---

# 7. 实施阶段与后续详细设计

## P0：架构验证

- 明确 Intent、Goal、Task、Capability 的边界。
- 完成 Model Gateway 最小验证。
- 完成单任务 Graph 执行。
- 验证 Runtime 状态持久化。
- 验证工具权限与人工审批。
- 建立 RAG 离线评测基线。

## P1：核心 Runtime

- Run / Task / Attempt 状态机。
- DAG Planner 与 Scheduler。
- Worker Lease 与并发控制。
- Checkpoint / Resume。
- Event Store 与 SSE。
- Tool Adapter 和领域服务边界。
- 错误分类、重试、停止和预算治理。

## P2：智能能力增强

- 多意图识别和动态规划。
- Critic / Reflection。
- 多 Agent / Subgraph 协作。
- RAG 重排与跨来源证据。
- 质量评测与反馈闭环。
- 复杂任务动态重规划。

## 下一阶段必须继续细化的设计文档

| 顺序 | 文档 | 具体交付 |
|---|---|---|
| 01 | 数据库 ER 设计 | Run、Goal、Task、Attempt、Event、Interaction、Approval、Artifact、Resource |
| 02 | API 时序与契约 | 输入、创建 Run、查询状态、暂停、恢复、停止、审批、资源选择 |
| 03 | SSE 事件流设计 | 事件 Schema、序号、回放、断线恢复、去重、迟到事件 |
| 04 | Node 输入输出契约 | 每个 Node 的输入 Schema、输出 Schema、错误码、权限、幂等要求 |
| 05 | RAG 评测规范 | 数据集、指标、阈值、回归、人工抽样 |
| 06 | Agent 自检规范 | Reflection、Critic、Verifier 触发策略和预算 |
| 07 | 安全与审批规范 | 风险分级、权限矩阵、审批绑定和过期策略 |
| 08 | 可靠性设计 | Lease、Checkpoint、恢复、重试、补偿、死信处理 |

---

# 8. 架构自审与验收条件

提交详细设计前必须进行两轮审查。

### 第一轮：需求覆盖审查

检查意图、多目标、历史资源、动态规划、Agent 自检、RAG 质量、人工确认、权限、并行、Checkpoint、恢复、错误治理、停止、SSE、业务写入和成本控制是否全部覆盖。

### 第二轮：架构反证审查

至少用以下故障案例验证：

1. 用户只上传简历，系统是否误触发岗位搜索。
2. 用户引用历史简历，但存在多个版本。
3. 用户要求多目标任务，某个前置 Task 失败。
4. Worker 在外部操作成功后、结果落库前崩溃。
5. 用户审批后资源版本发生变化。
6. 用户点击停止，但旧 Worker 迟到提交。
7. SSE 断线并重新订阅，是否重复展示或丢失事件。
8. RAG 找到相似资料但不能支持结论。
9. 多 Agent 输出互相矛盾。
10. Agent 反思和重试达到预算上限。
11. 用户撤销插件权限，但 Task 仍处于 READY。
12. 多个并行 Task 尝试修改同一个业务资源。

只有这些场景有明确的状态转换、错误处理、权限规则和验收用例，才能认为总体架构进入可实施状态。

---

## 9. 架构冻结声明

本文件定义 Xinglv Agent 系统的总体蓝图，不代表其中全部组件已经实现，也不代表技术候选已经完成最终选型。

后续详细设计必须沿用本文的职责边界，并通过 ER、API、SSE、Node 契约和测试用例逐层细化。

**核心架构原则：模型负责智能，Runtime 负责控制，领域服务负责业务，证据系统负责可信，人工负责关键决策，事件系统负责可观测和恢复。**

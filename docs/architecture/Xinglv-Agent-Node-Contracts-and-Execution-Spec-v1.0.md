# Xinglv Agent Node 输入输出契约与执行规范

> 版本：v1.0  
> 上位文档：Xinglv-Agent-Architecture-Blueprint-v1.0.md  
> 数据模型依据：Xinglv-Agent-Runtime-ER-and-State-Model-v1.0.md  
> API 与可观测性依据：Xinglv-Agent-API-Sequence-and-Observability-v1.0.md  
> 状态：Node 契约设计稿 / 待结合具体服务代码进行实现评审  
> 设计原则：中文优先、英文标识；契约先行；状态可追踪；执行可恢复；工具受权限控制；结果必须可验证。

---

## 阅读方式：中文优先，英文术语辅助

Node（节点）是 Agent 工作流中具有明确输入、输出、状态和失败语义的最小执行单元之一。Node 不等同于一个 Agent，也不意味着每个 Node 都必须调用模型。

本文件把架构拆成可实现、可测试的节点契约。代码中的 Node ID、字段名、状态枚举保留英文；职责、输入含义、输出解释和失败处理使用中文。

### 常用术语

| 中文 | 英文 | 解释 |
|---|---|---|
| 节点 | Node | 工作流中的一个执行步骤 |
| 节点契约 | Node Contract | 节点输入、输出、状态、错误和副作用约定 |
| 节点版本 | Node Version | 节点实现及契约版本 |
| 输入 Schema | Input Schema | 节点接受的数据结构 |
| 输出 Schema | Output Schema | 节点返回的数据结构 |
| 纯函数节点 | Pure Node | 相同输入产生相同结果，不产生外部副作用 |
| 副作用节点 | Side-effect Node | 会调用外部系统或改变业务数据 |
| 幂等键 | Idempotency Key | 防止同一业务动作被重复执行 |
| 执行上下文 | Execution Context | 节点运行所需的身份、预算、关联 ID 和权限 |
| 证据引用 | Evidence Reference | 结论对应的可核验来源 |
| 节点重放 | Node Replay | 在安全条件下重新执行节点 |
| 人工中断 | Human Interrupt | 节点暂停并等待用户决策 |

---

# 1. Node 设计总原则

## 1.1 Node 必须回答的十个问题

每个 Node 在进入开发前必须写清楚：

1. 为什么存在？
2. 负责什么？
3. 明确不负责什么？
4. 输入是什么，来源可信度如何？
5. 输出是什么，如何验证？
6. 允许调用哪些模型、工具或领域服务？
7. 失败如何分类，哪些情况可以重试？
8. 是否有副作用，如何保证幂等？
9. 如何记录状态、事件、日志和 Trace？
10. 如何测试、如何判断完成？

如果某个 Node 无法定义清晰的输入、输出和完成条件，就不应直接加入 DAG；应先拆清职责或合并到合适的节点中。

## 1.2 Node 标准执行包络

所有 Node 由 Runtime / Graph Adapter 在统一执行包络中运行：

~~~mermaid
flowchart TD
  A["Runtime 分配 Node"] --> B["检查 Run / Task / Attempt 状态"]
  B --> C["校验租约与 Fencing Token"]
  C --> D["校验 Node 输入 Schema"]
  D --> E["校验权限 / 预算 / 依赖"]
  E --> F["创建 Node Execution 与 Trace Span"]
  F --> G["执行 Node 业务逻辑"]
  G --> H["校验输出 Schema"]
  H --> I["Evidence / Business / Completion 验证"]
  I --> J["保存输出摘要与 Checkpoint"]
  J --> K["提交 Node 状态与运行事件"]
  K --> L["释放执行资源并返回调度器"]
  D -->|失败| X["记录契约错误"]
  E -->|失败| Y["阻断执行或转人工交互"]
  G -->|异常| Z["错误分类 / Retry Policy / Recovery"]
  H -->|失败| X
  I -->|不通过| Z
~~~

**注意：** Schema Validation 只是结构检查，不等于 Agent 自检，也不等于业务结果正确。需要时必须继续执行 Evidence、Business Rule 和 Completion 验证。

## 1.3 标准执行上下文 Execution Context

每个 Node 都接收由 Runtime 注入的上下文，模型不能自行伪造或覆盖这些字段：

~~~json
{
  "run_id": "run_01J...",
  "goal_id": "goal_01J...",
  "task_id": "task_01J...",
  "attempt_id": "att_01J...",
  "node_execution_id": "node_01J...",
  "session_id": "ses_01J...",
  "tenant_id": "tenant_internal_id",
  "actor": {
    "type": "user",
    "id": "user_internal_id"
  },
  "trace": {
    "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
    "span_id": "00f067aa0ba902b7"
  },
  "budget": {
    "remaining_model_calls": 12,
    "remaining_tool_calls": 18,
    "deadline_at": "2026-12-04T09:00:00Z"
  },
  "policy_context": {
    "policy_version": "policy-v1",
    "allowed_capabilities": ["resume.read", "job.search"]
  },
  "checkpoint_ref": "chk_01J..."
}
~~~

上下文由可信服务生成。Node 可以读取，不得擅自提高权限、延长预算或更改租户身份。

---

# 2. 全局 Node 契约规范

## 2.1 通用输入封装

~~~json
{
  "contract_version": "1",
  "input": {},
  "context": {
    "run_id": "run_01J...",
    "task_id": "task_01J...",
    "attempt_id": "att_01J...",
    "node_execution_id": "node_01J..."
  }
}
~~~

## 2.2 通用输出封装

~~~json
{
  "contract_version": "1",
  "status": "SUCCEEDED",
  "output": {},
  "evidence_refs": [],
  "warnings": [],
  "error": null,
  "metrics": {
    "duration_ms": 420
  }
}
~~~

允许的 Node 结果：

| 状态 | 中文含义 | 是否允许继续 |
|---|---|---|
| SUCCEEDED | 成功完成 | 按 DAG 依赖继续 |
| PARTIAL | 部分完成 | 由计划策略决定是否继续 |
| WAITING_INPUT | 等待用户补充信息 | 暂停当前依赖分支 |
| WAITING_APPROVAL | 等待用户审批 | 暂停受审批保护的动作 |
| RETRYABLE_FAILURE | 可重试失败 | 由调度策略决定有限重试 |
| FAILED | 不可恢复失败 | 失败分支或 Run 失败 |
| CANCELLED | 已取消 | 不再推进 |
| SKIPPED | 按策略跳过 | 记录原因后继续 |

Node 不得直接把 Run 标记为 SUCCEEDED。Run Manager 根据所有必需 Goal / Task 的验收状态计算 Run 终态。

## 2.3 通用错误对象

~~~json
{
  "code": "AGENT_MODEL_TIMEOUT",
  "category": "MODEL",
  "message": "模型调用超时",
  "retryable": true,
  "retry_after_ms": 1500,
  "safe_details": {
    "provider": "configured-provider",
    "operation": "intent_parse"
  }
}
~~~

错误分类至少包括：VALIDATION、INTENT、RESOURCE、PERMISSION、PLANNING、MODEL、TOOL、RAG、EVIDENCE、BUSINESS、WORKER、CHECKPOINT、BUDGET、CANCELLED、INTERNAL。

错误对象不得包含密钥、Cookie、完整简历正文、原始授权头或模型私有思维链。

## 2.4 通用日志与事件约定

每个 Node 至少产生以下可观测信息：

- node.started：Node 被实际领取并开始执行。
- node.completed：Node 已持久化完成结果。
- node.failed：Node 执行失败。
- node.waiting：Node 进入等待状态。
- node.retry_scheduled：调度器确认安排下一次尝试。
- node.checkpoint_saved：检查点已成功持久化。

每条结构化日志至少关联 run_id、task_id、attempt_id、node_execution_id、trace_id、component、operation、status、duration_ms 和 error_code（适用时）。

事件用于记录可回放的业务事实；调试日志用于解释内部执行细节。不要把每一条 DEBUG 日志都变成 SSE 事件。

---

# 3. 核心 Node 总览

| Node ID | 中文名称 | 主要职责 | 是否必须调用模型 |
|---|---|---|---:|
| intent_understanding | 用户意图理解 | 解析用户目标、动作、约束和歧义 | 通常是 |
| context_resolver | 上下文与资源解析 | 找到并校验附件、历史资源和版本 | 可选 |
| goal_planner | 目标规划 | 将用户目标转成可验收 Goal | 通常是 |
| task_planner | 任务规划 | 拆分 Task、依赖和并行关系 | 通常是 |
| plan_validator | 计划校验 | 检查能力、依赖、权限、风险和预算 | 否 |
| capability_router | 能力路由 | 从已注册能力中选择可执行能力 | 规则优先，可选模型辅助 |
| rag_retrieval | 知识检索 | 混合召回、重排、权限过滤和证据选择 | 可选 |
| model_call | 模型调用 | 通过现有工作台模型配置调用模型 | 是 |
| tool_execution | 工具执行 | 受控调用内部工具、MCP 或浏览器插件 | 否，模型只提出调用请求 |
| human_interaction | 人工交互 | 澄清、选择、授权、审批、纠正 | 否 |
| verifier | 结果验证 | 验证结构、证据、业务规则和完成条件 | 规则优先，可选模型辅助 |
| checkpoint | 检查点保存与恢复 | 保存可恢复状态并校验兼容性 | 否 |
| artifact_publish | 产物交付 | 保存、版本化并发布业务产物 | 否 |
| run_aggregator | 运行结果汇总 | 汇总必需目标、部分结果和 Run 终态 | 否 |

不是每个用户请求都要执行全部 Node。简单知识问答可走轻量路径；简历优化只走与简历优化相关的能力；复杂多目标任务才创建完整 DAG。

---

# 4. Intent Understanding Node（用户意图理解节点）

## 4.1 职责与边界

**为什么存在：** 自然语言不等于明确的执行计划。系统必须识别用户实际请求，避免仅因上传附件或提到岗位就擅自启动其他业务。

**负责：**
- 识别主意图、次意图和目标对象。
- 区分明确指令、上下文推断和不确定表达。
- 识别多目标请求、目标变更和指代。
- 输出澄清需求和置信度依据。

**不负责：**
- 不解析真实文件身份。
- 不决定资源权限。
- 不直接创建业务写入动作。
- 不直接启动 Worker 或调用任意工具。

## 4.2 输入契约

~~~json
{
  "user_message": "根据我之前的简历找最新岗位，并分析技能差距",
  "page_context": {
    "page": "chat",
    "explicit_action": null
  },
  "current_attachment_refs": [],
  "session_context_summary": "用户此前讨论过简历优化",
  "active_run_summary": null
}
~~~

## 4.3 输出契约

~~~json
{
  "primary_intent": {
    "type": "JOB_DISCOVERY",
    "target": "latest_jobs",
    "explicitness": "EXPLICIT",
    "confidence": 0.94
  },
  "secondary_intents": [
    {
      "type": "SKILL_GAP_ANALYSIS",
      "dependency": "JOB_DISCOVERY"
    }
  ],
  "constraints": {
    "time_scope": "latest",
    "resource_reference": "previous_resume"
  },
  "ambiguities": [
    {
      "type": "RESOURCE_REFERENCE",
      "requires_clarification": true
    }
  ],
  "routing_hint": "COMPOSITE_WORKFLOW",
  "reason_codes": ["EXPLICIT_JOB_SEARCH", "HISTORICAL_RESOURCE_REFERENCE"]
}
~~~

置信度仅是决策参考，不能代替权限校验或风险规则。低置信度、多个冲突目标或资源指代不明确时，应产生澄清要求，而不是猜测。

## 4.4 失败与验证

- 模型输出结构错误：有限修复重试。
- 无法识别目标：转 clarification。
- 用户仅上传简历、没有提出处理目标：不得自动创建岗位搜索 Goal。
- 只有知识问答意图：走知识问答路径，不启动复杂任务 DAG。
- 同时有多个明确目标：输出多个 Intent，由 Goal Planner 判断依赖和组合。

---

# 5. Context Resolver Node（上下文与资源解析节点）

## 5.1 职责与边界

系统负责解析资源的真实身份；模型只能提供指代线索。任何历史简历、岗位、面试记录或知识文档都必须通过资源目录和权限服务验证。

## 5.2 输入契约

~~~json
{
  "resource_mentions": [
    {
      "type": "resume",
      "reference": "我之前的简历"
    }
  ],
  "current_attachment_refs": [],
  "session_id": "ses_01J...",
  "conversation_id": "conv_01J...",
  "resource_scope": ["current_session", "user_history"]
}
~~~

## 5.3 输出契约

~~~json
{
  "resolved_resources": [
    {
      "resource_id": "resume_01J...",
      "resource_type": "resume",
      "version": "v7",
      "owner_id": "user_internal_id",
      "source": "historical_conversation",
      "access_check": "ALLOWED",
      "content_ref": "file_01J..."
    }
  ],
  "unresolved_mentions": [],
  "selection_required": false,
  "resource_snapshot_id": "snapshot_01J..."
}
~~~

## 5.4 解析优先级与规则

1. 用户本轮明确指定的资源。
2. 当前会话中明确引用的附件。
3. 用户明确指向的历史资源。
4. 在授权范围内检索的历史候选。

如果同一范围存在多个合理候选，输出候选列表并要求用户选择。资源绑定后冻结 resource_id + version；执行期间资源版本变化时必须重新校验。

## 5.5 失败处理

- 资源不存在：RESOURCE_NOT_FOUND。
- 无权限：RESOURCE_ACCESS_DENIED，不泄露其他用户资源是否存在。
- 多候选：WAITING_INPUT。
- 版本变化：RESOURCE_VERSION_CONFLICT。
- 资源已删除：终止依赖该资源的任务，保留其他独立任务的部分结果。

---

# 6. Goal Planner Node（目标规划节点）

## 6.1 职责

把用户目标转换为可验收的业务目标，而不是直接生成大量技术 Node。

每个 Goal 必须包含：
- goal_id
- goal_type
- desired_outcome
- required / optional
- completion_criteria
- input_resources
- constraints
- risk_level
- dependencies

## 6.2 输入示例

~~~json
{
  "intents": [
    {"type": "JOB_DISCOVERY"},
    {"type": "SKILL_GAP_ANALYSIS"},
    {"type": "LEARNING_PLAN"}
  ],
  "resolved_resources": [
    {"resource_id": "resume_01J...", "version": "v7"}
  ],
  "user_constraints": {
    "location": "Singapore",
    "time_scope": "latest"
  }
}
~~~

## 6.3 输出示例

~~~json
{
  "goals": [
    {
      "goal_id": "goal_jobs",
      "goal_type": "JOB_DISCOVERY",
      "required": true,
      "completion_criteria": [
        "岗位来源可追溯",
        "岗位信息包含必要字段",
        "重复岗位已去重"
      ]
    },
    {
      "goal_id": "goal_gap",
      "goal_type": "SKILL_GAP_ANALYSIS",
      "required": true,
      "completion_criteria": [
        "分析关联已绑定简历和岗位证据"
      ]
    },
    {
      "goal_id": "goal_learning",
      "goal_type": "LEARNING_PLAN",
      "required": true,
      "completion_criteria": [
        "学习计划包含优先级、步骤和可验证产出"
      ]
    }
  ]
}
~~~

## 6.4 失败处理

Goal 缺少验收标准时不得直接交给 Scheduler。Planner 可以有限修订；如果缺少用户偏好或关键约束，则创建 clarification。

---

# 7. Task Planner Node（任务规划节点）

## 7.1 职责

把 Goal 拆成可独立调度、执行、重试和验收的 Task，并输出 DAG。

## 7.2 输出契约

~~~json
{
  "plan_id": "plan_01J...",
  "plan_version": 1,
  "tasks": [
    {
      "task_id": "task_search",
      "capability": "job.search",
      "required": true,
      "depends_on": [],
      "parallel_group": "group_a"
    },
    {
      "task_id": "task_match",
      "capability": "resume.job_match",
      "required": true,
      "depends_on": ["task_search"],
      "parallel_group": null
    },
    {
      "task_id": "task_learning",
      "capability": "learning.plan",
      "required": true,
      "depends_on": ["task_match"],
      "parallel_group": null
    }
  ],
  "planning_limits": {
    "max_tasks": 20,
    "max_depth": 6
  }
}
~~~

## 7.3 约束

- DAG 必须无环。
- Task 依赖必须指向存在的 Task。
- 依赖关系必须符合业务语义。
- 只有互不依赖、资源读写安全的任务才可并行。
- Planner 不得自行增加未被用户目标授权的高风险动作。
- Task 数量、深度、并发必须受预算限制。

Task Planner 负责提出 DAG；Plan Validator 负责裁决是否可执行；Scheduler 负责具体调度。

---

# 8. Plan Validator Node（计划校验节点）

## 8.1 职责

使用确定性规则校验模型提出的计划。它是模型规划与实际执行之间的安全边界。

校验维度：

1. Schema 完整性。
2. DAG 无环与依赖存在性。
3. Capability / Tool 是否注册。
4. 用户、租户和资源权限。
5. 风险等级与人工审批要求。
6. 预算、并发和超时上限。
7. 业务边界和禁止动作。
8. 资源版本与依赖完整性。

## 8.2 输出契约

~~~json
{
  "validation_status": "REJECTED",
  "checks": [
    {"rule_id": "DAG_NO_CYCLE", "passed": true},
    {"rule_id": "CAPABILITY_ALLOWED", "passed": true},
    {"rule_id": "EXTERNAL_ACTION_APPROVAL", "passed": false}
  ],
  "blocking_reasons": [
    {
      "code": "APPROVAL_REQUIRED",
      "task_id": "task_external_apply"
    }
  ],
  "required_interactions": [
    {
      "type": "approval",
      "target_task_id": "task_external_apply"
    }
  ]
}
~~~

Plan Validator 失败时不得调度被阻断的 Task。允许安全的独立 Task 继续与否，由产品策略和 DAG 依赖决定。

---

# 9. Capability Router Node（能力路由节点）

## 9.1 职责

根据经过校验的 Task，从 Capability Registry 选择已注册、已授权且版本兼容的能力实现。

能力注册信息至少包括：

- capability_id、version、description。
- input_schema、output_schema。
- allowed_tools。
- permission_scopes。
- risk_level。
- timeout、retry_policy。
- side_effect_level。
- supported_resource_types。
- owner_service。

路由必须优先采用确定性规则和注册表匹配。模型可提供候选建议，但不能发明未注册的 Capability。

## 9.2 输出契约

~~~json
{
  "task_id": "task_search",
  "selected_capability": {
    "capability_id": "job.search",
    "version": "1.0",
    "implementation": "job_search_graph"
  },
  "allowed_tools": ["job.search_provider"],
  "permission_scopes": ["job.read"],
  "route_reason": "CAPABILITY_MATCH"
}
~~~

没有合法能力实现时返回 CAPABILITY_NOT_FOUND，不允许自动调用任意工具兜底。

---

# 10. RAG Retrieval Node（知识检索节点）

## 10.1 职责与检索链路

RAG Node 不只是调用向量数据库。它负责把查询转成有权限、可评估、可追溯的证据集合。

~~~mermaid
flowchart TD
  A["接收检索目标和上下文"] --> B["查询理解与分类"]
  B --> C["查询改写 / 多查询"]
  C --> D["知识库路由"]
  D --> E["权限与元数据过滤"]
  E --> F["BM25 关键词召回"]
  E --> G["向量语义召回"]
  F --> H["融合 / 去重"]
  G --> H
  H --> I["Reranker 重排"]
  I --> J["上下文选择"]
  J --> K["证据抽取与版本核验"]
  K --> L["Evidence Bundle"]
  L --> M["Grounded Generation / Citation 验证"]
  I -->|召回不足| N["有限补充检索"]
  N --> C
~~~

## 10.2 输入契约

~~~json
{
  "query": "该岗位要求的云平台技能有哪些",
  "query_type": "JOB_SKILL_RESEARCH",
  "knowledge_scopes": ["user_documents", "approved_knowledge_base", "job_sources"],
  "filters": {
    "resource_types": ["job_description", "learning_material"],
    "language": ["zh", "en"]
  },
  "top_k": 8,
  "require_citations": true
}
~~~

## 10.3 输出契约

~~~json
{
  "retrieval_status": "SUCCEEDED",
  "query_id": "qry_01J...",
  "index_versions": [
    {"knowledge_base_id": "kb_public", "version": "2026-12"}
  ],
  "candidate_stats": {
    "bm25": 30,
    "vector": 35,
    "fused": 22,
    "reranked": 8
  },
  "evidence_bundle": [
    {
      "evidence_id": "ev_01J...",
      "resource_id": "doc_01J...",
      "resource_version": "v3",
      "locator": {"page": 4},
      "relevance_score": 0.91,
      "snippet_ref": "secure_snippet_01J..."
    }
  ],
  "coverage": "PARTIAL",
  "abstention_required": false
}
~~~

## 10.4 质量与失败处理

- 权限过滤必须发生在证据交给模型之前。
- 召回不足时允许有限补充检索，不允许无限改写查询。
- 重排后证据不足时输出 PARTIAL 或 ABSTAIN。
- 过期文档应标记来源时间和版本。
- 引用必须能够定位到真实资源版本及页码、段落或片段。
- 不得用模型参数知识伪装成检索证据。

检索评估纳入 Recall@K、Precision@K、MRR、NDCG、Citation Precision、Faithfulness、正确拒答率、延迟和 Token 成本。

---

# 11. Model Call Node（模型调用节点）

## 11.1 职责

通过 Xinglv 工作台已有模型配置完成模型调用。Node 不负责重复建设模型管理、API Key 管理或供应商配置。

模型用途由 Model Adapter / Model Router 根据已配置模型能力和策略选择。

## 11.2 输入契约

~~~json
{
  "operation": "resume_analysis",
  "model_profile_ref": "configured_model_profile",
  "messages_ref": "secure_prompt_payload_ref",
  "response_schema": "ResumeAnalysisV1",
  "parameters": {
    "temperature": 0.2,
    "max_output_tokens": 4000
  },
  "timeout_ms": 45000
}
~~~

## 11.3 输出契约

~~~json
{
  "call_id": "call_01J...",
  "provider_id": "configured_provider",
  "model_id": "configured_model",
  "finish_reason": "stop",
  "structured_output_ref": "secure_output_01J...",
  "schema_validation": "PASSED",
  "usage": {
    "prompt_tokens": 1800,
    "completion_tokens": 900,
    "total_tokens": 2700
  },
  "latency_ms": 4200
}
~~~

## 11.4 失败处理

- Rate Limit：遵循供应商 Retry-After 和预算。
- Timeout：有限退避；不重复执行副作用。
- Invalid Output：Schema 错误可做有限修复调用。
- Provider Unavailable：只在工作台已配置且策略允许时降级。
- Budget Exhausted：停止新增调用并保留已有结果。

模型输出中的 Tool Call 只是提议，必须交由 Tool Gateway 重新做 Schema、权限、风险和幂等校验。

---

# 12. Tool Execution Node（工具执行节点）

## 12.1 职责

通过 Tool Gateway 调用已注册工具，包括内部领域工具、MCP Adapter 和 Chrome Extension Adapter。

**工具调用与业务写入不是同一层。** 工具网关负责受控执行，领域服务负责最终业务规则与数据写入。

## 12.2 输入契约

~~~json
{
  "tool_name": "job.search_provider",
  "tool_version": "1.0",
  "arguments_ref": "secure_arguments_01J...",
  "requested_by": "task_search",
  "risk_level": "LOW",
  "idempotency_key": "idem_01J...",
  "approval_ref": null
}
~~~

## 12.3 输出契约

~~~json
{
  "call_id": "toolcall_01J...",
  "tool_name": "job.search_provider",
  "execution_status": "SUCCEEDED",
  "result_ref": "secure_result_01J...",
  "external_receipt_ref": "receipt_01J...",
  "side_effect_status": "NONE",
  "duration_ms": 2300
}
~~~

## 12.4 执行前强制检查

1. 工具已注册且版本兼容。
2. 参数符合 Input Schema。
3. 当前用户、租户和资源具有权限。
4. 风险等级与人工审批要求满足。
5. 幂等键和请求摘要一致。
6. Run / Task 未取消、暂停或失去租约。
7. 预算和超时允许执行。

## 12.5 外部副作用状态

| 状态 | 含义 | 恢复方式 |
|---|---|---|
| NOT_STARTED | 尚未发起 | 可调度 |
| IN_PROGRESS | 已发起，等待结果 | 查询状态或等待 |
| SUCCEEDED | 已确认成功 | 不重复执行 |
| FAILED_CONFIRMED | 已确认失败且无副作用 | 按策略重试 |
| UNKNOWN | 外部结果未知 | 先查回执，禁止盲目重试 |
| COMPENSATION_REQUIRED | 需要补偿 | 进入补偿流程 |

Chrome 插件断开、用户尚未安装插件等情况应创建明确的人机交互，不得让 Worker 无限等待。

---

# 13. Human Interaction Node（人工交互节点）

## 13.1 六种交互类型

| 类型 | 中文含义 | 示例 |
|---|---|---|
| clarification | 意图澄清 | 用户说“帮我处理一下”，具体做什么？ |
| resource_selection | 资源选择 | 历史简历存在三个版本 |
| authorization | 权限授权 | 请求连接招聘平台插件 |
| approval | 业务审批 | 正式提交外部申请 |
| confirmation | 操作确认 | 确认将要执行的明确动作 |
| correction | 人工纠正 | 用户指出岗位分析中的错误 |

## 13.2 输入契约

~~~json
{
  "interaction_type": "approval",
  "run_id": "run_01J...",
  "task_id": "task_external_action",
  "question": "是否允许执行该外部操作？",
  "action_summary": {
    "action": "submit_application",
    "target_ref": "job_01J..."
  },
  "expires_at": "2026-12-04T10:00:00Z",
  "required_actor": "run_owner"
}
~~~

## 13.3 输出契约

~~~json
{
  "interaction_id": "int_01J...",
  "decision": "APPROVED",
  "actor_id": "user_internal_id",
  "decided_at": "2026-12-04T09:10:00Z",
  "decision_version": 1,
  "action_digest": "sha256:...",
  "resume_eligible": true
}
~~~

审批绑定具体动作摘要、资源版本、用户身份和过期时间。恢复前再次校验动作是否变化、权限是否仍有效。用户拒绝、过期或撤回授权时，不得继续受保护动作。

等待用户期间释放 Worker。用户响应通过 Runtime 唤醒调度器，不允许浏览器直接调用 Node 继续执行。

---

# 14. Verifier Node（结果验证节点）

## 14.1 五层验证

| 验证层 | 检查什么 | 实现方式 |
|---|---|---|
| Schema Validation | 输入输出结构是否正确 | Pydantic / JSON Schema |
| Evidence Validation | 结论是否有真实证据 | 规则与来源定位 |
| Business Rule Validation | 是否满足业务边界 | 确定性领域规则 |
| Agent Self-Reflection | 是否存在遗漏、矛盾或不完整 | 同模型有限反思或独立 Critic |
| Completion Validation | Goal / Task 是否真正完成 | 预定义验收标准 |

Agent 自检不能只靠模型说“我检查过了”。Verifier 必须拿到实际输入、输出、证据、业务规则和验收标准进行判断。

## 14.2 输入契约

~~~json
{
  "target_type": "TASK",
  "target_id": "task_match",
  "completion_criteria": [
    "每个匹配结论关联简历证据和岗位证据",
    "缺失技能明确标注"
  ],
  "candidate_output_ref": "artifact_draft_01J...",
  "evidence_refs": ["ev_resume_01J...", "ev_job_01J..."],
  "verification_policy": {
    "require_evidence": true,
    "allow_partial": true,
    "max_reflection_calls": 1
  }
}
~~~

## 14.3 输出契约

~~~json
{
  "verification_id": "ver_01J...",
  "result": "PARTIAL",
  "checks": [
    {"type": "SCHEMA", "passed": true},
    {"type": "EVIDENCE", "passed": true},
    {"type": "BUSINESS_RULE", "passed": true},
    {"type": "COMPLETION", "passed": false}
  ],
  "failed_criteria": [
    "部分岗位缺少完整技能要求来源"
  ],
  "repair_instruction": {
    "action": "RETRIEVE_MISSING_EVIDENCE",
    "max_attempts": 1
  },
  "approved_for_publish": false
}
~~~

## 14.4 验证失败处理

- 可补证据：回到 RAG Retrieval，限制补充检索次数。
- 可修复结构：回到对应生成 Node，限制修复次数。
- 业务规则失败：阻断产物发布，交领域服务或人工处理。
- 证据不足：标记 PARTIAL / ABSTAIN，不允许编造。
- 超过反思预算：停止反思，保留失败原因和部分结果。

独立 Critic 不是默认必选。只有高价值、复杂或高风险结果才考虑额外模型复核；低风险任务优先使用确定性规则。

---

# 15. Checkpoint Node（检查点保存与恢复节点）

## 15.1 职责

保存恢复所需的最小、完整且版本化的状态。Checkpoint 不应成为任意对象的无限快照。

## 15.2 输入契约

~~~json
{
  "run_id": "run_01J...",
  "task_id": "task_match",
  "graph_id": "resume_job_match",
  "graph_version": "2.1.0",
  "state_schema_version": "3",
  "completed_node_ids": ["context_resolver", "rag_retrieval"],
  "pending_node_ids": ["verifier"],
  "state_ref": "secure_state_blob_01J...",
  "event_sequence": 104
}
~~~

## 15.3 输出契约

~~~json
{
  "checkpoint_id": "chk_01J...",
  "status": "SAVED",
  "checksum": "sha256:...",
  "created_at": "2026-12-04T09:20:00Z",
  "resume_compatible": true
}
~~~

恢复必须检查：

- Graph 版本和 State Schema 版本。
- 资源绑定版本。
- 已完成副作用及外部回执。
- 幂等记录。
- 人工审批有效期。
- Run 预算和截止时间。
- Worker 租约和 Fencing Token。

版本不兼容时不得盲目反序列化；执行迁移、回退或人工处理。

---

# 16. Artifact Publish Node（产物交付节点）

## 16.1 职责

将通过验证的产物保存为版本化 Artifact，并建立 Evidence 关联。

## 16.2 输入契约

~~~json
{
  "artifact_type": "resume_analysis",
  "draft_ref": "artifact_draft_01J...",
  "verification_id": "ver_01J...",
  "evidence_refs": ["ev_01J...", "ev_02J..."],
  "visibility": "owner_only"
}
~~~

## 16.3 输出契约

~~~json
{
  "artifact_id": "artifact_01J...",
  "version": 1,
  "status": "PUBLISHED",
  "content_hash": "sha256:...",
  "evidence_count": 2,
  "published_at": "2026-12-04T09:30:00Z"
}
~~~

只有通过相应验证策略的产物才能发布。简历优化草稿、岗位发现结果、待投记录和正式投递属于不同业务边界，不得由 Artifact Publish 混为一个业务动作。

---

# 17. Run Aggregator Node（运行结果汇总节点）

## 17.1 职责

汇总 Goal / Task 的完成情况，由 Runtime 根据明确的终态规则完成 Run 收敛。

## 17.2 输入契约

~~~json
{
  "run_id": "run_01J...",
  "goals": [
    {"goal_id": "goal_a", "required": true, "status": "SUCCEEDED"},
    {"goal_id": "goal_b", "required": true, "status": "PARTIAL"},
    {"goal_id": "goal_c", "required": false, "status": "FAILED"}
  ],
  "unresolved_interactions": [],
  "budget_exhausted": false,
  "cancel_requested": false
}
~~~

## 17.3 输出契约

~~~json
{
  "run_outcome": "PARTIAL",
  "completed_goal_ids": ["goal_a"],
  "partial_goal_ids": ["goal_b"],
  "failed_optional_goal_ids": ["goal_c"],
  "user_message_ref": "summary_01J...",
  "reason_codes": ["REQUIRED_GOAL_PARTIAL"]
}
~~~

终态规则由 Runtime 统一裁决：
- 必需目标全部完成：SUCCEEDED。
- 必需目标部分完成且有可交付结果：PARTIAL。
- 用户取消：CANCELLED。
- 安全策略阻断：BLOCKED。
- 不可恢复错误导致目标无法完成：FAILED。
- 等待用户：WAITING_INPUT / WAITING_APPROVAL，不是终态。

---

# 18. 日志与数据库持久化：Node 级要求

每个 Node 必须留下可关联的运行记录，但不是所有 DEBUG 日志都写入 PostgreSQL。

## 18.1 哪些写数据库

| 数据 | PostgreSQL 持久化 | 说明 |
|---|---:|---|
| node_execution 记录 | 是 | Node 状态、开始结束时间、版本、错误码 |
| Run / Task / Attempt 状态 | 是 | 运行状态权威来源 |
| 关键状态事件 | 是 | Outbox 保证提交后可发布 |
| 人工交互与审批 | 是 | 决策和审计需要长期可查 |
| 关键工具执行回执 | 是 | 尤其是外部副作用和 UNKNOWN |
| Checkpoint 元数据 | 是 | 保存 Blob 引用、版本和校验和 |
| 详细 DEBUG 文本 | 否，默认 | 输出到结构化日志系统 |
| 大体积 Prompt / 文件正文 | 否 | 受控文件或 Artifact 存储，不进入普通日志 |
| Trace Span | 不建议直接写业务表 | 进入 Trace 后端 |
| Metrics 样本 | 不建议写业务表 | 进入 Metrics 后端 |

## 18.2 Node 执行记录建议字段

~~~sql
CREATE TABLE node_execution (
  id UUID PRIMARY KEY,
  run_id UUID NOT NULL,
  task_id UUID NOT NULL,
  attempt_id UUID NOT NULL,
  node_key VARCHAR(120) NOT NULL,
  node_version VARCHAR(40) NOT NULL,
  status VARCHAR(32) NOT NULL,
  input_hash VARCHAR(128),
  output_hash VARCHAR(128),
  started_at TIMESTAMPTZ,
  completed_at TIMESTAMPTZ,
  duration_ms BIGINT,
  error_code VARCHAR(120),
  retryable BOOLEAN,
  checkpoint_id UUID,
  trace_id VARCHAR(64),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_node_execution_run
  ON node_execution(run_id, created_at);

CREATE INDEX idx_node_execution_task
  ON node_execution(task_id, attempt_id);
~~~

这是逻辑示例，实际外键、租户字段、分区和索引需结合第二份 ER 文档统一设计，不能未经迁移评审就直接执行到生产数据库。

## 18.3 统一日志 JSON 示例

~~~json
{
  "timestamp": "2026-12-04T09:21:00.123Z",
  "level": "ERROR",
  "service": "agent-worker",
  "component": "verifier",
  "operation": "verify_job_match",
  "run_id": "run_01J...",
  "task_id": "task_match",
  "attempt_id": "att_02",
  "node_execution_id": "node_01J...",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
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

日志字段必须与第三份 API / Observability 文档的统一字段规范保持一致。禁止在日志里输出完整简历、Cookie、API Key、Authorization、用户隐私全文或模型私有思维链。

---

# 19. Node 重试、恢复与停止策略矩阵

| Node 类型 | 可否重试 | 重试前必须检查 | 最大策略 |
|---|---|---|---|
| Intent Understanding | 条件性 | 输入未变化、预算允许 | 少量修复 |
| Context Resolver | 条件性 | 资源状态和权限 | 有限查询 |
| Goal / Task Planner | 条件性 | 计划版本和用户目标未变化 | 限制规划轮次 |
| Plan Validator | 通常无需重试 | 计划是否已修订 | 修订后重新校验 |
| Capability Router | 条件性 | 注册表和权限状态 | 有限路由 |
| RAG Retrieval | 是 | 索引、权限、查询预算 | 限制补充检索 |
| Model Call | 条件性 | 超时、限流、输出错误分类 | 按供应商和预算 |
| Tool Execution | 取决于副作用 | 幂等键、外部回执、租约 | 禁止盲重试 |
| Human Interaction | 不自动重试决策 | 交互有效期和状态 | 等待或过期 |
| Verifier | 条件性 | 有新的候选结果或证据 | 限制反思次数 |
| Checkpoint | 条件性 | 写入幂等性、Blob 完整性 | 有限存储重试 |
| Artifact Publish | 条件性 | 产物版本和发布幂等键 | 不重复发布 |
| Run Aggregator | 可幂等重算 | 状态版本和事件序号 | 确定性重算 |

任何 Node 都必须响应 Run Cancel、预算耗尽、Lease Lost 和超时信号。不可中断的外部动作必须通过回执查询和补偿策略收敛。

---

# 20. 全场景 Node 路由示例

| 用户场景 | 主要 Node 路径 | 不应发生的行为 |
|---|---|---|
| 只上传简历 | Context Resolver → 简历资源登记 / 等待明确目标 | 自动搜索岗位 |
| 优化简历 | Context → 简历分析 / 生成 → Verifier → Artifact | 自动投递 |
| 简历评分看板 | Context → 分析 → Verifier → 看板 Artifact | 虚构评分依据 |
| 引用本轮简历 | Context → 版本绑定 → 对应任务 | 使用错误附件 |
| 引用历史简历 | Intent → Context → 用户选择（歧义时） | 模型猜测文件 ID |
| 搜索最新岗位 | Intent → Context → Planner → Validator → Capability Router → Tool | 未授权访问平台 |
| 岗位匹配 | Context → RAG / Match → Verifier | 缺少证据仍给确定结论 |
| 安装招聘插件 | Human Interaction → 连接验证 Tool → 恢复任务 | 仅凭用户口头说已安装就假定连接成功 |
| 查找学习资料 | RAG → Evidence Validation → 结果生成 | 将模型常识伪装成检索结果 |
| 学习计划 | Context → RAG → Planner → Verifier → Artifact | 不关联目标技能差距 |
| 面试模拟 | 对话 Node → 评价 Verifier → Artifact | 把模拟反馈当真实面试事实 |
| 面试复盘 | Context → 资源绑定 → 分析 → Evidence / Verifier | 编造面试记录 |
| 普通知识问答 | Query → RAG（按需）→ Grounded Answer | 强行启动完整 DAG |
| 多目标并行 | Intent → Goal Planner → Task Planner → Validator → Scheduler | 并行执行有依赖或冲突的写操作 |
| 用户改变目标 | Intent Re-evaluation → Plan Version 更新 → Scheduler | 静默篡改旧 Run 目标 |
| 暂停 / 继续 / 停止 | Runtime Command → Checkpoint / Worker 协作 | 由前端定时器模拟状态 |
| 人工审批 | Human Interaction → Approval → 权限复查 → Resume | 模型置信度替代用户审批 |

---

# 21. 测试与验收

## 21.1 单 Node 契约测试

每个 Node 至少测试：

- 合法输入。
- 缺失必填字段。
- 非法枚举和版本。
- 超大输入和预算边界。
- 权限不足。
- 下游服务超时。
- 重复执行。
- 取消信号。
- Lease 丢失。
- 输出 Schema 错误。
- 日志关联字段完整。
- 敏感字段脱敏。

## 21.2 关键集成测试

| ID | 测试场景 | 预期结果 |
|---|---|---|
| NODE-001 | 用户只上传简历 | 不生成岗位搜索任务 |
| NODE-002 | 历史简历唯一匹配 | 绑定准确资源及版本 |
| NODE-003 | 历史简历多个候选 | 等待用户选择 |
| NODE-004 | Planner 输出循环 DAG | Plan Validator 拒绝 |
| NODE-005 | 未注册 Tool 被提议 | Tool Gateway 拒绝 |
| NODE-006 | RAG 无证据 | 正确拒答或标记部分结果 |
| NODE-007 | 模型结构化输出错误 | 有限修复，超过上限停止 |
| NODE-008 | Tool 结果 UNKNOWN | 不盲目重试 |
| NODE-009 | 用户拒绝审批 | 受保护动作不执行 |
| NODE-010 | 审批后资源版本变化 | 恢复前重新校验 |
| NODE-011 | Worker Lease 丢失 | 旧 Worker 被 Fencing |
| NODE-012 | Checkpoint 版本不兼容 | 阻断盲恢复 |
| NODE-013 | Artifact 未通过验证 | 不发布 |
| NODE-014 | 可选 Goal 失败 | 必需 Goal 成功时允许按规则部分完成 |
| NODE-015 | Run 预算耗尽 | 停止新增调用并汇总部分结果 |
| NODE-016 | Node 日志关联 | 可通过 run_id 定位到 Node 和 Call |

## 21.3 验收标准

**开发人员只拿到 Node ID 和契约，就应能回答：**

- 这个 Node 什么时候被调用？
- 输入由谁提供？
- 输出由谁消费？
- 是否需要模型？
- 可以调用哪些工具？
- 是否有业务副作用？
- 如何鉴权和审批？
- 如何验证结果？
- 失败后如何恢复？
- 如何从日志定位问题？

如果以上问题没有明确答案，该 Node 契约不能标记为 Ready for Development。

---

# 22. 分阶段开发建议

## P0：统一 Node 执行规范

1. 定义通用 Execution Context 和 Result Envelope。
2. 定义 Node / Task / Attempt 状态映射。
3. 实现统一 Schema Validation。
4. 实现 Node Execution 持久化记录。
5. 统一错误分类和 Retry Policy。
6. 统一日志关联字段。
7. 先实现 Intent、Context、Plan Validator、Tool Gateway、Verifier 的基础契约。

**验收：** 任意 Node 可单独测试、可追踪、可失败、可安全重试。

## P1：完善智能执行能力

1. 实现 Goal / Task Planner。
2. 实现 Capability Registry / Router。
3. 实现 RAG Retrieval Node 和证据评估。
4. 实现 Human Interaction Node。
5. 实现 Checkpoint / Recovery。
6. 实现 Artifact Publish 和 Run Aggregator。

**验收：** 多目标任务可形成 DAG，人工等待后可恢复，结果可以证据验证。

## P2：提升规模和质量

1. 增加节点版本治理和契约兼容测试。
2. 建立 RAG 离线评测与线上质量监控。
3. 建立模型和工具调用质量基线。
4. 根据真实数据优化并行度、预算和重试策略。
5. 增加节点级故障诊断和回归测试。

**验收：** 新增业务能力优先通过注册新 Capability / Skill / Node 组合完成，而不是为每种用户表达新建一个 Agent。

---

# 23. 架构自审

## 第一轮：职责完整性

- [x] 意图识别与上下文资源解析分离
- [x] Goal Planner 与 Task Planner 分离
- [x] Planner 与 Plan Validator 分离
- [x] Capability Router 与 Tool Execution 分离
- [x] Schema Validation 与 Agent 自检分离
- [x] RAG 检索与 Grounded Generation 分离
- [x] 人工交互六种类型分离
- [x] Checkpoint 与业务 Artifact 分离
- [x] Node 状态与 Run 终态分离
- [x] 日志、事件、Trace、Metrics 分离

## 第二轮：失败场景反证

| 反证问题 | 设计防护 |
|---|---|
| 模型把上传简历理解成搜索岗位 | Intent 显式性与路由规则阻止隐式扩展 |
| 模型伪造历史资源 ID | Context Resolver 只接受系统资源目录结果 |
| Planner 生成循环依赖 | Plan Validator 拒绝 DAG |
| 模型调用未注册工具 | Capability Registry / Tool Gateway 阻断 |
| RAG 没找到证据却生成确定结论 | Evidence Validation 和 Abstention |
| 人工审批后动作内容发生变化 | Action Digest 和资源版本复核 |
| Worker 崩溃后重复外部操作 | Lease / Fencing / Idempotency / Receipt |
| Checkpoint 使用旧 Schema | 版本兼容检查和迁移 |
| Verifier 无限反思 | Max Reflection Calls 和总预算 |
| Node 直接宣布 Run 成功 | Run Aggregator 统一裁决 |
| 日志泄露用户简历 | 摘要、哈希、脱敏和受控详情访问 |
| 每个 Node 都调用模型 | 规则优先，按实际需要调用模型 |

---

# 24. 最终结论

Xinglv 的 Node 体系不是“把 Agent 拆成更多 Agent”，而是把复杂目标拆成职责清楚、输入输出确定、状态可持久化、失败可恢复、结果可验证的执行单元。

**模型负责理解和提出建议，Runtime 负责控制，Node 负责执行，Verifier 负责验证，领域服务负责业务规则，人工负责必要的决策，日志和 Trace 负责让整个过程可排查。**

四份文档的关系：

1. 总体架构蓝图：系统应该如何分层和协作。
2. Runtime ER 与状态模型：系统如何保存真实状态。
3. API、执行时序与可观测性：服务如何通信、事件如何推送、问题如何排查。
4. Node 输入输出契约：每个执行节点具体如何开发、测试和恢复。

本文是新架构的 Node 设计规范，不代表这些 Node 已经在当前仓库实现。开发前需将契约映射到实际服务、数据库迁移、模型网关和工具实现，并通过 P0 验收后再扩大覆盖范围。

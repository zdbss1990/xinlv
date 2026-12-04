# Xinglv 全场景 Agent 新架构文档总目录

> 版本：v1.0  
> 分支：`docs/xinglv-agent-blueprint-v1`  
> 语言规范：中文优先，英文术语辅助  
> 状态：设计文档包；所有实现状态以仓库代码和测试证据为准。

---

## 一、这套文档解决什么问题

本目录汇总 Xinglv 新一代 Agent 系统从总体架构到工程实施的设计基线。

目标不是为每种用户说法单独开发 Agent，而是建立统一的：

- 用户意图理解与上下文解析。
- Goal / Task / DAG 动态规划与能力路由。
- Agent Runtime、Worker、Node 和持久化状态。
- RAG 召回、证据验证和正确拒答。
- 人工澄清、资源选择、授权、审批、确认和纠正。
- Checkpoint、重试、恢复、停止和幂等。
- SSE 真实执行回显与任务诊断。
- 数据库、安全、部署、测试和运维体系。

## 二、七份核心设计与审计文档

### 01. 总体架构蓝图

**文件：** [Xinglv-Agent-Architecture-Blueprint-v1.0.md](./Xinglv-Agent-Architecture-Blueprint-v1.0.md)

**回答：系统整体应该如何分层和协作？**

包含六张核心图：
1. 全局分层架构图。
2. 用户意图识别与任务路由图。
3. Agent 自主执行与自检闭环图。
4. 多任务 DAG 动态编排图。
5. Runtime、Checkpoint、恢复与停止状态图。
6. 技术组件职责定位图。

### 02. Runtime ER 与状态模型

**文件：** [Xinglv-Agent-Runtime-ER-and-State-Model-v1.0.md](./Xinglv-Agent-Runtime-ER-and-State-Model-v1.0.md)

**回答：系统如何保存任务真实状态？**

包含 Run、Goal、Task、Dependency、Attempt、Node Execution、Checkpoint、Resource Binding、Interaction、Approval、Event、Outbox、Artifact、Evidence、Idempotency 和 Budget Ledger 等核心实体。

### 03. API、执行时序与可观测性

**文件：** [Xinglv-Agent-API-Sequence-and-Observability-v1.0.md](./Xinglv-Agent-API-Sequence-and-Observability-v1.0.md)

**回答：服务如何通信、SSE 如何回显、任务失败如何排查？**

包含 API 契约、六条关键执行时序、SSE 事件协议、结构化日志、Trace、Metrics、错误码、诊断页面和 Debug Bundle。

### 04. Node 输入输出契约与执行规范

**文件：** [Xinglv-Agent-Node-Contracts-and-Execution-Spec-v1.0.md](./Xinglv-Agent-Node-Contracts-and-Execution-Spec-v1.0.md)

**回答：每个执行节点具体如何开发？**

包含 Intent、Context Resolver、Goal Planner、Task Planner、Plan Validator、Capability Router、RAG、Model Call、Tool Execution、Human Interaction、Verifier、Checkpoint、Artifact Publish 和 Run Aggregator 的职责、输入、输出、失败处理和测试要求。

### 05. 数据库、安全、RAG、部署与测试实施手册

**文件：** [Xinglv-Agent-Implementation-Handbook-v1.0.md](./Xinglv-Agent-Implementation-Handbook-v1.0.md)

**回答：如何把设计变成可上线、可维护的工程系统？**

包含 PostgreSQL 物理设计基线与 DDL、迁移顺序、日志存储边界、安全权限、审批绑定、Prompt Injection 防护、RAG 评测、调度可靠性、SSE 验收、部署运维、备份恢复、自动化测试、技术 ADR 和 P0 / P1 / P2 实施门槛。

### 06. 现状—目标架构差距审计

**文件：** [Xinglv-Current-State-Gap-Audit-v1.0.md](./Xinglv-Current-State-Gap-Audit-v1.0.md)

**回答：当前仓库真实实现到了哪里，离目标架构还差什么？**

本报告基于指定分支源码和现有工程规格进行静态只读审计，区分已实现原型、局部实现、只有设计无实现证据和待确认事项；明确指出前端模拟运行、本地数据、模型连接、服务端 Runtime、SSE、RAG 和扩展接入的差距，并登记数据库路线等文档冲突。

### 07. 本总目录

本文是七份文档的导航、阅读顺序和一致性约定。

---

## 三、推荐阅读顺序

产品 / 业务负责人：
1. 总体架构蓝图。
2. 全场景路由矩阵和人工确认策略。
3. API / SSE 执行时序。
4. 实施手册中的业务验收用例。

后端 / Agent 工程师：
1. 总体架构蓝图。
2. Runtime ER 与状态模型。
3. Node 输入输出契约。
4. API / SSE / 日志规范。
5. 实施手册中的 DDL、调度、可靠性和部署章节。

前端工程师：
1. 总体架构蓝图中的意图与执行回显。
2. API / SSE 事件协议。
3. Node 的 Human Interaction 与 Artifact 契约。
4. 实施手册中的前端验收要求。

测试 / 运维工程师：
1. Runtime 状态模型。
2. API / SSE / 可观测性。
3. Node 失败与恢复契约。
4. 实施手册中的测试金字塔、故障演练、告警和灾备。

---


### 08. 简历改写可靠性改造路线图与 TODO

**文件：** [Xinglv-Resume-Rewrite-Implementation-Roadmap-v1.0.md](./Xinglv-Resume-Rewrite-Implementation-Roadmap-v1.0.md)

**回答：简历改写业务应该按什么顺序落地？**

定义原始资源、Chunk / Segment、上下文、模型候选、Evidence、Suggestion、Apply 和版本同步的业务不变量；按 Phase 0–7 分阶段列出实施 TODO、退出条件和交付报告。明确禁止以默认值、吞异常、静默降级或扩大选择范围掩盖业务缺陷。

### 09. 简历改写测试与业务验收规范

**文件：** [Xinglv-Resume-Rewrite-Test-and-Acceptance-Plan-v1.0.md](./Xinglv-Resume-Rewrite-Test-and-Acceptance-Plan-v1.0.md)

**回答：每个阶段如何证明真实业务正确？**

定义 T0–T5 测试层级、固定 PDF Fixture、模型网关与 Candidate 契约测试、Chunk / Segment 测试、Evidence 与事实验证、Apply / Undo、SSE / Runtime 和端到端场景。区分 Mock 测试、真实模型测试与人工业务验收。

### 10. 简历改写工程实施提示词包

**文件：** [Xinglv-Resume-Rewrite-Implementation-Prompts-v1.0.md](./Xinglv-Resume-Rewrite-Implementation-Prompts-v1.0.md)

**回答：如何要求代码 Agent 按业务规则实际修改代码？**

提供总控提示词、Phase 0–7 阶段提示词和单 Bug 根因修复提示词。强制先复现、定位根因、修正业务逻辑、增加回归测试，再提供 Commit 和测试证据。

## 四、架构一致性约定

以下规则是所有文档和后续代码实现的共同约束：

1. 模型提出意图、计划和工具调用建议；系统验证和裁决。
2. 只有 Runtime 能推进 Run / Task 生命周期状态。
3. Worker 不拥有最终 Run 终态裁决权。
4. Node 不得绕过 Tool Gateway 和领域服务直接写业务数据。
5. 用户只上传简历不代表授权搜索岗位或执行其他任务。
6. 历史资源必须由系统解析真实身份、所有权和版本。
7. RAG 证据必须保留来源、版本和定位；证据不足时正确拒答。
8. 人工审批绑定具体动作摘要和资源版本，执行前再次校验。
9. 外部副作用结果 UNKNOWN 时禁止盲目重试。
10. SSE 只传递持久化的真实运行事件，不模拟进度。
11. Runtime 必须有唯一权威事务存储；SQLite WAL 与 PostgreSQL 的首期选择尚待 ADR 决策。无论选择哪种，普通 Debug Logs 都不全部进入业务表。
12. 简历优化、岗位发现、加入待投、正式投递保持独立业务边界。
13. 所有预算、重试、并发、反思和运行时间都有上限。
14. 所有实现状态必须有代码路径、测试或运行证据，不得把设计稿描述为已实现。

若不同文档出现字段、状态、事件或职责冲突，应建立变更记录，统一修订相关文档和契约测试，不得在代码中私自选择一种解释。

---

## 五、实施总路线

### P0：可靠的最小 Runtime

- Run / Task / Attempt / Node 状态持久化。
- Scheduler、Worker Lease、Fencing。
- Tool Gateway、权限、幂等。
- Event Store、Outbox、SSE 断线恢复。
- 基础日志、错误码、Run 诊断。
- 取消、暂停、人工等待和恢复。
- 复用工作台模型网关。

**P0 完成标准：** 真实任务可以执行、回显、暂停、恢复、停止；Worker 崩溃不导致重复副作用；Run ID 可以定位问题。

### P1：动态规划和可信业务能力

- Intent / Context / Goal / Task Planner。
- DAG Validator / Capability Registry。
- RAG Hybrid Retrieval / Evidence / Verifier。
- 人工授权与审批。
- Artifact 交付和多目标并行。

**P1 完成标准：** 复杂目标能形成合法 DAG；资源歧义能澄清；证据不足能拒答；业务写入受控。

### P2：规模化和质量运营

- Graph Adapter / LangGraph 概念验证与必要集成。
- Loki / Tempo / Prometheus / Grafana 按规模启用。
- RAG Golden Set 和持续评测。
- 压测、混沌演练、灾备。
- Node 版本兼容和契约回归。

**P2 完成标准：** 系统在可测量的容量、恢复和质量目标下运行，新增场景优先通过 Capability / Skill / Node 组合实现。

---

## 六、审计发现与工程前置工作

**先阅读《现状—目标架构差距审计》，并完成其中列出的阻塞项。** 本轮已对指定分支完成第一轮静态只读审计；真实运行、测试和外部联调仍需在可执行环境中完成。

必须检查：
- 服务和模块结构。
- 数据库与迁移工具。
- 现有模型网关。
- 现有 SSE 事件。
- Worker / Queue / 定时器实现。
- Chrome 插件握手与消息协议。
- 简历、岗位、待投、投递领域服务。
- 文件资源和权限模型。
- 日志、审计、监控。
- CI、部署、备份和测试。

每项标记：
- A：已实现且可复用。
- B：部分实现，需要补齐。
- C：有设计无实现。
- D：尚未设计。
- X：与目标架构冲突。

每条结论都必须附代码路径、接口 / 表名或测试证据。没有证据就写“未知”，不推测。

---

## 七、最终冻结原则

这六份文档定义的是**目标架构和实施基线**，不是对当前代码实现状态的宣称。

后续开发必须坚持：

**先盘点现状，再做差距映射；先确定状态和权限，再开放 Agent 自主执行；先验证证据，再交付业务结果；先通过 P0 验收，再扩大复杂度。**

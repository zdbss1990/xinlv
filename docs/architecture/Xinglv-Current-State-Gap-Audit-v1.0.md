# Xinglv 现状—目标架构差距审计报告

> 版本：v1.0  
> 审计日期：2026-12-04  
> 审计对象：`zdbss1990/xinlv`  
> 审计分支：`docs/xinglv-agent-blueprint-v1`  
> 审计方式：GitHub 仓库目录、源码、README、测试和现有工程规格静态只读检查  
> 状态：第一轮静态审计；未执行本地构建、自动化测试、部署、浏览器插件安装或真实外部平台联调。  
> 重要边界：本文只把能从当前分支源码直接证明的内容判为已实现；文档设计、示例数据和界面演示不等于后端能力已实现。

---

# 1. 执行摘要

## 1.1 核心结论

当前审计分支是一个可运行的 PC 前端原型，不是已经接入 Agent Runtime 的全栈系统。

仓库 README 明确说明：
- Vite + React + TypeScript + Tailwind 的 PC 前端可以运行。
- 简历及业务样本主要存放在浏览器本地。
- 对话流式显示使用前端模拟数据。
- 当前没有独立 API、数据库或 Worker 的启动配置。
- 模型设置的测试按钮仅进行本地格式校验，不验证真实后端连接。
- 服务端 SSE、RAG 和 LangGraph Worker 属于待实现规格。

源码进一步证实：
- 工作台运行进度由浏览器定时器驱动。
- 岗位筛选直接读取本地示例岗位数组。
- 简历、会话、待投、面试和学习任务通过 localStorage 保存。
- 模型配置没有实际网络请求；API Key 只参与本地格式检查，未被保存。
- 当前测试集中在对话状态转换和本地筛选规则。

因此，当前最重要的工作不是继续增加 Agent 数量，而是先建立服务端权威状态和最小执行闭环。

## 1.2 审计判定

| 能力 | 当前判定 | 证据 / 说明 |
|---|---|---|
| PC 工作台和业务页面 | A：已实现原型 | React 页面、简历、职位、面试、知识库等 feature 目录 |
| 简历本地导入和预览 | A：已实现原型 | 浏览器解析 TXT / Markdown / 有文本层 PDF；保存仍是本地状态 |
| 会话、简历、待投等持久化 | A：本地原型 | `useLocalState` 使用 localStorage |
| 对话暂停 / 继续 / 停止交互 | A：前端模拟 | reducer 状态测试存在；不是服务端任务控制 |
| 本地示例岗位筛选 | A：本地规则 | `createRun` 直接过滤静态 jobs 数组 |
| 真实模型网关 | C：有设计无实现证据 | ModelDialog 没有 fetch；“测试连接”只做 URL / 字段格式检查 |
| 服务端 API | C：有设计无实现证据 | README 明确当前没有独立 API；源码树未见服务端目录 |
| Worker / Scheduler / Lease | C：有设计无实现证据 | 未见运行服务和任务队列实现 |
| 服务端 SSE / Event Store / Outbox | C：有设计无实现证据 | 前端用 setInterval 推进模拟文本；QA 文档为待实施规格 |
| PostgreSQL / SQLite Runtime 数据库 | C：有设计无实现证据 | 未见数据库依赖、迁移文件或后端连接配置 |
| RAG 索引与检索评测 | C：有设计无实现证据 | 知识库页面是前端功能；未见检索服务和评测集运行器 |
| Chrome 扩展真实接入 | D：本分支未见实现证据 | 根目录和源码目录未见 manifest、扩展后台脚本或连接器实现；既有规格说明扩展仍是手录 / 示例 |
| 多租户、服务端权限与审批 | C：有设计无实现证据 | 有设计契约，未见服务端执行边界 |
| 自动化测试 | B：局部实现 | 当前可见测试覆盖对话 reducer 和本地规则，不覆盖后端、SSE、数据库、RAG、权限和扩展联调 |

A 只表示该原型能力在当前源码中存在，不表示已达到生产级质量。C / D 也表示本轮没有在指定分支找到实现证据，不对其他未审计分支、私有部署或外部系统作断言。

---

# 2. 审计范围与证据清单

本轮重点读取：

| 路径 | 审计用途 |
|---|---|
| `README.md` | 当前运行方式、数据存储和后端状态声明 |
| `AGENTS.md` | 前端工程约定与模块边界 |
| `package.json` | 技术栈、依赖和可执行脚本 |
| `src/app/App.tsx` | 页面状态、localStorage、运行调度入口 |
| `src/features/chat/conversation.ts` | Run 数据结构、筛选逻辑和状态转换 |
| `src/features/chat/Chat.tsx` | 对话与进度 UI |
| `src/features/models/ModelDialog.tsx` | 模型配置与测试按钮行为 |
| `src/lib/storage.ts` | 浏览器本地持久化实现 |
| `src/features/resumes/readResume.ts` | 简历文件读取 |
| `src/features/jobs/data.ts` | 本地岗位样本 |
| `tests/conversation.test.ts` | 当前自动化测试覆盖 |
| `docs/Xinglv-Conversation-SSE-QA.md` | SSE / 暂停 / 恢复目标规格与待验收项 |
| `docs/Frontend-UI.md` | 前端演示与后端待接入边界 |
| `docs/BossHelp-Architecture-Self-Review-v1.0.md` | 历史静态自检结果 |
| `项目图片/BossHelp-Agent-Engineering-Plan-v1.9.md` | 当前工程方案的目标部署、SQLite 与 Harness 约束 |

本轮没有访问生产数据库、真实模型供应商、Chrome 浏览器会话、BOSS 平台或用户真实业务数据。

---

# 3. 关键源码发现

## 3.1 工作台运行进度由前端定时器推进

文件：`src/app/App.tsx`

可见逻辑：
- 通过 `activeRuns` 判断是否存在前端状态为 running 的会话。
- 使用 `window.setInterval` 周期触发 `transition(item, 'tick', ...)`。
- 定时器推进本地 Run 的 cursor。
- 页面刷新时，`restoreSessions` 把原在途运行归一为 paused。

文件：`src/features/chat/conversation.ts`

可见逻辑：
- `Run` 只有 id、skill、status、progress、response、jobIds 和 cursor 等演示字段。
- `createRun` 直接读取本地 `jobs` 数组并执行筛选。
- 生成的进度与回答为预置文本。
- `transition` 在本地推进字符游标，完成后把文本写回会话消息。

判定：当前暂停、继续、停止是前端模拟运行状态机。它不能证明服务端 Worker 已暂停、外部模型请求已取消、任务可跨进程恢复或旧 Worker 迟到写入已被 fencing 拒绝。

改造建议：
1. 保留现有 UI 交互和 reducer 测试，避免推倒重做。
2. 将 Run 状态来源改为服务端快照和事件。
3. 前端 timer 仅用于已接收文本的视觉渐显，不得创造业务进度。
4. pause / resume / cancel 通过幂等命令提交，并以服务端确认更新按钮状态。

## 3.2 业务数据当前保存在 localStorage

文件：`src/lib/storage.ts`

可见逻辑：
- 读取和写入 `window.localStorage`。
- key 使用 `xinglv.v1.<key>` 前缀。
- JSON 序列化整个状态对象。
- 捕获本地存储异常并返回 storageError。

文件：`src/app/App.tsx`

可见多个业务状态通过 `useLocalState` 保存，包括 sessions、applications、model、resumes、interviews、learning。

判定：这适合作为原型和单机 UI 状态持久化，不是多设备、并发 Worker、租户隔离、事务审批或服务端权威状态库。

改造建议：
- 为业务域建立 API / Repository 接口，页面不直接依赖 localStorage。
- 在迁移期可保留本地草稿缓存，但明确缓存不是权威数据。
- 简历、岗位、申请、面试答卷等按领域服务独立读写。
- 用户确认类写入必须有服务端幂等键、expected_version 和审计事件。

## 3.3 岗位筛选是本地示例规则

文件：`src/features/chat/conversation.ts` 与 `src/features/jobs/data.ts`

可见逻辑：
- 从本地静态 jobs 数组筛选。
- 按城市、最低薪资、通勤和职位关键词做简单判断。
- 返回本地 jobIds 和预置结果文案。

判定：当前可以验证界面和基础筛选体验，不是招聘平台实时搜索，不是 Chrome 连接器回传，也不是 RAG / Agent 岗位匹配。

改造建议：
- 把规则筛选做成后端确定性领域服务。
- 将真实采集、岗位去重、JD 版本化和来源时间作为独立能力。
- 区分规则筛选、AI 匹配、加入待投和外部投递。
- 真实搜索未接通时，UI 必须标记样例数据，不得包装成真实搜索结果。

## 3.4 模型设置目前不发起真实连接

文件：`src/features/models/ModelDialog.tsx`

可见逻辑：
- 用户可填写 provider、endpoint、model 和 API Key。
- 测试按钮使用 URL / 字段校验。
- 通过后显示“格式检查通过 · 真实连接待接入”。
- API Key 不保存，也没有可见 fetch 请求。

判定：模型配置 UI 已有，但真实模型调用、密钥管理、供应商连通性和模型用量没有实现证据。

改造建议：
- 前端只保存 model_profile_id 等非敏感配置引用。
- Secret 由服务端密钥存储管理，不返回浏览器。
- 测试连接通过后端 Model Gateway 执行最小探测。
- 记录 provider、model、配置版本、延迟、错误码和 usage；不记录 Secret。

## 3.5 当前测试范围有限但可复用

文件：`tests/conversation.test.ts`

可见测试覆盖：
- 暂停冻结游标和继续沿用同一轮。
- 停止保留部分回复，不发布正式岗位结果。
- 完成只提交一次和按词槽筛选。
- 不沿用历史示例的城市 / 薪资条件。
- 零分钟通勤上限边界。

判定：这些测试是有价值的前端行为回归，但无法验证服务端状态机、数据库事务、SSE 缺口补齐、Worker 崩溃恢复、权限、RAG 和真实招聘来源。

改造建议：保留现有测试，并新增独立后端单测、契约测试、PostgreSQL / SQLite 集成测试（按最终选型）、故障注入和浏览器端到端测试。

---

# 4. 目标架构差距矩阵

| 领域 | 当前状态 | 目标状态 | 差距级别 | 建议动作 |
|---|---|---|---|---|
| 前端工作台 | 页面和演示交互可用 | 展示真实 Run、Artifact、Approval 和事件 | B | 保留 UI，替换模拟数据适配层 |
| API 接入 | 未见后端服务 | 认证、会话、Run、领域命令、诊断 API | C | 新建 API 边界和共享 Schema |
| Runtime 状态 | 前端 Run 对象 | Run / Goal / Task / Attempt / Node 持久化 | C | 建立状态机和事务服务 |
| Scheduler / Worker | 未见实现 | 任务领取、Lease、Fencing、重试 | C | P0 最小 Worker |
| Graph / Node | 文档有契约 | 固定任务子图和 Node Adapter | C | 先确定性执行器，再评估 Graph 框架 |
| 数据库 | localStorage | 事务数据库和迁移 | C | 先解决 SQLite / PostgreSQL 决策 |
| Event / Outbox | 前端进度文本 | append-only Event + Outbox | C | 状态变更同事务写事件 |
| SSE | 前端模拟流 | 服务端真实事件、快照、重连回放 | C | 以 run_id + seq 建协议 |
| 模型网关 | 配置 UI | 服务端调用、密钥保护、预算和用量 | C | 复用工作台已有模型管理目标，但需确认是否存在服务 |
| Tool Gateway | 未见实现 | 能力白名单、参数、权限、幂等、超时 | C | 先只开放只读工具 |
| 简历领域服务 | 本地文件解析和本地存储 | 资源版本、权限、撤权、建议与确认保存 | B/C | 保留解析 UI，增加服务端版本和业务命令 |
| 岗位领域服务 | 本地示例数据 | 来源、版本、批次、规则和去重 | C | 先真实采集 / 手工导入，后做 AI 匹配 |
| 待投 / 投递 | 本地状态 | 用户确认命令、状态历史和审计 | C | 与匹配结果彻底隔离 |
| RAG / Evidence | 页面和规格 | 解析、索引、Hybrid Retrieval、证据校验、评测 | C | FTS 基线先行，向量与重排后置 |
| 人工交互 / 审批 | 前端交互原型 | 持久化 Interaction / Approval | C | P0 做等待输入，业务审批按风险逐步加 |
| Chrome 扩展 | 本分支未见 manifest / 脚本 | 独立扩展能力、授权、连接握手和审计 | D | 单独确认扩展所在仓库 / 分支后审计 |
| 观测与日志 | 前端调试能力 | Run / Task / Attempt / Trace 关联 | C | 结构化日志和 correlation id 先行 |
| 自动化测试 | 少量前端单测 | 契约、集成、E2E、恢复和安全测试 | B | 扩充质量门禁 |

---

# 5. 现有文档之间发现的冲突和待决策项

## 5.1 数据库路线必须统一（P0）

`项目图片/BossHelp-Agent-Engineering-Plan-v1.9.md` 第 2 节建议首期 SQLite + FTS5 + 本地向量，单 API + 单 Worker + WAL；PostgreSQL 作为多实例、并发写入或跨设备同步时的后续选项。

`Xinglv-Agent-Runtime-ER-and-State-Model-v1.0.md` 的数据库建议为 PostgreSQL 作为 Runtime 事务主库。

`Xinglv-Agent-Implementation-Handbook-v1.0.md` 也将 PostgreSQL 列为首选，并给出 PostgreSQL DDL。

这三者尚未形成唯一 ADR。不能一边按 SQLite 开发、一边按 PostgreSQL 写迁移和并发测试。

建议评审：
- 如果明确单机、单 API、单 Worker、单用户 / 小规模试运行：SQLite WAL 可作为 P0 选择，但必须验证事务、备份、迁移和并发边界。
- 如果 P0 就需要多 Worker、多实例、跨设备和更强并发：选择 PostgreSQL，避免先做 SQLite 再迁移。
- 选型由部署形态、并发目标、备份和团队运维能力决定；本审计不擅自替项目做最终决策。

## 5.2 Run / Task 状态模型需要与 v1.9 统一（P0）

工程方案 v1.9 描述固定任务子图、Run / Attempt / lease_generation、等待补参后同一 Run 创建新 Attempt、节点事件和统一 END。

新 ER 文档包含 Goal / Task / Attempt / Node Execution / Checkpoint 等更完整实体。

需统一：
- v1.9 的 task_type / flow_type 与 ER 的 run_type / capability_id / task_type 的映射。
- run_id、task_id、attempt_id、node_execution_id 的必填关系。
- waiting_input / waiting_review 与 Run、Task、Attempt 的状态归属。
- pause_requested / paused / cancelling / cancelled 的完整转换。
- 同一会话活动 Run 的唯一约束。
- 单个用户命令如何原子地消费 Interaction 并创建续跑 Attempt。

## 5.3 Chrome 扩展是独立工作流（P0 / P1）

工程方案 v1.9 明确 PC 搜索连接器和 Chrome 本地小窗是不同能力；扩展当前按手录 / 示例和独立本地待投处理，真实 BOSS 页面读取和 PC 同步待接入。

本分支没有找到扩展 manifest / 后台脚本证据。需要先确定扩展代码所在仓库或分支，不能把 PC 原型和扩展设计文档当成真实连接器。

## 5.4 RAG 首期不应直接上复杂向量体系（P1）

工程方案 v1.9 规定先做资料解析、脱敏、发布、FTS 基线，再评估本地向量和重排。

新实施手册提出 Hybrid Retrieval、Reranker 和 Golden Set。

建议保持一致：先建立有权限过滤、版本和定位的全文检索基线，再用标注集证明向量 / 重排有增益后增加复杂度。

## 5.5 模型网关和 API 复用情况仍未知（P0）

新架构文档建议复用工作台模型网关；但当前分支是前端原型，模型设置无真实连接实现。

必须审计用户实际运行的工作台后端或其他仓库，确认是否已有：
- 用户 / 工作区认证。
- 模型配置和 Secret 管理。
- 模型调用代理。
- 用量和计费记录。
- 文件存储与资源权限。
没有证据前，标记为“待确认复用”，不写成已有基础设施。

---

# 6. 推荐实施顺序

## P0-A：确定工程基线

1. 确定后端部署形态和运行环境。
2. 解决 SQLite / PostgreSQL 决策，形成 ADR。
3. 确认用户、工作区、简历、岗位、待投的权威数据归属。
4. 定义 API / Event / Node Schema 的唯一来源。
5. 确定是否存在可复用的 Model Gateway、身份认证和文件服务。

交付物：《ADR-001 数据库与部署选型》《共享契约 v1》。

## P0-B：最小 Runtime

1. 创建 Session / Run / Task / Attempt。
2. 实现状态转换服务和幂等创建 Run。
3. 实现单 Worker、租约、心跳和 fencing。
4. 实现一个纯规则 Node 和一个模型 Node Adapter（模型调用可先 Fake）。
5. 实现 Event + Outbox + SSE 快照与回放。
6. 实现等待输入、暂停、继续、取消。
7. 实现结构化日志和 run_id 诊断。

验收：一个真实任务可创建、运行、回显、暂停、恢复、取消；Worker 崩溃后可恢复；重复命令不产生重复副作用。

## P0-C：领域服务接入

1. 简历版本 / 资源绑定 / 草稿确认保存。
2. 岗位来源 / 版本 / 规则批次。
3. 用户确认加入待投。
4. 用户本人外部发送后的独立回记。
5. 资源撤权和删除传播。

验收：简历上传不自动入库；规则筛选不读简历；匹配不自动加入待投；删除或撤权后旧任务无法继续读取。

## P1：RAG 与语义能力

1. FTS 检索基线。
2. Evidence Bundle 和 Citation Verification。
3. Golden Set、Recall / NDCG / Faithfulness 评测。
4. 证明需要后再加 Embedding / Reranker。
5. Verifier 和有限修订。

## P2：扩展、规模化与运维

1. 单独审计 Chrome 扩展仓库 / 分支。
2. 验证用户授权的连接握手和只读能力。
3. 按实际并发增加 Worker 和队列。
4. 接入完整 Trace / Metrics / Logs 平台。
5. 压测、混沌演练和灾备。

---

# 7. 当前阻塞项与下一轮审计清单

| 编号 | 待确认事项 | 为什么阻塞 | 需要的证据 |
|---|---|---|---|
| B01 | Chrome 扩展源码具体在哪个仓库 / 分支？ | 本分支未找到 manifest 和扩展脚本 | 扩展仓库 / 分支和目录 |
| B02 | 实际工作台后端 / 模型网关是否已存在？ | 当前仓库只有前端原型 | 后端仓库、部署服务或 API 入口 |
| B03 | 首期部署是单机单 Worker 还是多实例？ | 决定 SQLite / PostgreSQL | 目标部署环境、并发和可用性目标 |
| B04 | 用户与工作区身份由哪个服务管理？ | 决定 tenant_id / owner_id / ACL | 认证服务和用户表契约 |
| B05 | 真实招聘平台搜索的连接器是否已有实现？ | 是核心业务价值，不能用示例结果代替 | 连接器源码、授权方式和回传测试 |
| B06 | 当前目标分支是否就是后续工程实施分支？ | 防止把架构文档分支误当作生产主线 | 分支合并策略和目标基线 |

这些是需要从仓库所有者 / 部署环境补充的事实，不以猜测填空。

---

# 8. 审计结论

当前可复用的资产：
- PC 页面和交互原型。
- 简历本地文件读取和编辑体验。
- 本地业务页面及领域 UI。
- 对话 reducer 和边界测试。
- 详细的 v1.9 业务工程规格。
- 新增的六份 Agent 目标架构文档。

当前真正缺少的工程主干：
- 服务端 API 和身份边界。
- 权威数据库和迁移。
- Runtime 状态机、Scheduler 和 Worker。
- Tool Gateway / Model Gateway 真实执行。
- Event Store、Outbox、服务端 SSE。
- RAG 索引、证据校验和评测运行器。
- 真实 Chrome 扩展连接与招聘来源回传的实证。
- 后端集成、恢复、安全和 E2E 测试。

**建议结论：保留当前前端，不推倒重写；先建立后端控制面和领域服务；首个里程碑只打通一个可恢复的真实 Run。**

完成 P0 之前，不把当前原型宣传为完整 Agent 系统，不把样例岗位称为实时搜索结果，不把前端暂停称为服务端暂停，也不把模型配置格式检查称为真实连接成功。

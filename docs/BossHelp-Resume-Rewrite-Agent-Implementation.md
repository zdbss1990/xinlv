# 行履简历模块改写 Agent 技术方案

日期 2026-12-03 · 实施规格 · 适用分支 `workspace-integration`

用户从 PDF 预览中选择一个完整模块，把修改要求引入主对话。发送后，主对话展示完整改写，右侧浮层读取同一条建议做对比。用户确认后，只在编辑稿内替换对应模块并保存新版本，原版 PDF 继续可查看。Python 领域服务负责版本和写入，LangGraph 负责生成建议所需的节点编排与中断恢复。

![简历改写四状态视觉稿](images/resume-rewrite-ui-flow.png)

## 1. 当前实现与本次范围

| 当前仓库 | 本次需要补齐 |
|---|---|
| FastAPI 上传和草稿接口、PyMuPDF 文本块坐标、PDF.js 原版预览，已支持选中提取块并随对话发送 `anchors` | 将提取块聚合为语义模块。使用模块引用生成、对比和应用改写 |
| 对话接口在请求中执行路由与模型调用，SQLite 有 `runs`、`nodes`、`events`、`commands`、`checkpoints` | 持久化建议和结构化会话引用。引入固定任务子图与可恢复 Worker。为改写提供独立的运行事件和查询 |
| 现有 `checkpoints` 用 `run_id/generation/node` 记录节点或状态。服务启动时会把中断的普通对话标为失败 | 接入 LangGraph 持久化 checkpointer，按运行恢复图状态。现有上传任务与普通聊天继续走各自入口 |
| 简历库已有 SQLite 版本保存、版本冲突检查及索引更新 | 增加模块级替换、建议幂等应用和编辑稿读模型，复用简历版本写入逻辑 |

[后端聊天实现](../backend/chat.py) · [上传与启动恢复](../backend/app.py) · [SQLite 初始迁移](../backend/001.sql) · [简历版本接口](../backend/resumes.py) · [Agent 总体方案 v2.0](BossHelp-Agent-Engineering-Plan-v2.0.md) · [首页后端规格 v1.6](BossHelp-Homepage-Backend-Implementation-Spec-v1.6.md)

首版支持含文本层的 PDF 和清晰的编辑稿预览。PDF 原件通过现有接口读取，浏览器负责连续分页渲染。编辑稿从结构化模块渲染。OCR、任意 PDF 模板还原和重新生成保版式 PDF 各自评审。

## 2. 四个界面状态

| 状态 | 用户操作与页面结果 | 后端边界 |
|---|---|---|
| 01 选择模块 | 在连续滚动的 PDF 中选中一个完整项目或个人优势。右侧浮层提供自定义要求和快捷项 | 获取模块与每页选区。输入内容留在前端 |
| 02 引入对话 | 输入框出现可移除的引用标签，例如 `项目经历 · 企业知识库工作台`。用户仍可修改要求 | 用户点击发送后，API 才绑定版本、落用户消息并入队 |
| 03 回复与对比 | 左侧展示完整建议，消息中的「对比并替换」打开右侧浮层。两处引用同一个建议 | 发布聊天消息时关联 `suggestion_id`。刷新后可查建议。点「继续调整」回到 01 并保留上次要求，重新发送时创建新运行 |
| 04 确认替换 | 编辑稿显示新版本，左侧建议标为「已应用」。原版仍可切回核对 | 幂等写命令提交新版本。历史引用继续显示发送时绑定的版本 |

右侧文件卡保持紧凑定宽、文件名单行省略，上传进度在文件名下方。编辑浮层覆盖预览层，文档流不会因浮层开合而移动。模块 TAG 使用模块名称，浮层快捷项表达修改意图。已发送消息上的 TAG 作为历史引用保留。

```mermaid
flowchart LR
  A["01 选模块与输入要求"] -->|"引入对话"| B["02 主输入框待发送"]
  B -->|"用户发送"| C["03 主对话回复与右侧对比"]
  C -->|"继续调整，保留要求"| A
  C -->|"确认替换"| D["04 保存编辑稿新版本"]
  C -->|"关闭浮层"| H["历史消息可重新打开建议"]
  H --> C
```

## 3. 模块识别与版本

- **导入模块。** 在提取块上识别版面列、阅读顺序、章节标题和项目标题。个人优势、教育、技能按章节分组，项目经历按项目标题分组。每个模块返回 `section_id, kind, title, block_anchors, page_regions, confidence, order`。跨页项目保持一个 `section_id`，每页保留单独坐标区域。识别不确定时提示确认模块范围，允许合并相邻项目块或改选。低置信的块不默认开启逐行选区。
- **源文件和编辑稿。** 上传已就绪后可以读取导入模块。首次正式保存或应用建议时，按源文件建版本化草稿。用唯一源文件绑定避免重复建立同一份编辑稿。如果上传后尚未正式保存，使用已登记的导入快照作为基线，事务内检查该源是否已产生更新版本。
- **稳定标识。** `section_id` 由初始分组登记产生，在内容替换后沿用。页码和矩形属于原版定位，编辑稿通过模块 ID 定位。版本中的模块快照包含顺序、标题、文本、原版来源引用及内容哈希。界面后续引用使用编辑稿的当前版本，历史消息保留发送时的版本和模块引用。
- **多选边界。** 聊天可以多选模块做分析。首版一条可替换建议只绑定一个目标模块。用户多选后要求应用时，先明确目标，避免建议同时覆盖多个项目。

## 4. FastAPI 接口改动

以下为计划新增或扩展的契约。所有读写按会话、源简历及版本校验归属。应用命令由服务端按建议记录找到源和目标。

| 方法与路径 | 关键输入与输出 |
|---|---|
| `GET /api/uploads/{upload_id}/draft` | 保留现有 `blocks`。加入 `source_revision, sections`，返回原版选区和模块识别状态。已有导入按当前分组规则生成一次并持久化 |
| `POST /api/chat/{session_id}/messages` | 新分支 `intent=resume_section_rewrite`，参数为 `text, source_ref, section_id, base_version, parent_suggestion_id?`。使用 `Idempotency-Key`。改写异步受理，返回 `202`、`message_id, run_id, trace_id, events_url`。现有聊天和旧 `anchors` 协议继续可用 |
| `GET /api/runs/{run_id}`、`GET /api/runs/{run_id}/events` | 返回运行快照，SSE 支持 `Last-Event-ID`。事件含运行状态、单调事件 ID、阶段、原因码与可查询结果引用 |
| `POST /api/runs/{run_id}/commands` | 用于等待补参、取消或重试可恢复运行。补参携带当前状态版本和等待标识，同一等待只能消费一次 |
| `GET /api/chat/{session_id}/messages` | 改写回复返回完整建议正文，以及 `suggestion_id, section_title, source_version, application_status`。刷新和回看历史复用同一条消息 |
| `GET /api/resume-suggestions/{suggestion_id}` | 返回原文快照、建议正文、修改要求、目标模块、基线版本和应用状态。来源撤权时返回可识别的失效错误 |
| `POST /api/resume-suggestions/{suggestion_id}/apply` | 携带 `expected_version` 和 `Idempotency-Key`。返回 `resume_id, new_version, section_id, application_status`。错版返回 `409 VERSION_CONFLICT`，并提供当前版本供重新对比 |

受理事务写用户消息、运行和可领取任务。改写完成事务写建议、助手消息和结果事件。应用事务校验权限和当前版本，插入新版本、推进活动版本并标记建议已应用。唯一约束防止同一建议应用两次。请求超时后，同幂等键可以取得原结果；同一个键提交不同参数应返回冲突。索引更新与现有版本逻辑共用，旧索引只能服务对应版本。

## 5. Agent State、Node 和 Checkpoint

### State 与任务图

每次发送创建一个 `run_id`。LangGraph 使用 `thread_id=run_id`，历史会话用 `session_id` 关联多次运行。Worker 领取一次产生 `attempt_id`，重新领取或撤销执行权时推进 `lease_generation`。修改运行状态须检查 `state_version`。

```python
from typing import TypedDict


class ResumeRewriteState(TypedDict, total=False):
    run_id: str
    session_id: str
    attempt_id: str
    lease_generation: int
    state_version: int
    graph_version: str
    user_message_id: str
    source_ref: str
    base_version: str
    section_id: str
    source_hash: str
    request_ref: str
    parent_suggestion_id: str | None
    evidence_refs: list[str]
    candidate_ref: str
    suggestion_id: str
    assistant_message_id: str
    waiting_input_ref: str
    reason_code: str
```

State 只保存持久化引用、指纹和控制字段。模型输入材料由节点受控读取，Checkpoint 和日志均不携带原简历全文、密钥或模型思考过程。任务图使用固定节点和枚举路由。

| Node | 执行动作 | 分支和产物 |
|---|---|---|
| `bind_section` | 校验会话、源版本、模块及权限，冻结模块哈希 | 绑定成功进入取证。找不到模块或已撤权则终止，记录原因 |
| `load_evidence` | 读取选中版本的原文。任务显式依赖岗位且无 JD 时生成补参卡 | 有证据则生成。缺必填材料时在 `wait_input` 通过中断持久化状态并释放执行槽 |
| `generate_candidate` | 调用已配置模型，要求返回完整替换文本和可追溯的事实引用。保持时间、技术名词与量化事实有依据 | 持久化候选引用。不可用、超时或预算耗尽则返回可解释状态 |
| `validate_candidate` | 检查输出结构、来源引用、目标模块及新增事实。发布前再次校验当前执行代次和来源授权 | 通过则发布。可修复的问题最多定向修订一次。缺证据或事实冲突则待核对，不开放确认 |
| `publish_suggestion` | 以 `run_id` 为唯一键提交建议和完整助手回复，附相同建议 ID | 发 `suggestion_ready`。生成运行结束为 `succeeded`，建议进入 `pending` 等待用户处理 |

**生成运行**有 `queued → running → waiting_input → running → succeeded`，也可能以 `failed`、`cancelled` 或 `needs_review` 结束。**建议状态**独立为 `pending / applied / superseded / revoked`。右侧打开、关闭对比浮层只是界面状态。等待用户确认期间由建议表承接，无需让图一直挂起。点「继续调整」只恢复修改要求到前端；再次发送会创建新 run 并引用上次建议。新版建议成功发布后可将同一基线的旧建议标记为已替代。

### 持久化与恢复

- LangGraph Checkpointer 首版拟用 SQLite 持久化实现，独立于现有 `checkpoints` 表。沿用本机单 Worker 部署，先验证依赖版本和重启恢复。业务数据库记录 `run_id`、当前节点、执行代次与最新 Checkpoint 引用。
- 补料恢复前校验该 run 的等待标识、版本与权限。中断节点恢复时可能从节点开头执行，节点内的持久化写入用固定操作键保护。重复提交补参只推进一次。
- 模型请求前后分别记录操作键和候选引用。崩溃前若候选已持久化，重跑直接复用。外部请求是否受理未知、且服务商无法确认时，记录 `MODEL_OUTCOME_UNKNOWN`。重试按预算和重试策略有界执行，避免盲目再次计费。
- 建议发布以 `run_id` 唯一。业务事务已经提交但图进度落后时，恢复时先回查建议和节点产物，跳过重复发布。取消、撤权或租约被回收后，迟到 attempt 的发布由代次校验拦截。
- 页面刷新先查消息或运行快照，再按事件游标补齐。刷新只重新订阅，不触发模型重跑。历史对比读保存的原文和建议快照。确认替换时若活跃版本已变化，保持旧建议供核对并返回版本冲突。

## 6. 日志、事件和监控

### 日志产出与检索

复用 `runs`、`nodes`、`events`、`commands` 和 `audit`。扩展节点执行记录的开始时间、attempt、代次、输入和输出引用，保留现有耗时和原因字段。每个节点写可配对的开始与完成结果，崩溃恢复时给未完成节点补 `interrupted`。通过结构化 JSON 日志查时序与异常，通过 SQLite 查当时状态和实际写入。

```text
trace_id → run_id → attempt_id / lease_generation → node_execution_id
         → section_id / base_version → suggestion_id → command_id → new_version
```

以下为拟产出的结构化日志样例。值为合成数据。

```jsonl
{"event":"run.accepted","trace_id":"tr_demo","run_id":"r42","section_id":"sec_project_a","base_version":"3","status":"queued"}
{"event":"node.finished","trace_id":"tr_demo","run_id":"r42","attempt_id":"a1","lease_generation":1,"node":"generate_candidate","duration_ms":1410,"reason_code":"OK","output_ref":"candidate_42"}
{"event":"suggestion.ready","trace_id":"tr_demo","run_id":"r42","event_seq":7,"suggestion_id":"s42","assistant_message_id":"m42","status":"succeeded"}
{"event":"suggestion.applied","trace_id":"tr_demo","run_id":"r42","suggestion_id":"s42","command_id":"c42","expected_version":3,"new_version":4,"reason_code":"OK"}
```

失败统一记录安全的 `reason_code`，例如 `VERSION_CONFLICT`、`SOURCE_REVOKED`、`MODEL_TIMEOUT`、`OUTPUT_INVALID`、`CHECKPOINT_RESUMED`、`STALE_ATTEMPT_REJECTED`。日志记录内部 ID、时间、耗时、节点名、事件序号、结果和计量字段。原件、联系方式、原文、改写正文、模型请求正文和令牌密钥保留在各自受控系统中。用户看到的 SSE 事件只含界面所需的状态和已授权结果引用。

可以先用现有表查询 run 和节点轨迹，再在迁移后加入 attempt 及应用命令查询：

```sql
SELECT r.trace_id, r.status AS run_status, n.generation, n.name,
       n.elapsed_ms, n.status AS node_status, n.reason
FROM runs r
LEFT JOIN nodes n ON n.run_id = r.id
WHERE r.trace_id = :trace_id
ORDER BY n.id;
```

### 最小监控面板

| 指标 | 观测口径 | 查到异常时先看 |
|---|---|---|
| 待执行任务数、最老任务等待时长 | 采样当前队列与领取滞后时间 | Worker 存活、租约续期、最老 run |
| 成功率与端到端 P50/P95 | 从入队到建议发布，单独报告等待补料时长 | 分节点耗时、模型错误、版本冲突 |
| 模型超时率、修订率、用量 | 按模型配置和任务类型统计，不把 run ID 当指标标签 | `generate_candidate`、`validate_candidate` |
| 恢复成功率与迟到结果丢弃数 | 从中断恢复到允许的终态，单列被撤权和过期的操作 | attempt、代次与 Checkpoint 引用 |
| 确认应用率、版本冲突率、重复应用次数 | 按唯一建议计数，重复成功响应不重复计入 | 应用命令、版本记录、幂等回放 |

先用可检索的 JSON 日志与 SQLite 诊断查询完成联调，再接项目采用的监控栈。初始联调验收要求，任一成功、超时或冲突任务在给定 trace ID 后可以查到所选模块版本、执行节点、对应建议，以及最终是否写入新版。重复应用新增版本次数的验收目标为 0。

## 7. 实施与验收

| 顺序 | 交付 | 验收 |
|---|---|---|
| 1 | 导入模块分组与稳定引用 | 个人优势只有一个 TAG，两个项目各有自己的 TAG。跨页项目只有一个模块 ID，多个页区都能高亮 |
| 2 | 对话改写子图与建议发布 | 点击「引入对话」没有模型请求。发送后左侧收到完整建议。右侧对比读取同一个建议 ID，两端正文一致 |
| 3 | 确认替换与版本 | 新版只修改目标模块，原版 PDF 可按原件读取。刷新后仍可回看尚未应用的建议。双击只写一个新版本，同时编辑导致错版返回 409 |
| 4 | Checkpoint、事件重放与故障验证 | 注入节点前后崩溃和断网。恢复原 run 可定位到具体 attempt。旧代次不能发布。删除来源后历史对比受控。继续调整保留要求并产生新一轮 |
| 5 | 可观测联调 | 使用受控测试模型验证路径，记录成功、超时、冲突的 trace 样例。按日志与 SQLite 对照，证明生成与应用分别可查 |

**工作量估算。** Python 与 Agent 约 4–8 个工作日，覆盖模块识别、建议与应用契约、恢复、集成测试。前端约 2–4 个工作日。估算按单人开发、现有模型提供方可配置、首版以有文本层的常见简历为前提。任意模板 PDF 保版式导出或 OCR 要单独评估。

## 8. 快捷 TAG 请求契约

右侧快捷项多选与手写要求分别管理，进入主输入框后可独立删除每个 TAG。模块 TAG 删除时清掉该模块的快捷项，正文仍留在输入框。选择、引入和删除都只写前端草稿。发送时才提交 `shortcut_ids`。模块有效且有已知快捷项或非空手写要求即可发送，普通聊天仍需非空文字。

迁移 `005.sql` 为 `rewrite_runs` 增加 `shortcut_ids` 和 `prompt_template_version`。现有运行默认空快捷项和模板 v1。后端先去重、拒绝未知 ID，再存输入版本与原始手写要求。Worker 通过冻结的模板版本取白名单指令。只选 `tailor_to_job` 也会触发缺 JD 等待分支。历史消息和建议详情返回原始快捷项 ID，「继续调整」据此还原 TAG 和手写要求。空快捷项的既有请求保持原幂等指纹。

## 9. 岗位描述补充卡

普通问答走原路由。通用改写可直接生成。只有明确定向且缺 JD 的改写进入 `JD_REQUIRED`。前端可以在同一轮使用 `岗位描述：…` 或 `JD：…` 标记行附带资料，API 也支持明确的 `jd` 字段。历史 JD 需要用户重新提供或由调用方显式填入本轮字段。

迁移 `007.sql` 保存有效执行模式、是否请求过 JD 以及等待动作。对话按 run 在触发消息下展示补充卡。补 JD 或改为通用后同一个 run 递增执行代次，复验绑定版本和来源。通用模式跳过定向快捷项，保留原请求供回查。卡片动作通过现有幂等命令与代次检查消费等待状态。Trace 只记录触发码、命令和模式等结构化信息。

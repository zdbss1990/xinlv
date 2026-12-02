# BossHelp · 原型模块与技术边界

这份文档用于从页面动作追到 API、数据、LangGraph、调度和验收。核对依据为 [工作台 v14](https://chatgpt.com/library?file_id=libfile_74d3a2a50e80819181b823b9ce3a28f7&account_id=personal)、[Chrome 原型 v2](https://chatgpt.com/library?file_id=libfile_c0bc8896eb1481918c5123a01c7ca3f9&account_id=personal) 与 [后端全量规格 v4](https://chatgpt.com/library?file_id=libfile_eddaed398f208191b4eeb009d88662de&account_id=personal)。对照以原型源码与规格为准。下文 API、队列名和调度参数是建议的实施契约，运行行为需通过验收确认。

[模块映射](#modules) · [调用与状态边界](#contracts) · [任务调度](#scheduler) · [故障恢复](#recovery) · [差距与实施顺序](#gaps)

<a id="modules"></a>
## 1. 从页面动作追到业务、技术和验收

工作台顶栏的「我的简历」「待投清单」只负责开抽屉。左侧历史对话、首页抽屉与完整列表读取各自领域的同一份数据。打开面板由前端处理，写业务状态通过领域 API，涉及推理才创建模型运行。

| ID · 页面动作 | 入口与权威数据 | 处理、工具与条件边 | 结果与验收 |
|---|---|---|---|
| M01 · 工作台新建会话、历史恢复、发消息、暂停／继续／停止生成 | `POST /v1/sessions`、`GET /v1/sessions/{id}/messages`、`POST /v1/runs`；sessions、messages、runs | 按钮显式传 task_type；自然语言只从受控枚举中分类。validate → assemble_context → route → finalize。缺岗位、选区或授权则返回补充表单。摘要仅引用已提交消息；偏好从业务表读取 | 恢复历史显示同一消息及状态；中断后按 seq 续读；撤回的偏好在压缩后仍失效；重复提交使用同一 run |
| M02 · 对话附件、简历卡片、导入与脱敏确认 | `POST /v1/documents`、`POST /v1/documents/{id}/redaction-review`；document_versions、resume_versions | worker 解析 → 定位敏感字段 → 脱敏预览。本人确认后才生成可用于模型的脱敏版。诊断显式触发，生成证据、问题、优先级、建议动作；原件与模型输入分开存 | 扫描件提取失败可补文本；解析成功仍未授权时显示「待核对脱敏」；打开卡片预览不触发模型 |
| M03 · 预览点选段落、快捷标签、手动编辑、应用改写、导出 | `POST /v1/runs` 传 resume_version、block_id、source_hash、可选 jd_version；`POST /v1/resume-proposals/{id}/apply`；resume_versions、proposals | freeze → rewrite → validate → propose；AI 只写候选段。手动编辑和应用走版本比较；排版/打印先用本地渲染。无根据数字、职责升级或超范围输出进入一次修订，失败则提示补证 | 同段先手改再应用旧建议返回 409；只变目标段；取消保留原文；导出选择明确版本 |
| M04 · Chrome 当前岗位、本页采集、开始／暂停／恢复 | `POST /v1/job-batches`、`POST /v1/job-batches/{id}/items`、`POST /v1/job-batches/{id}/commands`；batches、batch_items、job_versions | 插件读取用户页面上允许使用的字段；记录来源 ID 和观察时间。服务端规范化、去重、判断版本。暂停时完成已领取的安全步骤、停止新领；恢复按条目游标继续。详情缺失写待补 | 重传同条不增数量；切换来源页时提示另建批；旧快照不覆盖新版；插件离线有明确提示 |
| M05 · 插件筛选、发现职位、岗位匹配与职业方向比较 | `GET /v1/jobs`、`POST /v1/runs` 的 job_batch / career_compare；job_versions、rules_versions、match_results | SQL 做薪资、通勤、HR 活跃／回复率三值判断。缺时间戳或回复样本时记未知。通过与待确认项可选择做模型解释，绑定简历版本；转型比较只基于有地区、级别、时间范围的样本 | 16–22K 对 18K 底线为待确认；批次中变更筛选产生新规则版本；匹配解释可追到 JD 与简历原句 |
| M06 · 插件打招呼、待投抽屉、投递材料核对 | `POST /v1/applications`、`POST /v1/runs` 的 prepare_application、`POST /v1/approvals/{id}/decision`；applications、drafts、approvals | prepare → freeze recipient/job/message/attachment → review → ready_for_user。本人在招聘平台操作；状态凭可核对回执或人工记录更新，二者区分来源。改文案或附件后摘要失效 | 抽屉和插件共享记录；同公司多岗按岗位 ID 区分；复制话术不计投递；回执不明进入待核对，禁止自动重试外发 |
| M07 · 我的职位、跟进待办、记录邀约 | `PATCH /v1/applications/{id}`、`POST /v1/applications/{id}/events`；application_events、todos | 状态与时间线在同事务写入；跟进话术只生成草稿。点击邀约进入面试准备，绑定申请与已发简历快照。手工纠正追加事件并重算当前状态 | 待投数跨页面一致；两个标签页修改产生版本冲突提示；待办日期传时区；拒绝／归档保留历史 |
| M08 · 模拟面试首页、题库筛选、题库详情、建面试向导 | `GET /v1/question-banks`、`POST /v1/interviews`；banks、questions、interview_sessions、plans | 首页查询题库；明确点击新建才进入「基本信息 → 面试设置」。准备任务 freeze → retrieve → assemble，按 JD、专业方向、轮次生成题集及自我介绍练习；无 JD 走通用题分支 | 专业／综合／HR 路由可验证；文字模式可用；音频设备失败显式切换；原型与当前全量范围未证实的媒体能力单独验收 |
| M09 · 面试答题、追问、结束、历史报告 | `POST /v1/interviews/{id}/answers`、`POST /v1/interviews/{id}/finish`；answers、reports | persist_answer → evaluate → follow_up / next / finish。原答持久化先于评分；结束后以最新已冻结答卷生成报告，核对 rubric 和引用，允许显式部分报告 | 双击同一 submission_id 只记一次；迟到的评分不推进已结束会话；刷新可恢复题目；无原答依据的扣分不能进入正式报告 |
| M10 · 报告知识点、学习清单、完成／复测 | `POST /v1/learning-tasks`、`PATCH /v1/learning-tasks/{id}`、`POST /v1/learning-tasks/{id}/retests`；learning_tasks、retests | 报告建议 → 本人勾选创建 → 待练／已练 → 复测。引用能力标签、原答和资料；同能力用新题复测。手工勾选和测验通过分别留痕 | 重试不生成重复学习项；报告重算不重置已完成任务；复测失败保留历史并回待练 |
| M11 · 知识库题库、资料上传、查询、引用来源 | `POST /v1/knowledge/documents`、`POST /v1/runs` 的 rag_qa；document_versions、chunks、index_revisions | 解析 → 脱敏 → 按标题及 token 窗口切片 → 混合索引 → 验证后切活动版。召回按专业库、权限和版本过滤；关键词与向量并行、融合去重、低证据转澄清。公开资料可选只读 MCP | 建索引失败保留活动版；删除后引用不可再访问；前端、AI 应用、Agent 专业库分别算 Recall@5、引用正确率与证据支持率 |
| M12 · 模型切换、个人 Key、SSE、审批卡与审计 | `GET /v1/model-profiles`、`GET /v1/runs/{id}/events`、审批 API；run_events、usage、tool_calls、test_runs | 模型选择在提交 run 时冻结；Key 服务端持有。预算先预留再结算。SSE 记录任务阶段、引用与可见结果；审核等用户时释放 worker。审批命令校验摘要、版本及操作者 | 新一轮才用新模型；重连不重调用；假模型跑 CI，日志带 run_id、节点、耗时、版本与错误码，过滤凭据和原文 |

<a id="contracts"></a>
## 2. LangGraph、服务、模型与 MCP 的边界

| 层 | 输入与职责 | 输出约束 |
|---|---|---|
| API / 领域服务 | 身份、资源版本、前端 action id。校验归属，负责业务状态与数据库事务 | 同幂等键同请求返回原结果，异请求冲突。校验失败可定位字段 |
| LangGraph | `run_id, thread_id, session_id, task_type, input_refs, version_refs, deadline_at, approval_id, error_code`。业务节点输出局部 State，条件边返回枚举。子图只拿自己需要的引用 | `needs_input / waiting_review / succeeded / partial / failed / cancelled`。等待型节点只等待，应用型节点做状态写入 |
| Worker | 领取持久任务、更新租约、限并发、处理取消和重放 | 调度记录维护执行状态；结果与业务记录通过稳定键关联。模型调用记录能追到具体节点 |
| 模型 / 工具网关 | 模型做提炼、改写、追问、评分建议。规则、版本校验、投递状态由业务服务决定。工具接收结构化参数，服务端注入身份、权限和超时 | 工具返回 `status, data_ref, evidence_refs, error_code`。参数或结果校验失败时走限定修订或暂停；记录工具选错、参数错、结果无据三类错误 |
| MCP 可选适配器 | 先试只读公开技术资料检索；入参限定主题、版本和公开来源，结果参与 RAG 证据校验 | 外部检索超时使用本地资料或明确证据不足。个人简历、对话和招聘沟通内容留在本地业务侧 |

**状态归属。** `jobs/applications/interviews` 维护各自业务状态，`runs` 维护用户可见执行状态，`tasks` 维护队列状态，`checkpoints` 维护图恢复位置。SSE 用 `(run_id, seq)` 严格排序并可回放，业务提交与持久事件同事务写入。流式文本可按片段合并持久化，最终消息与终态一同提交。前端看到“等待核对”时，关联具体审批单和版本。

<a id="scheduler"></a>
## 3. 技术任务调度

单人自用与全量规格统一，以 SQLite WAL 持久队列和独立单 worker 为起点，租约和事务在真实文件型 SQLite 验证。需要 PostgreSQL 时另行验收迁移与并发。任务字段至少有 `task_id, kind, run_id, item_key, idempotency_key, depends_on, status, priority, available_at, lease_until, lease_generation, attempts, max_attempts, deadline_at, result_ref`。以下并发为起始建议，按本机资源和模型限流调整。

| 任务类 | 派发与依赖 | 并发、失败与恢复 |
|---|---|---|
| 交互生成 | 用户提交，依赖冻结材料和预算预留。含聊天、改写、招呼语 | 全局远程模型并发初始 2，优先保障交互。同会话默认只允许一个写入主回复的 run。429 退避并遵守重试提示；已输出内容后断线先回放 |
| 文档解析与嵌入 | 上传完成 → 解析 → 脱敏审核 → 切片 → 批量嵌入 → 索引校验 → 发布 | 本地重计算初始并发 1。解析与嵌入按文件版本／切片哈希去重。索引发布前重新检查源文件和授权版本 |
| 岗位批次 | 导入 → 去重 → 规则 → 可选模型解释 → 汇总 → 待用户选中 | 按 job_version 和 rules_version 落每条终态。汇总只在所有已接收条目终结后产生。暂停不领新项，已在途项可完成；部分失败只重试失败项 |
| 面试回合与报告 | 原答提交后派发回合，同场按回合序号串行；报告依赖结束快照 | 回合高优先；报告可后台跑。结束与评分并发时，基于 session_version 拦住迟到的推进。报告重试复用同一答卷快照和评分规则 |
| 审批恢复 | 用户提交批准、拒绝或过期命令，写决定并派发恢复任务 | 审批与恢复可分别重试；唯一键防重。围绕审批摘要做 compare-and-set；审批期间不占执行槽 |
| 摘要、删除、提醒、评测 | token 达阈值生成摘要；撤销立即标记再后台清理；待办到点生成提醒；回归手工或 CI 派发 | 摘要按消息水位更新且不覆盖较新摘要。撤销在授权和读路径即时生效，后台清索引、缓存与派生物。提醒按待办及时间去重；评测分配独立额度 |

**通用恢复。** worker 用事务认领到期且依赖满足的任务，持租约并续期。回收旧租约后增加 generation，迟到 worker 的业务提交须校验 generation。可重试的网络故障最多重试两次；权限、格式、版本冲突走明确分支。模型已经受理但返回丢失时记录用量待核对，避免把超时当作未调用。队列设最大等待时间，后台任务允许用户查看失败项并重跑。

<a id="recovery"></a>

### 对话控制与跨模块验收

完整状态表、竞争规则和十类 QA 用例见[对话、流式进度与暂停恢复技术规格](https://chatgpt.com/library?file_id=libfile_54b620c1a3608191b4e54d77fe55413c&account_id=personal)。

- 用户消息右对齐，助手消息左对齐。运行时进度贴合对话正文，以灰字、细线和逐段打字呈现。完成后收为可展开摘要。运行中提供暂停与停止，已暂停提供继续。
- `pause_requested → paused → queued` 由服务端确认。暂停接受时固定正文截止序号；旧 attempt 失效后才能发布 paused。继续前核验资源、授权、版本与预算。可恢复本地步骤复用 checkpoint，远程模型重新续写时生成新 attempt 并单独计量。停止保留不可应用的部分正文。断线、关闭页面和切会话仅改变订阅。
- 正式接口统一 /v1。增加 `GET /v1/runs/{id}` 返回正文与 last_seq 快照，`POST /v1/runs/{id}/pause` 与 `/resume` 接收 command_id 和 expected_state_version，停止继续用 `/cancel`。事件含 run_id、seq、attempt_id、state_version，旧 attempt 或重复 seq 不追加。等待审批走审批接口。
- 模型配置规划 `POST /v1/model-profiles/test`：只发送最小测试，返回鉴权失败、模型不可用、限流、超时等状态类别。使用配置版本过滤迟到回应。Key 由服务端管理。
- 回归分视觉交互、键盘与输入法、协议、暂停和竞争、关机与恢复、业务快照、模型和隐私、会话摘要及准确性。部分正文单独标记，只用于本次续写和历史展示，不进入长期事实或可应用建议。

## 4. 有分支的端到端恢复

```mermaid
flowchart TD
 A["页面提交动作"] --> B{"权限、版本、路由"}
 B -->|缺字段| U["提示补充"]
 B -->|通过| C["同事务登记 run 与首任务"]
 C --> D["领任务并执行子图"]
 D --> E{"节点结果"}
 E -->|需本人审核| H["保存审批单并释放 worker"]
 H -->|批准且版本有效| D
 H -->|拒绝或过期| F["记录终态和原因"]
 E -->|可重试| J["按租约和退避重新排队"]
 J --> D
 E -->|成功或终止| F
 F --> G["按 seq 回放业务事件"]
```

| 注入场景 | 验证点 |
|---|---|
| 导入已写库、worker 在提交 ACK 前退出 | 重新认领后使用同操作键，岗位数与事件数保持一致 |
| 等待审批时改了目标段或附件 | 旧审批失效，回到预览，已有内容可查看 |
| 批次暂停时仍有两条在执行 | 只允许当时已领的安全步骤落库，点继续从未处理项开始 |
| SSE 断线、随后审批重复点击 | 回放补全同一 run，审批只产生一次有效业务提交 |
| 用户撤回简历云处理授权，旧任务稍后恢复 | 调用前重新验证授权；不得继续发送被撤销资料 |
| 模型返回假证据、同名岗位、无话术回执 | 证据校验拦截，按岗位 ID 路由，投递状态显示待核对 |
| 更新 JD 后打开旧面试报告 | 仍展示生成时冻结的 JD 和简历，缓存或新索引不会改写历史引用 |

<a id="gaps"></a>
## 5. 对照自查与技术任务顺序

| 优先级 | 已对上与差距 | 待开发任务与完成标志 |
|---|---|---|
| P0 · 同一业务数据 | 原型有独立插件和工作台交互。插件 v2 使用 localStorage 储存预览待投和文案，正式方案要求共享待投数据 | 先建 job/source/application 唯一键、历史事件和读写 API，再接三个入口。三端添加、移除、改文案后状态一致 |
| P0 · 明确投递含义 | 有待投、材料核对与操作入口。规格已有回执未知处理；页面仍需明确区分已准备、已沟通、已发附件、已确认投递 | 对齐按钮和提示，接投递事件及证据；模拟断线、重复记录与手工修正 |
| P0 · 可恢复执行 | 有 SSE 和批准交互；规格已有 run、事件序号和审批摘要。真实 worker 领租约、暂停在途、重启回放需联调 | 建队列、事件表、审批恢复与端到端故障测试。带调度日志验证无双写、无越权 |
| P1 · 简历从选区到发布 | v14 有点击选区、快捷建议、手动编辑，提交参数包含原段与模型上下文 | 用稳定 block_id 和版本替换前端位置作为保存依据，完成脱敏预览、证据校验、409 与历史版本验收 |
| P1 · 插件批次与指标口径 | v2 展示筛选、暂停恢复和历史回复率。样本数、观测时间、可实际取得的字段覆盖仍需测 | 对接真实授权数据契约，补字段可用率与未知分支。能分辨观测状态、样本不足和实际不满足 |
| P1 · 面试题库到学习 | v14 有答题数和查看报告入口，后端规格已有准备、回合和报告三图 | 落地题库版本、原答、报告证据与学习复测，测转写失败、答题重复、报告生成失败回退 |
| P1 · RAG 召回和准确率 | 规格已有按专业分库、混合召回、索引与评测。原型的相关资料展示不能证明真实召回质量 | 固定同模型和留出集，跑直接提示、规则与版本、混合检索、结果验证四组。分场景记录命中、证据正确、正确拒答、延迟和 token |
| P2 · MCP 与数字人 | 后端规格给出可选外部工具与数字人范围；具体能力、时延、成本待验证 | 先接一个公开资料只读工具，测试工具错参、超时及回退。面试先验文字与语音状态，再单独量媒体的可用性 |

**实施依赖。** 先交付「数据身份与版本 → 持久任务、事件和审批」。在同一基础上依次打通「插件导入—筛选—待投」与「简历脱敏—段落改写—应用」，再接「知识库—面试准备—回合—报告—学习复测」。每个切片一起接 UI、API、日志和故障测试。上线前先验状态一致性与权限，再回归召回和模型质量。

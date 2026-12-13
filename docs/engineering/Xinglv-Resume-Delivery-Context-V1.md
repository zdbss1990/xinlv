# 简历优化：先交付、按需增强与逐阶段 Context

基线：workspace-integration@07818998f75a166fe467e22e65d7a127052568c8。关联《行履首页入口设计》《Agent Runtime V1》《Implementation Atlas V1》。以下本轮实现优先于旧版描述。本轮不改变 Tag 路由、偏好、知识库及普通对话。

## 1. 产品设计
【现状】V8 能生成、评价、有限反馈重试，但原文缺数字、引用覆盖信号和 PDF 布局问题混入普通聊天，候选格式变化误认为改写。
【本轮实现 RES-DELIVERY-11】选区+Tag → 先生成候选 → 查看原文/成稿 → 确认替换、继续优化或撤回。无意义改写自动重试，仍相同时显示正文未变化，不显示大对比和内部评分。原文缺少量化事实时仍按已有事实写作；评价器最多提供两条可选补充问题，候选操作独立，不填写不拦截。填入真实资料后选定同一任务，将补充资料带入下一轮发送。事实冲突、未核验模型结果以及布局不可安全替换分别保留原版。已确认候选支持撤销。相同请求幂等；并发修改以版本冲突处理。

## 2. 接口
【本轮实现】沿用 POST /api/rewrite/{session}/runs，Cookie + CSRF + Idempotency-Key，返回 202 Run 快照；新增可选 confirmed_fact（字符串，最多1000字符，仅关联 parent_suggestion，不与 fit_to_pdf 同用）。旧客户端省略该字段仍兼容既有指纹。父任务必须同会话、同选区、同资料及兼容版本；否则 404/409。新增事实过长或累计超过4000字符为422。示例：

```json
{"source_id":"resume-id","section_id":"section-id","version":0,"parent_suggestion":"prior-run-id","confirmed":true,"text":"结合补充事实继续优化","shortcut_ids":["emphasize_contribution"],"confirmed_fact":"实际带领 3 人团队"}
```

SSE /runs/{run}/events、GET /suggestions/{run}、POST /suggestions/{run}/commands 沿用。GET /runs/{run}/diagnostics 新增 context_budgets 数组（授权、no-store）；旧字段不变。确认写入依旧检查版本及选区指纹、候选状态、PDF 实际渲染及 V8 持久化审核证据。词汇/数字风险仍可拦截；独立语义审核通过后不再用字面覆盖与引用缺失重复否决。非 V8 协议不改。

## 3. 数据
【本轮实现】不新增表、不做 SQLite 迁移。现有 rewrite_runs.run_id → runs.id；parent_suggestion → 同范围历史候选；rewrite_suggestions 保存候选及接受状态；nodes 保存运行证据。新增节点类型 confirmed_rewrite_facts，input_ref TEXT(JSON) ：[{"text":"实际带领 3 人团队","source":"user_confirmation"}]，run_id 归属当前会话，generation=1，写入与新 Run 同事务。子 Run 复制父链当前已确认事实，独立任务不读取，取消不写简历或长期偏好。删除沿用既有 Run 归属清理策略。上下文预算记录在 generate_candidate/evaluate_context 的 input_ref 内，仅计数进日志。不持久化新增的完整模型上下文副本。既有数据库不变。回滚代码时旧版本忽略新增节点字段。

## 4. Agent 与工作流
【本轮实现】保留 LangGraph prepare → generate → evaluate → validate_publish；评价未达目标、真实风险、无实质变化时有界回到 generate。无需为了架构拆出额外收费模型调用。图状态短期运行值；SQLite runs/events/checkpoints 仍是恢复权威，不是长期记忆。

| 阶段 | Context 必需数据 | 裁剪策略 | 输出预算 |
|---|---|---|---|
| 首次生成 | 完整选区、当前目标、Tag、按需 JD | 不加载整会话或其他项目 | 8192 |
| 继续优化 | 同上 + 完整最近候选 + 用户确认事实 | 只取关联父稿，历史评价提取前两条反馈 | 8192 |
| 协议重试 | 同上 + 本次协议错误 | 不加载所有旧稿 | 8192 |
| Optimizer | 同上 + 最新候选 + 具体评价反馈 | 替换旧候选，不追加所有尝试 | 8192 |
| Evaluator | 完整原文、当前候选、事实、目标、Tag、按需 JD | 不载入生成系统 Prompt、旧候选或全部诊断 | 1536 |
| PDF 布局 | 原文锚点、候选、已有版本计划 | 无模型调用 | 0 |

CTX-STAGE-04：每次模型调用前预算 = 保守输入估算 + 输出预留 + 安全余量 <= 配置上下文容量。默认 65536，余量1024，生成另保留旧的48000 UTF-8字节上限。估算使用 JSON UTF-8 字节长度+64，不是供应商 tokenizer 的精准计数；上线应按真实模型能力设置窗口。预算不足明确 CONTEXT_LIMIT；V8 完整原文与关联旧稿不得任意截掉。历史旧协议保留可选旧稿裁剪。模型输出事实缺口不进入事实依据；用户明确填写才增加事实。模型评价非真实正确率。布局检测不再触发普通内容重写；不可安全原位替换时保留候选，可走既有原位精简版。

## 5. Harness
| 需求 | 用例 | 入口 | 断言 |
|---|---|---|---|
| RES-DELIVERY-11 | test_v8_optional_confirmed_fact_scoped_and_inherited | RES-DELIVERY-11 | 不填写可用，确认事实只继承关联任务，独立任务不污染 |
| CTX-STAGE-04 | test_v8_token_budget_every_model_stage_and_required_parent | RES-DELIVERY-11 | 分节点预留，超限不调用，完整关联稿不丢 |
| RES-DELIVERY-11 | RT-SCENE-BROWSER | backend/tests/runtime_scene_browser.py | 实际 Chromium 对比、展开选填、无需填写即可确认、撤销 |
| RES-DIFF-10 | test_v8_format_only_and_source_gaps | RES-DIFF-10 | 折行空格等价、事实缺口不阻断 |
| 既有边界 | test_rewrite.py | RES-CHAIN-09 | 越权、版本竞争、重试、恢复、布局、不可用 |

【待定】供应商 tokenizer/usage 采集，超大选区按逻辑条目分批后汇总审核，真实 DeepSeek 同选区10次质量评测，跨文档 RAG、全局历史摘要。不得声称这些已实现。本次仍采用受控测试模型夹具，不是业务运行模拟数据。真实模型效果需凭据和真实简历验证。

## 6. 依赖及变更
backend/context_engine.py、rewrite.py、rewrite_policy.py；前端 Chat/App/UploadPreview 与样式；现有验收目录和测试。未改变普通对话的上下文、路由、上传、账号、地图、数据迁移。

### 实际验收记录
- `cd backend && python -m unittest discover -s tests -p test_rewrite.py -v`：46/46 通过。
- `cd backend && CHROMIUM_PATH=/tmp/chromium XINGLV_RT_EVIDENCE=/tmp/xinglv-delivery-evidence python tests/runtime_scene_browser.py`：真实 Chromium 1440×900 通过（受控模型响应，非模型质量评测），[截图](../images/architecture/acceptance/res-delivery-11-chromium.png)。
- `cd xinglv-frontend && npm run check`：构建、类型检查、6 项前端单测通过。
- 全后端 discover：97 项，5 failures + 3 errors。基线副本复跑 test_chat_runtime.py 同样 4 failures + 3 errors（缺少 semantic_router 依赖）；test_job_description_card.py 同样 1 failure（旧 prompt 文案断言）。本轮未改路由及 JD 文案；不是全量通过。
- 真实模型：当前隔离环境未配置模型凭据，未执行十轮真实评测。截图仅验证交互，不证明改写质量。

## V9 · Tag 目标驱动、快捷补充与预览恢复（现行方案）
基线 workspace-integration@8de647d22b0b38a1c34d21edb86ba8152ec4aa6a。以下替代前版共享行高、单输入框补充和只在组件挂载期保持预览的行为。截图均为真实 Chromium、隔离测试账号与受控模型响应，原分辨率保存，非真实业务数据或模型质量证明。

### 1. 紧凑对比（RES-GOAL-12）
![原文和 AI 改写独立双栏](../images/architecture/acceptance/res-goal-12/scenario-01-comparison.png)

两侧独立自然布局，去掉空行造成的跨列占位；保留标题和列表层级；对齐算法仅用于 Diff 计算，不为一侧插入空白行或共享行高。中文提取空格、续行的归一化只服务展示，不改变源 PDF。窄屏单列。

### 2. 方案一：对话式快捷补充（RES-QUESTION-12）
默认态（原尺寸实拍）：
![方案一默认无输入框](../images/architecture/acceptance/res-goal-12/scenario-01-facts-default.png)

展开态（原尺寸实拍）：
![按问题展开输入](../images/architecture/acceptance/res-goal-12/scenario-01-optional-facts.png)

每项问题独立展开；仅填写真实信息，箭头提交本问题+答案，沿关联 parent_suggestion 创建新改写任务；不提前改变正式简历。跳过不影响确认替换；失败保留输入。跳过持久化到已有 nodes，按父任务链继承；同一原问题过滤，语义等价问题通过模型提示避免，未承诺百分百去重。新独立任务不继承跳过记录。无需新增业务表。
- GET /api/rewrite/{session}/suggestions/{run}/questions 返回 skipped 字符串数组。
- POST 同路径，body {"question":"实际覆盖多少客户？"}；请求必须是本候选实际 source_gaps 中的原问题，未授权404/401，未知问题422，重复跳过幂等。
- 确认答案复用 /runs 的 confirmed_fact（包含问题和答案），版本/父任务授权、幂等机制不变。

### 3. 跨模块恢复最新生效版本（RES-PREVIEW-12）
![返回工作台恢复 v1 PDF](../images/architecture/acceptance/res-goal-12/scenario-01-restored-preview.png)

记录最近预览 source id（现有会话 scoped sessionStorage），返回工作台重新查询已授权资源及当前 RewriteDocument；加载中不展示旧 PDF 冒充最新版本；已删除、不可用或无权限不恢复。成功上传记录最近资源，不自动将恢复预览作为新会话附件。候选预览、确认后正式版本、撤销后的生效版本相互独立。原始 PDF 保持不变。暂不引入跨设备同步预览偏好。

### 4. Tag 业务契约与逐条目标评价

![条目级目标规划与评价（按对话确认布局复刻）](../images/architecture/acceptance/res-goal-12/rewrite-planner-flow.svg)

| Tag | 执行目标 |
|---|---|
| 更简洁 | 去冗余，已有简洁条目可保留 |
| 突出成果 | 逐条梳理问题、方案与定性/定量成果 |
| 补充量化依据 | 提取已有数字、不虚构；没有数据不阻断 |
| 写得更详细 | 用已有事实展开技术细节与业务价值 |
| 换个说法 | 可编辑正文实质性句式重构，固定信息保留 |
| 强调个人贡献 | 突出已证实职责，不升级为主导 |
| 贴合目标岗位 | 调整相关能力表达，JD 不作为个人事实 |

仍使用现有 LangGraph prepare → generate → evaluate → 有界 optimize → publish；不新增每条独立模型调用。rewrite_goals.py 声明目标契约及逻辑列表条目 ID，prepare 注入目标计划（不是另一个 Planner 模型），独立 evaluator 接收 source 行号索引、目标、候选和确认事实，逐条返回 met/retain/revise 与可定位候选引用。缺失条目评价不能自动判整段完成；换个说法明确不接受原样保留的可编辑列表项。正文非列表部分仍由整体语义评价覆盖。禁止固定改写比例或每条必须改变的统一规则。
优化时仅把未达项目标反馈给生成器，已达成条目作为保护参考。若候选结构相同且唯一标题锚点稳定，程序合并保留已通过条目；其他结构由模型保留并整体复核，不强行按行号拼接。最多现有一次语义优化，最终再评价；不满足时保留候选待核对。上下文原文只发送一次，logical_units 仅发送 ID 和行号，仍用既有预算门禁。未配置真实模型时不得声称六条实质改写已验收。

### 5. 实测
- RES-GOAL-12 专项 test_rewrite_goals.py：3/3，部分条目未达目标、rephrase、稳定锚点合并。
- test_rewrite.py：46/46；全后端108项107通过，1项既有 JD 文案断言失败。
- 前端 npm run check：构建、类型检查、7项前端单测通过。
- RT-SCENE-BROWSER：真实1440×900 Chromium，默认无输入框、按问题展开、跳过/刷新、箭头提交确认事实、候选确认、跨模块恢复当前版本、PDF 画布渲染、撤销；通过。受控响应仅证明工程交互，不证明模型改写质量。窄屏完整视觉验收及真实模型十轮评测未完成。

## V10：以真实改写效果为验收目标（2026-12-13）

基线：031d764b3b60227fb68a24d2ac6f60bbbf4b5054。保留 Semantic Router、业务 Router、运行态、版本与用户隔离机制；不新增数据库表。

```mermaid
flowchart TD
 A[选区原文 / Tag / 指令] --> B[Context：原文事实、上一稿、已确认事实、Token预算]
 B --> C{全局重写还是局部修订}
 C -->|初次或全局目标| D[Generator：重组句子与成果]
 C -->|补充事实或明确指定条目| P[Patch：生成单条候选]
 P --> M[服务端按条目ID合并，其他内容不变]
 M --> E[Evaluator：事实与目标]
 D --> E
 E -->|有针对性的改进| R[有限重试]
 R --> C
 E -->|通过| F[发布候选 / 版本与PDF适配]
 F --> Q[可选补充事实，不阻塞当前稿]
 Q --> B
```

- 新确认数字（如90%）必须进入相应候选；非目标条目按原候选文本保留。仅支持可定位的列表条目增量，非结构化或歧义选区需进一步扩展；不编造个人贡献和量化数字。
- 评价缺失资料属于可选补充，不直接扣除已有事实写作质量。独立评价反馈优先条目级并去重，继续沿用有限重试。没有新增事实时可重组表达，不能靠改写百分比判断。
- SSE 真实 result.delta 按生成代次展示未核验文本；审核阶段不把临时文本当最终稿。补充表单采用「取消」「确认并优化」文字按钮。
- 真实模型评测：`.github/workflows/resume-quality.yml`，使用已有仓库 Secret；8 个独立场景各10次，基线各1次（不是统计等量对照）。匿名合成项目六条事实、人工参考评价准则，不提交私人简历。单独评价调用使用同一模型供应商、低温，不等同人工评分；每条 JSON 记录候选、终态、耗时、评分、检查、预算和诊断。建议门槛：目标与写作均≥85、事实通过、合法提交成功、确认数字保留、非目标不变，每场景≥9/10。此阈值只用于离线评测，不作为业务写死的改写率。
- 验收平台新增 RES-PATCH-13、LIVE-QUALITY；真实批量报告来自 Actions artifacts（保留7天），不将受控模型测试计入真实评分。
- 本地验证：改写相关 unittest 52 项通过，前端 check（含7项差异测试）通过，真实 Chromium 使用受控模型的对照、补充文字按钮、应用、预览恢复与撤销通过。真实模型评分仍需 Actions 结果确认。

## V11：评测驱动的写作策略（RES-PLAN-14）

基线 workspace-integration@0b66efc1d5c949bf7cf9499f1de645f03015820c。V10 真实评测的 EVAL-01、EVAL-02 均 0/10 综合通过；同义词微调获 95 分，应用检查仍为 false。不能视为业务达标。

```mermaid
flowchart TD
 A[用户选区和组合目标] --> B[Prepare 事实来源和版本范围]
 B --> C[Analyze + Plan 独立模型调用]
 C --> D[Generator 依据策略重构表达]
 D --> E[Evaluator 事实和逐目标写作评价]
 E -->|针对性反馈一次| D
 E --> F[PDF适配 / 候选交付]
 F --> G[必要且首次有效的可选补充]
 G --> H[局部 Patch 保留上一稿其他条目]
```

- 新增 plan LangGraph 节点：原文逻辑单元、组合目标、已确认事实，经预算约束后由模型生成有原文短引用的写作计划；无配置或异常使用既有生成路径，不假造规划。策略不作为事实来源，存既有 nodes，禁止跨选区读取。取消或代次变化时不发布旧结果。
- 分开事实与目标评价维度，同一评价模型调用减少开销；逐条每个已选目标须有明确语义评价与理由。没有实质改善的同义词和连接词替换不算完成。未完成目标、局部补充和后续轮不自动显示补充问题。首次完成目标时最多一个高价值问题。不新增 SQL 表。
- 写作阶段不承担 PDF 行宽/字体适配。原位替换仍有独立版面安全约束，不承诺无空间时直接替换。
- 评测扩展匿名合成材料复杂度；离线评价新增低质量负例校准、实质优化判断、终态/应用状态与网关错误码，校准失败不得宣称质量达标。四组温度 0.3/0.5/0.7/0.9，各三次候选、一次旧版初步对照，不使用私人简历，不足以形成统计结论。校准、真实采样、工程验收分别记录。真实评测仍需 CI 结果；后续获得稳定方案后扩展黄金集、人工盲评和其他七场景。
- 本地 55 项改写相关测试通过；受控测试不代表实际模型质量。

## RES-LAB-15：先隔离生成效果，再调整生产链路

V11 仍未取得真实效果通过证据。基于同一合成六条项目经历，固定三个目标、温度 0.7，对比直出、先计划、逐条独立生成、整段后重新构思四种策略，各两次；每组先用已知轻微改写负例与人工撰写正例校准评分。保留实际模型正文、耗时、评价、错误码与校准状态。不将未通过校准的分数作为业务通过。每组样本少，仅用于筛选；不能替代真实 PDF 交付、人工盲评与多样化案例。工作流 .github/workflows/resume-prompt-lab.yml 使用仓库已有密钥，不读生产数据库，不提交私人简历；实验不修改业务生成路径。

## MODEL-HARNESS-16：开源组件复用与模型思考模式适配

真实诊断日志：1024 Token 输出预算耗尽、正文 0 字符、finish_reason=length；增至 4096 后部分恢复，仍存在截断。官方 DeepSeek thinking mode 文档说明开启思考时温度无效；此前温度比较无法确认模式，不能据此选取温度。参考 https://api-docs.deepseek.com/guides/thinking_mode/ 与 https://api-docs.deepseek.com/guides/json_mode/ 。

- 保留现有 LangGraph StateGraph 和 SQLite Run/SSE 权威状态；直接使用已安装的 LangChain Core PydanticOutputParser / RunnableLambda.with_retry，声明依赖版本；规划、语义评价采用类型解析，截断文档不自动修复为成功。重试只针对 JSON/类型解析错误，最多两次，鉴权和截断不进行相同参数重试。
- native api.deepseek.com 默认明确关闭思考模式，第三方兼容网关默认不传专有参数；实验 CI 显式关闭，若不支持须报告错误。配置 XINGLV_MODEL_THINKING=auto/disabled/enabled/provider_default。模型同步超时使用配置，默认60秒。同步截断独立错误码，规划6144、审核8192输出预算，计入 schema 输入和现有上下文预算，不截断原文。
- 实验保存 reasoning 字符数、供应商返回的 reasoning_tokens（不可用为 null）、输出结束原因，不记录思考正文。离线正例校准改为事实一致且有实质改善且优于负例，不再因缺少未知指标扣分；生产发布仍检查事实及目标。
- 缓存边界：现有 profile LRU 是本地自实现且按用户、修订号隔离；LangGraph InMemoryCache 不等同容量有界 LRU；暂不迁移用户记忆、不启用全局模型缓存，避免跨租户或复用旧候选污染评测。未来纯确定性节点可使用 CachePolicy，需明确作用域、版本、TTL 及失效策略。
- 验证 55 项改写、10 项模型网关/结构化、5 项实验协议测试通过（受控）；真实效果等待非思考模式实验。无 DB 迁移。Model adapter 仍兼容现有 SSE 和工具接口，未擅自替换第三方传输。

## AGENT-COMPONENTS-17：ChatModel / CachePolicy / Checkpointer

基线 workspace-integration@2765c7f67ac6c831a38ff5dbabb39697a2956dce。关闭思考模式后的 V12 实际 direct 目标 78/78、写作 82/82；planned 目标 78/72、写作 82/74，第二次事实未通过。两组均 0/2 综合验收，不能宣传为写作达标。

- 默认底层调用经 langchain-deepseek ChatDeepSeek（原生 DeepSeek 或型号前缀识别）或 langchain-openai ChatOpenAI（其他兼容供应商），保留 Gateway 鉴权、错误码、流式回调和供应商元数据归一化。复用 SDK 重试配置而禁用内部自动重试以避免叠加；无全局模型缓存。XINGLV_MODEL_ADAPTER=legacy 可显式回退，XINGLV_MODEL_PROVIDER=auto/deepseek/openai 可覆盖识别。真实 SDK + MockTransport 验证原生请求字段、Token 元数据、流式输出；不等于模型效果通过。
- LangGraph Node Cache：仅缓存 public_goal_contracts 的公开静态 Tag 合同；key 由版本与排序去重标签构成，TTL 300 秒，不包含用户 ID、原文、版本候选、已确认事实或工作流副作用；不缓存生成/评价/提交。
- LangGraph InMemorySaver：每次 invocation 唯一 thread_id，运行结束清理，即使失败也清理。现有 SQLite Run/事件/版本继续作为跨进程持久化恢复权威；未引入独立持久化 checkpointer 或修改用户数据删除策略，不能宣称 LangGraph 跨进程恢复已实现。后续若采用 SQLite/Postgres saver，须定义图状态最小化、权限、删除、恢复幂等及迁移契约。
- 官方参考：https://docs.langchain.com/oss/python/integrations/chat/deepseek 、https://docs.langchain.com/oss/python/integrations/chat/openai 、https://docs.langchain.com/oss/python/langgraph/graph-api 。本地 55 改写测试、13 模型测试及 2 组件测试（受控），CI ChatModel 实验仍需实测。

## MODEL-SERVICE-18：移除旧 Model Gateway，仅保留 ChatModel

基线 workspace-integration@228f84c18e798c6a94b9d116bfb3f865eb6e30ca。用户本地 Windows 虚拟环境报 ModuleNotFoundError: langchain_openai；根因是新增依赖未同步安装，不是两种模型调用冲突。

- 删除 model_gateway.py 及旧手写 HTTP/SSE 路径、legacy 回退开关。业务函数改用 model_service.py，唯一供应商调用为 LangChain ChatDeepSeek/ChatOpenAI。保留配置、鉴权凭据、业务错误码及 SSE 事件契约，不改数据库与前端 API。旧基线比较脚本仅在独立历史 worktree 中读取对应旧模块。
- 缺失 SDK 统一返回 MODEL_DEPENDENCY_MISSING 及安装提示，模型状态/测试与流式调用不再抛裸 ImportError；开发启动命令预检当前虚拟环境。安装时执行项目根目录的 .venv Python -m pip install -r backend/requirements.txt，之后重启后端。
- 真实模型质量和通信测试分别记录；不因依赖安装成功宣称改写质量达标。

用户随后报告本地启动失败：旧 running Run 在 lifespan 恢复时再次 INSERT 固定 generation=1 的 checkpoint，违反 (run_id,generation) 唯一约束。RUN-RECOVERY-18 改用实际 generation 的 UPSERT，事务内标记中断并保留历史，不删除数据库。隔离库覆盖 generation 1/3 已存在检查点、重复启动两次、事件与历史无重复。模型接口缺依赖 HTTP 回归验证返回可读错误而非500。

## RES-FACT-19：事实驱动分项生成候选子图（待真实验收）

基线 workspace-integration@8a9b7bcaf92a2c401fd3c3fe3b8be3a2ac591853。已确认问题是复制原文句式、评价故障被误当作写作失败。原则：LangChain/LangGraph 已有能力直接复用，业务差异才新增实现。

```mermaid
flowchart TD
 A[现有 Prepare / 选区与目标] --> B[事实与策略提取 / Pydantic]
 B --> C[Send 动态分派]
 C --> D[Worker LCEL / 纯正文]
 D --> E[原文与候选成对比较]
 E -->|不安全或无改善 / 最多重试一次| D
 E --> F[Reducer 聚合 / 原文或更好候选]
 F --> G[现有整段事实复核 / PDF / 版本交付]
```

- fact_workflow.py 使用 StateGraph、Send、Annotated Reducer、ChatPromptTemplate、RunnableLambda、StrOutputParser 与现有 typed_call。模板策略仅为数据，事实必须有同一条目原文逐字证据；条目生成不输入整个旧句，只接收事实和策略。比较使用事实一致、择优、实质改善，不依赖改写率。最多两次单条生成，错误保留该条原文；并发上限2，最多12个单行逻辑条目。非结构化、跨行、后续轮/已确认事实继续现有路径，未扩展到任意选区。
- 当前仅在 XINGLV_REWRITE_FACT_WORKFLOW=1 的初轮实验启用，旧业务默认为0；不擅自切换生产。现有选区、取消、SSE、最终事实复核、PDF、版本保留。只发布选出的最终正文，不发送各 worker 失败候选；未改动用户主动历史版本UI。
- GitHub Actions resume-fact-workflow.yml 用相同合成项目、三标签，各3个独立样本评测现有路径/新子图，记录实际正文、诊断、子图是否执行、事实与应用结果。若评测未达标不得默认启用。未使用用户私人简历，不把受控测试视为真实效果。
- 研发原则写入 Agent Harness Skill，并在本项目 AGENTS.md 固化。

## RES-FACT-20：候选交付与运行状态隔离

- 简历改写的生成、语义核对及内部重试共用一个「正在优化简历…」状态；不渲染内部 SSE delta，不重复显示项目标题，不清空重填草稿。重连提示、取消、终态刷新沿用现有机制；普通对话流式正文不变。
- 仅渲染已持久化的终态候选；写作质量未达标时提示可继续优化，不在用户侧默认罗列 item-id 和评委反馈。实际事实疑点和 PDF 适配仍保留相关操作，原始审核记录不修改。
- 回归：RT-SCENE-BROWSER 使用受控候选与独立评测同步点验证生成、核对阶段不展示内部文本，最终展示对比、确认与撤销。真实模型实验另行验收。
- 质量现状：Actions 49091556032 的合成 Markdown 对照中，实验子图 3/3 可应用，旧版 0/3；严格目标和写作门槛两组均 0/3。未证明真实 PDF 场景或多轮交付达到质量门槛，因此不开启实验默认配置。

## RES-FACT-21：等待反馈与逐条质量核验
- 发送改写请求后立即显示提交状态；持久 Run 出现后由 SSE 实际事件推进读取、表达组织、事实与目标核对、PDF 检查。内部重试不回退界面、不输出候选 delta，不显示虚构百分比。
- 质量核验：等长逻辑条目对齐时，候选证据必须来自对应条目；完全未改的条目不能标记 met（原文已满足目标可明确 retain）。实验子图最终评价也必须带原选中标签，不能绕过逐条质量门禁。未达标候选明确标记，不可替换。
- 实验 worker 同时读取原文与逐字证据，禁止从技术机制推断未声明的效果；开启原 A/B 工作流回归。实验仍不默认启用，等待真实验收，不将界面状态通过当作写作质量通过。

## RES-FACT-22：事实卡片重构与双项目对照
- 上一轮真实 A/B（49099652396）两组严格门禁均 0/3；新旧都存在单仓双流水线条目照抄。事实保留不等于写作达成。
- 实验子图先提取可定位的原子事实卡片及明确的成果/动作主句；生成节点不再接收原始长句或逐字引文，以减少原文锚定。独立比较节点保留完整原文，核验遗漏、职责、技术以及实际改善；有限重试改变句子组织策略。旧路径同时明确事实重构写作目标。不得降低评测阈值。
- 新增匿名数据库项目 EVAL-09（工程、适配、迁移对比、组件、性能、版本），与 EVAL-02 一起各 3 次探索实验；只使用合成资料。日志输出最终候选及语义评价；稳定达标后才扩大样本并评测真实 PDF。
- 修复用户切换通用优化后仍保留定向标签的问题；独立评价不可用时不以未改写作为再次调用模型的理由。

## RES-FACT-23：直接自然文本与工作流效果诊断
- 真实 A/B 49100668833：合同项目旧链路目标/写作 82/84、78/82、78/82，新事实卡片链路 78/76、82/80、78/82；数据库旧链路 72/74、55/62、78/80，新链路 62/68、78/82、72/74。四组均 0/3 严格通过，不能启用新路径作为默认。
- 真实候选出现“参与”省略、“支持”改“实现”、未确认的可维护性收益；修订明确职责及程度证据、使用类型化逐目标评价（77f3e4a）。
- 单次自然文本对照 49101205625：无业务工作流、无 JSON 约束、无候选重试，直接生成完整 Markdown。合同 3 份均 82/84；数据库为 78/82、72/74、72/74。六份均被独立评价判定存在实质改善，但严格阈值均未达标；自然文本确实出现背景/职责/成果分层，也有结果重复及未证实效果。此实验只验写作，不包含原位 PDF 或应用。
- 结论：不能从模型评分直接推导人类写作体验；应并列记录真实逐条候选、人工偏好、事实边界与交付可用性。继续保留原始阈值，不以降低分数门槛冒充质量通过。未经确认的量化指标只进入可选补证，不写正文。自然文本方案暂不切换正式用户入口。

## RES-FACT-24：换个说法独立契约与付费测试保护
- 单选 rephrase 使用现有单次生成及独立事实/目标核验，跳过写作规划、分项 fan-out 和自动二次生成；其他标签与局部补证路径不变。
- 句式重组而非附加总结，保持原有固定信息、技术、角色、数据和列表；明确禁止用未知成果扩写。检查完全照抄和原文长句追加尾缀，真正确认仍需语义核验。
- 所有付费模型 Actions 改为手动触发；普通代码提交只运行离线质量门禁。不得以工程红绿判定真实模型稳定性，本轮不调用真实模型。

## RES-FACT-25：确认替换时检查 PDF，收敛用户交互
- V8 不再在成稿发布前运行 PDF 布局检查；写作质量建议不阻止用户确认，评价记录保留用于研发。仅真实事实疑点需要明确人工确认，不完整候选不可写入。
- 对比卡只保留取消、确认替换。旧 V8 已保存的布局或质量待核对候选也可在确认时重新检查；真正事实疑点显示人工确认弹窗。取消不改版本，已应用保留撤销。
- 确认事务内严格核验来源/版本/事实授权，尝试原字号及有界字号适配（不低于原字号 85% 且不低于 8pt），不删改候选文本、不越原区域、不自动发起模型调用。若无法安全排版，保留原 PDF 和候选，仅在此时告知原因；跨页或结构不匹配仍禁止不安全替换。
- 老版非 V8 接口兼容保留。专项离线测试覆盖发布可确认、确认时布局失败不写入、人工事实确认门禁及简化按钮。

## RES-FACT-26：折行不等于改写
- 对比组件先对齐经另一侧精确证明相同的连续普通正文，允许 PDF 折行为一个逻辑段落；不合并列表或标题，不忽略实际新增、删除及职责变化。
- V8 无显式项目描述标题的长未结束 PDF 正文支持同页续行归并，保留行坐标映射；布局适配使用同一规则。已完成句子、角色信息、标题和列表保持独立。
- V8 单页选区不再向生成节点附带下一页完整续句；对已知跨页片段保持原文，仅本页事实可编辑。已知相邻整句被模型直接复制时恢复本页片段；不猜测截断句尾。本轮未发起模型请求，不宣称实际改写稳定性达标。

## RES-FACT-27：真实选区修正与确认后的整文档重排
- PDF 抽取依旧使用 PyMuPDF 文本 span / baseline / bbox，针对异常字体上升部与偏离基线的字形修复坐标；再根据实际阅读顺序、装饰前缀章节、公司日期及项目日期分段。顶部双栏个人信息不再误判为整页双栏。附加文件仅本地离线核验，未上传到代码仓库。实际样本从 4 个大块改为 13 个模块，项目、工作、技能及教育独立。
- 确认应用先尝试原位替换；V8 原位失败自动切换独立、可分页的文本版式，保留各业务模块正文与遗漏的独立标题，嵌入 CJK 字体并回读全文，生成新的模块坐标。不调用模型、不删改候选、不破坏原 PDF；保持原有用户归属、版本及人工事实确认。
- 新版本保存重排坐标映射，预览读取新 PDF；后续修改使用重排逻辑。撤销恢复整个前一版本的布局数据；原始上传仍可获取。重排采用统一单栏文本样式，不复刻原 PDF 的图像、装饰及表格外观。
- 实际样本纯本地将一个项目正文重复用于超长排版压力测试：2 页变 5 页，13 个模块均有新坐标、目标跨 2 页、PDF 文本回读一致。正式回归使用合成无个人信息的样本。普通 CI 不调用付费模型。

# 行履 Agent Runtime V1 · 业务场景 01

基线：workspace-integration@31584c7fdfb2d1edaae73df610833438ef3ff573。规格 ARCH-RT-01 / RES-STRUCT-01；总体架构见 [架构总纲](Xinglv-Agent-Architecture-V1.md)。

## 1 产品边界及实际闭环
用户选中简历已有段落，优化正文而非重写版式。原有有序/无序列表编号、顺序、条目数、固定标题及可识别缩进保留。已解析 PDF 的视觉折行可合为同一逻辑条目，不视为新增段落；原位置、字号及分页由现有 PDF 渲染约束检查。布局无法安全满足时不给正式替换。无可信原文的编号/层级不得推断。

![实际场景流程图](../images/architecture/v1/runtime/08-runtime-scenario-01.svg)

### 实际 PDF 产出（隔离夹具，非用户简历、非真实模型）
| 原始 PDF 截图 | 应用改写后 PDF 截图 |
|--|--|
| ![原始](../images/architecture/v1/runtime/scenario-01-original.png) | ![优化后](../images/architecture/v1/runtime/scenario-01-revised.png) |

真实 PDF 生成，测试断言四条编号/符号及其正文均存在，撤销后的 PDF 字节与原件一致。

## 2 接口与数据
【现状/复用】POST /api/rewrite/{session}/runs、GET /api/rewrite/{session}/runs/{run}、SSE /api/rewrite/{session}/runs/{run}/events、POST /api/rewrite/{session}/suggestions/{run}/commands。认证、资源归属、请求和响应保持不变；Idempotency-Key 和 expected_version 延续。数据库不迁移。

| 现有对象 | 职责 |
|--|--|
| runs(id, session_id, trace_id, name, status, generation, reason, removed) | 一次执行；业务运行状态权威 |
| nodes(run_id, generation, name, input_ref, status, elapsed_ms, reason) | 原有细粒度节点与审计记录 |
| checkpoints(run_id, generation, node) | 原有运行位置记录，不是 LangGraph 完整序列化状态 |
| events(id, run_id, payload) | SSE 事件与游标 |
| rewrite_runs | 源 ID、选区、base_version、hash、指令及模板版本 |
| rewrite_suggestions | 候选稿、来源、审核状态、已应用版本 |
| commands | 幂等响应及请求指纹 |

## 3 实际 LangGraph 接入（首次批次）
新增 backend/agent_runtime.py，LangGraph 1.3.3；执行 execute(run) 进入真实编译图，三个节点复用原函数拆分，不复制业务服务。

| 节点 | 输入 | 输出/下一步 |
|--|--|--|
| prepare | run_id | 查验 queued、选区归属与版本、组装本轮证据；缺 JD 等待，错误终止 |
| generate | transient prepared | 生成/有限重试，严格条目 ID 合成，候选/检查结果；过期代次终止 |
| validate_publish | prepared/generated | 再核版本，校验事实和 PDF，持久化候选与事件 |
| 外部审核事务（不是 Graph Node） | suggestion_id、expected_version | 重新核权、幂等确认、撤回或撤销 |

首版 Graph State: run_id、prepared、generated（后两项为进程内临时工作值，不序列化到第二份状态库）；现有 SQLite runs/checkpoints 保留权威。审核候选稿持久化，服务生命周期重启后可读取与确认，不重新调用模型。运行中断仍按原有失败/重试处理，未实现 LangGraph 持久 checkpointer、interrupt、任意节点续跑、统一暂停与多任务调度。此批不是完整 Runtime 规范落地；下一批需字段级定义和状态权威/恢复协议评审。

## 4 RES-STRUCT-01 结构门禁
新建多逻辑行/含列表选区时使用已有 v5 ID 协议；模型只输出正文和 unit_ids，程序恢复精确编号、符号、缩进、固定行与空行；不允许合并、重排、缺失或新增列表条目。单行现有恢复式草稿仍获最终单行校验。历史 v6/v7 多段草稿保留历史行为，非强制重写旧记录。确认时严格模式再次校验结构。PDF 物理缩进以原布局坐标为准；文本缩进按可识别源数据，DOCX 原生 numbering/复杂嵌套、扫描 PDF 和原文解析已丢失的结构待专题，不保证完整还原。改写对比 UI 保留原列表符号与文本缩进。

## 5 Harness 与验证
实际用例 RT-SCENE-01 登记 acceptance_catalog.py；正常、重启时保留候选、幂等确认、撤销、编号/符号/缩进错误等测试。测试夹具中 DeepSeek 替换为受控模型，LangGraph、FastAPI、SQLite、PDF 实际运行。

运行：cd backend && python -m unittest discover -s tests -p test_rewrite.py -v。30 项通过（含原有回归、新增混合列表及结构拒绝）。输出截图可用 XINGLV_RT_EVIDENCE 指定隔离证据目录。真实模型、实际用户文件、通勤和地图暂未验证。未改变原有验收断言。

实际 Chromium：CHROMIUM_PATH=/tmp/chromium python backend/tests/runtime_scene_browser.py 通过，真实上传/改写 HTTP 请求、对话比较、确认和撤销；模型为隔离夹具。用例 RT-SCENE-BROWSER。

![实际比较截图](../images/architecture/v1/runtime/scenario-01-comparison.png)

前端 npm run check：构建、6 项单测通过。未执行地图或岗位外部调用。

## RES-BOUNDARY-02 · 跨页项目边界与矢量列表（修复）
基线 0285983474f0b5ca55694a8b5eb6d0fd4b4b760c。真实三页 PDF 复现：无日期项目标题未被识别，后续不同项目误归前一项目；另外部分 PDF 将圆点画为矢量图形而非文本，造成结构丢失。并非真实模型连接的充分证明。
- 项目边界：在项目章节内，支持日期列的年份/年范围；无日期标题需相邻同页、同左边界、紧邻明确角色元数据，避免只凭关键词猜测项目。
- 矢量列表：仅识别与独立正文行对齐的重复填充圆形，保留原始文本/坐标并增加内部标记；呈现及条目合同恢复圆点，渲染时不重复绘制字形。
- 跨页重复行：同一逻辑项目的页末页首原文完全重复时，保护边界条目，不将其交由改写覆盖。保持页级选择及原有版本边界。
- 严格 ID 合同：正文条目数和顺序不变，若模型返回带完整列表的正文，只接受 ID 完全一致、结构和固定行均相符的形式；不放宽事实及 PDF 校验。失败提示明确预期与实际条目数。
- 旧上传的 blocks 无矢量标记；需重新上传原文件才能取得完整新提取结果，无需清库。无数据库迁移。
- 实际验收：隔离真实私人三页 PDF 上传与两页接口选区、受控模型格式往返通过；私人原件及内容不归档，不调用外部模型。32 项简历回归（含无日期标题、跨页项目隔离、矢量圆点实际 PDF 应用/撤销）通过；OWN-PDF 双账号隔离通过。真实模型连接、实际私人 PDF 安全替换未验证；对未知字体/布局仍拒绝强制写回。
- 私人 PDF Chromium 实机额外验证：实际上传及预览，第 2、3 页同项目联动选中，后续无日期项目及年份项目保持未选中。证据仅留本轮隔离环境，不归档个人 PDF 或截图。

## RES-EVIDENCE-03 · 证据定位（本轮实现）

基线 a1732de705cae8095d57cb9acc8efca94fc51ecf。模型连接测试仅验证网关，不能代替简历改写验收。v5 严格结构协议的 evidence 优先使用本选区 editable_units 已有 line-N ID；服务端确定性解析为原文正文，兼容旧的逐字引用，未知 ID / 选区外引用仍拒绝，不放宽事实、结构及 PDF 审核。不改变 HTTP 契约、表和用户界面。严格模式失败或需要重试时，复用现有 nodes.rewrite_diagnostic 记录本次输入、原始输出（限长）、失败引用，沿用有会话归属校验的 diagnostics 接口；不在普通对话及共享研发验收暴露个人资料。旧失败未保存原始输出的不能追溯。验收 RES-EVIDENCE-03；真实模型仍须本机联调。

## RES-UNIT-04 · 条目 ID 与正文绑定

基线 5f772de。严格模式不再要求模型维护两个独立顺序数组，而是 unit_texts 对象数组；兼容旧协议。未知或重复 ID 拒绝；缺失明确 ID 保留原文，最多自动重试一次，仍缺失时展示待核对候选、禁止直接替换；不能定位的旧协议不猜测。流式按完整对象正文推送，最终按原始 ID 顺序组装。表与 API 不变。

## RES-EVALUATE-08 / CTX-REWRITE-02 · 目标驱动生成

新任务默认 V8，生成协议、轻量覆盖阈值、事实风险及 PDF 适配分离。原位精简使用 V5。具体规格与上下文预算见 [技术实现总册 V1](Xinglv-Implementation-Atlas-V1.md#本轮架构决议--res-evaluate-08--ctx-rewrite-02)。无新表。

## RES-CHAIN-09 · 生成和评价节点闭环

新 V8 Graph: prepare → generate → evaluate → validate_publish，evaluate 可以将具体反馈通过条件边返回 generate 一次；持久化 semantic_evaluator 节点及最终 evaluation。独立参数策略见 backend/rewrite_policy.py。旧稿与任务绑定沿用 parent_suggestion 和版本约束。PDF 候选预览及字体适配见 [技术实现总册](Xinglv-Implementation-Atlas-V1.md)。

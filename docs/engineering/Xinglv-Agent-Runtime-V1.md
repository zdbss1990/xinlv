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

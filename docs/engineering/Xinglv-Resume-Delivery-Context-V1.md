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

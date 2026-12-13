# 行履 · Agent Memory 与 Context Engineering V1

基线：workspace-integration@54e13dac8c33f72acec4e37643c9c515426004d7。2026-12-13（北京时间）。
范围：长期偏好语义治理、短期上下文、历史回顾、简历相同候选重试与 Diff；总体架构沿用原七层，不改变四入口。以下明确区分本次实现与后续选型。

## 1. 产品设计

![01 总体架构](../images/architecture/memory-v1/01-memory-architecture.svg)

用户发送请求后，业务先判断需不需要偏好、任务、短期或历史资料。记忆读取与写入独立；模型提取结构化操作，程序校验及提交。默认不将临时要求保存为长期偏好，不将候选稿当真实事实。现有正则明确命令是快速路径，其他明确长期变更进入语义提取（仅自由对话，无附件，配置模型时）；不确定不写，不假装保存成功。

![02 六轮场景](../images/architecture/memory-v1/02-six-turns.svg)

| ID | 用户动作 | 预期 |
|---|---|---|
| MEM-STATE-01 | 以后主要投前端 → 改 Python 全栈 | 单值更新，保留历史原话 |
| MEM-STATE-01 | 上海也考虑、杭州也考虑、去掉上海 | 集合追加和删除；乱序完成按事件序号重放 |
| MEM-SEM-03 | 这次英文、今天前端面试、假设远程 | 不写长期偏好，当前指令优先 |
| MEM-STATE-01 | 清除通勤要求 | 当前值清空；旧异步任务不得复活 |
| MEM-CTX-02 | 第100轮问第一轮说了什么 | SQL 同会话读取首条用户原话；无历史如实说明 |
| MEM-CTX-02 | 新会话、本轮选了简历或不同项目 | 不自动继承旧附件/JD/选区；当前业务资源优先 |
| MEM-RES-04 | 优化只改变空白、列表符号 | 不制造 Diff；内部有界重试，从原文重新构思 |
| MEM-RES-04 | 确认替换、撤销、并发版本变化 | 沿用既有版本、授权与 PDF 布局核验 |

【拟议】跨语义不确定时独立确认面板、可视化记忆管理、显式撤销偏好变更、历史彻底删除和索引失效。清除偏好不同于彻底删除个人信息。历史保留但不可作为当前偏好。

## 2. 接口设计

沿用账户 Cookie/CSRF、Idempotency-Key 和 owner 隔离。旧客户端兼容。
- GET /api/me/profile-card：可选 keys，返回 fields 中 state/value/effective_value/revision/source。
- PUT /api/me/profile-card/fields/{key}：现有 set/append，新增 remove（仅城市、备选岗位集合）。body 为 operation/value/expected_revision。返回 status/key/revision。422 类型或枚举不合法；409 版本或幂等冲突，页面刷新字段重试，不静默覆盖。
- DELETE /api/me/profile-card/fields/{key}?expected_revision=N：清空当前值、保留顺序标记。响应同上。空值会回退默认值（若字段有默认）。
- POST /api/chat/{session}/messages：无需新增客户端字段。普通对话模型配置时在已有 Run worker 中提取；语义提取失败转普通回答，不写偏好。历史首轮回顾走精确 SQL。SSE 复用 PROFILE_UPDATED / HISTORY_RETRIEVED 状态。
- GET /api/rewrite/{session}/runs/{run}/diagnostics：现有鉴权和 no-store，V8 记录真实原始模型响应（最多65536字符）及已有模型上下文预算。

示例请求：{"operation":"remove","value":["北京"],"expected_revision":3}；响应：{"status":"applied","key":"career.target_cities","revision":4}。不得将用户 ID 从客户端传入作为授权依据。

## 3. 数据设计

![03 数据关系](../images/architecture/memory-v1/03-storage.svg)

【现状】users → sessions → messages/runs；user_preferences 存有效偏好；profile_mutations 保存幂等操作结果；rewrite_runs/rewrite_suggestions 保留任务、版本与候选。各表详见账号契约与实现图谱。
【本轮实现】SQLite v11 新增 memory_events，服务偏好操作顺序和历史追踪：
| 字段 | SQLite | 约束 / 用途 |
|---|---|---|
| user_id | TEXT | NOT NULL，FK users，CASCADE |
| preference_key | TEXT | NOT NULL，应用层白名单 |
| event_seq | INTEGER | NOT NULL，正整数，用户消息提交序号 |
| operation | TEXT | NOT NULL，CHECK set/append/remove/clear |
| value_json | TEXT | NULL 表示 clear，其余为合法 JSON，类型由程序验证 |
| source_message_id | TEXT | 可空 FK messages，删除消息 SET NULL |

组合主键 user_id/preference_key/event_seq 同时作为重放索引。归属由服务端确定，写入与 user_preferences、profile_mutations 同事务。迁移将现行有效值作为基线事件，不伪造既往历史；明确清除保留历史事件及 tombstone 顺序。旧代码可忽略新表，但旧代码运行期间不会记录事件，回滚再升级必须重建基线或迁移前备份；禁止直接在生产恢复旧库。彻底删除及备份保留策略待实现。

【拟议】conversation_summaries 持久化带 source range 和 revision 的滚动摘要；memory_index 历史检索索引；统一 task_memory 以 Run/资源版本为权威。当前只做有界即时主题摘录，不冒充持久化摘要或向量索引。

## 4. Agent 与工作流

![04 历史存储与上下文装配（1000轮）](../images/architecture/memory-v1/04-window.svg)

### 4.1 历史会话归档与热点缓存（MEM-CTX-02）

【拟议，2026-12-13 补充】上图按对话中确认的 1000 轮时间轴原布局复刻：灰色为持久化历史、浅蓝为摘要覆盖、深蓝为活跃窗口，下方为 LRU 热点缓存与最终 Model Context。色块仅示意逻辑范围，不代表固定轮数或物理迁移，完整历史包括摘要覆盖和活跃窗口中的消息。

- 原始历史完整存档，窗口裁剪、LRU 淘汰和摘要更新均不删除原始消息。
- 近期完整问答按 Token 预算选取；早期摘要可重建；按需查询相关历史。第1000轮询问第一轮时按会话 ID 和消息顺序精确查询原话，不依赖摘要或向量猜测。
- LRU + TTL 仅用于可重建的热点缓存（例如历史检索、简历解析），不用于淘汰当前偏好或原始历史。
- 当前阶段继续使用 SQLite + WAL；后续完善会话内序号、创建时间、Token 估算和组合索引 (session_id, sequence_no)，通过游标分页避免大 OFFSET。实际瓶颈出现后再评估 PostgreSQL、Redis、对象存储；不按用户分表。
- 偏好事件合并后可增加带事件序号的状态快照（Compaction），保证迟到事件不被错误丢弃；原始历史仍保留，避免每次全量重放。

【现状】已有同会话的预算窗口、即时主题摘录、第一轮精确查询；持久化滚动摘要、LRU、组合索引增强、事件快照与历史语义召回尚未全部实现，本次仅更新文档及图稿。

![05 记忆写入](../images/architecture/memory-v1/05-extraction.svg)

| 节点 | 输入 | 输出及下一步 |
|---|---|---|
| Harness / Router | 已鉴权原话、Tag、附件 | 既有确定性路由与语义冲突检查 |
| Context Orchestrator | 业务类型、当前会话/任务 | 当前实现按既有 task_context/附件/普通对话分支装配；全业务统一需求契约拟议 |
| History Window | 同会话早于本轮的完成消息 | 最多1000条查询，分 run 成组，按输入预算选择近期完整问答；可选历史主题摘录最多6条，每条120字符，不当当前事实 |
| Memory Analyzer | 当前用户原话 | 确定性明确命令快速路径；否则无附件自由对话使用模型 JSON，不执行 SQL |
| Memory Resolver | key, operation, value, quote | 精确逐字证据、类型、字段验证；不确定/无有效操作返回空，临时要求不写 |
| Write Guard | 同会话归属、消息序号、有效 generation | 顺序重放，事务更新，幂等，失败不宣称已保存 |
| Resume Graph | 原始选区、Tag、候选、事实 | 原文相同的失败候选不再作为重试参考；从原文重新构思；真实输出存授权诊断 |
| Layout | 已验收候选与锚点 | 程序排版核验；不改变真实 PDF 事实 |

模型提取最多768输出 tokens，普通对话512，简历生成8192、评价1536；budget_messages 保守字节估算（非真实 tokenizer），输入+输出预留+margin不超配置容量，旧字节门禁继续有效。首轮原文回顾直接查询。未实现任意历史语义召回、持久化摘要刷新以及跨业务统一 Context Orchestrator；不新增向量库。

![06 并发](../images/architecture/memory-v1/06-concurrency.svg)

单值晚到拒绝；集合事件按提交序号重放，最新清除/整体替换之前事件不得生效。事务失败回滚，不让模型直接写库。当前集合上限8，超出返回422；多次操作同一字段每条消息只接受一个操作。语义提取受控证据不能证明模型理解正确，用户高价值或歧义操作确认机制待评审。

![07 优先级](../images/architecture/memory-v1/07-context-priority.svg)

P0系统约束 > P1本轮指令 > P2任务/绑定资源 > P3当前有效偏好 > P4近期窗口 > P5摘要/召回 > P6可选资料。此顺序用于指令冲突与裁剪，不允许编造事实。Checkpoint 只恢复执行，不代替业务资源版本。

## 5. Harness
| 需求 ID | 用例 ID / 入口 | 断言 |
|---|---|---|
| MEM-STATE-01 | MEM-STATE-01 / test_memory_engine.py | 异步追加顺序、清除防复活、集合删除 |
| MEM-SEM-03 | test_classifier_requires_exact_quote_and_scope | 模型提取只接受白名单及原文引用 |
| MEM-CTX-02 | test_complete_turn_budget | 窗口不保留孤立半轮 |
| MEM-RES-04 | test_rewrite.py / RES-CHAIN-09 | 相同候选重试不送失败旧稿；候选替换/撤销 |
| MEM-RES-04 | rewriteDiff.test.ts | 混合空白与真实改写仅标记真实字符 |
| OWN-01 | test_accounts.py | 现有账号隔离、幂等、版本、迁移 |

真实模型、任意语义历史召回、摘要失效、彻底遗忘、并发跨会话 E2E 尚待完整评测。

## 6. 依赖及开发优先级

![08 研发优先级](../images/architecture/memory-v1/08-roadmap.svg)

建议投入25%长期记忆、25%公共 Context、20%短期窗口摘要、15%冲突并发、10%历史混合召回、5%用户可视化与验收。首轮实现为上述最小链路：profiles/memory_engine/chat/chat_runtime、011.sql、rewrite 与前端 Diff、验收目录；其他业务图和向量库暂不变。下一阶段先完成持久化摘要及语义回顾、跨业务 context requirements，确认删除与索引生命周期再引入检索引擎。

### 实际执行记录
- python -m unittest discover -s tests -p test_memory_engine.py -v：3/3。
- test_rewrite.py：46/46；test_accounts.py：12/12（含100轮首条原话及跨账号拒绝）；test_chat_runtime.py：11/11；test_upload.py：4/4。
- python -m unittest discover -s tests -v：101项，100通过，1失败（既有 test_general_override_preserves_other_requirements_and_trace，精简表述旧文案断言，前一版已复现）。
- npm run check：生产构建、TS类型检查、7项前端测试通过。
- 8张 SVG XML 解析通过；本次未运行真实 Chromium UI 验收。
- 模型密钥未配置，语义提取测试使用受控响应；不代表真实 DeepSeek 改写质量达标。真实样本连续10次评测尚未完成。

## 7. 历史治理实施二期（MEM-STORAGE-01 / MEM-CACHE-01 / MEM-SUMMARY-01 / MEM-SNAPSHOT-01）

基线 workspace-integration@98715c710967b66c2a2e564e1664268b637301e5。保留第4.1节确认图，不改业务 UI 或简历 Agent。本文此前拟议内容以本节实施范围为准。

- SQLite v12：messages 增加 sequence_no（历史按原 rowid 回填，新消息由触发器分配会话递增序号）、created_at（历史未知留 NULL，不伪造时间，新消息 UTC 秒）、会话/序号唯一索引与 run/序号索引。新增 conversation_summaries、memory_snapshots；原始数据无删除。事件重置部分索引。当前不增加消息 Token 字段：仍按 UTF-8 保守估算。
- GET /api/chat/{session_id}/history?before=可选正整数&limit=30：Cookie 会话归属校验，1–100；返回 items（按序号升序，每项 id/sequence_no/created_at/role/text/run_id）、next_before（有更早数据才返回）。越权404，无效参数422；旧 /messages 完全兼容，前端本轮不切换分页接口。
- memory/cache.py：有锁有界 LRU 容量256、TTL300秒，返回副本；当前接入结构化偏好的 JSON 解码缓存，键含用户、字段、revision 与数据库原值；每次读仍查询权威状态，事务回滚也不会命中错误版本。摘要、简历解析、检索结果缓存暂未接入，不声称已缓存整个历史。
- memory/summary.py：后台最多一个维护任务，聊天完成后调度；保留近期约8192 UTF-8 字节（非真实 token 数），旧完整轮次累计4096估算字节或20轮触发；每批最多400消息/12000字节，输出2048模型 tokens，并受当前对话输入预算1/4约束。无模型凭据或失败保留旧摘要，下一次成功聊天再尝试；不阻塞 SSE。摘要写入要求源批次和 revision 仍与生成前相同；暂停任务和跨越边界的完整 run 不压缩。单个超大旧轮次分片及持久后台队列待定。
- conversation_summaries：session_id 主键、through_seq 正整数、revision 正整数、body TEXT、updated_at UTC秒。FK sessions CASCADE，按会话读取；摘要是历史参考，不作为当前个人事实。当前输入预算不足时退回未摘要的近期原文。
- memory/snapshot.py：memory_snapshots (user_id,preference_key) 主键，through_seq 正整数、value_json 可空、source_message_id 可空 FK。集合增删达到100个尾部事件后尝试快照；只有所有较早可写任务已终结（排除本事务正在写的当前消息）才推进水位；旧事件保留，读当前值不用重放，写入仅重放快照之后事件。快照与偏好更新事务一致。
- context/orchestrator.py：普通问答根据当前会话与序号装配摘要及近期完整对话，附件与面试计划保持现有按需契约，简历 rewrite Context 仍独立。精确首轮查询使用序号。全文/语义历史召回、跨业务统一需求契约、真实 tokenizer、彻底遗忘与归档删除策略仍待后续。
- 迁移回滚：旧代码可读原消息但不维护新结构；不要直接在新数据上回退后再升级，需先备份库并制定重建索引、摘要和快照的策略。禁止删除原始事件。

验收入口 MEM-STORAGE-01（test_memory_storage.py），覆盖 LRU/TTL/副本/失效、游标分页与会话隔离、摘要前缀及历史不删除、暂停任务阻止快照。账号验收补充历史分页的归属检查。真实模型摘要质量需另行验证。

实测：MEM-STORAGE-01 4/4；后端全量105项104通过、1项既有 JD 文案断言失败（test_general_override_preserves_other_requirements_and_trace）；账号专项12/12（含新分页归属断言）。未改前端；未配置真实模型凭据，后台摘要规划已测，模型实际生成及质量未验证。此次无数据库生产迁移。

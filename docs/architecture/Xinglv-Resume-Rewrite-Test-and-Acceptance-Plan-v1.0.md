# 行履简历改写测试与业务验收规范

> 版本：v1.0  
> 状态：测试计划，尚未执行  
> 对应路线图：Xinglv-Resume-Rewrite-Implementation-Roadmap-v1.0.md  
> 测试原则：验证真实业务规则，不验证“程序没有抛异常”这一最低标准。

## 1. 测试分层与责任

| 层级 | 目标 | 依赖 | 运行频率 |
|---|---|---|---|
| T0 静态检查 | 语法、类型、构建 | 无真实模型 | 每次 PR |
| T1 单元测试 | 纯函数、解析、验证、状态机 | Mock 外部服务 | 每次 PR |
| T2 集成测试 | API、SQLite 事务、Run / Suggestion / Apply | 测试数据库 | 每次 PR |
| T3 浏览器 E2E | 用户实际操作闭环 | 测试后端、固定文件 | 每次 PR 或 nightly |
| T4 真实模型测试 | Provider、模型输出、Prompt 质量 | 独立测试 Key | 手动 / nightly |
| T5 真实简历样本验收 | PDF 解析、Chunk、事实保护、视觉定位 | 脱敏 Fixture + 人工标注 | 每个解析逻辑变更 |

Mock 测试证明程序对已知响应的处理正确；它不能证明真实模型服务可用或模型改写质量合格。真实模型测试不能取代确定性单测。

## 2. 测试数据集

每份测试文件都应保存 fixture_id、文件 SHA-256、文件类型、页数、来源说明、标注版本和预期输出版本。

| Fixture ID | 内容 | 必测业务问题 |
|---|---|---|
| RESUME-EMP-01 | 单页、多家公司工作经历 | 公司 / 职位 / 日期边界 |
| RESUME-EMP-02 | 同一公司经历跨两页，续页无重复公司标题 | 跨页续接与独立 Segment |
| RESUME-EMP-03 | 新公司从下一页开始 | 不能把新公司并入上一家公司 |
| RESUME-PROJ-01 | 多项目、项目标题和成果混排 | 项目 Chunk 边界 |
| RESUME-PROJ-02 | 单个项目跨页 | 项目 Logical Chunk 与 Page Segment |
| RESUME-EDU-01 | 两条教育经历 | 学校、学历、专业、时间分组 |
| RESUME-SKILL-01 | 个人优势 / 技能列表 | 无固定实体字段的分组 |
| RESUME-UNTAGGED-01 | 无明确标题的连续文本 | 未分类内容保留，不丢失 |
| RESUME-DOCX-01 | DOCX 导入 | 文本读取和资源引用 |
| RESUME-TXT-01 | TXT / Markdown 导入 | 文本结构与编码 |
| RESUME-PDF-IMG-01 | 图片型或部分图片型 PDF | OCR 能力边界与不可读取内容状态 |

Fixture 中的个人信息必须脱敏或使用合成数据。人工标注应由业务负责人确认，不能由当前解析器自动生成后直接作为“标准答案”。

## 3. Phase 0：基线复现用例

- [ ] 运行 `python -m compileall backend`。
- [ ] 运行后端全部单元测试。
- [ ] 运行前端 typecheck、build、全部测试。
- [ ] 运行当前 CI workflow 并保存 Job 日志。
- [ ] 对每一个失败用例记录实际输入、实际输出、预期业务规则和代码路径。
- [ ] 确认 CI 与本地 Python / Node 版本一致或记录差异。
- [ ] 对数据库测试使用隔离临时库，不复用开发者真实数据库。

已知基线缺陷（来自 2026-12-04 已检查的 workflow run 47320637566；必须重新运行确认是否仍存在）：

| 已知现象 | 业务影响 | 回归要求 |
|---|---|---|
| 未配置模型时返回 MODEL_FAILED，而测试预期 MODEL_UNCONFIGURED | 用户无法区分配置错误和模型故障 | 配置缺失必须稳定返回配置错误 |
| 跨页工作经历切片带入了不属于该 Segment 的雇主标题 | 选择区域与业务内容不一致 | Segment 文本和 Chunk 归属符合人工标注 |
| 跨页项目切片带入项目标题，导致测试预期内容不匹配 | 页面切片边界与业务逻辑不清 | 明确标题属于哪个视觉 Segment、哪个逻辑 Chunk |
| 教育经历分组数量为 0 | 教育模块无法被正确选择和改写 | 每条教育经历可独立解析或明确组合 |
| 个人优势分组混入“项目：甲”标题 | 不同业务类型混淆 | 个人优势和项目分组必须独立 |
| 还有 1 项错误未在摘要中呈现根因 | 未知 | 获取完整 traceback 后登记 |

注意：表中“测试预期”不自动等于最终业务规则。若断言与人工标注冲突，先由业务负责人确认，再同时修订实现和测试；禁止单方面修改断言迎合当前代码。

## 4. Phase 1：模型网关与输出契约测试

### 4.1 配置和传输

- [ ] 缺少 API Key：返回 MODEL_UNCONFIGURED，模型服务不被调用。
- [ ] Base URL 不合法：返回 MODEL_CONFIG_INVALID。
- [ ] Model 名为空：返回 MODEL_CONFIG_INVALID。
- [ ] 401 / 403：返回 MODEL_AUTH_FAILED。
- [ ] 429：返回 MODEL_RATE_LIMITED，保留 Retry-After（若上游提供）。
- [ ] 5xx：返回 MODEL_UNAVAILABLE。
- [ ] 连接超时：返回 MODEL_TIMEOUT 或明确的 CONNECT_TIMEOUT 子码。
- [ ] 读取超时：返回 MODEL_TIMEOUT。
- [ ] DNS / 网络错误：返回 MODEL_NETWORK_ERROR。
- [ ] 非 JSON 上游响应：返回 MODEL_RESPONSE_INVALID。
- [ ] choices 缺失 / message 缺失 / content 类型不符：返回 MODEL_RESPONSE_INVALID。
- [ ] content 为空：返回 MODEL_RESPONSE_EMPTY。
- [ ] 正常响应：保存 model、finish_reason、usage（如果供应商返回）和耗时。
- [ ] 日志不得出现 API Key、Authorization、Cookie 或完整简历正文。

### 4.2 Candidate 结构

针对当前 Candidate v1 契约至少测试：

- [ ] 完整合法 JSON。
- [ ] 空 text。
- [ ] evidence 缺失。
- [ ] evidence 为空数组。
- [ ] evidence 项为空字符串。
- [ ] evidence 不存在于原文。
- [ ] evidence 仅有部分相似但并非逐字子串。
- [ ] concerns 类型错误。
- [ ] text / evidence / concerns 类型错误。
- [ ] 缺少必填字段。
- [ ] 未知字段。
- [ ] JSON 前后有解释性文字。
- [ ] Markdown code fence 包裹 JSON。
- [ ] 截断 JSON。
- [ ] 多个 JSON 对象。
- [ ] 输出超过最大字段长度。

**判定**：只接受当前明确版本契约允许的格式。不要自动剥离围栏、提取第一个 JSON 或猜字段；如果要支持某种格式，必须先升级输出契约并增加独立测试。

### 4.3 重试与 Attempt

- [ ] 仅允许配置白名单内的瞬态错误重试。
- [ ] 鉴权、配置、Schema、Evidence 和业务事实错误不自动重试。
- [ ] 每次尝试有不同 attempt_id / attempt_no。
- [ ] retry 次数不超过 Run Policy。
- [ ] 记录每次尝试的开始、结束、错误码和耗时。
- [ ] 超出预算后进入明确失败状态。
- [ ] 取消后不再发起新尝试。
- [ ] 同一个 Run 的失败尝试不得被后续成功结果覆盖掉审计记录。

## 5. Phase 2：PDF 解析与业务结构测试

### 5.1 Block 完整性

- [ ] 每个输入文本块都能追溯至原始文件。
- [ ] 阅读顺序稳定。
- [ ] 页码正确。
- [ ] bbox 若可用，坐标与实际页面一致。
- [ ] 无法读取的页面有明确状态和原因。
- [ ] 不允许无日志地丢弃 Block。

### 5.2 Chunk / Segment 关系

- [ ] 一个 Chunk 可包含多个 Segment。
- [ ] Segment 必须属于一个且仅一个 Chunk，或明确为 unclassified。
- [ ] 跨页同一工作经历保持同一个 logical_id。
- [ ] 新雇主标题开始新 Chunk。
- [ ] 跨页项目续接不创建虚假的新项目。
- [ ] 新项目标题不能并入上一项目。
- [ ] 学校和学历条目不会被误识别为项目。
- [ ] 技能 / 个人优势不会被错误并入工作经历。
- [ ] 任何无法判定的 Block 都保留并标记原因。
- [ ] Chunk / Segment 输出与人工标注逐项比较，不只比较数量。

### 5.3 关键不变量

对每个 fixture：

`input_blocks = assigned_blocks + explicitly_unclassified_blocks`

不允许存在静默丢弃的 Block。对每个 Chunk / Segment，输出来源 Block ID 必须可追踪且不能重复归属到互斥业务单元。

## 6. Phase 3：证据和事实正确性测试

- [ ] 改写不得增加原文不存在的数字、百分比、金额、人数、时间。
- [ ] 不得把“参与”改为“主导”，除非原文证据支持。
- [ ] 不得把“协助”改为“负责 / 牵头”。
- [ ] 不得把技术接触改成架构设计或专家级掌握。
- [ ] 不得把团队成果表述为个人独立成果。
- [ ] 不得将 JD 中的技术、职责或指标写成用户已具备的经历。
- [ ] 每个事实性主张都有证据定位或 NEEDS_HUMAN_VERIFICATION 状态。
- [ ] Evidence 指向正确 source_id、version、block_id 和文本范围。
- [ ] 原文版本变更后，旧 Evidence 不得继续用于新版本。
- [ ] 验证失败时不创建可 Apply 的 Suggestion。

建议指标：
- 结构合规率：合法结构响应 / 所有有效模型响应。
- Evidence 定位准确率：正确回指证据 / 所有证据引用。
- 无依据事实率：无证据事实主张 / 所有事实主张。
- 目标范围准确率：正确修改目标 / 所有 Apply。
- 非目标内容变更率：Apply 后发生变化的非目标块 / 所有非目标块。

**硬门槛**：关键事实无依据新增数必须为 0；非目标内容变化数必须为 0。

## 7. Phase 4：Suggestion 与交互测试

- [ ] Suggestion 只在验证通过后发布。
- [ ] needs_review 与 succeeded / failed 状态语义明确。
- [ ] UI 展示原文、建议、修改说明、证据、风险。
- [ ] 用户继续调整时保留 parent_suggestion 和来源版本。
- [ ] 补充 JD 后生成新的 generation，前一轮记录仍可追溯。
- [ ] 选择通用优化时不把 JD 内容注入事实依据。
- [ ] Cancel 后不能继续发布候选。
- [ ] 页面刷新后可以通过 Run 查询恢复当前状态。
- [ ] UI 操作按钮与后端允许动作一致。
- [ ] 所有失败都显示可读原因和 Run ID。

## 8. Phase 5：Apply / Undo / 版本测试

- [ ] 用户未确认时不能写入简历。
- [ ] Apply 前 source_version 一致。
- [ ] Apply 前目标 Chunk / Segment hash 一致。
- [ ] Apply 只改变授权目标。
- [ ] 非目标内容逐块 hash 完全一致。
- [ ] Apply 成功后新版本可从 API 重新读取。
- [ ] 原始文件 hash 完全一致。
- [ ] 同一个 Idempotency-Key + 同一请求重复提交只产生一个业务结果。
- [ ] 同一个 Idempotency-Key + 不同请求返回冲突。
- [ ] 并发 Apply 只有一个成功，另一个收到 VERSION_CONFLICT。
- [ ] Undo 创建新版本，历史版本仍然可查询。
- [ ] 进程重启后版本和 Suggestion 状态一致。
- [ ] 预览重建结果与持久化版本一致。

## 9. Phase 6：Runtime、事件和恢复测试

- [ ] Run 状态转换符合状态机。
- [ ] Node 不直接设置 Run 终态。
- [ ] 事件与业务状态在同一事务中提交。
- [ ] Outbox 发布失败后可继续发布，不丢事件。
- [ ] SSE 事件 sequence 单调递增。
- [ ] Last-Event-ID 断线续传无关键事件丢失。
- [ ] 客户端重连不会重复执行命令。
- [ ] Worker / 服务重启后恢复规则可验证。
- [ ] 取消、暂停、等待输入、恢复的状态和 UI 一致。
- [ ] 副作用不确定时不盲目重放。
- [ ] 每个事件可关联 run_id、trace_id、task_id、attempt_id 和 node_execution_id（适用时）。

## 10. Phase 7：端到端业务场景

### E2E-01：正常改写并确认

上传固定简历 -> 打开 PDF -> 选择一个工作经历 Segment -> 解析父 Chunk -> 输入通用改写指令 -> 模型生成 -> 验证通过 -> 展示 Suggestion -> 用户确认 -> 新版本写入 -> 重新读取 -> PDF 预览同步。

验收：
- 用户选择的目标正确。
- 模型上下文包含必要父级信息。
- 新版本只修改目标 Chunk。
- 原始文件不变。
- Run 终态成功，完整事件可追踪。

### E2E-02：岗位 JD 定向改写

选择工作经历 -> 输入明确 JD -> 意图识别为 targeted -> JD 被单独保存为岗位上下文 -> 模型按岗位相关性调整表达 -> 所有事实仍回指原文。

验收：JD 不成为个人事实证据。

### E2E-03：模型鉴权失败

模型返回 401 -> Gateway 产生 MODEL_AUTH_FAILED -> Run 失败 -> UI 展示鉴权问题 -> 不生成 Suggestion -> 诊断可定位 Model Attempt。

验收：不把错误显示为“改写完成”，不执行伪成功路径。

### E2E-04：结构化输出失败

模型返回非法 JSON -> OUTPUT_PARSE_FAILED -> 保留失败 Attempt -> 不发布 Suggestion -> 用户可以明确选择重新生成（若产品支持）。

验收：没有静默格式修复和自动降级。

### E2E-05：证据失败

模型返回不存在于原文的 Evidence -> EVIDENCE_INVALID -> 不允许 Apply -> 诊断指出失败的证据条目。

验收：没有跳过 Evidence 校验。

### E2E-06：源版本并发变化

模型生成期间用户修改了简历 -> 当前 Run 再次校验版本 -> VERSION_CONFLICT -> 不发布旧版本 Suggestion 或不允许 Apply（依业务状态定义）。

验收：不能覆盖用户新内容。

### E2E-07：跨页工作经历

选择第一页工作经历的 Segment -> 上下文加载完整跨页 Chunk -> Suggestion 只绑定指定业务目标 -> 预览显示每页独立 Segment。

验收：页面选择与业务上下文同时正确。

### E2E-08：撤回与 Undo

生成 Suggestion -> 撤回 Suggestion -> 确认未写入；另一路完成 Apply -> Undo -> 新恢复版本产生。

验收：撤回建议和恢复已保存版本是两个不同业务动作。

## 11. CI 门禁与真实模型门禁

### 每次提交必须通过

- Python compile。
- 后端 unit tests。
- 后端 integration tests。
- 前端 typecheck。
- 前端 build。
- 前端 unit / browser tests。
- PDF Fixture 回归。
- API 契约测试。

任何必需 job 失败，PR 不得标记为通过。

### 独立真实模型门禁

每次真实模型测试记录：
- provider / model。
- model 参数（temperature 等，若适用）。
- prompt_template_version。
- output_schema_version。
- fixture_id。
- source_context_hash。
- run_id / trace_id。
- latency / usage。
- 结构验证结果。
- Evidence 验证结果。
- 人工质量评分。

真实模型质量不能只靠“HTTP 200”判定。

## 12. 测试报告模板

```text
Test Run ID：
Commit SHA：
环境：
模型 / Provider：
Prompt Version：
Fixture Set Version：

层级：T0 / T1 / T2 / T3 / T4 / T5
执行命令：
总数：
通过：
失败：
错误：
跳过：

业务规则：
预期结果：
实际结果：
Run ID / Trace ID：
失败节点：
根因：
回归测试位置：

结构合规率：
Evidence 定位准确率：
无依据事实率：
目标范围准确率：
非目标内容变更率：

结论：PASS / FAIL / BLOCKED
```

## 13. 最终验收红线

1. 无依据新增关键事实：0。
2. Apply 后非目标内容变化：0。
3. 原始上传文件被改写：0。
4. 无诊断信息的模型失败：0。
5. 通过吞异常、默认值或静默降级制造的成功：0。
6. 未经用户确认的简历持久化写入：0。
7. 未经验证的测试通过结论：0。

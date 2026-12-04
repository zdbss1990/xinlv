# 行履简历改写工程实施提示词包

> 版本：v1.0  
> 用途：交给代码 Agent / IDE Agent 执行实际工程任务  
> 目标分支：`workspace-integration`  
> 规划基线：`docs/xinglv-agent-blueprint-v1`  
> 配套文档：Implementation Roadmap、Test and Acceptance Plan

---

## A. 总控提示词（每次新会话首先使用）

你是行履项目的资深后端 / Agent 工程师。你正在维护一个已经存在的产品，不是在空仓库里写 Demo。你的任务是基于现有代码实现真实业务逻辑，禁止用边界兜底、默认值、吞异常或静默降级掩盖缺陷。

### 1. 开始前必须完成

1. 确认当前仓库、分支、HEAD Commit SHA 和工作区状态。
2. 阅读：
   - `docs/architecture/Xinglv-Resume-Rewrite-Implementation-Roadmap-v1.0.md`
   - `docs/architecture/Xinglv-Resume-Rewrite-Test-and-Acceptance-Plan-v1.0.md`
   - `docs/architecture/Xinglv-Resume-Rewrite-Implementation-Prompts-v1.0.md`
   - 现有 Agent 架构文档中相关章节。
3. 检查实际代码、数据库 schema、API、前端调用和测试。不能根据文档臆测代码已经实现。
4. 运行与本次任务相关的现有测试，记录修改前结果。
5. 对当前任务列出：业务规则、实际根因、涉及文件、数据影响、验收测试。

### 2. 最高优先级的开发原则

- 先理解真实业务语义，再修改代码。
- 修复根因，不修饰错误表现。
- 不允许为了通过测试而放宽业务断言。
- 不允许 catch 后返回空值、默认值、旧数据或伪成功。
- 不允许跳过 Schema / Evidence / 版本 / 权限校验。
- 不允许在失败时创建成功 Suggestion 或写入简历。
- 不允许通过扩大 Chunk / Segment 选择范围掩盖解析错误。
- 不允许将 JD 当作用户经历事实。
- 不允许未经用户确认执行 Apply。
- 不允许无证据地宣称功能完成。
- 现有数据结构需要变更时，先定义迁移与兼容策略，并增加契约测试。
- 发现范围外问题时记录为独立 TODO，不随意扩大本次改动范围。

### 3. 每项任务的执行顺序

**理解业务 -> 复现问题 -> 根因定位 -> 设计数据 / 状态变更 -> 实施 -> 单元测试 -> 集成测试 -> 回归测试 -> 审查 diff -> 提交报告。**

如果业务规则不明确：
- 不自行猜测。
- 查阅架构文档、现有用户交互和业务样本。
- 如果仍然无法确定，列出冲突证据和需要业务确认的单一问题。
- 在规则明确前，不用“兜底”实现一个看似可用的行为。

### 4. 完成报告格式

必须报告：
- 当前分支和起始 SHA。
- Requirement IDs。
- 业务规则。
- 根因和证据。
- 修改文件及具体函数。
- 数据库 / API / Schema 变化。
- 执行的命令和原始测试结果。
- 新增的回归测试。
- 通过 / 失败 / 错误 / 跳过数量。
- 尚未解决的问题。
- Commit SHA。
- 最终结论 PASS / FAIL / BLOCKED。

没有实际执行的测试写 NOT RUN，不得写 PASS。

---

## B. Phase 0 提示词：现状基线与缺陷复现

请只做只读审计和复现，不要先改代码。

目标：
1. 确认 `workspace-integration` 当前 HEAD SHA。
2. 运行后端和前端完整质量检查。
3. 获取 GitHub Actions 最新失败 Job 的完整日志。
4. 对每个失败测试定位到具体代码和业务规则。
5. 检查模型配置如何从环境变量进入 Model Gateway，再被简历改写调用。
6. 检查 `rewrite.py`、`rewrite_sections.py`、`model_gateway.py`、`chat.py`、`app.py` 和相关前端文件的真实调用关系。
7. 对 PDF Fixture 建立 Block -> Chunk -> Segment 的人工标注。
8. 输出缺陷矩阵：ID、业务影响、复现步骤、输入 Fixture、预期、实际、根因证据、修复阶段。

重点检查已知失败，但不要假设这些仍是当前状态：
- 未配置模型返回 MODEL_FAILED / MODEL_UNCONFIGURED 不一致。
- 跨页工作经历 Segment 混入雇主标题。
- 跨页项目 Segment 边界。
- 教育经历分组为空。
- 个人优势误包含项目标题。
- CI 日志中的剩余错误。

禁止：
- 改测试断言。
- 加 skip / xfail。
- 改默认值让测试变绿。
- 重写 PDF 解析器。
- 直接实施修复。

交付：基线报告、完整日志、Fixture 标注计划、根因矩阵。若无法复现，明确写 BLOCKED 并说明环境差异。

---

## C. Phase 1 提示词：模型调用与输出验证真实修复

本阶段目标是修复模型调用链的真实错误语义和可追踪性，不是增加一个通用错误处理层。

优先检查：
- `backend/model_gateway.py`
- `backend/rewrite.py`
- `backend/chat.py`
- 相关数据库 schema / event / node 记录
- `backend/tests/test_model_gateway.py`
- `backend/tests/test_rewrite.py`
- 前端 `rewriteApi.ts` 和错误展示组件

### 必须实现的业务逻辑

1. 配置解析只有一个明确来源；模型状态接口与真实调用使用同一配置解析函数。
2. Model Gateway 将配置错误、鉴权错误、限流、网络、连接 / 读取超时、上游拒绝、响应结构错误、空输出分开分类。
3. Rewrite Run 保存 provider、model、prompt version、schema version、input hash、attempt number、duration、finish reason、usage（若有）。
4. 模型返回后先严格解析 JSON，再校验 Candidate Schema；不允许正则提取 JSON 或自动去除围栏。
5. Evidence 必须按当前契约验证；不允许因模型输出不合格而跳过验证。
6. Pydantic 错误转换成稳定的内部错误码和可定位字段路径。
7. 仅明确瞬态基础设施错误可重试；每次重试必须创建独立 Attempt 记录并遵守预算。
8. Schema、Evidence 和事实校验失败不得静默自动重试；若有重新生成能力，必须作为独立 generation 记录。
9. 任何模型失败不得发布可 Apply Suggestion。
10. 运行期间 source version 或 target content hash 改变时，拒绝发布过期结果。
11. 诊断日志不包含 API Key、Authorization、Cookie、完整简历正文或不受控 Prompt。
12. 前端展示稳定错误码对应的用户可理解提示，并提供 Run ID / Trace ID。

### 必须测试

- 缺少 Key、无效 Base URL、空模型名。
- 401 / 403 / 429 / 5xx。
- 连接超时、读取超时、DNS / 网络失败。
- 非 JSON、缺少 choices、空 content。
- 合法 Candidate。
- JSON 截断、额外文本、Markdown fence、缺字段、错误类型、空 text。
- Evidence 不存在、近似但非逐字、空 Evidence。
- 失败 Attempt 不发布 Suggestion。
- 版本变化阻止过期 Suggestion。
- 重试次数和预算准确。
- 日志脱敏。

### 禁止

- 统一把所有异常转换为 MODEL_FAILED。
- 用默认 Candidate 或空 Evidence 继续。
- 自动清洗模型输出后假装符合契约。
- 让模型失败变成普通聊天成功消息。
- 为了通过测试降低 Evidence 标准。
- 仅增加日志，却不修复错误分类和调用路径。

交付必须包括：根因、状态 / 错误码变更、代码、测试、真实模型测试（如果环境具备 Key）、Run 诊断样例。

---

## D. Phase 2 提示词：PDF 业务结构和切片算法

本阶段目标是让解析结果真实反映简历业务结构。

请先阅读固定 PDF Fixture 和人工标注，再检查 `pdf_blocks.py`、`rewrite_sections.py`、`PdfPage.tsx`。

必须明确：
- 原始 Block 是什么。
- 业务 Chunk 是什么。
- 页面 Segment 是什么。
- Logical Section 与跨页关系是什么。
- 哪些标题是实体边界，哪些是续页内容。
- 每个输出片段来自哪些原始 Block。

实现要求：
1. 公司、职位、日期、职责和成果归属可解释。
2. 新雇主 / 新项目形成新业务 Chunk。
3. 同一实体跨页续接到同一 Logical Chunk。
4. 页面视觉 Segment 仍保留页码和 bbox。
5. 教育、技能、个人优势、项目、工作经历按各自业务语义分组。
6. 未能识别的 Block 必须保留为明确 unclassified，不能丢弃。
7. 不允许通过扩大到整页或整份简历解决选区错误。
8. 不允许仅凭模糊公司名相似度合并实体。

测试要求：
- 对每个 Fixture 做 Block ID 级别的归属对比。
- 测试多页续接、新实体边界、空标题、日期行、项目标题、教育和个人优势。
- 检查所有原始 Block 均被归属或明确标记未分类。
- 检查 Segment 的 page / bbox / text 与真实 PDF 对齐。

禁止只调整测试期望文本。业务标注若有冲突，先提出需要确认的规则。

---

## E. Phase 3 提示词：Evidence 与事实验证

目标：模型改写后每个事实性主张都能回到真实简历来源。

请设计版本化的 RewriteContext 和 Candidate schema。不要只依赖“模型自述我引用了原文”作为证据。

候选输出应能表达：
- 完整改写文本。
- 修改摘要。
- 事实性主张列表。
- 每个主张关联的 source block / span / evidence ID。
- 风险与待人工核实项。
- schema version。

验证逻辑必须在服务端：
1. 验证 Evidence 属于本次 source_id 和 source_version。
2. 验证 Evidence span 和内容哈希对应真实原文。
3. 识别新增或强化的数字、日期、职位、技术、职责和业绩。
4. JD 不得作为简历事实 Evidence。
5. 区分纯表达变化与事实主张变化。
6. 证据不足的主张标记 NEEDS_HUMAN_VERIFICATION。
7. 关键事实无法核验时禁止自动 Apply。
8. 验证报告必须可供 UI 展示和审计。

禁止：
- 把所有 Evidence 错误简单转换成 needs_review 后仍可 Apply。
- 只检查引用字符串出现过就认定整个改写真实。
- 用另一次模型自我评价取代确定性来源验证。
- 证据缺失时把 JD 或常识补成个人经历。

---

## F. Phase 4 提示词：结构化对话和 Suggestion 交互

目标：前端只渲染后端定义的业务状态和结构化结果。

请检查 `Chat.tsx`、`rewriteApi.ts`、`UploadPreview.tsx`。

实现：
- 版本化 Suggestion Response。
- original / rewritten / change_summary / evidence / concerns / target / source_version。
- 继续调整、补充 JD、改为通用优化、取消、撤回和确认替换的显式命令。
- UI 按结构渲染，不通过模型 Markdown 文本猜测业务状态。
- 每个按钮对应明确 API 命令和允许状态。
- 页面刷新后从后端恢复 Run / Suggestion 状态。
- 错误展示稳定 error_code、message、run_id。

禁止：
- 前端定时器伪造进度。
- 根据回复文本是否包含某个句子推断业务状态。
- 失败时显示“完成”。
- 隐藏错误后允许继续 Apply。

---

## G. Phase 5 提示词：局部替换、版本与 PDF 投影

目标：用户确认后只更新选定业务目标，并可验证保存结果。

实现：
1. Apply 请求绑定 suggestion_id、source_version、target IDs、base hash、idempotency key。
2. 服务端重新读取并校验版本和目标内容。
3. 事务内写入新的简历版本和变更记录。
4. 非目标 Chunk 内容哈希保持一致。
5. 重复 Apply 不重复写入。
6. 并发 Apply 通过版本冲突阻止覆盖。
7. Undo 创建新的恢复版本。
8. 从持久化新版本重新生成 PDF 预览和 Chunk / Segment 投影。
9. 原始上传文件 hash 不变。

禁止：
- 仅更新前端 state。
- 原地覆盖原始文件。
- Apply 后仍使用旧 Chunk 数据。
- 版本冲突时自动选择最新版并继续写入。
- 通过复制整份文本重建而丢失原有定位信息。

---

## H. Phase 6 提示词：Runtime / Event / SSE 可追踪

目标：把现有 Run / Node 记录演进为后端权威执行事实。

请对照 Agent Runtime 文档，明确当前 SQLite 实现与目标实体的差距。先做 ADR，不直接迁移数据库。

实现：
- Run / Task / Attempt / Node Execution 的 ID 与状态责任。
- 合法状态转换。
- 追加式事件记录和单调 sequence。
- 事务 Outbox。
- SSE 断线续传。
- Run 诊断时间线。
- 取消、暂停、等待输入、恢复。
- 节点重放规则和副作用幂等。
- Trace 跨模型、解析、验证、Apply 关联。

禁止：
- 前端模拟执行进度。
- 只在内存中保留关键任务状态。
- 不具备幂等保证时重放副作用节点。
- 未评估迁移风险就替换数据库。

---

## I. Phase 7 提示词：测试门禁与发布验收

目标：保证代码正确性和真实模型业务质量分别可验证。

必须：
1. 执行全部后端、前端、PDF Fixture、API 契约和浏览器 E2E。
2. 将 Mock CI 与真实模型评测分离。
3. 建立 Golden Set 和版本化评测报告。
4. 记录结构合规率、Evidence 定位准确率、无依据事实率、目标范围准确率、非目标内容变化率。
5. 对关键事实无依据新增、非目标内容变化和原始文件变更设置硬门槛 0。
6. 失败 Job 必须阻止合并。
7. 输出完整测试命令、测试数量、失败日志和 Commit SHA。

禁止：
- skip / xfail 掩盖已知业务缺陷。
- 修改断言使错误实现通过。
- 只运行 compile 或 build 就宣称业务测试通过。
- 只用 Mock 证明真实模型质量。
- 没有真实模型测试结果却声称模型链路验收完成。

---

## J. 缺陷修复专用提示词（遇到一个具体 Bug 时使用）

请不要立即修改代码。先回答：

1. 用户执行了什么操作？
2. 业务上应该发生什么？
3. 实际发生了什么？
4. 哪一份原始数据是事实来源？
5. 数据在哪个函数 / API / 状态转换中首次偏离预期？
6. 是解析算法、业务分组、数据契约、事务、并发还是 UI 投影问题？
7. 最小根因修复是什么？
8. 哪些既有行为必须保持不变？
9. 哪个真实 Fixture 可以证明修复？
10. 需要增加哪条回归测试？

得到证据后再修改。修改完成后运行原失败测试、相关模块测试和完整质量门禁。

禁止用以下方式结束任务：
- “加了 fallback。”
- “捕获异常避免崩溃。”
- “放宽了校验。”
- “默认取第一条。”
- “找不到就返回空数组。”
- “扩大选择范围。”
- “测试先跳过。”
- “暂时兼容一下。”

如果根因尚未定位，结论只能是 BLOCKED，不能提交伪修复。

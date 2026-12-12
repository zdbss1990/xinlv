# 行履首页入口设计

> 关联总体设计：[行履 Agent 总体架构 V1](Xinglv-Agent-Architecture-V1.md)。当前实施以模块已确认规格为准。

本文从产品操作讲到后端入口。凡标为 **拟议** 的字段、结果和流程均待实现。筛选控件改版单独交付，普通聊天请求暂沿用现有结构。

已验证 UI 基线 `fde04aa7e43af953b71698ae57d1874dc4adac8c`。用户体系契约和聊天接口按该版本核对。

**【现状】基线** `workspace-integration@228397643d0f58fa7dc886a74e85961ab38107c0`。本轮范围为首页输入、消息受理、确定性第一跳与冲突反馈契约。语义查验和上下文读取作为后续设计说明。

## 0. V4 四入口统一契约（HOME-TAG-04）

**【现状／本轮实现】基线** `workspace-integration@a84ba738fa41f1bb0d87eb6a377585322f69dfc5`。本节优先于下文所有历史设计及截图。取消独立「核对通勤」Tag，不再有对应新任务或语义候选。

| 入口 | ID | 用户目标 |
| --- | --- | --- |
| 岗位筛选 | job_search | 按地区、岗位、薪资、公司等寻找职位；可增加地图出发地、交通方式、单程上限 |
| 简历优化 | resume_optimize | 选择、上传或提供简历以进行优化 |
| 面试准备 | interview_prep | 围绕求职方向或岗位准备面试 |
| 自由对话 | free_chat | 开放式咨询 |

- 岗位筛选默认不启用通勤；开启后填写出发地（地图选点或手输）、出行方式、0–300 分钟上限。关闭不提交通勤字段，切换其他 Tag 不提交岗位字段。不自动更新长期偏好。
- API：POST /api/chat/{session}/messages?stream=true；现有 Cookie、会话授权和 Idempotency-Key 不变。只接受四个 Tag；旧 commute_check 请求及分流试跑返回 422；已过期的旧切换动作返回 409。缺出发地、方式或上限返回 422 INCOMPLETE_COMMUTE_FILTER。非当前业务条件返回 422 UNSUPPORTED_WORKSPACE_CONDITIONS。
- `conditions.origin`（string，1–200）、`origin_point`（可选 BD09LL lat/lng 数值）、`travel_mode`（transit/driving/cycling）、`commute_max_minutes`（0–300 整数）只用于当前 job_search 请求。目标地址不属于岗位筛选输入。区域仍是 city/region_codes。沿用运行节点 JSON，不新增表、不迁移数据。历史路线结果保留，启动时取消未完成的旧独立任务，旧确认动作失效。
- **【待定】** 真实招聘连接器和实际批量通勤能力未接；不输出假岗位或假路线。示例岗位没有可信办公地址，故不提供假查询按钮。后续先查询候选岗位，再由内部地图工具按真实办公地址核算；自由对话的地图 Tool 调用也尚未接入。地图地址搜索、逆向解析、路线工具及历史 RouteCard 保留。
- 验收：HOME-FIRST-HOP / HOME-ROUTE-PREVIEW / HOME-PANEL-RUN-BROWSER / 前端 check，验证四入口、旧 ID 拒绝、跨 Tag 条件隔离、0 分钟、地图选点、暂停恢复。真实地图与真实岗位未验证。
- [四入口现行 UI 截图](../images/ui-design/README.md#v4-四入口)。

**HOME-COMPOSER-02【本轮 UI】** 发送/生成由同位按钮加载、暂停和继续图标反馈；助手流式光标和正文替代普通生成状态文案。主动停止附件导入仅清除待处理卡片，不报错，真实错误与恢复提示保留。无接口、数据或路由变更。验收 HOME-COMPOSER-BROWSER。

### HOME-UPLOAD-02【本轮实现】附件同行、后台任务与断点

基线 `e68e4c6042a0eac0f4760c476dcafd77be54ead0`。附件卡紧跟 Tag / 更多筛选，同一行垂直居中，窄屏空间不足才换行。离开工作台不会取消已开始的传输或解析；返回同会话复用当前草稿与任务，刷新时以会话范围的待处理任务标识重新查询授权接口。简历历史只显示真实状态，不把历史附件自动绑定到草稿。暂停时保留已完成页数，继续同一个 Run，不重新上传原始 PDF。

- API 沿用 `POST /api/uploads`、`GET /api/sessions/{session_id}/uploads`、`GET /api/uploads/{id}`、`POST /api/uploads/{id}/commands`、SSE。鉴权与幂等不变；running/paused 快照增加可选 progress（stage=parse_pages、completed、total），原有客户端兼容。
- SQLite v10：新增 `upload_page_checkpoints`，主体为现有 artifacts.run_id（外键）；复合主键 (run_id,page)，page=0 是已读取总页数的标记；total 1–200，blocks JSON、has_text 0/1。完成页结果及进度事件同事务提交，只有当前 generation/running 可写；暂停、进程重启保留，完成/失败/停止/删除清理。旧库无已保存页的 PDF 从零起步一次；迁移不改变原始文件、已完成版本和账号归属。回滚至旧版不读取新表，恢复旧备份则丢失迁移后的数据，禁止在生产直接回滚。
- 范围取舍：PDF 分页级解析断点（中断中的单页重做），不属于 HTTP 字节级断点上传；DOCX 转换阶段仍重跑，TXT/Markdown 保持现有处理。无需新增模型或 Agent 调用。
- 验收：HOME-UPLOAD-BROWSER 及 test_upload.py、HTTP-PREVIEW、账号隔离；以真实 PDF、隔离库、受控页边界测试。

## 1. 工作台第一板块：入口校验、意图拦截与业务分发

**HOME-GATE-01（已实现）**  用户点击发送后，前置校验通过才计算相似度。入口拦截采用双指针；最终 Tag 经放行或用户确认后，才进入业务 Router。

```mermaid
flowchart TD
    A["用户请求 · Tag / 原话 / 条件 / 附件引用"] --> B["FastAPI 前置校验"]
    B -->|"非法或越权"| X["拒绝 / 返回错误"]
    B -->|"业务 Tag 通过"| C["Semantic Router · 一次编码，全量候选评分"]
    C --> D["双指针 · 已选 Tag / 语义候选"]
    D --> E{"双阈值及分差"}
    E -->|"当前匹配或无明确冲突"| F["放行当前 Tag"]
    E -->|"其他意图明显更强"| G["提示切换 · 等待用户确认"]
    E -->|"分数不足或竞争候选接近"| H["澄清任务"]
    G -->|"确认"| I["业务 Router · 最终 Tag"]
    F --> I
    B -->|"自由对话"| I
    I --> J["对应业务工作流 · 按需装配上下文"]
    classDef semantic fill:#eff6ff,stroke:#93c5fd,color:#1e3a8a
    class C,D,E semantic
```

| 层 | 输入 / 处理 | 出口 |
| --- | --- | --- |
| 前置校验 | 登录主体、会话归属、Tag、条件、附件状态与版本、幂等键 | 合法后评分；错误或已完成重放直接返回 |
| 语义评分 | 用户原话与全部样例向量；保留当前 Tag 分数与所有候选 | Semantic Router 的实际匹配分数，不独立建设 BM25 或粗召回服务 |
| 双指针拦截 | 已选 Tag 和最强其他候选；同时检查其他候选是否有明显分差 | 放行、建议切换／自由对话、澄清 |
| 业务 Router | 已选 Tag 或用户确认的新 Tag | 只在通过拦截后调用业务；自由对话的正式入口保持原有开放行为 |

**示意分数（非实测值）**：选简历优化，询问通勤，岗位筛选 0.86、简历优化 0.25、面试准备 0.19、非求职 0.12。最强其他候选应触发切换面板。当前正式字符向量的放行阈值 0.32、切换阈值 0.32、最小分差 0.12；这些是本地小样本基线。替换预训练中文 embedding 后须重新校准。

- 当前得分达放行阈值时，只有另一候选同时达到切换阈值，并对当前 Tag 及第二强的其他候选有足够分差，才建议切换。
- 当前得分低且另一个候选明显占优时，提示切换；若非求职样例明确占优，提供自由对话出口。所有分数偏低或候选竞争时，澄清。
- 校验与编码分别进行，编码不持有 SQLite 写锁；写入运行快照前重新核权。被拦截的请求保留原话和本轮材料，不执行下游任务。
- 新增快照字段 `selected_tag`、`detected_tag`、`alternative_tag`、`alternative_score`、`score_gap`、`continue_threshold`，保留原有 `first_hop` 兼容字段。使用现有 JSON 存储，无数据库迁移。
- Harness：`HOME-FIRST-HOP`、`HOME-ROUTE-PREVIEW` 和 `BACKEND-REGRESSION` 验证双指针决策、真实本地评分以及越权、无效附件版本跳过评分。试跑只返回诊断结果。

## 1.1 产品设计

**【现状】** 用户已登录并打开工作台，当前可选场景、填写条件、上传简历。筛选值在前端使用，普通发送请求还不带 Tag 和条件。

**【拟议】** 本轮的终点是服务器确认第一跳并保存请求快照，或给出可操作的输入错误。业务执行结果另由对应工作流返回。

**HOME-UI-01** 用户可以先选场景、填写本轮条件、上传一份简历并输入文字。点发送才发起任务。切换场景保留草稿和附件。附件只提供材料，场景仍以用户选择为准。筛选面板的重置先改草稿，应用后才更新只读摘要。

| 现有场景 | 拟议稳定 ID | 第一跳 |
| --- | --- | --- |
| 岗位筛选 | `job_search` | 岗位筛选入口 |
| 简历优化 | `resume_optimize` | 简历优化入口 |
| 面试准备 | `interview_prep` | 面试准备入口 |
| 自由对话 | `free_chat` | 自由对话入口 |

**HOME-ROUTE-01（拟议）** 相同 Tag ID 提供相同的用户入口指针。正式业务分发在拦截放行后执行。后续若统一由 LangGraph 受理，可用同一张表做条件边。服务端拥有映射，前端只提交稳定 ID。选择和上传时无需发起入口判断。

**HOME-CONFLICT-01（拟议）** 一致性检查放在参数和权限校验之后、正式业务 Router 之前。下面是产品验收的预期交互。

| 场景 | 用户原话或动作 | 预期页面和运行效果 |
| --- | --- | --- |
| 通勤请求，地址缺失 | 「去这个岗位坐地铁多久？」 | 只补缺失的出发地或目的地 |
| 明确指向另一个入口 | 选「简历优化」，问「坐地铁到这家公司多久？」 | 提示「切到岗位筛选」。用户确认后用原话继续 |
| 明显不相关 | 选「岗位筛选」，问「我今天吃啥了？」 | 提供「切到自由对话」，保留原话。保持通勤任务未开始 |
| 含义不明 | 选「岗位筛选」，说「帮我看看」 | 有明确岗位时沿用当前范围。缺对象时追问。匹配工具未命中时保留「不确定」 |
| 上传材料 | 选「岗位筛选」，上传简历 | 岗位筛选入口保持不变，附件引用保持可见 |
| 切换已选入口 | 从岗位筛选切到面试准备 | 保留原话和文件。旧入口的筛选值留在草稿，当前请求只提交当前入口支持的条件 |

统一状态如下。重复发送、关闭面板和切换场景分别属于不同操作。

| 状态 | 事件 | 后续状态与用户反馈 |
| --- | --- | --- |
| 编辑中 | 展开或关闭条件面板 | 关闭放弃未应用修改，保留已经应用的值 |
| 编辑中 | 点应用或先重置再应用 | 更新本轮条件摘要；保持编辑状态 |
| 附件处理中 | 尝试发送 | 保留草稿，等待附件就绪后再发 |
| 可发送 | 第一次发送 | 冻结这次提交的输入，界面显示受理中 |
| 受理中 | 网络断开或重复点击 | 同一意图的重试复用请求键，已落库时恢复同一运行 |
| 等待用户决定 | 收到明确的入口冲突 | 保留原话。选择切换后创建新请求；取消后回到编辑 |
| 已受理 | 用户改变 Tag、删除草稿附件 | 改变下一次发送的草稿。已受理的快照仍可回看 |

## 2. HTTP 接口

**【现状】入口差异与证据**

| 来源 | 核对结果 |
| --- | --- |
| 原 Word 账号方案与现行仓库文档 | 原稿以邮箱和外部身份为主。现行账号文档及 [账号实现](../../backend/accounts.py) 使用本地用户名、密码和现有登录 Cookie |
| [发送代码](../../xinglv-frontend/src/app/App.tsx) 与 [后端请求](../../backend/chat.py) | UI 样式已完成。普通聊天的 payload 与 `Turn` 均无 Tag 和筛选字段，接入需前后端协同 |
| [聊天受理](../../backend/chat_runtime.py) | 现状在同一个写事务内完成会话核权、幂等检查、写消息与运行，并直接执行文本规则及部分个人偏好处理 |
| [个人档案](../../backend/profiles.py) 与页面条件 | 长期通勤偏好为 0–300 的整数分钟。当前页面允许 0–600 及小数 |

当前 `POST /api/chat/{session_id}/messages?stream=true` 使用 `backend/chat.py` 的 `Turn`，接收 `text`、`attachment`、`anchors`、`attachment_version`。`App.tsx` 的普通聊天发送尚未提交场景或筛选条件。选区改写走既有 `POST /api/rewrite/{session_id}/runs`，该请求保持独立。

**HOME-API-01（拟议）** 扩展现有消息入口。复用登录态、资源归属、同源校验、CSRF、幂等键和既有 SSE。沿用旧客户端时，缺少 `tag_id` 走原有处理路径。前端这次提交 UI 后，只有后续 API 批次启用时才开始发送下列新增值。

```http
POST /api/chat/s_01/messages?stream=true
Content-Type: application/json
Idempotency-Key: 84a2c0d8-6d27-4c2f-bd0c-a922ae286a86

{
  "tag_id": "job_search",
  "text": "看看坐地铁去这个岗位要多久",
  "attachment": null,
  "conditions": {"city": "张家口", "origin": "西二旗地铁站", "travel_mode": "transit", "commute_max_minutes": 45}
}
```

| 拟议字段 | 类型与规则 | 来源 |
| --- | --- | --- |
| `tag_id` | 稳定枚举。未知值返回 422 | 发送瞬间选中的入口 |
| `conditions.city` | 可省略的非空字符串，服务端去首尾空格 | 当前场景已应用的条件 |
| `conditions.commute_max_minutes` | 提议新契约统一为 0–300 整数分钟，0 是有效输入。上线时同步更新页面校验 | 当前场景已应用的条件 |
| `conditions.salary_min_k` | 只允许岗位筛选。数值单位为千元人民币每月，明确写入接口单位 | 当前场景已应用的条件 |

留空的草稿字段不提交。未知条件和本场景不支持的条件由服务端拒绝，避免静默误用。首跳通过后继续沿用运行 ID 和事件订阅格式。用同一个幂等键重试要比较原话、入口、材料和条件。已持久化的运行重放返回同一次受理结果，同键不同输入返回 409。

复用的受理响应示例（当前字段形状）：

```json
{
  "run_id": "run_01",
  "trace_id": "trace_01",
  "generation": 1,
  "status": "queued",
  "reason": "MESSAGE_ACCEPTED"
}
```

页面继续按运行 ID 查询状态，并通过 `/api/chat/{session_id}/runs/{run_id}/events` 订阅真实进度。拟议的冲突反馈应保留同一个受理外壳，在对应结束事件里携带交互动作与建议 Tag；受理响应不提前承诺业务执行成功。

一致性检查的拟议运行结果为 `continue`、`suggest_switch`、`offer_free_chat`、`clarify`。切换建议需由用户确认，确认后提交一次带新 Tag 的请求并使用新幂等键。现有 SSE 契约的事件名、状态和兼容方式等到实现批次按实际代码确认。现有鉴权 401 和资源错误沿用应用层兜底。

**【拟议】接口对照与前端处理**

| 所在模块／调用方 | 方法与路径 | 鉴权和关键输入 | 成功、错误及前端行为 |
| --- | --- | --- | --- |
| 账号／工作台初始化 | GET `/api/auth/me` | 有效会话 Cookie | 200 用户摘要及 CSRF；401 进入现有登录交互 |
| 上传／附件选择器 | POST `/api/uploads?session_id=s_01` | Cookie、同源与 CSRF、请求幂等键；multipart `file` | 返回上传记录和状态，附件就绪后可发送；413/415 显示大小或格式错误；409 提示幂等键冲突 |
| 聊天／首页发送 | POST `/api/chat/{session_id}/messages?stream=true` | Cookie、同源与 CSRF、幂等键；见上面的 JSON | 200 受理；401 保持草稿并走现有登录交互；404 表示资源不可用；422 保留输入并标记无效场景或条件；409 原键不重复执行，用户确认后才创建新请求 |
| 运行／工作台订阅 | GET `/api/chat/{session}/runs/{run}/events` | Cookie，校验会话与运行归属；断线时传 `Last-Event-ID` | 200 SSE。按事件 ID 消费，恢复订阅时沿用游标；401/404 终止当前订阅，保留已展示结果 |
| 档案／已确定业务的上下文装配 | 服务端复用档案读取；用户查看仍用 GET `/api/me/profile-card?keys=jobs.commute_max_minutes` | 按用户归属读取，只请求任务需要的键 | 200 返回字段状态和值。首跳与语义冲突检查不调用档案读取 |

**【拟议】兼容性和竞态。** 这个新增契约先覆盖流式发送入口。未带新增字段时保留现行逻辑；非流式请求若主动带这些字段，返回 422，避免忽略用户所选入口。同会话同键的并发提交只允许一份写入，数据库事务及 `commands` 联合主键负责兜底。语义判定和外部调用放在提交事务以外，由已持久化运行触发。首次判定落库后重连或重放可以恢复同一决定。始终以请求快照为准，后续标签页操作不改变已经受理的场景。

拟议的冲突反馈示例，具体 SSE 字段须随前后端评审锁定：

```json
{
  "status": "needs_input",
  "reason": "TAG_MISMATCH",
  "route": {
    "selected_tag_id": "resume_optimize",
    "decision": "suggest_switch",
    "suggested_tag_id": "job_search"
  }
}
```

## 3. 数据表与账号文档复核

账号以 [仓库当前设计](../Account-Requirements-and-API-Design.md) 为准。最初的 Word 使用邮箱验证、外部身份服务和找回密码，仓库已经改为本地用户名和密码。首页入口沿用当前账号接口，旧 Word 的邮件接口不回写。长期偏好仍沿用现有档案接口，包括 `GET /api/me/profile-card` 的按键读取和 PUT／DELETE 的版本校验。

| 数据对象 | 现有表或字段 | 本需求拟议变化 |
| --- | --- | --- |
| 用户登录态 | `users`、`local_credentials`、`auth_sessions` | 复用。浏览器提交场景和本轮参数，用户 ID 由服务端取得 |
| 会话与聊天消息 | `sessions.owner_user_id`、`messages.session_id`、`messages.run_id`、`messages.body` | 保持会话归属。切换 Tag 对当前请求生效 |
| 本轮执行 | `runs`、`nodes.input_ref`、`events` | 首版建议在现有 `chat_input` 节点的 `input_ref` 中保存 `tag_id` 和规范化的 `conditions`，便于回放和诊断。先复用表结构，等出现实际查询需求再评估拆列或索引 |
| 附件与来源 | `artifacts`、`message_files`，正式简历读取对应版本 | 沿用版本和归属。附件正文由下游按需读取 |
| 持久偏好 | `user_preferences(user_id, preference_key)`、`profile_mutations` | 复用按键查询、版本和清除语义。本轮条件应用或筛选重置都属于草稿操作 |

### 本轮输入记录示例（拟议，不需新表）

`nodes.input_ref` 现有类型为 SQLite TEXT。下列两个 JSON 字段拟附加到 `chat_input` 节点中。它们记录一轮任务的真实输入，供诊断和重试按运行读取。

| JSON 字段 | 类型与缺省 | 谁写、谁读 | 生命周期 |
| --- | --- | --- | --- |
| `tag_id` | 枚举字符串。旧请求可省略 | 服务端受理校验后写，入口路由与诊断读取 | 跟随该次运行 |
| `conditions` | 规范化 JSON 对象，无条件时可省略 | 服务端校验字段和单位后写，对应任务读取 | 跟随该次运行。点击应用只调整未发送的草稿，发送后固定快照 |

示例 `{"tag_id":"job_search","conditions":{"city":"张家口","origin":"西二旗地铁站","travel_mode":"transit","commute_max_minutes":45}}`。归属沿用 `nodes.run_id → runs.session_id → sessions.owner_user_id`。本次设计未要求跨会话按筛选值查询，因此先复用运行的读取路径。

### 归属关系

```mermaid
flowchart TD
    U["用户"] --> S["会话"]
    U --> P["长期偏好"]
    S --> M["消息"]
    S --> R["任务运行"]
    R --> N["节点与事件"]
    M --> F["附件引用"]
    F --> A["上传工件"]
```

### 相关表的关键字段

**【现状】** 表结构以 [001.sql](../../backend/001.sql)、[006.sql](../../backend/006.sql) 和 [008.sql](../../backend/008.sql) 为准。这里列入口需求直接读写的列；账号和档案全量字段由账号文档维护。

| 表.字段 | SQLite 类型、可空和默认 | 约束／索引 | 读写与样例 |
| --- | --- | --- | --- |
| sessions.id | TEXT，主键，未声明默认 | PK | 会话服务创建，聊天受理读取；`s_01` |
| sessions.owner_user_id | TEXT，可空，无默认 | FK → users.id，归属索引 | 新行按登录主体写入；旧无主行按原隔离策略处理；`u_01` |
| messages.session_id / run_id / body | TEXT，可空，无默认 | session_id 是 FK，有会话索引；run_id 当前为普通 TEXT | 聊天服务在受理时写入；`s_01` / `run_01` / 用户原话 |
| runs.id / session_id / trace_id | TEXT，未声明额外 NOT NULL 或默认 | id 是 PK；session_id 是 FK 并有索引；trace_id UNIQUE | 服务端生成运行 ID 与追踪 ID；`run_01` |
| nodes.run_id / generation / name / input_ref | TEXT / INTEGER / TEXT / TEXT，均可空、无默认 | run_id 外键；联合索引 `nodes_run(run_id,generation)`；现有 input_ref 无 JSON CHECK | 受理服务写入 `chat_input`，运行器和诊断读取 |
| commands.scope / key / fingerprint / response | TEXT，未显式声明 NOT NULL 或默认 | 联合 PK(scope,key) | 幂等受理事务写读；`chat_stream:s_01` / UUID / 摘要 / 首次响应 |
| message_files.message_id / source_id / filename | TEXT，message_id 为 PK，后两项非空，无默认 | message_id FK → messages.id，source_id FK → artifacts.run_id | 受理后记录已核权的简历引用；`m_01` / `up_01` / `简历.pdf` |
| events.id / run_id / payload | INTEGER / TEXT / TEXT，run_id 和 payload 可空、无默认 | id 自增 PK，run_id 外键；`events_run(run_id,id)` | 运行器发布，SSE 按 ID 订阅；`57` / `run_01` / 状态 JSON |
| user_preferences.user_id / preference_key / value_json / revision | TEXT / TEXT / TEXT / INTEGER，仅 value_json 可空，无默认 | 联合 PK(user_id,preference_key)；键枚举、JSON 和版本 CHECK | 档案服务读写。可空值保留清除语义，修订号用于冲突检测 |

**【拟议】归属与删除。** `用户 → 会话 → 消息、运行 → 节点、事件`。附件通过 `message_files` 追到上传，能否引用取决于源会话和目标会话的所有者。档案表由用户直接拥有。本轮新增快照内容随现有运行生命周期管理，不单独删除或过期。正式资源撤权后，引用不能继续作为授权使用。沿用现有已核实的删除路径，当前表未声明的级联关系不作为实现假设。

**【拟议】迁移。** 复用 `nodes.input_ref`，不需要 DDL。旧行没有新增键，按旧协议读取。回滚时关闭新版入口，旧代码继续忽略这些附加 JSON 键。已存运行快照保留用于审计。

**【待定】上限和单位。** 建议新 API 与档案采用 0–300 整数分钟。确认后同步更改页面边界。当前 UI 仍保留旧范围。薪资字段的单位和币种在 API 评审锁定。

## 4. Agent 与上下文

**HOME-CTX-01（拟议）** 先查表确定入口。需要时才做语义校验。传给 `semantic-router` 的候选输入是原话、明确的入口和解释省略语所需的当前任务指针。第一跳使用结构化的 Tag 和引用，语义判断无需全量短期历史、附件正文或长期偏好。语义未命中是「不确定」，可结合当前对象走最短澄清。具体任务确认后才读取需要的历史和已授权资料，并按键查询长期偏好。本轮显式值优先，长期值需按对应业务决定是默认值还是待确认建议。

**【拟议】节点契约**

| 节点 | 输入 | 输出和状态变化 | 下一步 |
| --- | --- | --- | --- |
| 受理 | 当前登录态、消息请求、幂等键 | 核权后的运行 ID、结构化资料引用 | 查表 |
| 第一跳 | 已验证的 `tag_id` | 入口 ID；冻结本轮条件 | 进入该业务入口 |
| 一致性检查 | 原话、入口、当前明确对象指针 | 继续、建议切换、自由对话出口、澄清 | 确认入口后才补全上下文 |
| 上下文装配 | 确认的任务、同轮条件、授权引用 | 按需取短期历史、指定档案字段和正文 | 到业务执行边界 |

**【拟议】Tool 边界。** 一致性检查服务可按需调用语义路由组件，只传原话和需要解释的最少入口线索，返回候选与匹配信息；超时或未匹配走不确定分支。档案读取只由确认后的任务调用，接收可信用户上下文和键列表，返回值、状态和版本。首批 Tag 与条件契约不需要新增 MCP Server。LangGraph 的 State 与 Checkpoint 属于执行与恢复，现有 SQLite `checkpoints` 是应用运行记录；首批保持它现有用途。简历版本、消息和权限继续由业务服务持有。

## 5. Harness 验收

| 用例 | 给定 | 应看到 |
| --- | --- | --- |
| HOME-UI-01A | 打开通勤条件并写入城市和 45 分钟 | 应用后显示只读摘要；关闭未应用时保留旧值；正文保留 |
| HOME-UI-01B | 在通勤与岗位筛选之间切换 | 通勤面板只显示城市和通勤，岗位筛选显示月薪下限 |
| HOME-ROUTE-01A | 同 Tag 分别有附件和无附件 | 本轮第一跳相同，执行计划可从请求追溯 |
| HOME-API-01A | 未知 Tag、重放、旧客户端缺少 Tag | 分别产生 422、复用原运行、走旧处理；不同输入重复使用幂等键返回 409 |
| HOME-CONFLICT-01A/B | 优化简历却问通勤／岗位筛选却问今天吃什么 | 前者建议切岗位筛选，后者提供自由对话出口；原场景均未执行 |
| HOME-CTX-01A | 输入明确通勤上限 45 分钟 | 路由阶段没有加载偏好或全文。任务阶段采用本轮值，偏好表不发生写入 |

**【拟议】追加验收与证据**

| 需求 ID／用例 | 建议测试入口 | 关键断言 | 状态与证据 |
| --- | --- | --- | --- |
| HOME-ROUTE-01／并发双提交 | 后端集成，下游执行加计数 | 并发提交复用同 run，业务派发一次；同键改 Tag 返回 409 | 未执行 |
| HOME-API-01／跨账号资料与 SSE | 扩展 `backend/tests/test_accounts.py` | A 不能用 B 的附件或运行，订阅停止且未发出私有内容 | 新用例未执行 |
| HOME-CONFLICT-01／语义组件不可用 | Router 单测及浏览器用例 | 未知时只呈现澄清或显式选择，原场景不被静默覆盖 | 未执行 |
| HOME-CTX-01／偏好读取时序 | 扩展 `test_new_context_one_batch_and_explicit_language` | 路由阶段零档案查询；任务阶段仅按需批读一次；明确本轮值不写档案 | 新用例未执行 |
| HOME-UI-01／状态变化与关闭 | 工作台浏览器回归 | 未应用编辑丢弃、已应用摘要保留、切换保留原话和附件 | 基线 UI 验证可见于交付记录；本轮未重跑 |

日志登记 `trace_id`、`run_id`、请求 Tag、路由决定、附档数、阶段耗时和错误码。验收样本可以使用去标识资料，生产日志只存诊断所需的元数据。

## 6. 依赖与变更范围

| 部位 | 第一批改动候选 | 依赖与暂缓项 |
| --- | --- | --- |
| `App.tsx`、`Chat.tsx` | 发送已应用的本轮条件和稳定 Tag ID，保留旧交互 | 等枚举和单位评审 |
| `backend/chat.py`、`chat_runtime.py` | 识别新请求、事务内绑定输入、按表确定第一跳、回放 | 三方语义判断和上下文装配以后分批接入 |
| 账号、档案、上传、选区改写 | 复用现有接口及核权，添加回归 | 消息契约变更不改这些模块的公共 API |
| SQLite | 复用 `nodes.input_ref` 与 `commands` | 本轮设计没有迁移 |
| 测试与研发验收 | 登记上面的用例 ID 和证据索引 | 先验证确定性第一跳，语义冲突单独投用 |

**【现状】本轮验证记录。** 执行仓库分支比对、源文件与 SQL 读取，并以 `git diff --check` 校验本次规格改动。未运行应用测试、未进行数据库迁移。

## 7. 本批实现和验收

**【现状】** 本批从 `2209b37af822ed232d57014227700b7d11f1175a` 开发。普通流式发送携带稳定 Tag 和本轮条件，未传新字段的客户端兼容原请求。通勤条件统一为 0–300 整数分钟。受理快照保存在当前 `chat_input`，无迁移。

本批用保守规则覆盖明确冲突和少数已登记的无关问法。通勤路线提供方、外部 embedding 与 `semantic-router` 尚未接入。地址提示为资料补充入口，当前没有实际路线结果。继续生成沿用后端已有语义，由新 generation 重新生成。

待确认操作由 SSE 和历史查询提供。切换或关闭走 `POST /api/chat/{session}/runs/{run}/decision`，请求为 `{"action":"switch"}` 或 `{"action":"dismiss"}`。服务端核权，校验该建议仍为最后一轮，按原运行 ID 原子消费，重复同动作返回原响应。确认切换时以服务端记录复用原话和附件，不带源场景条件。

| 用例 | 目录入口 |
| --- | --- |
| HOME-FIRST-HOP | `python backend/acceptance_catalog.py HOME-FIRST-HOP` |
| HOME-PANEL-RUN-BROWSER | `python backend/acceptance_catalog.py HOME-PANEL-RUN-BROWSER` |
| 回归 | `npm --prefix xinglv-frontend run check` 和 `python backend/acceptance_catalog.py BACKEND-REGRESSION` |

浏览器用例使用真实 HTTP、SSE、Chromium 和临时 SQLite。模型流由可控夹具触发暂停、继续和完成，用于把 UI 验收与付费模型可用性分开。

## 8. 工作台筛选表单与消息定位（历史版，UI 以第 9 节为准）

设计参考：[UI 设计稿索引](../images/ui-design/README.md)。

**HOME-FILTER-01**：岗位筛选默认展示工作地点、岗位、月薪最低／最高值。展开更多筛选：求职类型、经验、学历、行业、人数、融资、指定公司。更多条件应用后回显。未填写字段省略。换模式保留草稿，但只发送当前模式支持的字段。V4 通勤仅作为岗位筛选中的可选条件；出发地、方式、上限由用户确认，目标地址由可信候选岗位提供（待接真实招聘数据）。模型和附件控件保留。

请求继续复用已有 `/api/chat/{session}/messages?stream=true`。新增字段保存在既有本轮 conditions JSON 中，月薪单位 K，最低不能高于最高。后端拒绝跨场景字段与非法交通方式。旧客户端原字段继续兼容。仅有结构化条件时，前端提交明确的任务描述，不要求用户重复输入。地图与招聘数据服务未配置时显示服务未接入，不制造岗位或通勤结果。

**HOME-ANCHOR-01**：同一会话有三条用户消息起显示消息导航，按用户轮次定位到对应消息容器。键盘可达，悬停显示原话，当前轮次高亮。导航定位退出自动跟随，返回最新恢复跟随。会话切换使用自己的消息集合。

验收：`HOME-PANEL-RUN-BROWSER` 覆盖字段填充、薪资边界、条件隔离、消息跳转和既有切换／暂停流程；`BACKEND-REGRESSION` 覆盖请求兼容。真实地图与招聘数据源另需服务联调。

## 9. HOME-VISUAL-02 原型一致性修正

基线远端：`99d2448da662997c3bbdc61fac575bd5d5c97eda`。

**【现状】** 第 8 节的浮层、手输薪资和横向通勤控件被用户确认稿 v2 替代。V2 历史稿见 UI 索引 09–11，当前以 V4 四入口为准。内嵌更多条件在应用后生效，重置仅针对更多条件；城市使用首版本地常用城市数据（后续可扩展完整行政区划），薪资区间映射原有 min/max，不限省略；通勤上限采用分钟下拉。已有结构参数、归属、运行控制不变。通勤纵向布局保留可选补充文字（支持自由语义纠错）。历史示例职位卡标注来源，实际岗位连接器仍未配置。

**【拟议/接入边界】** 新增鉴权 GET /api/maps/suggestions?query=西二旗&city=北京，返回 `{"available":false,"items":[]}`（未启用），启用时返回 name/address 候选；429 配额限流，503 服务异常。输入联想 550ms 防抖，取消旧请求；手动填写仍可提交。仅在 XINGLV_MAP_ENABLED=1 且 XINGLV_BAIDU_MAP_AK 存在时向百度调用，进程内每日 80 次、500ms 间隔保护，不记录地址或密钥。该限制不跨重启或多进程，正式上线需集中配额控制及核对授权；真实百度 AK 与路线查询尚未联调。无新增数据库迁移，不调用生成模型。

**【验收】** HOME-PANEL-RUN-BROWSER 对照确认稿，检查工作台内嵌双列、选择、重置、应用、标签、通勤垂直对齐、无地图配置反馈、附件卡片位置与悬停、窄屏；XINGLV_UI_EVIDENCE 可导出实际 Chromium 截图。用户确认的视觉稿是交付门禁，不得只凭接口通过宣称视觉一致。

## 10. HOME-GEO-03 地理位置与组件一致性 V3

基线远端：652d03c2ab65aff055829ec5ef04671c35c7adc4。第 9 节的单级城市选择被 Cascader 替代，保留内嵌筛选。业务字号 12px、表单控件 40px、工具栏 36px、图标 14px、间距 6px、圆角 6px；表单位置字段与地图选择按钮等高。公共 RegionSelector 使用 MIT china-area-data 5.0.1 本地数据（历史快照，区划变更需定期同步），按省市区编码提交，兼容旧 city 字符串。LocationPicker Modal 中打开百度 JSAPI 4.0；搜索、点击地图反查、确认回填、取消/X/Esc 放弃操作。未配置浏览器密钥时提示，保留手动地址；重新编辑文字清除旧坐标。

服务端环境变量：XINGLV_MAP_ENABLED=1、XINGLV_BAIDU_MAP_AK；前端 VITE_XINGLV_BAIDU_BROWSER_AK 是独立浏览器 AK，必须限制来源域名。不得写入 Git。普通 CI 无需密钥；真实地图联调单独授权。地址联想、反查、路线均使用后端 Web API。origin_point / destination_point 为 BD09LL 坐标，可空，手动地址在任务中地理编码。V3 历史实现曾在后台 worker 调用地图并存储事件；V4 不再启动这类任务，只保留地图工具与旧结果展示。无迁移。配额为单进程基础保护，不保证重启或多实例统一限制。

验收：HOME-PANEL-RUN-BROWSER（级联、地图弹窗取消/确认、控件尺寸、回填）、BACKEND-REGRESSION（路线夹具、历史结果、无模型）。真实百度服务需单独配置并确认授权。视觉规范与实际截图按 V3 生效稿核对。

### 本地地图配置（PowerShell）
```powershell
$env:XINGLV_MAP_ENABLED="1"
$env:XINGLV_BAIDU_MAP_AK="服务端 AK，仅本机设置"
$env:VITE_XINGLV_BAIDU_BROWSER_AK="浏览器端 AK，限制开发域名"
npm run dev
```
前端浏览器 AK 可见，不能使用服务端 AK 替代。普通 Quality Gates 不配置真实密钥。

## UI-008 控件文本中心与隐藏滚动条

Ant Design 单行 Input/Select/Cascader 统一 20px 文本行高，输入内层与外框中心对齐，地图弹窗两项均为 40px；多行文本保留顶部对齐。应用滚动条视觉隐藏（包含虚拟下拉列表），滚动容器的 overflow 不改变；鼠标滚轮、触摸板和键盘仍可滚动。研发验收浏览器用例检查文字行盒几何、级联滚动和关闭。

地图配置可长期保存在本地忽略文件：后端 `backend/.env` 设置 `XINGLV_MAP_ENABLED=1`、`XINGLV_BAIDU_MAP_AK`；前端 `xinglv-frontend/.env.local` 设置 `VITE_XINGLV_BAIDU_BROWSER_AK`，必须是浏览器端 AK，不得复用服务端密钥。更改后重启开发服务。Git 不提交这些文件。

## HOME-GEO-04 逆地理编码失败诊断
外部地图返回非零 status 时，后端只返回安全数字状态 `MAP_BAIDU_<status>`，不暴露供应商原文、请求 URL 或 AK。区分未配置、网络、超时、鉴权、配额；前端提示对应原因。点击地图后即使地址反查失败，保留地图选点坐标和明确的坐标标签，用户可确认后继续尝试路线服务（不伪造地址）。手动编辑、重新选点及关闭取消过期请求。实际百度授权由用户控制台确认，不以夹具冒充真实请求。
区域交互联动：沿用上方省市区 Cascader，选择区域时通过浏览器 JSAPI Geocoder 获取区域中心并按省/市/区缩放层级自动移动视野（不产生虚假选点）；地图内提供定位所选区域、放大、缩小按钮。行政区划筛选仍以城市为检索范围。过期区域定位回调不覆盖用户后续点击；浏览器授权失败时保留手动拖动和地点搜索入口。浏览器验收使用隔离 SDK/HTTP 夹具验证定位和反查失败恢复，不调用真实地图。

## HOME-GEO-05 路线详情空白修复
等待 Modal 打开并挂载地图容器再初始化 SDK；每个结果使用独立容器标识。详情始终展示该轮真实返回的起终点、出行方式、耗时、距离、限制判断；加载、无轨迹或异常显式提示。路线段数据暂未接入，不生成虚假换乘指令。首次打开与重复打开使用 SDK/HTTP 夹具进行浏览器验收。

### HOME-TAG-04 实际验收（V4）
- `npm --prefix xinglv-frontend run check`：构建及 6 项单测通过。
- `cd backend && python -m unittest discover -s tests -p 'test_*.py' -v`：78 项通过（包含旧任务取消、旧切换失效、历史保留）。
- `python backend/tests/route_preview_acceptance.py`：8 条真实本地字符路由样例通过，旧 Tag 422。
- `CHROMIUM_PATH=/tmp/chromium XINGLV_UI_EVIDENCE=docs/images/ui-design/evidence-v5 python backend/tests/workspace_browser.py`：实际 Chromium 通过，覆盖模式切换、选点、通勤字段、窄屏、附件和旧路线详情重复打开；外部地图与模型均用隔离夹具，不代表真实外部服务成功。
- 无数据库迁移。若回滚代码，已结束的旧独立任务保持结束，不会自动再次查询地图；历史数据仍可查看。

## QA-UI-02 用户界面与研发证据隔离
基线：`1683577f86390c5d72e76fd42dd155e96582d01c`。普通聊天取消「查看运行明细」及其模型输入/原始响应文本框；保留用户可操作的改写建议、原文依据、确认、撤销、继续优化。原有归属鉴权的诊断接口和数据保留，不将个人资料转发到研发验收。研发验收页使用现有 API 实际结果显示用例 ID、规格、模块、环境、状态、耗时、预期、实际、测试路径、运行 ID 和进程日志。无输出显示暂无证据，旧结果标需重测；无自动生成成功记录。本轮不改 API、业务流程或数据库。后续节点评审见 [Agent Context 节点规划](Xinglv-Agent-Context-Node-Plan.md)。

实际验证：前端构建及 6 项单测通过；`CHROMIUM_PATH=/tmp/chromium python backend/tests/workspace_browser.py`（隔离历史投影及地图/模型夹具）通过；`CHROMIUM_PATH=/tmp/chromium python backend/tests/account_browser.py`（真实本地隔离账户、实际 OWN-PDF 五步输出）通过。真实外部模型未重新执行。

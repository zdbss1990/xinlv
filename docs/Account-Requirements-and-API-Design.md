# 行履 To C 账号与结构化用户档案技术设计

基线：`zdbss1990/xinlv` 的 `workspace-integration`，`69f3f523e6c06e446b899659f4585e557a927d28`。本文是实施前契约，SQL、路由、字段和流程均为拟议内容，除非明确标为现状。

## 1. 现状、范围与选型

| 领域 | 基线现状 | 首版拟新增或调整 |
| --- | --- | --- |
| 账户入口 | 已有[登录稿](images/account-login-modal.png)与[注册稿](images/account-registration-modal.png)。工作台尚无账户认证路由 | 未登录默认显示邮箱和密码弹窗，支持邮箱验证、登录、退出、验证邮件重发和找回密码。注册提交后先显示查收邮件，验证成功再进入 |
| 数据库 | `backend/001.sql` 至 `007.sql`；`backend/app.py` 启动时按 `user_version` 应用迁移，连接启用外键，启动启用 WAL | 保留 SQLite。拟新增 `008.sql`，迁移脚本及路由在后续实现 |
| 资源归属 | 已有聊天会话级附件校验，缺用户级归属；上传历史按客户端传入的会话 ID 集合查询 | 通过登录主体做资源和操作鉴权。账号与聊天会话分别建模 |
| 档案与长期偏好 | 无持久化的用户结构化档案 | 用户可通过对话查看、修改或清除记忆。首版沿用对话界面和现有设置入口，无需新增档案卡页面 |
| Chrome 扩展 | 独立扩展及本地能力 | 保留安装检测。账号绑定与手机号、短信、团队角色均暂缓 |
| 本期边界 | 已有会话、Run 和 SSE | 只定义与账号、资料归属和上下文输入有关的边界。会话摘要、滑动窗口、向量记忆和后续 Agent 工作流另议 |

身份服务候选为 **Supabase Auth**，负责邮箱账号唯一性、密码存储和验证、发信和一次性邮箱凭据。FastAPI 通过适配器调用服务，维护行履用户、网页会话、资源归属和长期设置。应用库不保存供应商令牌、密码或邮件凭据。验证或重置所需供应商授权只在该请求内存中使用。当前 SQLite 与身份服务存储独立。测试邮件可使用受支持的测试地址，对外发信需验证自定义 SMTP 和送达。

站内采用同源 API，生产环境通过 HTTPS 下发 `__Host-xinglv_session`，属性为 `Path=/; Secure; HttpOnly; SameSite=Lax`，不设 Domain。会话值为服务端生成的 32 字节随机数，库里存摘要。状态变更请求校验 Origin，使用 JSON 和同源自定义请求头，Cookie 鉴权的变更加校验绑定会话的 CSRF 值。匿名表单和邮箱回调提交也执行 Origin 检查，回跳采用固定站内地址。邮件凭据通过 URL fragment 进入页面，前端读取后立即清除地址栏，不使用请求查询参数传递。敏感响应设置 `Cache-Control: no-store`。邮箱链接进入站内页面后，由用户点击确认或提交新密码触发 POST，GET 页面加载不消耗凭据。邮件链接页设 `Referrer-Policy: no-referrer`，不加载第三方资源，隐藏并清理地址栏令牌，不记录凭据、邮箱链接参数或 Cookie。相同邮箱不作为跨身份服务合并账户的凭证。

参考：[邮箱密码与恢复](https://supabase.com/docs/guides/auth/passwords) · [发信限制](https://supabase.com/docs/guides/auth/auth-smtp) · [OWASP 会话管理](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) · [OWASP 资源鉴权](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)

## 2. SQLite 逐表逐字段

时间统一为 UTC Unix 秒，示例使用整数。下表中「无」指必须由写入方显式提供，「NULL」表示允许为空。个人数据和凭据派生值不进通用日志。注销事务和个人资料法定保留期限另行定稿，账号注销前先撤销会话和业务访问。

### 2.1 `users` 与 `user_identities`

账号模块。前者是资源归属的根。后者由服务方主体唯一映射到本地账户，账号删除时级联清理身份。业务资源归属引用采用 RESTRICT，删除账号前需先按产品策略处理个人资源。

| 表名 | 字段 | SQLite 类型 | 空值／默认 | 约束与索引 | 来源、修改者、读写时机 | 敏感性／清理 | 示例 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| users | id | TEXT | 非空／无 | PK | 后端首次验证身份时生成，每次鉴权读取 | 私有标识，账号清理末尾删除 | `u_01` |
| users | status | TEXT | 非空／active | active 或 disabled | 账号服务创建或停用，每次鉴权读取 | 私有状态，随账号删除 | `active` |
| users | session_epoch | INTEGER | 非空／0 | ≥0 | 认证服务在密码重置开始时递增，签发和鉴权读取 | 内部状态，随账号删除 | `2` |
| users | reset_state | TEXT | 非空／idle | idle、pending 或 unknown | 密码恢复服务条件更新，登录／签发检查 | 内部状态，随账号删除 | `idle` |
| users | reset_operation_id | TEXT | 可空／NULL | 与 reset_state 一致，指向当前操作的逻辑引用 | 恢复事务领取时写，确认结果后清除 | 私有操作标识，以恢复审计策略保留 | `rop_01` |
| users | profile_seq | INTEGER | 非空／0 | ≥0 | 档案服务在接受显式设置或接收用户消息时分配顺序 | 内部状态，随账号删除 | `41` |
| users | created_at | INTEGER | 非空／无 | ≥0 | 后端创建时写，支持账户展示 | 私有元数据，随账号删除 | `1797000000` |
| user_identities | provider | TEXT | 非空／无 | 联合 PK，非空字符串 | 由后端配置确定，验证与登录后读取 | 内部标识，随账号级联 | `supabase` |
| user_identities | provider_subject | TEXT | 非空／无 | 联合 PK，非空字符串 | 经验证的供应商响应写入，用于映射 | 私有标识，随账号级联 | `sub_ab12` |
| user_identities | user_id | TEXT | 非空／无 | FK → users，UNIQUE(user_id, provider) | 首次验证映射时写，只允许后端维护 | 私有标识，随账号级联 | `u_01` |
| user_identities | email | TEXT | 非空／无 | 非空字符串，用于显示及本地预读索引 | 来自已验证响应，登录时同步变更 | 个人信息，随账号级联 | `user@example.com` |
| user_identities | email_lookup | TEXT | 非空／无 | INDEX(provider, email_lookup) | 同供应商规则规范化，用于登录前读取会话代次 | 个人信息，随账号级联 | `user@example.com` |
| user_identities | verified_at | INTEGER | 非空／无 | ≥0 | 首次观察到供应商确认邮箱已验证时写，邮箱更新则重设 | 私有元数据，随账号级联 | `1797000000` |

`email_lookup` 只用于登录前记录已有本地账号及代次。登录后仍按供应商主体核对关联。如果登录前没有可靠匹配，供应商返回的主体却已关联旧账号，要求重新发起登录并刷新代次，避免跨过正在发生的重置。首登的本地创建事务按主体唯一约束取得同一个账号。

### 2.2 `auth_sessions`、`auth_recoveries`、`auth_request_limits`

均属认证模块。会话撤销、过期和代次检查在查询时生效。恢复表只记已尝试的本地操作，验证邮箱链接主要由供应商单次消费，因此无需本地邮箱凭据表。恢复结果不确定时保留状态，不按普通过期记录删除。会话和恢复随账号级联，限流桶按窗口后台清理。

| 表名 | 字段 | SQLite 类型 | 空值／默认 | 约束与索引 | 来源、修改者、读写时机 | 敏感性／清理 | 示例 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| auth_sessions | token_digest | TEXT | 非空／无 | PK，长度 64 | 后端签发时写摘要，每次请求由 Cookie 计算后查 | 凭据派生数据，过期或撤销后按保留期清掉 | 64 位十六进制摘要 |
| auth_sessions | user_id | TEXT | 非空／无 | FK → users，INDEX(user_id, revoked_at) | 签发时绑定，鉴权和退出读取 | 私有标识，随账号删除 | `u_01` |
| auth_sessions | session_epoch | INTEGER | 非空／无 | ≥0 | 签发时复制当前代次，鉴权比对 | 内部状态，随会话删除 | `2` |
| auth_sessions | created_at | INTEGER | 非空／无 | ≥0 | 后端签发时写 | 私有元数据，随会话删除 | `1797000000` |
| auth_sessions | expires_at | INTEGER | 非空／无 | > created_at，INDEX | 签发时计算，鉴权与清理读取 | 私有元数据，随会话删除 | `1797604800` |
| auth_sessions | revoked_at | INTEGER | 可空／NULL | ≥ created_at | 退出或重置时写，鉴权读取 | 私有元数据，随会话删除 | `NULL` |
| auth_recoveries | operation_id | TEXT | 非空／无 | PK | 后端领取重置操作时生成，结果对账读取 | 私有标识，终态按保留期清除 | `rop_01` |
| auth_recoveries | user_id | TEXT | 非空／无 | FK → users，INDEX(user_id, state) | 供应商验证恢复凭据后取得主体并映射，在领取时写 | 私有标识，随账号删除 | `u_01` |
| auth_recoveries | state | TEXT | 非空／pending | pending、succeeded、failed 或 unknown | 后端领取后按供应商确证更新，异常恢复读取 | 内部状态，未决时保留 | `unknown` |
| auth_recoveries | started_at | INTEGER | 非空／无 | ≥0 | 领取时写，监控未决耗时 | 私有元数据，随操作清理 | `1797000000` |
| auth_recoveries | updated_at | INTEGER | 非空／无 | ≥ started_at | 状态变更时写，处理未决和清理 | 私有元数据，随操作清理 | `1797000008` |
| auth_settings | key | TEXT | 非空／无 | PK | 后端服务生成或查密钥时用。固定为 rate_secret 或 profile_hmac | 内部配置键，随数据库安全归档 | `rate_secret` |
| auth_settings | value | TEXT | 非空／无 | 单键唯一由主键保障 | SQLite 随机值，限流和幂等摘要使用，运行时不输出 | 密钥，只由后端读取并随数据库保护 | 64 位十六进制值 |
| auth_request_limits | action | TEXT | 非空／无 | 联合 PK，枚举 | FastAPI 确认当前动作后写 | 内部元数据，窗口到期清理 | `password_forgot` |
| auth_request_limits | subject_digest | TEXT | 非空／无 | 联合 PK，长度 64 | 以服务端密钥分别对规范化邮箱、可信来源 IP 做 HMAC，校验并计数 | 可关联的派生信息，窗口到期清理 | 64 位十六进制摘要 |
| auth_request_limits | window_start | INTEGER | 非空／无 | 联合 PK，INDEX 用于清理 | 服务端算窗口开始，限流时读写 | 内部元数据，窗口到期清理 | `1797000000` |
| auth_request_limits | attempt_count | INTEGER | 非空／1 | ≥1 | 服务端事务内原子增加 | 内部元数据，窗口到期清理 | `2` |

### 2.3 `user_preferences` 与 `profile_mutations`

档案与偏好模块。首版对档案字段和偏好采用**一张按键注册的结构化表**。显示昵称、目标方向与默认语言的字段类型由代码登记，支持按项读写、按项版本和明确清除。账号与登录字段仍使用专用表。清除时去掉值和来源消息引用，保留最小版本标记。两表随账号级联删除。

| 表名 | 字段 | SQLite 类型 | 空值／默认 | 约束与索引 | 来源、修改者、读写时机 | 敏感性／清理 | 示例 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| user_preferences | user_id | TEXT | 非空／无 | 联合 PK，FK → users | 后端从身份取得，所有读写按此隔离 | 私有标识，随账号删除 | `u_01` |
| user_preferences | preference_key | TEXT | 非空／无 | 联合 PK，首版枚举 | 设置服务或对话提取后校验，按键查询 | 私有元数据，随账号删除 | `interview.language` |
| user_preferences | value_json | TEXT | 可空／NULL | 有效非 null JSON 或 SQL NULL，键级类型由服务校验 | 用户设置、明确对话指令或确认后写 | 私有偏好，清除即移除现值 | JSON `"en"` 或 SQL NULL |
| user_preferences | revision | INTEGER | 非空／无 | ≥1 | 每次有效操作递增，前端更新／清除时比较 | 内部状态，清除值后保留 | `4` |
| user_preferences | last_event_seq | INTEGER | 非空／无 | >0 | 复制该次用户动作顺序，异步候选提交时比较 | 内部状态，清除值后保留 | `41` |
| user_preferences | source | TEXT | 可空／NULL | profile_form 或 conversation，清除时为 NULL | 后端根据入口设定，查看设置时读取 | 私有元数据，清除即移除 | `conversation` |
| user_preferences | source_message_id | TEXT | 可空／NULL | FK → messages，ON DELETE SET NULL | 聊天写入记录经核权的消息 ID，设置页留空 | 私有引用，字段清除或原消息删除时移除 | `m_12` |
| user_preferences | updated_at | INTEGER | 非空／无 | ≥0 | 事务提交时写，用于展示和排查 | 私有元数据，随账号删除 | `1797000010` |
| profile_mutations | user_id | TEXT | 非空／无 | 联合 PK，FK → users | 鉴权后写，查重时读取 | 私有标识，随账号删除 | `u_01` |
| profile_mutations | operation_id | TEXT | 非空／无 | 联合 PK，非空 | UI 用幂等请求 ID；对话用消息 ID 与字段派生，每消息每键至多一项 | 私有操作标识，按重试窗口清理 | `chat:m_12:interview.language` |
| profile_mutations | request_digest | TEXT | 非空／无 | 长度 64 | 后端对规范化字段、操作、值和版本做 HMAC，辨别同 ID 的不同请求 | 私有派生数据，随操作清理 | 64 位十六进制摘要 |
| profile_mutations | preference_key | TEXT | 非空／无 | 非空，服务端注册表校验 | 后端由请求或候选解析后写 | 私有元数据，随操作清理 | `interview.language` |
| profile_mutations | outcome | TEXT | 非空／无 | applied 或 stale | 后端同更新事务记录，重放时读取 | 私有操作状态，随操作清理 | `applied` |
| profile_mutations | resulting_revision | INTEGER | 非空／无 | ≥0 | 记录首次操作返回版本，重放不读取旧值 | 内部状态，随操作清理 | `4` |
| profile_mutations | created_at | INTEGER | 非空／无 | ≥0，INDEX | 后端提交时写，供有界重试窗口清理 | 私有元数据，随操作清理 | `1797000010` |

### 2.4 现有表新增字段

| 表名 | 字段 | SQLite 类型 | 空值／默认 | 约束与索引 | 来源、修改者、读写时机 | 敏感性／清理 | 示例 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| sessions | owner_user_id | TEXT | 旧数据可空／NULL | FK → users，INDEX(owner_user_id, created) | 新会话由服务端从登录主体写入。旧行仅由受控迁移补齐 | 私有归属，删除会话时清理，账号删除前处理 | `u_01` |
| resume_library | owner_user_id | TEXT | 旧数据可空／NULL | FK → users，INDEX(owner_user_id, deleted) | 新建或首次正式保存时服务端写入，旧行仅由受控迁移补齐 | 私有归属，删除策略同简历，账号删除前处理 | `u_01` |
| messages | profile_intent_seq | INTEGER | 可空／NULL | >0 或 NULL | 接收并持久化已登录用户消息时，与 `users.profile_seq` 递增在同一事务。助手和历史消息留空 | 私有顺序标识，随消息删除。无此值的旧消息禁止自动写长期设置 | `40` |

### 2.5 首版字段字典

所有键缺省均为「用户未设置」。有产品默认时只在读取计算时补齐。列表替换和追加去空、去重、保留顺序。规范化空字符串或空列表用显式清除处理。JSON `false`、`0` 是真实值，接口与检索按存在性判断。

| key | 类型／形状 | 允许值、单位和校验 | 有效默认 | 应用范围 |
| --- | --- | --- | --- | --- |
| `profile.display_name` | 字符串，单值 | 去首尾空白，1–40 字符，可保留中英文 | 无 | 用户个人信息展示 |
| `career.primary_role` | 字符串，单值 | 岗位名称，去空白后 1–60 字符 | 无 | 岗位建议、面试方向 |
| `career.alternate_roles` | 字符串数组 | 1–8 项，每项 1–60 字符，归一化比较去重 | 无 | 备选岗位，用户明确说「也考虑」时追加 |
| `career.target_cities` | 字符串数组 | 1–8 项，每项 1–40 字符。输入未明确城市时留空 | 无 | 岗位筛选候选条件 |
| `jobs.salary_min` | 对象，单值 | `amount_minor` 为 1–1000000000 的整数最小货币单位，`currency` 首版 CNY 或 TWD，`period` 为 month 或 year。按相同币种周期比较，未知就提示待核对 | 无 | 岗位筛选候选条件 |
| `jobs.commute_max_minutes` | 整数，单值 | 0–300，分钟，0 为明确上限 | 无 | 通勤筛选候选条件 |
| `jobs.accept_remote` | 布尔，单值 | `true` 表示接受远程，`false` 表示明确排除纯远程 | 无 | 岗位筛选候选条件 |
| `interview.language` | 枚举字符串 | `zh-CN` 或 `en`，本轮语言优先 | `zh-CN` | 面试准备与模拟面试，仍检查产品能力是否支持 |
| `interview.feedback_detail` | 枚举字符串 | `concise`、`standard`、`detailed` | `standard` | 面试复盘 |
| `resume.rewrite_style` | 枚举字符串 | `concise`、`neutral`、`detailed` | `neutral` | 简历成稿表达，事实与版面校验保持独立 |

岗位筛选的长期条件可用来回显待确认值。未经本次选择的城市、薪资、通勤不静默成为硬筛条件，以适配当前空词槽的产品语义。主目标岗位可以作为面试计划的方向默认值。个人档案不会授予文档访问权限，也不会替代本轮选择简历版本或 JD。

### 2.6 拟议 SQLite DDL

以下是当前实现的 `008.sql`，基于现有 `007.sql`。执行端须已打开 `foreign_keys`。下列 ALTER 只加可空归属，旧数据后续按可信映射核对。

```sql
BEGIN IMMEDIATE;

CREATE TABLE users (
  id TEXT NOT NULL PRIMARY KEY,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
  session_epoch INTEGER NOT NULL DEFAULT 0 CHECK (session_epoch >= 0),
  reset_state TEXT NOT NULL DEFAULT 'idle' CHECK (reset_state IN ('idle', 'pending', 'unknown')),
  reset_operation_id TEXT,
  profile_seq INTEGER NOT NULL DEFAULT 0 CHECK (profile_seq >= 0),
  created_at INTEGER NOT NULL CHECK (created_at >= 0),
  CHECK ((reset_state = 'idle' AND reset_operation_id IS NULL)
      OR (reset_state <> 'idle' AND reset_operation_id IS NOT NULL))
);

CREATE TABLE user_identities (
  provider TEXT NOT NULL CHECK (length(provider) > 0),
  provider_subject TEXT NOT NULL CHECK (length(provider_subject) > 0),
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  email TEXT NOT NULL CHECK (length(email) > 0),
  email_lookup TEXT NOT NULL CHECK (length(email_lookup) > 0),
  verified_at INTEGER NOT NULL CHECK (verified_at >= 0),
  PRIMARY KEY (provider, provider_subject),
  UNIQUE (user_id, provider)
);
CREATE INDEX user_identities_email_idx ON user_identities(provider, email_lookup);

CREATE TABLE auth_sessions (
  token_digest TEXT NOT NULL PRIMARY KEY CHECK (length(token_digest) = 64),
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  session_epoch INTEGER NOT NULL CHECK (session_epoch >= 0),
  created_at INTEGER NOT NULL CHECK (created_at >= 0),
  expires_at INTEGER NOT NULL CHECK (expires_at > created_at),
  revoked_at INTEGER CHECK (revoked_at >= created_at)
);
CREATE INDEX auth_sessions_user_idx ON auth_sessions(user_id, revoked_at);
CREATE INDEX auth_sessions_expiry_idx ON auth_sessions(expires_at);

CREATE TABLE auth_recoveries (
  operation_id TEXT NOT NULL PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  state TEXT NOT NULL DEFAULT 'pending'
    CHECK (state IN ('pending', 'succeeded', 'failed', 'unknown')),
  started_at INTEGER NOT NULL CHECK (started_at >= 0),
  updated_at INTEGER NOT NULL CHECK (updated_at >= started_at)
);
CREATE INDEX auth_recoveries_user_state_idx ON auth_recoveries(user_id, state);

CREATE TABLE auth_settings (key TEXT NOT NULL PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE auth_request_limits (
  action TEXT NOT NULL
    CHECK (action IN ('register', 'email_resend', 'email_verify', 'login', 'password_forgot', 'password_reset', 'mail')),
  subject_digest TEXT NOT NULL CHECK (length(subject_digest) = 64),
  window_start INTEGER NOT NULL CHECK (window_start >= 0),
  attempt_count INTEGER NOT NULL DEFAULT 1 CHECK (attempt_count >= 1),
  PRIMARY KEY (action, subject_digest, window_start)
);
CREATE INDEX auth_request_limits_window_idx ON auth_request_limits(window_start);

CREATE TABLE user_preferences (
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  preference_key TEXT NOT NULL CHECK (preference_key IN (
    'profile.display_name', 'career.primary_role', 'career.alternate_roles',
    'career.target_cities', 'jobs.salary_min', 'jobs.commute_max_minutes',
    'jobs.accept_remote', 'interview.language', 'interview.feedback_detail',
    'resume.rewrite_style'
  )),
  value_json TEXT CHECK (value_json IS NULL OR
    CASE WHEN json_valid(value_json) THEN json_type(value_json) <> 'null' ELSE 0 END),
  revision INTEGER NOT NULL CHECK (revision >= 1),
  last_event_seq INTEGER NOT NULL CHECK (last_event_seq > 0),
  source TEXT CHECK (source IN ('profile_form', 'conversation')),
  source_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
  updated_at INTEGER NOT NULL CHECK (updated_at >= 0),
  CHECK ((value_json IS NULL AND source IS NULL AND source_message_id IS NULL) OR
         (value_json IS NOT NULL AND source IS NOT NULL)),
  CHECK (source_message_id IS NULL OR source = 'conversation'),
  PRIMARY KEY (user_id, preference_key)
);

CREATE TABLE profile_mutations (
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  operation_id TEXT NOT NULL CHECK (length(operation_id) > 0),
  request_digest TEXT NOT NULL CHECK (length(request_digest) = 64),
  preference_key TEXT NOT NULL CHECK (length(preference_key) > 0),
  outcome TEXT NOT NULL CHECK (outcome IN ('applied', 'stale')),
  resulting_revision INTEGER NOT NULL CHECK (resulting_revision >= 0),
  created_at INTEGER NOT NULL CHECK (created_at >= 0),
  PRIMARY KEY (user_id, operation_id)
);
CREATE INDEX profile_mutations_created_idx ON profile_mutations(created_at);

ALTER TABLE sessions ADD COLUMN owner_user_id TEXT REFERENCES users(id);
CREATE INDEX sessions_owner_idx ON sessions(owner_user_id, created);
ALTER TABLE resume_library ADD COLUMN owner_user_id TEXT REFERENCES users(id);
CREATE INDEX resume_library_owner_idx ON resume_library(owner_user_id, deleted);
ALTER TABLE messages ADD COLUMN profile_intent_seq INTEGER CHECK (profile_intent_seq > 0);

PRAGMA user_version=8;
COMMIT;
```

`reset_operation_id` 与恢复记录的同主体关系由领取和完成事务验证，完成时限定 `users.id` 与 `reset_operation_id` 同时匹配，避免旧恢复操作解锁新操作。

## 3. 档案生命周期与冲突

| 动作 | 入口与语义 | 提交行为 |
| --- | --- | --- |
| 新增 | 设置页填写空字段，或对话明确要求今后保存 | 无物理行时预期版本为 0；已有清除标记时用其版本。保存有效值与来源 |
| 修改／替换 | 改单项，或明确说整个列表换成某项 | 对一个键更新，列表使用 `set` 表示整组替换 |
| 追加 | “也考虑 AI 应用岗” | 仅允许列表字段 `append`，在事务内按当前值合并去重 |
| 删除／恢复默认 | 设置页清除，或明确说忘掉该项 | 将值、来源和来源消息清空，推进版本与顺序。有效值回退到产品默认或空 |
| 精确召回 | 查看档案或填充任务入参 | 查询 `user_id + key`，读取当前有效值。返回 `unset`、`cleared` 或 `set`，显示当前值及版本 |
| 含糊候选 | “最近也看看全栈岗” | 聊天提供建议，首版不建持久候选表。只有之后明确确认的用户动作可以写入 |

**写入事务。** 已鉴权的用户消息入库时，原子分配单调的 `profile_intent_seq`。UI 更新在通过版本检查后，从同一用户的 `profile_seq` 取序。对话提取在事务外运行，输出注册键、操作和值。提交时核对来源消息归属、确认表达及顺序，要求新序号高于该字段的 `last_event_seq`。一个消息针对同一键的多种意图先合并成一项，仍有歧义就问用户。稍后确认的动作使用确认消息的序号。

UI 的 `expected_revision` 先于分配序号校验，避免旧页面在较晚到达时覆盖新值。字段更新和幂等记录同事务提交。相同幂等 ID 与摘要重放只返回首次操作状态和版本，同 ID 不同内容返回 `409`。重放体不保存旧偏好值。档案清除标记保留到账号清理。旧消息没有顺序就不能异步回写，幂等记录过期后，字段顺序仍能挡住已处理的旧消息。

| 案例 | 写入前 | 写入后 |
| --- | --- | --- |
| “以后模拟面试用英文” | `interview.language` 未设置，有效值 `zh-CN` | `"en"`，`revision=1`，来源为当前消息 |
| “这次用英文” | 档案语言为 `"zh-CN"` | 档案不变，本次输入覆盖为 `en` |
| “也考虑 AI 应用岗” | 主目标 `"前端全栈"`，备选 `["前端开发"]` | 主目标不变，备选追加为 `["前端开发","AI 应用岗"]` |
| “以后主要投 AI 应用岗” | 与上一行结果相同 | 主目标改为 `"AI 应用岗"`；备选清单保留。消费端合并主备时去重 |
| 消息序号 40 的英文提取晚到，设置页已经改中文 | 该字段已经是中文，序号 41 | 返回 `stale`，保持中文 |
| 消息序号 40 的提取晚到，用户已经清除 | 值为 SQL NULL、序号 41、版本 5 | 保持已清除。新明确设置分到序号 42 后可以写入 |
| 同一消息消费两次 | 第一次修改得到版本 6 | 第二次重放返回版本 6，不再写。两标签页都持版本 6 时，先提交的一方写成 7，另一方收到冲突并刷新 |

## 4. 接口契约

请求类型为 JSON。除特殊情况外，失败返回 `{"code":"PROFILE_VERSION_CONFLICT","trace_id":"tr_01"}` 一类结构。经认证的冲突可带最新版本号；`429` 带 `Retry-After`。认证过期用 `401`，访问别人的资源或无归属旧资源统一 `404`，来源或 CSRF 校验失败用 `403`，字段格式错误用 `422`。后端依据已验证会话取得用户 ID，接口无需接收客户端指定的用户 ID。

账号成功响应中的 `user` 只包含当前用户 ID 和可显示邮箱。`GET /api/auth/me` 还返回用于变更请求的会话绑定 CSRF 值，前端内存持有。浏览器同时维护多个标签页时，各页收到退出通知后关闭流并清空私有数据，服务端撤销是最终依据。

| 方法与路径 | 鉴权及实际请求字段 | 成功示例 | 错误与前端表现 | 幂等及并发 |
| --- | --- | --- | --- | --- |
| `POST /api/auth/register` | 匿名同源，`email:string, password:string`。确认密码只在表单内校对 | `202 {"status":"check_email"}` | `422 INVALID_INPUT` 标字段；邮箱已存在仍显示查收邮件；`429 RATE_LIMITED` 显示重试时间；`503 AUTH_UNAVAILABLE` 显示稍后重试 | 供应商处理重复邮箱，应用邮箱与 IP 限流。供应商超时不自动重复发信 |
| `POST /api/auth/email/resend` | 匿名同源，`email:string` | `202 {"status":"check_email"}` | 已注册与未知邮箱统一提示；`429` 显示冷却，`503` 显示发信暂不可用 | 注册和重发共享邮箱发信冷却预算，同时应用各自的动作限流 |
| `POST /api/auth/email/verify` | 匿名同源，`verification_token:string`，用途由入口固定，不接受指定用户 | `200 {"user":{"id":"u_01","email":"user@example.com"}}` 并设置 Cookie。若已存在本地账号只返回 `200 {"status":"verified_sign_in_required"}` | `400 LINK_INVALID_OR_USED` 显示重发入口；`429` 等待；`503` 提示先试登录或重发 | 供应商一次消费，首次本地用户按主体唯一性创建。回调已消费而本地未完成时，可用账号密码重新登录建立映射 |
| `POST /api/auth/login` | 匿名同源，`email:string, password:string` | `200 {"user":{"id":"u_01","email":"user@example.com"}}`，下发新 Cookie | `401 INVALID_CREDENTIALS` 统一提示。只有正确密码并确认未验证时显示 `403 EMAIL_UNVERIFIED` 并可重发；`409 SIGN_IN_RETRY` 重新登录；`429` 提示等候；`503` 暂不可用 | 重复登录允许独立本地会话。提交前检查供应商主体、重置状态和代次，迟到的旧认证结果不得签发有效会话 |
| `GET /api/auth/me` | 有效 Cookie，无请求体 | `200 {"user":{"id":"u_01","email":"user@example.com"},"csrf_token":"<session-bound-value>"}` | `401 AUTH_REQUIRED` 显示登录；`503` 或超时显示重试，保留网络错误语义 | 只读，过期、撤销或旧代次立即拒绝 |
| `POST /api/auth/logout` | 同源；有效 Cookie 时核对 CSRF，无请求体 | `204`，撤销当前会话并清 Cookie | `403 CSRF_INVALID` 提示刷新；网络错误显示可重试 | 相同会话重复撤销返回 `204`，不存在或已失效会话也清 Cookie；不影响其他有效设备会话 |
| `POST /api/auth/password/forgot` | 匿名同源，`email:string` | `202 {"status":"check_email"}` | 统一显示查收邮件；`422` 校验；`429` 冷却；`503` 稍后重试 | 按邮箱和 IP 原子限流，供应商返回未知状态时不立即补发 |
| `POST /api/auth/password/reset` | 同源，`recovery_token:string, new_password:string`。邮件落地页提交一次，确认密码不发送 | `204`，返回登录表单 | `400 LINK_INVALID_OR_USED` 请求新链接；`409 RESET_IN_PROGRESS` 显示正在处理或待确认；`422` 定位密码；`429` 冷却；`503 RESET_OUTCOME_UNKNOWN` 提示状态待确认 | 供应商令牌一次消费。本地按账号条件领取，将授权仅在此请求内存使用。旧会话先失效，最终结果按操作 ID 条件提交 |
| `GET /api/me/profile-card` | 登录 Cookie，可选 `keys`，只接受注册键；省略时读取档案 | `200 {"fields":{"interview.language":{"state":"set","value":"zh-CN","effective_value":"zh-CN","revision":3,"source":"conversation"}}}` | `401` 登录；`422 UNKNOWN_FIELD` 检查请求；`503` 重试 | 只读快照。不把默认值反写成用户设置 |
| `PUT /api/me/profile-card/fields/{key}` | 登录 Cookie、CSRF、`Idempotency-Key`；`operation:set或append, value, expected_revision:int` | `200 {"status":"applied","key":"interview.language","revision":4}` | `409 PROFILE_VERSION_CONFLICT` 先读当前值再决定是否重提；`409 IDEMPOTENCY_CONFLICT` 提示请求冲突；`422` 显示字段限制 | 比较版本、推进顺序、更新字段和幂等写入同事务。对话调用同一业务服务，无额外公开候选写入接口 |
| `DELETE /api/me/profile-card/fields/{key}?expected_revision=4` | 登录 Cookie、CSRF、`Idempotency-Key`；键和版本来自路径与查询 | `200 {"status":"applied","key":"interview.language","revision":5}` | `401` 登录；`409` 重新核对；`422` 无效字段 | 写清除标记且不留旧值。相同请求重放返回原版本。首次清除尚未设置的字段也保留顺序，挡住在途旧提取 |

`state=unset` 表示没有记录，版本为 0。 `state=cleared` 表示保留了清除版本，`value:null`。返回 `effective_value` 时按字段默认补齐。正常确认密码不提交，密码约束由后端和身份服务统一校验，正式长度上限待供应商联调确定。配置服务端初筛、供应商限流与站内接口限流时，避免给真实邮箱和不存在邮箱产生可区分的公开响应。配置 Supabase 邮件模板与 HTTPS 回调后实测一次性用途、失效和重放。

### 密码重置的边界

1. 请求已通过同源、限流和输入校验，先用供应商检验一次性恢复凭据并取得主体。对应本地身份存在时，在短事务中占用该用户的恢复操作，增加 `session_epoch`，写 `auth_recoveries.pending`。尚无本地账号的已验证身份，可在同一事务内建立用户和身份映射并领取操作。
2. 紧接着在事务外调用供应商修改密码。自领取起旧 Cookie 均不再有效，`pending/unknown` 阻止签发新会话。供应商临时授权在请求结束时丢弃。
3. 确定成功或确定失败时，按操作 ID 写终态、释放状态。旧代次保持失效。确定失败时允许重新登录后发起新的操作。发生超时、返回不确定、进程在外部调用前后崩溃时转为 `unknown`，不凭旧令牌自动重试、不直接解锁。上线前需验证供应商能够确认业务结果或确定旧请求已无副作用，并定稿安全解除未决状态的流程。未验证前该路径是上线阻塞项。
4. 登录先取得本地 ID 和代次，再事务外校验密码，提交时再次比较。旧结果不能越过重置事务。已存在账号的验证邮件回调不代替登录。

## 5. 新对话上下文示例

拟新增 `POST /api/sessions` 创建已绑定账号的业务会话，接收空对象，返回 `201 {"session_id":"s_01"}`。会话创建请求使用同源 Cookie、CSRF 和幂等键。同一账号与请求 ID 重放返回原会话，同 ID 不同内容返回 `409`。新会话没有上一线程的选区、JD、简历或临时偏好。

用户在新会话上传简历，发送「根据我刚上传的简历，做 7 天面试计划，这次用英文」：

1. FastAPI 从 Cookie 得到 `u_01`，核对会话 `s_01` 和本轮附件 ID、当前可读版本。附件未就绪或归属不符则先反馈状态。
2. 分类只取得当轮消息和必要附件信息，得到 `interview_plan`、`days=7`、临时语言 `en`。
3. 档案读取服务按 `u_01 + keys` 查 `career.primary_role` 和 `interview.language`。例如岗位为「前端全栈」、默认语言为 `zh-CN`。本轮明确 `en` 覆盖默认语言，档案不改。旧会话资料和未选中的 JD 不进入本次上下文。
4. 只交付本任务的字段。资源读取入口接收本轮 verified 引用并复核上下文的用户，题库入口接收方向和授权范围，生成入口接收所需的证据、天数和输出语言。登录凭据、姓名、联系方式、全量偏好都不传给模型。

```json
{
  "task": "interview_plan",
  "session_id": "s_01",
  "actor_user_id": "u_01",
  "resources": {
    "resume": {"kind": "upload", "id": "up_01", "generation": 1},
    "job_description": null
  },
  "parameters": {
    "days": {"value": 7, "source": "current_message"},
    "language": {"value": "en", "source": "current_message"},
    "target_role": {"value": "前端全栈", "source": "profile", "revision": 2}
  }
}
```

上例是服务端交给任务的输入。用户与归属标识用于后端核验，模型只收任务所需的内容。无附件的普通概念问答可以只读当前问题。

### 5.1 档案读取与上下文装配性能

首版沿用 SQLite，登录态、归属、撤销和长期偏好都从数据库核对。新建空会话不读取档案，确定任务后按 `user_id + preference_key` 最多批查一次所需字段。本轮已明确的值可省查，装配结果在本轮内复用。按鉴权、档案读取、资料加载、装配分别观察查询次数和 P50／P95。

| 数据 | 首版 | 何时考虑 Redis |
| --- | --- | --- |
| 会话、归属和长期偏好 | SQLite 鉴权与精确读取 | 缓存命中不得替代权限或撤销校验 |
| 认证限流 | SQLite 原子计数 | 多实例或写锁竞争明显后考虑原子计数与过期。同窗口保持同一计数后端 |
| 可复用的资料提取结果 | 按已授权资源与版本读取 | 重复解析成本明显时考虑。按用户、资源版本、处理版本隔离，先核权再使用，过期用于回收 |

验收覆盖普通问答不查档案、已明确的本轮语言不查询默认语言、清除后新任务即时生效。后续接 Redis 时再测回源、故障、跨账号和撤权。

## 6. 归属关系和代码影响

```mermaid
flowchart TD
    A["用户"] --> B["聊天会话 · 直接归属"]
    A --> C["正式简历 · 直接归属"]
    A --> D["登录会话与偏好 · 直接归属"]
    B --> E["Run、消息与上传原件"]
    E --> F["事件、诊断与改写建议"]
    E --> G["改写文档映射"]
    C --> G
    C --> H["简历版本、切片与搜索索引"]
```

| 文件或入口 | 基线行为 | 拟变更 |
| --- | --- | --- |
| [backend/app.py](../backend/app.py) | SQLite 初始化、自动迁移、上传、状态、PDF、草稿及上传事件。按调用方传来的 session ID 查上传历史 | 加认证及档案路由，迁移到 v8。上传前检查并绑定会话。现有按需建会话路径必须通过统一归属入口，可在过渡期接受客户端会话 ID 后原子创建并校验归属。详情、PDF、草稿、命令、SSE 由 Run 追溯会话。上传历史查询必须按当前账号约束，传入的会话集合仅用于缩小范围 |
| [backend/chat.py](../backend/chat.py) | `GET/POST /api/chat/{session_id}/messages`，按会话查消息并按需建立会话 | 先核对所有者和附件，再读取或提交。为已登录用户消息分配写入顺序。现有 `INSERT ... VALUES` 改用明确列名 |
| [backend/chat_runtime.py](../backend/chat_runtime.py) | 流式消息受理、运行命令和 `/api/chat/{session}/runs/{run}/events` | 核对会话与 Run 同归属，工作进程凭已绑定用户、会话和材料继续。浏览器订阅检查对应登录会话 |
| [backend/resumes.py](../backend/resumes.py) | `GET /api/resumes` 以及按 ID 保存、删除正式简历 | 列表、写入、删除以及索引候选都按正式简历所有者过滤。新建写入归属，版本和切片随父资料 |
| [backend/rewrite.py](../backend/rewrite.py) | `/api/rewrite/{session}` 下的来源、版本 PDF、运行、诊断、事件、建议与命令 | 核对会话、Run、上传源、建议、简历版本的一致归属。 `rewrite_documents` 同时验证 `source_id` 和 `resume_id` 所属账号一致。读取诊断与执行替换都要检查，不能只检查 URL 中的会话 |
| [backend/models.py](../backend/models.py) · [backend/model_gateway.py](../backend/model_gateway.py) | 模型状态、连接和工具测试，部署共享服务端模型配置 | 所有模型设置接口要求登录。测试会消耗额度，增加受控限流并使用固定测试材料。响应不暴露密钥。首版保持部署共享配置 |
| [xinglv-frontend/src/app/App.tsx](../xinglv-frontend/src/app/App.tsx) · [storage.ts](../xinglv-frontend/src/lib/storage.ts) | 启动时请求简历及恢复会话，浏览器存储键按应用前缀 | 首次先还原登录态，再请求私有资源；缓存按账号隔离。退出或切换时撤掉前一账号请求、事件流、预览 URL 和内存状态。原无归属浏览器缓存不自动并入新账号 |
| [UploadPreview.tsx](../xinglv-frontend/src/features/resumes/UploadPreview.tsx) · [ResumeGallery.tsx](../xinglv-frontend/src/features/resumes/ResumeGallery.tsx) · [rewriteApi.ts](../xinglv-frontend/src/features/resumes/rewriteApi.ts) | 预览、上传历史、命令、按事件游标断线续接 | 同源会话鉴权，`401` 统一收口。退登切号关闭事件源，历史列表与预览按账号重新加载 |
| [ModelDialog.tsx](../xinglv-frontend/src/features/models/ModelDialog.tsx) · [Chrome 扩展说明](../Xinglv-Chrome-Extension/INSTALL.md) | 模型弹窗触发测试，扩展独立运行 | 模型测试按账户入口处理。扩展安装检测保持独立，首版不新增扩展长期会话或绑定表 |

已有 `commands` 的幂等 scope 在读写前先核对父资源，新增账号相关请求按用户或匿名限流主体隔离。SSE 握手和续订核对会话与 Run，并在输出前及心跳阶段重复确认会话有效性。退出后的关闭延时受心跳上限约束。已授权的后台任务是否继续由其业务状态决定，退出后旧网页不能再读取结果。

## 7. 迁移与回滚

1. **迁移准备。** 暂停写入，使用 SQLite 一致性备份方法取得可恢复快照，记录 `user_version`、表行数、归属映射和旧资源数。测试用新库和备份副本分别演练。
2. **应用 v8。** 在 `BEGIN IMMEDIATE` 中建表、索引、补列并更新 `user_version`。失败回滚。新代码上线前，把所有位置式 `INSERT INTO sessions/messages VALUES` 改用列名，并测试启动恢复分支。旧代码不可直接面对新增列的数据库。
3. **历史归属。** 仅依据可信的迁移映射或显式本地导入绑定旧会话与简历。检查改写映射两端归属、Run 与附件链路、正式版本和 FTS 来源。未知资料保持 `owner_user_id IS NULL`，个人业务查询排除，浏览器旧缓存也不能直接认领。新记录创建时必须带所有者。
4. **发布核对。** 登录后用两个真实测试账号查所有入口；核对行数、`foreign_key_check`、无归属过滤、索引和旧数据链路。切换认证前，禁止旧程序在新库继续写。
5. **回滚。** 迁移失败用事务回滚。发布后要回滚应用时，先停止流量并导出新写入的账号业务数据，评估是否能保留，再恢复旧应用与 v7 一致性备份。对外仍保持维护状态，直到重新启用认证与归属校验。外部身份服务和已发送邮件不能随 SQLite 自动回滚，需另行核对待验证账号和邮件状态。

## 8. 验收清单

| 用例 | 观察结果 |
| --- | --- |
| 双标签页并发同邮箱注册，两个验证回调 | 身份服务只有一个主体；本地只有一个用户及身份关联；异常分支可以由正常登录恢复 |
| 同一验证链接、同一恢复链接各提交两次 | 每个凭据最多被供应商消费一次；第二次提示失效或继续登录；复跑不重复签发会话或修改密码 |
| 暂停旧密码登录请求，完成密码重置，再放行旧请求 | 旧请求不能签发有效 Cookie。并测供应商超时及进程在外部调用前后崩溃，未决时不误解锁 |
| 网页退出、密码重置后用旧 Cookie 读取并续订 SSE | 新请求返回 `401`；已有事件流在已定窗口内关闭；敏感写入提交前拒绝旧会话 |
| A/B 两账号互换会话、上传、版本 PDF、Run、建议、诊断、SSE ID | 统一 `404`，数据内容、事件及搜索结果均不泄漏；无归属旧资源也被隔离 |
| 清除偏好后释放较早的异步模型提取 | 提取报告 stale，旧值不复活，新的显式设置可成功 |
| 同消息重复处理、双标签页同版本编辑、同幂等键换请求体 | 同动作只提交一次，旧版本返回冲突，同键不同体拒绝 |
| 新建对话，用当前附件生成计划，且本轮语言覆盖默认 | 只串入已授权的当前附件、相关档案及本轮参数，无旧会话 JD、临时条件或邮箱 |
| 邮箱发信测试、未登录门禁、数据库升级与回滚演练 | 测真实邮件到达和一次性消费；未登录首屏无私有请求；保留历史数据并核对隔离 |

## 9. 待定项

| 待定项 | 初步建议 | 影响 |
| --- | --- | --- |
| 身份服务及 SMTP | 先验证 Supabase 邮箱密码方式和可用的低成本 SMTP。测试目标用户常用邮箱的送达和超时 | 注册、验证和密码找回可用性。供应商未决重置的可验证恢复是上线条件 |
| 登录、链接及重置有效期 | 登录绝对时长先按 7 天评估。验证与恢复链接分别采用供应商可配置的短期限，最终用真实收信、链接扫描和失败回退定稿 | 重新登录频率、风险窗口、重发体验 |
| 邮件与认证限流 | 邮件发送按邮箱跨动作先用 60 秒冷却做试验；另设邮箱和可信来源 IP 窗口。最终阈值根据供应商限额及测试结果确定 | 邮费、暴力请求防护与多人共享 IP 的体验 |
| SSE 注销检查周期 | 对已有流建议先用 5 秒上限做联调，压测连接数量、查询量与关闭延迟 | 退出后的最长观察窗口与数据库读压力 |
| 幂等记录与操作保留期 | 幂等记录建议覆盖至少一天的客户端重试窗口，之后依靠字段顺序防止旧动作复活。恢复未决记录保留到结果确定 | 追踪能力、数据库容量和删除策略 |
| 旧本地数据导入与账号注销细节 | 旧资料默认隔离，先验证受控映射导入。注销规则和保留时限另行确认 | 用户历史资产保留和账号退出体验 |

## 10. 本稿验证记录

已核对远端基线、工作区、两张 PNG 设计稿、`001.sql`–`007.sql`、SQLite 启动逻辑、实际 FastAPI 路由及相应前端调用。文档中的建议值、迁移、SQL 和接口尚未实施。当前阶段不接身份服务、不执行迁移、不改变前端或后端代码。

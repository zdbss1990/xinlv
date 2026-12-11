# 行履 To C 账号与结构化用户档案技术设计

基线：`zdbss1990/xinlv` 的 `workspace-integration`，`69f3f523e6c06e446b899659f4585e557a927d28`。既有账号实现基线为 `b340d12`。本版首选本地用户名和密码，取代 v8 的邮箱身份方案。

## 1. 现状、范围与选型

| 领域 | 基线现状 | 首版拟新增或调整 |
| --- | --- | --- |
| 账户入口 | [原登录稿](images/account-login-modal.png)和[原注册稿](images/account-registration-modal.png)提供样式参考 | 复用弹窗，改为用户名与密码。注册成功立即登录，用户名重复时在字段下显示「已注册」 |
| 数据库 | React、FastAPI 与 SQLite，已有关联账号、会话、档案和归属的 v8 迁移 | v9 单独新增本地凭据表，保留 v8 普通业务记录和历史身份数据 |
| 资源归属 | 已有聊天会话级附件校验，缺用户级归属；上传历史按客户端传入的会话 ID 集合查询 | 通过登录主体做资源和操作鉴权。账号与聊天会话分别建模 |
| 档案与长期偏好 | 无持久化的用户结构化档案 | 用户可通过对话查看、修改或清除记忆。首版沿用对话界面和现有设置入口，无需新增档案卡页面 |
| Chrome 扩展 | 独立扩展及本地能力 | 保留安装检测。账号绑定与手机号、短信、团队角色均暂缓 |
| 本期边界 | 已有会话、Run 和 SSE | 只定义与账号、资料归属和上下文输入有关的边界。会话摘要、滑动窗口、向量记忆和后续 Agent 工作流另议 |

FastAPI 在同站 API 下验证本地用户名和密码，不依赖外部身份或发信服务。用户名去掉首尾空格后只允许 3–32 位英文大小写字母、数字、下划线和连字符，入库时转小写并唯一。密码采用 Argon2id，注册与密码登录保留 SQLite 原子限流和进程级密码计算并发上限。

站内采用同源 API，生产环境通过 HTTPS 下发 `__Host-xinglv_session`，属性为 `Path=/; Secure; HttpOnly; SameSite=Lax`，不设 Domain。会话值为服务端生成的 32 字节随机数，库里存摘要。状态变更请求校验 Origin，使用 JSON 和同源自定义请求头，Cookie 鉴权的变更加校验绑定会话的 CSRF 值。匿名注册和登录同样检查 Origin。敏感响应设置 `Cache-Control: no-store`。密码、凭据哈希和 Cookie 不进入业务日志。

参考：[OWASP 密码存储](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) · [OWASP 会话管理](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) · [OWASP 资源鉴权](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)

## 2. SQLite 逐表逐字段

时间统一为 UTC Unix 秒，示例使用整数。下表中「无」指必须由写入方显式提供，「NULL」表示允许为空。个人数据和凭据派生值不进通用日志。注销事务和个人资料法定保留期限另行定稿，账号注销前先撤销会话和业务访问。

### 2.1 `users` 与 `local_credentials`

账号模块。`users` 是归属主体，`local_credentials` 是本地认证凭据。历史 `user_identities`、重置字段和恢复表保留供迁移追溯，本版不再从这些表取得登录身份。业务资源归属引用采用 RESTRICT。

| 表名 | 字段 | SQLite 类型 | 空值／默认 | 约束与索引 | 来源、修改者、读写时机 | 敏感性／清理 | 示例 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| users | id | TEXT | 非空／无 | PK | 后端首次验证身份时生成，每次鉴权读取 | 私有标识，账号清理末尾删除 | `u_01` |
| users | status | TEXT | 非空／active | active 或 disabled | 账号服务创建或停用，每次鉴权读取 | 私有状态，随账号删除 | `active` |
| users | session_epoch | INTEGER | 非空／0 | ≥0 | 新会话保存并核对当前代次，后续需要整体撤销时可递增 | 内部状态，随账号删除 | `0` |
| users | profile_seq | INTEGER | 非空／0 | ≥0 | 档案服务在接受显式设置或接收用户消息时分配顺序 | 内部状态，随账号删除 | `41` |
| users | created_at | INTEGER | 非空／无 | ≥0 | 后端创建时写，支持账户展示 | 私有元数据，随账号删除 | `1797000000` |

| local_credentials | user_id | TEXT | 非空／无 | PK、FK → users | 后端注册时在同事务绑定 | 私有标识，随账号级联删除 | `u_01` |
| local_credentials | username | TEXT | 非空／无 | UNIQUE，3–32 位小写 ASCII 字母、数字、下划线和连字符 | 注册时规范化写入，登录精确查询 | 登录标识，随账号级联删除 | `demo_user` |
| local_credentials | password_hash | TEXT | 非空／无 | 非空 | 后端哈希后保存，登录验证时读取 | 凭据派生值，不返回或记录，随账号删除 | `$argon2id$…` |
| local_credentials | created_at | INTEGER | 非空／无 | ≥0 | 注册时后端写入 | 私有元数据，随账号删除 | `1797000000` |

v8 邮箱账号和资料继续绑定原 `user_id`；未绑定本地凭据的历史账号不受理新登录，其旧 Cookie 无法访问私有业务。新注册不认领历史身份或资源。

### 2.2 `auth_sessions` 与 `auth_request_limits`

会话撤销、过期、用户状态和代次在读取时核对。注册与登录按来源 IP 和规范化用户名原子计数；过期桶清理。v8 的 `auth_recoveries` 保留历史数据，本版不读写。

| 表名 | 字段 | SQLite 类型 | 空值／默认 | 约束与索引 | 来源、修改者、读写时机 | 敏感性／清理 | 示例 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| auth_sessions | token_digest | TEXT | 非空／无 | PK，长度 64 | 后端签发时写摘要，每次请求由 Cookie 计算后查 | 凭据派生数据，过期或撤销后按保留期清掉 | 64 位十六进制摘要 |
| auth_sessions | user_id | TEXT | 非空／无 | FK → users，INDEX(user_id, revoked_at) | 签发时绑定，鉴权和退出读取 | 私有标识，随账号删除 | `u_01` |
| auth_sessions | session_epoch | INTEGER | 非空／无 | ≥0 | 签发时复制当前代次，鉴权比对 | 内部状态，随会话删除 | `2` |
| auth_sessions | created_at | INTEGER | 非空／无 | ≥0 | 后端签发时写 | 私有元数据，随会话删除 | `1797000000` |
| auth_sessions | expires_at | INTEGER | 非空／无 | > created_at，INDEX | 签发时计算，鉴权与清理读取 | 私有元数据，随会话删除 | `1797604800` |
| auth_sessions | revoked_at | INTEGER | 可空／NULL | ≥ created_at | 退出时写，鉴权读取 | 私有元数据，随会话删除 | `NULL` |
| auth_settings | key | TEXT | 非空／无 | PK | 后端服务生成或查密钥时用。固定为 rate_secret 或 profile_hmac | 内部配置键，随数据库安全归档 | `rate_secret` |
| auth_settings | value | TEXT | 非空／无 | 单键唯一由主键保障 | SQLite 随机值，限流和幂等摘要使用，运行时不输出 | 密钥，只由后端读取并随数据库保护 | 64 位十六进制值 |
| auth_request_limits | action | TEXT | 非空／无 | 联合 PK，枚举 | FastAPI 确认当前动作后写 | 内部元数据，窗口到期清理 | `register` |
| auth_request_limits | subject_digest | TEXT | 非空／无 | 联合 PK，长度 64 | 以服务端密钥分别对规范化用户名、可信来源 IP 做 HMAC，校验并计数 | 可关联的派生信息，窗口到期清理 | 64 位十六进制摘要 |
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

### 2.6 SQLite DDL

以下先保留历史 `008.sql`，用于说明从 v7 升级所需的结构。邮箱相关表与列属于历史结构。执行端须已打开 `foreign_keys`。下列 ALTER 只加可空归属，旧数据后续按可信映射核对。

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

当前本地账号迁移 `009.sql`：

```sql
BEGIN IMMEDIATE;

CREATE TABLE local_credentials (
  user_id TEXT NOT NULL PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  username TEXT NOT NULL UNIQUE
    CHECK (length(username) BETWEEN 3 AND 32 AND username NOT GLOB '*[^a-z0-9_-]*'),
  password_hash TEXT NOT NULL CHECK (length(password_hash) > 0),
  created_at INTEGER NOT NULL CHECK (created_at >= 0)
);

PRAGMA user_version=9;
COMMIT;
```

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

账号成功响应只返回用户 ID、用户名及当前会话的 CSRF 值。邮箱验证、重发、找回和重置路由退出本版。

| 方法与路径 | 鉴权及实际请求字段 | 成功示例 | 错误与前端表现 | 幂等及并发 |
| --- | --- | --- | --- | --- |
| `POST /api/auth/register` | 匿名同源，`username:string, password:string`。确认密码只在前端校对 | `201`，返回用户摘要及 CSRF，设置 Cookie，立即进入工作台 | `409 USERNAME_TAKEN` 在用户名框下显示「已注册」；`422` 校验输入；`429` 显示等待时间 | 用户与凭据同事务写入；唯一约束防止并发重复注册，冲突时回滚新用户 |
| `POST /api/auth/login` | 匿名同源，`username:string, password:string` | `200`，返回用户摘要及 CSRF，设置 Cookie | 用户名不存在、密码错误统一 `401 INVALID_CREDENTIALS`；`429` 限流 | 按规范化用户名精确查询，Argon2id 校验在写事务之外，签发时复核账号和凭据 |
| `GET /api/auth/me` | 有效 Cookie | `200 {"user":{"id":"u_01","username":"demo_user"},"csrf_token":"<session-bound-value>"}` | `401` 显示登录；网络失败可重试 | 只读，过期、撤销和非本地账号会话均拒绝 |
| `POST /api/auth/logout` | 同源，已登录时附 CSRF | `204`，撤销会话并清 Cookie | `403` 提示刷新，无响应可重试 | 重复退出可安全执行 |

| `GET /api/me/profile-card` | 登录 Cookie，可选 `keys`，只接受注册键；省略时读取档案 | `200 {"fields":{"interview.language":{"state":"set","value":"zh-CN","effective_value":"zh-CN","revision":3,"source":"conversation"}}}` | `401` 登录；`422 UNKNOWN_FIELD` 检查请求；`503` 重试 | 只读快照。不把默认值反写成用户设置 |
| `PUT /api/me/profile-card/fields/{key}` | 登录 Cookie、CSRF、`Idempotency-Key`；`operation:set或append, value, expected_revision:int` | `200 {"status":"applied","key":"interview.language","revision":4}` | `409 PROFILE_VERSION_CONFLICT` 先读当前值再决定是否重提；`409 IDEMPOTENCY_CONFLICT` 提示请求冲突；`422` 显示字段限制 | 比较版本、推进顺序、更新字段和幂等写入同事务。对话调用同一业务服务，无额外公开候选写入接口 |
| `DELETE /api/me/profile-card/fields/{key}?expected_revision=4` | 登录 Cookie、CSRF、`Idempotency-Key`；键和版本来自路径与查询 | `200 {"status":"applied","key":"interview.language","revision":5}` | `401` 登录；`409` 重新核对；`422` 无效字段 | 写清除标记且不留旧值。相同请求重放返回原版本。首次清除尚未设置的字段也保留顺序，挡住在途旧提取 |

`state=unset` 表示没有记录，版本为 0。 `state=cleared` 表示保留了清除版本，`value:null`。返回 `effective_value` 时按字段默认补齐。确认密码不提交。注册密码允许 8–256 字符。数据库唯一约束是注册查重的最终判断，首版没有独立用户名查询接口。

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
| [backend/app.py](../backend/app.py) | SQLite 初始化、自动迁移、上传、状态、PDF、草稿及上传事件。按调用方传来的 session ID 查上传历史 | 加认证及档案路由，迁移到 v9。上传前检查并绑定会话。现有按需建会话路径必须通过统一归属入口，可在过渡期接受客户端会话 ID 后原子创建并校验归属。详情、PDF、草稿、命令、SSE 由 Run 追溯会话。上传历史查询必须按当前账号约束，传入的会话集合仅用于缩小范围 |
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
2. **应用 v8 后再应用 v9。** 在 `BEGIN IMMEDIATE` 中建表、索引、补列并更新 `user_version`。失败回滚。新代码上线前，把所有位置式 `INSERT INTO sessions/messages VALUES` 改用列名，并测试启动恢复分支。旧代码不可直接面对新增列的数据库。
3. **历史归属。** 仅依据可信的迁移映射或显式本地导入绑定旧会话与简历。检查改写映射两端归属、Run 与附件链路、正式版本和 FTS 来源。未知资料保持 `owner_user_id IS NULL`，个人业务查询排除，浏览器旧缓存也不能直接认领。新记录创建时必须带所有者。
4. **发布核对。** 登录后用两个真实测试账号查所有入口；核对行数、`foreign_key_check`、无归属过滤、索引和旧数据链路。切换认证前，禁止旧程序在新库继续写。
5. **回滚。** 迁移失败用事务回滚。发布后要回滚应用时，先停止流量并导出新写入的账号业务数据，评估是否能保留，再恢复旧应用与 v7 一致性备份。对外仍保持维护状态，直到重新启用认证与归属校验。恢复旧版代码前，先备份和评估 v9 新注册用户及资料的保留方式。

## 8. 验收清单

| 用例 | 观察结果 |
| --- | --- |
| 双标签页并发注册同一个规范化用户名 | 一条用户和凭据记录，一次 201 和一次 409；冲突项显示「已注册」 |
| 错误密码与不存在的用户名 | 都返回 401；正确密码能使用大小写等价的用户名登录 |
| 网页退出后用旧 Cookie 读取并续订 SSE | 新请求返回 `401`；已有事件流在已定窗口内关闭；敏感写入提交前拒绝旧会话 |
| A/B 两账号互换会话、上传、版本 PDF、Run、建议、诊断、SSE ID | 统一 `404`，数据内容、事件及搜索结果均不泄漏；无归属旧资源也被隔离 |
| 清除偏好后释放较早的异步模型提取 | 提取报告 stale，旧值不复活，新的显式设置可成功 |
| 同消息重复处理、双标签页同版本编辑、同幂等键换请求体 | 同动作只提交一次，旧版本返回冲突，同键不同体拒绝 |
| 新建对话，用当前附件生成计划，且本轮语言覆盖默认 | 只串入已授权的当前附件、相关档案及本轮参数，无旧会话 JD、临时条件或邮箱 |
| 注册门禁、数据库升级与回滚演练 | 验证注册提交后直接进入工作台；未登录首屏无私有请求；保留历史数据并核对隔离 |

## 9. 待定项

| 待定项 | 初步建议 | 影响 |
| --- | --- | --- |
| 登录有效期 | 网页会话当前为 7 天 | 重新登录频率和风险窗口 |
| 认证限流 | SQLite 按 IP、用户名与动作计数，密码计算设置并发上限 | 高频请求的响应时间及资源消耗 |
| SSE 注销检查周期 | 对已有流建议先用 5 秒上限做联调，压测连接数量、查询量与关闭延迟 | 退出后的最长观察窗口与数据库读压力 |
| 幂等记录与操作保留期 | 幂等记录建议覆盖至少一天的客户端重试窗口，之后依靠字段顺序防止旧动作复活 | 追踪能力、数据库容量和删除策略 |
| 旧本地数据导入与账号注销细节 | 旧资料默认隔离，先验证受控映射导入。注销规则和保留时限另行确认 | 用户历史资产保留和账号退出体验 |

## 10. 本稿验证记录

本版以用户名注册、并发去重、本地密码登录及真实 Chromium 字段提示为核心验收。具体结果见 [个人账户与研发验收交付记录](Account-Implementation-Acceptance.md)。

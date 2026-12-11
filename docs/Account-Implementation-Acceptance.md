# 个人账户与研发验收交付记录

本记录前半部分保留 v8 邮箱版的历史验收。当前用户名版以文末记录为准。

目标分支为 `workspace-integration`。开发基线为 `69f3f523e6c06e446b899659f4585e557a927d28`。实施前发现技术规格在本地工作区尚未提交，保留并补全了规格。另一份工作区的独立提交未改动。[账号需求与 API 设计](Account-Requirements-and-API-Design.md)

| 批次 | 范围 | 代表用例 |
| --- | --- | --- |
| AUTH-01／02／03 与 MIG-01 | 邮箱登录、验证、密码恢复、迁移、登录弹窗 | AUTH-LINK、AUTH-RESET、MIG-V7、BROWSER-ACCOUNT |
| OWN-01 | 会话、简历、PDF、改写、诊断、SSE 归属和模型入口门禁 | OWN-PDF、HTTP-PREVIEW、BACKEND-REGRESSION |
| PREF-01／CTX-01 | 偏好读写、清除、防迟到写入、按需批量装配新对话 | PREF-REVISION、CTX-FIRST |
| QA-01 | 本地用例运行器、测试面板、固定命令目录和 CI 调用 | test_acceptance、FRONTEND-FAST、BROWSER-ACCOUNT |

运行命令以目录为准：

```text
python backend/acceptance_catalog.py OWN-PDF
python backend/acceptance_catalog.py all
python backend/acceptance_catalog.py BROWSER-ACCOUNT
```

面板的失败证据是测试的原始退出结果、断言和受限日志。独立测试环境创建临时数据库。真实邮箱配置、供应商重置结果未知时的对账、真实付费模型和 Chrome 扩展实机额外验收。迁移和回滚演练只对备份副本与临时库执行。正式环境先备份再上线，具体回滚条件见技术规格。

## 本地执行结果

- `python backend/acceptance_catalog.py all`：前端类型、构建及 5 条测试通过；后端 66 条测试通过；单项账号、偏好和 v7 副本迁移通过；HTTP 预览与两个真实服务进程之间的 SSE 续读通过。
- `CHROMIUM_PATH=<本地 Chromium> python backend/acceptance_catalog.py BROWSER-ACCOUNT`：真实 Chromium、Vite 和 FastAPI 通过登录门禁、上传、A 预览、B 访问 404、退出后旧 Cookie 401，且验收页能运行和呈现 OWN-PDF 五步结果。外部邮件供应商由隔离的身份测试夹具替代，本项只验证浏览器与行履自身的服务交互。
- 生产前端产物不含研发验收 API 字符串；自动化验证生产后端该入口返回 404。
- 未验证项：真实邮件和 SMTP、供应商结果未知状况的在线对账、付费模型、Chrome 扩展侧栏实机。其他历史浏览器脚本需在具备对应测试账号和模型设置的隔离环境运行。


## v9 用户名账号验收

验证覆盖真实本地密码哈希校验、大小写与首尾空格规范化、并发提交只有一个 201、
重复用户名返回 409、用户名输入框显示「已注册」，以及退出和跨账号权限回归。
邮箱、短信和找回密码没有运行入口，也不需要配置身份服务。

本地结果：后端 67 项通过，前端构建及 5 项测试通过。真实 Chromium 验证本地注册、
同名提示、账号登录、PDF 访问隔离、注销及研发验收面板；使用临时 SQLite，
注册和登录调用真实行履后端。v8 旧身份、简历归属及 v7 迁移回滚用例通过。

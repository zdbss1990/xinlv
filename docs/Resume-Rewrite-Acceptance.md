# 简历模块改写验收报告

日期 2026-12-03 · 分支 `workspace-integration`

FastAPI 与 Vite 联调在 Linux 云端执行。测试模型为本机可控 HTTP 服务，后端测试用临时 SQLite 和合成简历。生产模型没有参与验收。

## 验收结果

| 场景 | 结果 | 实测证据 |
|---|---|---|
| PDF 连续页、模块高亮、跨页只显示一个 TAG | 通过 | Chromium 检查两个页面及一个模块 TAG；后端测试检查两个项目拆分、个人优势合并、一个模块含跨页坐标 |
| 点击「引入对话」后再发送 | 通过 | Chromium 捕获请求，发送前无改写 run 请求；发送后有且仅有一个 |
| 主对话与右侧对比同一建议 | 通过 | Chromium 从历史消息打开浮层并核对改写正文；后端核对消息建议 ID 和建议正文一致 |
| 刷新后重新打开对比、继续调整 | 通过 | Chromium 刷新后从历史打开原建议，编辑浮层恢复原要求；下一轮请求含上一条建议 ID |
| 撤回后拒绝应用、重复确认、应用与撤回并发 | 通过 | Python 接口测试；并发返回一个 200、一个 409；同幂等键回放相同结果 |
| 旧版本冲突，撤销保存新版，原版保留 | 通过 | Python 接口测试验证基线冲突和版本 1、2；核对原版 PDF 字节；Chromium 可切到原版 |
| 版本确实只替换目标模块 | 通过 | 两个项目和个人优势夹具中更新一个项目，另外两个模块的结构与内容逐项相等 |
| 等待 JD 时真正重启 FastAPI，接着补参 | 通过 | 两个 Uvicorn 进程连接同一临时库，补参后相同 run 从执行代次 1 进入 2 并发布 |
| SSE 按游标回放，不重复执行 | 通过 | Python 测试带 Last-Event-ID 回放，受控模型调用次数保持为一次 |
| 撤权时拒绝旧 Worker 发布 | 通过 | 阻塞测试模型，删除源上传后放行，检查建议表无记录 |
| 可疑候选禁止应用 | 通过 | 把原文中的 React 40% 改成 Vue 70% 的夹具被标为待核对，应用返回冲突 |
| trace 追到节点与入库版本 | 通过 | 对同一 run 查询 SQLite 节点及版本，日志输出包含执行代次和目标模块 |
| 线上模型语义准确率、多模板识别率、Windows 实机 | 未验证 | 识别使用标题规则和低置信时手动确认。字段、数字、技术词和部分职责变动有规则校验，任意中文改写的事实等价性仍需评测 |

## 复测命令

在仓库根目录创建并安装 README 所述环境。后端与前端构建可分别运行：

```bash
(cd backend && python -m unittest discover -s tests -v)
npm --prefix xinglv-frontend run build
npm --prefix xinglv-frontend test
```

HTTP 重启和浏览器测试使用受控模型，先开一个终端运行：

```bash
node xinglv-frontend/tests/rewrite-model.mjs
```

保留模型服务，再运行 `python backend/tests/rewrite_restart_smoke.py`。浏览器复测需 Chromium 与 playwright-core，可用环境变量 `CHROMIUM_PATH` 和 `PLAYWRIGHT_MODULE` 指向已安装的可执行文件和包入口。启动一套隔离测试服务，并在另一终端运行：

```bash
XINGLV_DEV_API_PORT=18118 XINGLV_DEV_WEB_PORT=15178 \
XINGLV_DB=/tmp/xinglv-rewrite-browser.sqlite \
XINGLV_MODEL_BASE_URL=http://127.0.0.1:18117 XINGLV_MODEL_NAME=controlled-rewrite npm run dev
```

```bash
XINGLV_TEST_URL=http://127.0.0.1:15178/ node xinglv-frontend/tests/rewrite.browser.mjs
```

## 实测 Trace 摘要

```text
HTTP 重启 smoke
trace_id=f7ec643ffa9b499fbbe1ca23d8c483a4
run_id=c44c4426f0cb4d899c12012eab7cce7e
generation=1  bind_section VERIFIED → load_evidence WAITING_INPUT
generation=2  bind_section VERIFIED → load_evidence VERIFIED
generation=2  generate_candidate MODEL_REPLIED → validate_candidate VERIFIED
generation=2  publish_suggestion SUCCEEDED

应用与撤销测试
trace_id=497246554d4a4a2fac609a0d5e808913
bind_section → load_evidence → generate_candidate → validate_candidate → publish_suggestion
apply → undo → 当前版本 v2
```

改写使用固定 Python 节点与 SQLite 状态恢复。现有 `checkpoints` 存每代最后的节点，`rewrite_runs` 保存冻结的模块版本与输入引用数据。该实现未引入 LangGraph。已派发模型请求时如果进程中断，任务标记失败并可重新发送，避免在请求是否计费未知时自动重跑。队列和等待输入的任务可以在进程重启后继续。部署仍为单机单服务，沿用当前会话范围校验。

## 快捷 TAG 与输入栏增量验收

日期 2026-12-03。复用同一套 FastAPI、受控模型服务和 Chromium 测试环境。

| 场景 | 结果 | 证据 |
|---|---|---|
| 自由对话、导入按钮、文件卡同排 | 通过 | Chromium 检查工具栏 `nowrap`、文件区溢出可横滚、长文件名省略。1400px 级桌面和 900px 视口通过 |
| PDF 选区留白 | 通过 | 描边扩展 8px，页面容器裁切描边。覆盖样式 `pointer-events: none`，点击范围仍然是原矩形。原有 PDF 预览与替换回归通过 |
| 快捷项默认背景、多选和反选 | 通过 | Chromium 检查未选有背景、选中颜色切换、两个标签可同时选中、重按后取消 |
| 只选 TAG，未填写文字 | 通过 | Chromium 验证引入不发请求，Enter 发出 `text=""` 与所选 ID。Python 返回 202，并把白名单指令交给受控模型 |
| 删除快捷 TAG 或模块 TAG | 通过 | 请求记录显示删去的 ID 未发送，其余 ID 和手写要求保留。移除模块后快捷项一并移除，手写要求仍在 |
| 空请求、未知 ID、快捷项触发补 JD | 通过 | Python 用例检查空白与未知 ID 返回 422；仅选 `tailor_to_job` 进入 `waiting_input`，补 JD 后同一 run 成功。真实重启 smoke 也通过 |
| 历史恢复和原链路回归 | 通过 | 刷新后从历史打开，继续调整恢复上次快捷项；修改后新 run 关联上一建议。旧的纯文字改写、对比、替换、撤回及普通聊天测试通过 |
| Windows 实机、真实模型的改写质量 | 未验证 | 本轮只用云端 Chromium 与受控模型验证交互和请求契约 |

复测命令（启动受控模型、隔离服务，并按上文配置浏览器环境）：

```bash
(cd backend && python -m unittest discover -s tests -v)
npm --prefix xinglv-frontend run build
npm --prefix xinglv-frontend test
python backend/tests/rewrite_restart_smoke.py
XINGLV_TEST_URL=http://127.0.0.1:15178/ node xinglv-frontend/tests/rewrite-shortcuts.browser.mjs
XINGLV_TEST_URL=http://127.0.0.1:15178/ node xinglv-frontend/tests/rewrite.browser.mjs
```

## 岗位描述补充卡验收

| 场景 | 结果 | 实测证据 |
|---|---|---|
| 普通问答、通用 TAG、已带 JD 的定向改写 | 通过 | Chromium 等到模型回复并核对补参卡数量为 0。同轮可用标记行提供 JD，如 `岗位描述：…`。接口测试另验证模糊提到岗位不触发 |
| 定向且缺 JD | 通过 | 对话中只创建一张左对齐的助手补参卡，位于对应用户消息正下方。JD 为空时仅主动作不可用，主输入框保留 |
| 刷新和切换会话 | 通过 | 切走时等待卡从界面移除，返回和刷新后由会话接口恢复。初测发现对话与输入框的 React key 重复，已修复并复测 |
| 补交继续 | 通过 | 延迟受控模型让「已补充 · 处理中」可观察；命令响应、SSE 和最终建议使用原 run，同一轮只有一条建议 |
| 转通用 | 通过 | 保持同一 run，`effective_mode=general`；模型仍收到精简等快捷要求和手写内容，跳过定向模板且无 JD；继续执行不再等待 |
| 取消、并发、归属 | 通过 | Chromium 刷新后仍显示已取消，表单已关闭。后端并发测试一个动作成功，另一个 409；同幂等键回放，跨会话请求 404 |
| Trace 与重启恢复 | 通过 | 运行事件保留 `JD_REQUIRED`，节点轨迹记录动作、模式与最终结果。受控日志断言不含简历与 JD 正文。真实 FastAPI 重启流程回归通过 |
| 外部模型质量与 Windows 实机 | 未验证 | 浏览器联调使用受控模型和云端 Chromium |

服务启动命令与前文一致。启动受控模型时设置 `REWRITE_MODEL_DELAY_MS=1500`，并让测试脚本使用同一延迟变量以核对处理中状态。

```bash
REWRITE_MODEL_DELAY_MS=1500 node xinglv-frontend/tests/rewrite-model.mjs
(cd backend && python -m unittest discover -s tests -v)
npm --prefix xinglv-frontend run build
npm --prefix xinglv-frontend test
python backend/tests/rewrite_restart_smoke.py
XINGLV_TEST_URL=http://127.0.0.1:15180/ REWRITE_MODEL_DELAY_MS=1500 node xinglv-frontend/tests/job-description-card.browser.mjs
XINGLV_TEST_URL=http://127.0.0.1:15180/ node xinglv-frontend/tests/rewrite-shortcuts.browser.mjs
XINGLV_TEST_URL=http://127.0.0.1:15180/ node xinglv-frontend/tests/rewrite.browser.mjs
```

实测脱敏轨迹 `trace_id=956fe57516994c998a857e2562f359f4`。第一代 `load_evidence/WAITING_INPUT`，第二代 `continue_general/ACCEPTED → bind_section/VERIFIED → load_evidence/VERIFIED → generate_candidate/MODEL_REPLIED → validate_candidate/VERIFIED → publish_suggestion/SUCCEEDED`。最终模式为 `general`。

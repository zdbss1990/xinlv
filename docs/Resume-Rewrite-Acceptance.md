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

# 行履 · PC 工作台

Vite + React + TypeScript + Tailwind CSS。项目包含工作台、简历、发现职位、我的职位、模拟面试和知识库。页面约定见 `AGENTS.md` 和 `docs/Frontend-UI.md`。

## 前端启动

使用 Node.js 22.13+ 或 24 LTS。进入仓库根目录运行。

```bash
npm ci
npm run dev
```

默认打开 http://localhost:5173（端口占用时以终端输出为准）。构建产物位于 `dist/`，运行 `npm run preview` 可本地预览构建结果。

```bash
npm run typecheck
npm test
npm run build
npm run preview
```

## 后端运行状态

本仓库目前只包含可运行的 Vite 前端，简历及业务样本存放在浏览器本地，运行前端无需启动独立 API、数据库或 Worker。PDF 正文由浏览器读取。对话流式显示使用前端模拟数据。

工程方案中的 API、LangGraph Worker、SQLite、RAG 和服务端 SSE 仍是待实现的后端规格。当前没有对应的后端启动命令或环境变量配置。模型设置中的测试按钮做本地格式校验，无法用于验证真实后端连接。

## 可验证的交互

- 用户气泡靠右，助手正文、岗位表与透明进度区域靠左。
- 城市、最低月薪和通勤上限默认留空。按需展开「筛选条件」填写后发送。样本规则筛选由浏览器执行。
- 生成时点击暂停，当前位置被冻结，继续从同一位置打字。停止保留已显示的部分回复。重新打开页面后，原在途运行恢复为已暂停。
- 通过岗位详情加入待投。右上角分别打开待投清单与简历预览。左侧支持新建和切换会话。
- 模型设置可编辑服务商、模型和地址。测试按钮只做格式校验，API Key 不会保存。通用聊天附件操作只演示文件名标签；「导入简历」入口会读取文件正文。

## 源码结构

| 路径 | 责任 |
|---|---|
| `src/app` | 工作台骨架、导航和跨模块状态 |
| `src/components` | Button、IconButton、Chip、Drawer、Modal、DataTable、Empty |
| `src/features/chat` | 消息、编辑器、可折叠进度、模拟运行状态机 |
| `src/features/jobs` | 示例数据、岗位表、待投清单、详情 |
| `src/features/models` | 模型设置和本地格式验证 |
| `src/features/resumes` | 简历导入、编辑和预览 |
| `src/lib`、`src/styles` | 本地持久化、Tailwind 主题与复用样式 |
| `tests` | 暂停、停止、完成与规则筛选的状态测试 |
| `docs` | 前端页面约定、参考模块边界和对话实施规格 |

当前运行使用本地样本和定时驱动的流式演示。接真实模型及 SSE 的协议、恢复语义和 QA 用例见 docs。

## 图稿校准版

- Ant Design 5 用于交互组件，保持行履布局和颜色。
- 工作台词槽按需展开，直接在标签里输入，可删除条件。简历库与抽屉采用卡片，并支持二次确认删除。
- 新建面试为独立两步向导。语言、作答方式、面试官声音可以选择；当前启用中文文字场次。麦克风和扬声器按钮用于本机设备自检。
- 从发现职位进入「招聘侧栏预览」可试用本地筛选、草稿和待投交互。

工作台首页、简历抽屉和简历库均可点击「导入简历」，支持 TXT、Markdown 和有可提取文字的 PDF。从工作台导入后留在当前对话，右侧自动打开「我的简历」抽屉，预览未保存的正文，可在抽屉内编辑或保存。从简历库导入则进入预填编辑面板。确认保存后才更新简历库。扫描件可改用有文本层的 PDF，或将正文保存为 TXT 后导入。

## 当前文档

- [产品需求 v1.7](docs/BossHelp-PRD-v1.7.md)
- [Agent 工程方案 v1.9](项目图片/BossHelp-Agent-Engineering-Plan-v1.9.md)
- [架构自检 v1.0](docs/BossHelp-Architecture-Self-Review-v1.0.md)
- [前端页面约定](docs/Frontend-UI.md)

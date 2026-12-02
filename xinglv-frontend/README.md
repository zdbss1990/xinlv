# 行履 · PC 工作台

Vite + React + TypeScript + Tailwind CSS。项目包含工作台、简历、发现职位、我的职位、模拟面试和知识库。页面约定见 `AGENTS.md` 和 `docs/Frontend-UI.md`。

## 本地启动

建议 Node.js 22.13+ 或 24 LTS。

```bash
npm ci
npm run dev
```

在浏览器打开终端显示的本地地址。构建产物位于 `dist/`。

```bash
npm run typecheck
npm test
npm run build
npm run preview
```

## 可验证的交互

- 用户气泡靠右，助手正文、岗位表与透明进度区域靠左。
- 城市、最低月薪和通勤上限默认留空。按需展开「筛选条件」填写后发送。样本规则筛选由浏览器执行。
- 生成时点击暂停，当前位置被冻结，继续从同一位置打字。停止保留已显示的部分回复。重新打开页面后，原在途运行恢复为已暂停。
- 通过岗位详情加入待投。右上角分别打开待投清单与简历预览。左侧支持新建和切换会话。
- 模型设置可编辑服务商、模型和地址。测试按钮只做格式校验，API Key 不会保存。附件操作只演示文件名标签。

## 源码结构

| 路径 | 责任 |
|---|---|
| `src/app` | 工作台骨架、导航和跨模块状态 |
| `src/components` | Button、IconButton、Chip、Drawer、Modal、DataTable、Empty |
| `src/features/chat` | 消息、编辑器、可折叠进度、模拟运行状态机 |
| `src/features/jobs` | 示例数据、岗位表、待投清单、详情 |
| `src/features/models` | 模型设置和本地格式验证 |
| `src/features/resumes` | 简历示例预览 |
| `src/lib`、`src/styles` | 本地持久化、Tailwind 主题与复用样式 |
| `tests` | 暂停、停止、完成与规则筛选的状态测试 |
| `docs` | 前端页面约定、参考模块边界和对话实施规格 |

当前运行使用本地样本和定时驱动的流式演示。接真实模型及 SSE 的协议、恢复语义和 QA 用例见 docs。

## 图稿校准版

- Ant Design 5 用于交互组件，保持行履布局和颜色。
- 工作台词槽按需展开，直接在标签里输入，可删除条件。简历库与抽屉采用卡片，并支持二次确认删除。
- 新建面试为独立两步向导。语言、作答方式、面试官声音可以选择；当前启用中文文字场次。麦克风和扬声器按钮用于本机设备自检。
- 从发现职位进入「招聘侧栏预览」可试用本地筛选、草稿和待投交互。
- `docs/BossHelp-PRD-v1.3.md`、`docs/BossHelp-Agent-Engineering-Plan-v1.2.md` 同步记录页面与接口设计。

工作台、简历抽屉和简历库均可点击「导入简历」。当前支持 TXT 或 Markdown，读取后直接进入编辑面板，手动修改并保存后更新简历库。待投、AI 改写和外部同步各自独立。

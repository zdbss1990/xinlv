# Xinglv 简历 PDF 分页选区修复与 DeepSeek 默认模型接通实施指令

> 版本：v1.0  
> 仓库：`zdbss1990/xinlv`  
> 基线分支：`workspace-integration`  
> 语言：中文优先  
> 本任务包含两个相互独立的交付：A. PDF 页内选区边界修复；B. DeepSeek 真实模型配置与连接测试。

---

## 一、任务总目标

请直接基于当前仓库已有代码实施，不要重新设计整个产品，不要只写分析文档。

本次要解决两个真实问题：

1. **简历 PDF 选区 / 切片不能跨页串联。** 当前简历章节分组可能把第 N 页末尾和第 N+1 页开头合并成一个逻辑选区，导致用户点击某个模块时高亮区域、选区文本、改写证据或定位范围不准确。必须把“页面上的可视选区”严格限制在单页，同时保留必要的跨页章节语义关联。
2. **DeepSeek 模型目前没有真正接通。** 当前模型设置弹窗存在“本地演示、仅格式检查”的行为；后端聊天和简历改写虽然已经读取环境变量，但没有完整的设置、真实连接测试、模型能力验证和默认配置闭环。请完成服务端安全配置、真实 API 测试和前端状态展示。

两个任务都必须沿用现有 Xinglv 白蓝 UI 风格和业务流程。不得推倒首页，不得引入另一套模型管理系统。

## 二、必须先检查的现有实现

先检查并记录当前分支和工作区状态，再阅读：

### PDF / 简历选区相关
- `backend/pdf_blocks.py`
- `backend/rewrite_sections.py`
- `backend/rewrite.py`
- `backend/app.py`
- `backend/tests/test_pdf_project_boundaries.py`
- `xinglv-frontend/src/features/resumes/PdfPage.tsx`
- `xinglv-frontend/src/features/resumes/UploadPreview.tsx`
- `xinglv-frontend/src/features/resumes/rewriteApi.ts`

### 模型相关
- `backend/chat.py`
- `backend/app.py`
- `backend/.env.example`
- `xinglv-frontend/src/features/models/ModelDialog.tsx`
- `xinglv-frontend/src/app/App.tsx`
- `xinglv-frontend/src/lib/storage.ts`
- `xinglv-frontend/tests/rewrite-model.mjs`
- `xinglv-frontend/package.json`
- 后端启动脚本 / Vite 代理配置 / 现有测试。

先确认实际接口、配置加载顺序、前端 localStorage 使用方式和当前测试。不得假定文档描述等于代码已经实现。

---

## 三、任务 A：修复 PDF 页内选区与切片边界

### A1. 先明确产品交互定义

页面上的 PDF 选区是一个**单页、可视、可定位的矩形或多个同页矩形集合**，不允许一个可点击选区跨越两张 PDF 页面。

请区分三个概念：

1. **页面选区 Page Slice**：用户在 PDF 页面上看到并点击的选区，必须且只能属于一个 page_number。
2. **章节 / 语义分组 Logical Section**：例如“项目经历”章节，语义上可以跨多页，但不能因此把多页 bbox 合并成一个跨页矩形。
3. **改写目标 Rewrite Target**：本轮真正交给模型改写的内容，必须由用户确认的一个或多个 Page Slice 组成，并记录每个 Slice 的页码、anchor、原文和来源版本。

章节跨页时，UI 应显示为“项目经历（第 1 页）”“项目经历（第 2 页）”等页内子选区；如需跨页整体改写，必须由用户明确多选这些页内片段，UI 清楚显示已选页码与片段数，不能默默扩大范围。

### A2. 核心边界规则

- 每一个可点击 hitbox / Slice 只能属于一个 PDF 页。
- 一个 Slice 的 bbox 必须完全落在所属页的坐标系内，归一化坐标范围为 0–1 或由当前坐标转换明确保证在页面边界内。
- 禁止把不同 page_number 的 bbox 做 min/max 合并。
- 禁止使用跨页的首尾坐标构造一个大矩形。
- 页面顶部 / 底部相邻页的文本不能因为距离近、字体相似或章节延续而被误合并成同一个可视 Slice。
- 页码必须参与 anchor、Slice ID、区域映射和验证。
- PDF 页面旋转、缩放、懒加载和滚动定位必须继续正确。
- 用户点击第 N 页选区时，只能高亮第 N 页对应区域，不能在第 N+1 页出现同一 hitbox 的延伸。
- 任何跨页逻辑章节必须拆成按页存储的 slices，并以 section_id / parent_id 关联；不能丢失原章节上下文。

### A3. 后端数据模型建议

在不破坏旧数据的前提下，将结构演进为明确的页内片段结构，字段可按现有模型适配：

```json
{
  "section_id": "logical-section-id",
  "title": "项目经历",
  "kind": "项目",
  "parent_id": null,
  "slices": [
    {
      "slice_id": "page-1-slice-id",
      "page": 1,
      "anchors": ["page:1:line:12", "page:1:line:13"],
      "text": "仅第 1 页中属于该片段的正文",
      "regions": [
        { "page": 1, "bbox": [0.1, 0.2, 0.9, 0.5] }
      ]
    },
    {
      "slice_id": "page-2-slice-id",
      "page": 2,
      "anchors": ["page:2:line:1", "page:2:line:2"],
      "text": "仅第 2 页中属于该片段的正文",
      "regions": [
        { "page": 2, "bbox": [0.1, 0.1, 0.9, 0.4] }
      ]
    }
  ]
}
```

以上是目标语义示例，不要求机械照抄字段。必须明确：
- 旧版 section / anchors / regions 数据如何兼容读取。
- 新数据如何写入。
- API 返回结构如何版本化或兼容。
- RewriteRequest 如何绑定精确 slice 集合。
- Evidence 如何逐一指向原始 page + anchor。
- 版本冲突时如何拒绝应用建议。

### A4. 分组算法要求

检查 `group_blocks()` 当前按章节标题、项目标题和工作经历标题聚合 blocks 的实现。

必须保证：
- 分组可以跨页保持逻辑章节关系，但输出可视 Slice 时按 page_number 分桶。
- 绝不跨页聚合 bbox。
- 跨页章节每页生成独立 slice_id。
- 页首没有标题的续页内容，可以在有充分结构证据时关联到上一逻辑章节，但不能仅凭“它是下一页”就认定归属。
- 结构不明确的块标记为“待确认范围”，让用户选择，不得让模型猜测。
- 多栏 PDF、日期列、项目标题、页眉页脚、页码、空白行不得造成跨页错误合并。
- 同一页内一个章节由多个不连续 bbox 组成时，可以保留多个 regions，但这些 regions 必须都属于同一页。

### A5. 前端 PDF 呈现要求

基于现有 `PdfPage.tsx` 的 Canvas + overlay + Popover 交互修复，不要换掉 PDF.js，不要改变现有 UI 风格。

期望交互：
- PDF 仍在右侧预览区域展示。
- 每页分别渲染本页 Slice 的高亮框。
- 点击某个高亮框，弹出原有“修改这个模块”小窗口。
- 窗口显示章节名和页码，例如“修改：项目经历 · 第 2 页”。
- 修改输入框、快捷优化标签、“确认高亮范围是要改写的模块”和“引入对话”按钮继续保留。
- 已选内容在对话输入区显示页码与片段标记。
- 如果用户明确多选跨页片段，显示“已选择第 1、2 页，共 2 个片段”，并允许逐片段取消。
- 不允许因为点击单页 Slice 就自动带入同一逻辑章节的其他页内容。

### A6. 必须增加的测试

至少覆盖以下 PDF fixture / 单元测试：

1. 单页项目经历：选区仅包含该页。
2. 项目经历在第 1 页开始、第 2 页续写：输出两个独立 Page Slice。
3. 第 1 页底部与第 2 页顶部文本：不得合并 bbox。
4. 第 2 页没有重复章节标题：可在证据充分时关联父章节，但 Slice 仍是第 2 页独立区域。
5. 同一页一个章节多个不连续 bbox：保留多个 regions，不扩大到中间无关内容。
6. 双栏简历：左右栏不能错误跨列 / 跨页合并。
7. 页面旋转 90 / 180 / 270 度：overlay 位置仍准确。
8. 页面缩放和滚动懒加载：高亮位置不漂移。
9. 用户只选第 1 页 Slice：模型输入和证据不包含第 2 页内容。
10. 用户明确选择两页 Slice：模型输入只包含这两个明确选择的片段，并保留页码证据。
11. 旧数据兼容：升级前已保存的简历仍可预览和改写。
12. 资源版本发生变化：拒绝过期 Slice 的应用。

---

## 四、任务 B：真正接通 DeepSeek，并设为默认模型

### B1. 当前发现与修复方向

当前代码中：
- `ModelDialog.tsx` 默认显示 DeepSeek，但描述仍为“当前为本地演示，可检查配置格式”。
- “测试连接”当前只校验 URL / 文本格式，没有发出真实模型请求。
- 前端输入的 API Key 只保存在组件临时 state，保存 profile 的逻辑只保存 provider / endpoint / model。
- 后端 `chat.py` 通过 `XINGLV_MODEL_BASE_URL`、`XINGLV_MODEL_NAME`、`XINGLV_MODEL_API_KEY` 环境变量请求 OpenAI-compatible `/chat/completions`。
- 简历改写 `rewrite.py` 的 `rewrite_candidate()` 复用了 `chat.model_reply()`，因此模型配置问题会同时影响普通问答和简历改写。
- `App.tsx` 的 profile 当前保存在前端本地状态；不能把 API Key 放入 localStorage。

请以实际代码复核以上事实，有变化则以代码为准。

### B2. 默认模型目标

将 DeepSeek 设为 Xinglv 本地开发环境默认模型：

- 服务商：DeepSeek
- API Base URL：`https://api.deepseek.com`
- 默认模型：`deepseek-chat`
- API 路径由后端统一拼接为 OpenAI-compatible Chat Completions 路径；不得重复拼接 `/chat/completions`。
- 模型名、Base URL、API Key 从后端环境变量读取。
- 默认模型 profile 可在 UI 中显示，但 API Key 只能保存在后端环境 / Secret Store。
- 不要求用户每次打开工作台重新选模型。
- 如果未配置 API Key，界面明确显示“尚未配置”，不能显示“已连接”。
- 不允许把 Key 返回给前端；前端只获取 masked / configured 状态。

### B3. API Key 安全要求

**绝不把用户在聊天里发送的 Key 写入代码、Git、文档、测试快照、日志、数据库明文或前端 localStorage。**

由用户在本机生成新 Key 并写入 `backend/.env`（该文件必须在 .gitignore 中）或操作系统环境变量。仓库只提交 `.env.example`，其中只保留空占位符。

需要：
- 检查 `.gitignore` 是否忽略 `.env`、`.env.*`，但允许提交 `.env.example`。
- 确认启动脚本实际加载 `backend/.env`；如果没有加载，明确补上安全加载方案。
- 不允许日志输出 Authorization header、Key、完整请求头或密钥片段。
- 后端错误返回前端时必须脱敏，不能把供应商原始响应中的敏感内容直接回显。
- 不允许在浏览器中直接请求 DeepSeek API。
- 不允许把 Key 放到 Vite 环境变量（VITE_*）或前端构建产物。
- 提供 Windows PowerShell 配置步骤，Key 由用户自己粘贴到本机，不要求用户把 Key 发给 Agent。
- 用户已经在聊天中暴露过的旧 Key 必须提示撤销；不得继续使用它做连接测试。

### B4. 后端配置与连接测试

请完成服务端配置闭环：

1. 统一读取并校验 Base URL、Model Name、API Key、超时和最大输出 Token。
2. 启动时检查配置，但 Key 缺失不应导致整个应用无法启动；模型功能应显示未配置。
3. 新增真实模型连接测试 API，例如 `GET /api/models/status` 和 `POST /api/models/test`（端点命名可适配现有 API 规范）。
4. Test API 必须由后端发起最小真实请求，验证：
   - DNS / 网络可达。
   - HTTP 状态成功。
   - 返回结构可解析。
   - choices[0].message.content 非空。
   - 实际 model 字段 / 响应元数据合理（如供应商提供）。
5. 设置合理连接和读取超时；处理 401、403、429、5xx、超时、DNS、无效 JSON、空响应。
6. 测试响应只返回 success、provider、model、latency_ms、safe_error_code、checked_at；绝不返回 Key。
7. 普通聊天和简历改写都通过同一个 Model Adapter / Gateway；不要两处各写一套 HTTP 调用。
8. Function Calling / Tool Calling 需要单独测试：如果当前模型适配器尚未支持 tools，明确实现支持或准确标记不支持，不能把普通文本请求成功等同于 Function Calling 成功。
9. 模型不可用时，任务进入明确失败 / 可重试状态，不生成假回答、不伪装成功。
10. 对模型调用记录 trace_id、run_id、model、latency、token usage（若响应提供）、reason_code；不记录密钥和不必要的简历全文。

### B5. 前端模型设置 UI

沿用 Xinglv 当前白蓝色、轻量弹窗风格，不要做独立模型管理后台。

设置弹窗保留：
- 服务商
- API 地址
- 模型名称
- API Key 输入（密码框）
- 测试连接
- 保存 / 取消

改为真实状态：
- 未配置
- 正在测试
- 连接成功（显示模型和延迟）
- 鉴权失败
- 网络失败
- 请求受限 / 额度问题
- 模型暂不可用

交互规则：
- API Key 输入后提交到后端安全设置接口；保存成功后清空前端输入框。
- 再次打开弹窗只显示“已配置”，绝不回显原 Key。
- “测试连接”调用真实后端测试接口。
- 连接成功后可将 DeepSeek 设为默认模型。
- 工作台顶部 / 模型选择器显示当前默认模型名称和连接状态。
- 未配置或连接失败时，聊天输入仍可使用，但明确提示模型未连接。
- 不允许只把前端 profile 写入 localStorage 就声称模型配置已生效。

### B6. Windows 本地配置说明

提交一份中文说明，按项目真实启动方式给出 PowerShell 步骤：
- 复制 `backend/.env.example` 为 `backend/.env`。
- 使用安全方式编辑 `backend/.env` 并粘贴用户新生成的 Key。
- 确认 `backend/.env` 不会被 Git 跟踪。
- 重启后端服务。
- 在模型设置中点击“测试连接”。
- 通过普通问答测试真实回复。
- 通过简历选区改写测试结构化输出和证据验证。
- 如何诊断 401、429、timeout、模型名错误。
不要要求用户把 Key 贴进聊天或终端历史命令参数。

---

## 五、整体验收标准

### PDF 选区
- 视觉选区绝不跨页。
- 页码与 slice_id / anchors / bbox 一致。
- 只选择一页时，后端改写输入严格只包含该页所选内容。
- 跨页整体修改必须用户明确选择多个页内片段。
- 原有 PDF 预览、快捷优化、引入对话、建议对比、确认替换、撤回和撤销均正常。
- 不改变首页整体布局和白蓝 UI 风格。

### DeepSeek
- Key 不出现在前端、Git、日志、API 响应和截图中。
- 默认 DeepSeek profile 生效。
- 真实 Test API 返回可验证连接结果。
- 普通聊天真实调用成功。
- 简历改写真实调用成功，返回结构化 Candidate 且 evidence 能在原文中逐字找到。
- Function Calling 单独验证，不能只测文本聊天。
- 未配置 / 鉴权失败 / 限流 / 超时均有准确 UI 状态。
- 不允许 Mock 成功冒充真实连接成功。

### 工程交付
- 先跑现有测试并记录基线。
- 新增后端和前端测试。
- 执行 lint / typecheck / build / pytest 或仓库现有等效命令。
- 对关键流程提供真实本机或集成环境测试证据。
- 任何未执行测试标记“未验证”。
- 分两个独立提交：`fix: enforce page-scoped resume slices` 与 `feat: configure and verify DeepSeek model gateway`。
- 更新 `backend/.env.example`、中文 Windows 配置说明和验收记录。
- 不要提交真实 API Key。

## 六、实施顺序

1. 冻结工作区和测试基线。
2. 先完成 PDF 分页选区的数据模型、分组算法和后端测试。
3. 完成前端页内 Slice 呈现和精确引用。
4. 完成 DeepSeek Model Gateway / 安全配置 / Test API。
5. 接入现有 ModelDialog 和默认模型状态。
6. 分别完成 PDF 端到端和 DeepSeek 真实调用验收。
7. 提交两个独立 Commit，汇报文件、测试命令、结果和未验证项。

**最高原则：PDF 可视选区必须单页，语义章节可以跨页但必须显式拆片；模型 Key 只能在服务端安全保存，连接成功必须由真实供应商响应证明。保留 Xinglv 已有 UI 和业务体验，不要推倒重做。**

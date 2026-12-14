# RES-STRUCTURED-01 · 结构化简历渲染切换（历史实验，默认入口已撤回）

**2026-12-14 生效修正：** 用户要求保留上传 PDF 的原始视觉、原有选区框/浮层/快捷 Tag/操作位置。工作台恢复原 PdfPage 单一预览及原确认替换接口，不再自动套用 HTML 模板，不增加切换按钮、主题工具栏或第二预览。此前已保存的结构化版本不删除、不覆盖；用同一 PDF 预览显示其历史内容，因坐标不对应暂不允许选区，用户可沿用撤销恢复此前版本。以下为历史实验记录，不代表现行默认方案；任意 PDF 编辑后的原样式保真仍未解决。

## 决策（2026-12-13）
用户确认参考 HTML section、原生列表、CSS 版面原理。行履采用自己的白底蓝色模板，不复制第三方界面。替代此前以原 PDF 为编辑权威的路径；保留原件只读查看与历史版本兼容。不是 PDF→Word 高保真转换，也不承诺任意原模板视觉一致。

## 结构
原件 PDF/DOCX/TXT/MD → 已有导入/业务切片 + 原始锚点 → 统一语义模型（schema_version、template、theme、sections、paragraph/bulletList/orderedList） → HTML/CSS 统一模板 → 浏览器原生 DOM、自动换行 → Playwright Chromium CSS print / 用户浏览器打印。

现有 LangGraph、事实确认、会话用户归属、原始页面锚点、版本号、幂等、撤销继续复用。新 UI apply 明确传 layout_mode=structured；确认事务只更新目标 section text 与 presentation 标记，不走 PyMuPDF 擦除、字体重绘/原位容量校验。版本内容保存所有归属与未归属原文块；已有版本存储表复用，无新表。旧 API 未指定新模式时保持原逻辑；已进入结构化版本的新编辑继续结构化提交。撤销恢复原版本标记和正文。原始文件字节不变。

## 技术实现
- backend/structured_resume.py：以现有 anchors 与文本构成可序列化模型；原文未分组块也纳入；唯一性检查，HTML 全量转义；native section/p/ul/ol/li；固定原生 A4 print CSS，浏览器负责分页，不裁剪长正文。仅文本模板，不自动迁移原 PDF 图片和装饰；缺少可提取页面时不进行结构化提交。
- GET document 提供 structured_document、structured_html；前端 StructuredResume 使用无脚本 sandbox iframe，真实 DOM click/key 绑定已有选区和 Tag。默认新模板预览，原件按钮只读查看；字体、字号、行高、主题色是本次局部预览/导出参数，未持久化成跨会话偏好。
- 页面是 A4 宽度连续预览，浏览器打印时自动分页；没有实现屏幕精确纸页断点模拟。导出按钮打印当前 HTML，用户选择保存 PDF。可选服务端 Playwright PDF endpoint 使用同模板默认样式，安装 backend/requirements-render.txt 与 Chromium，或 XINGLV_CHROMIUM 指向本机 Chrome；无依赖时错误提示走前端打印，编辑提交不依赖浏览器服务。
- 尚未迁移 MinerU 为生产导入默认，也未引入通用 Tiptap 手工编辑器或多款可保存模板；现阶段 AI 段落替换及原生列表显示闭环先落地。原 PDF 分组质量仍由现有解析链决定，未知归属不自动猜测。

## 验收
1. 真实本地两份原 PDF 2/3 页 → Chromium 按默认模板输出分别 4/4 页；13/15 个现有模块，结构化模型及导出 PDF 的源文字字符多重集召回均 100%（忽略标点/空白，仅诊断非严格语义或视觉相同）。真实用户文件与渲染结果未进仓库。该实验不依赖收费模型。
2. 合成安全夹具 RES-STRUCTURED-01 3 项：列表编号、未分组内容、HTML 转义、重叠锚点拒绝、原锚点与旧计划隔离。
3. 改写相关 67 项通过（含新 apply 绕过 PDF 绘制、版本及 undo）；前端 build/typecheck+12 项通过。
4. CHROMIUM_PATH 指向 Chromium 时运行 python backend/tests/structured_resume_browser.py，真实隔离 Chromium、真实登录/API/上传、受控模型：DOM section 选择、Tag 引入、确认 v1、字号控件、查看原件、撤销 v2、窄屏显示通过。证据：[合成夹具截图](../images/architecture/acceptance/structured-resume/browser-fixture.png)。真实模型质量未测。

参考：Chrome Headless PDF 打印 https://developer.chrome.com/docs/automation-and-testing/headless-cli ，MDN CSS 打印 https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Media_queries/Printing 。

## 2026-12-14 恢复验收
- 原 PDF Canvas、原选区浮层、快捷 Tag、引入对话、确认替换及撤销：独立真实 Chromium + 受控模型通过；确认请求不再包含 structured 模式，原件字节未变化，撤销后 Canvas 像素与原版一致，窄屏仍可见。前端构建与 12 项单测通过。
- 当前验收入口：CHROMIUM_PATH 指向 Chromium 后运行 python backend/tests/pdf_preview_restore_browser.py（RES-PDF-PREVIEW-RESTORE）。历史 HTML 浏览器用例已被现行 PDF 回归替代。
- 未声明修改后任意 PDF 样式逐像素保真；原始预览恢复与任意 PDF 编辑保真是两个不同门禁。未调用付费模型。

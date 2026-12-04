# Phase 1 修复与 CI 测试报告 v1.0

日期：2026-12-04  
仓库：`zdbss1990/xinlv`  
分支：`workspace-integration`  
验证 Commit：`d1c23d0e81c5c55b487d04d2daafb219810f100e`  
GitHub Actions：[#10 Quality Gates](https://github.com/zdbss1990/xinlv/actions/runs/47338785252)

## 1. 执行结论

**PASS（本轮 CI 质量门禁）**

在验证 Commit `d1c23d0e81c5c55b487d04d2daafb219810f100e` 上，GitHub Actions 的前端和后端 Job 均成功。

| 检查 | 结果 | 证据 |
|---|---:|---|
| Python compileall | PASS | Backend Job step 5 |
| 后端 unittest | PASS | 28 tests，1.764s |
| 前端 typecheck / check | PASS | Frontend Job step 5 |
| 前端 build | PASS | Vite build 完成 |
| 前端自动化测试 | PASS | 5 passed，0 failed |
| Workflow 总体 | PASS | Run #10，conclusion=success |

本报告的 PASS 仅代表上述 CI 基线通过，不代表已完成真实第三方模型 API 联网验收或真实用户 PDF 样本验收。

## 2. 本轮修复

### FIX-01：模型未配置错误码

- 文件：`backend/model_gateway.py`
- 现象：空 `XINGLV_MODEL_BASE_URL` 被当作非法 URL，导致调用层收到 `MODEL_CONFIG_INVALID`，再被映射成 `MODEL_FAILED`。
- 修复：Base URL 未设置或为空时采用默认 Provider URL；缺少 API Key 时由网关明确返回 `MODEL_UNCONFIGURED`。
- 验证：`test_chat_without_model_and_explicit_preview_binding` 通过。

### FIX-02：跨页项目标题混入正文

- 文件：`backend/rewrite_sections.py`
- 现象：项目条目标题被同时作为章节元数据和可改写正文保留。
- 修复：项目标题行不再重复进入正文；同一逻辑项目仍保留按页切分的 Segment 和父子关联。
- 验证：`test_project_sections_are_split_into_page_scoped_slices` 通过。

### FIX-03：跨页工作经历雇主标题混入正文

- 文件：`backend/rewrite_sections.py`
- 现象：雇主/职位标题及日期被重复纳入页面正文。
- 修复：工作经历条目标题作为元数据处理，正文只保留该条目下的经历内容。
- 验证：`test_employment_continuation_is_a_separate_page_slice` 通过。

### FIX-04：教育经历测试样本无法正确提取中文

- 文件：`backend/tests/test_rewrite.py`
- 现象：教育 PDF 回归样本使用 Helvetica 写入中文；PyMuPDF 提取出的中文变成不支持字形占位符，导致学校、学历和教育标题无法识别。
- 根因：该回归 Fixture 本身不是有效的中文 PDF 输入，不是已证明的教育分组算法缺陷。
- 修复：Fixture 改用 PyMuPDF 的 `china-s` CJK 字体；没有放宽教育识别规则或测试断言。
- 验证：`test_education_resume_document_endpoint_does_not_500` 通过；教育分组相关测试通过。

### FIX-05：个人优势与项目标题混淆

- 文件：`backend/rewrite_sections.py`
- 现象：项目条目标题留在项目正文，造成 UI 中看起来像正文内容混入项目标题。
- 修复：项目标题和工作经历标题从正文文本中剥离；教育记录作为完整业务记录保留。
- 验证：`test_groups_personal_advantages_and_projects` 通过。

### FIX-06：Apply / Undo 保存版本失败

- 文件：`backend/rewrite.py`
- 现象：Apply 生成正式版本时错误地从 SQLite 的 suggestion Row 读取不存在的 `title` / `text` 字段。
- 修复：版本正文从更新后的章节集合 `section_item` 生成；章节标题与正文均从章节对象读取。
- 验证：`test_apply_undo_conflict_and_original` 通过，包含 Apply、Undo、版本冲突、原始 PDF 不变及版本记录检查。

## 3. 回归样本调整说明

Apply / Undo 回归用例原先使用“React specialist with 40% faster delivery”作为模型候选。原文只有“React 40%”，候选新增了原文无法支持的事实，按现有事实审核规则应进入 `needs_review`，不能直接 Apply。

为使该测试聚焦 Apply / Undo 的版本生命周期，候选样本改为仅重排已有事实的“40% React”。未修改测试断言以绕过审核，也未放宽 Candidate / Evidence 校验。

## 4. 本轮 CI 命令与结果

Workflow 文件：`.github/workflows/quality-gates.yml`

后端执行：
- `python -m compileall -q .` — exit code 0
- `python -m unittest discover -s tests -v` — exit code 0；28 tests；0 failures；0 errors

前端执行：
- `npm ci` — success
- `npm run check` — success
- 测试汇总：5 tests；5 passed；0 failed；0 skipped
- Vite build：success

构建有 chunk size 提示，但未导致构建失败。

## 5. 重要边界与未完成验证

1. **真实模型 API 联网测试尚未完成。** 当前 `test_model_gateway.py` 的 HTTP 调用通过 mock 验证 OpenAI-compatible 请求/响应契约；CI 没有把真实 API Key 注入模型测试，也没有在 CI 中执行真实 Provider 请求。
2. 因此本轮只能确认模型配置错误码和网关适配单测通过，不能声称已验证真实 Provider 的 Key、余额、模型权限、网络可达性或 Function Calling 实际表现。
3. 本轮 PDF 回归使用自动生成的测试 Fixture；尚未用经人工标注的多份真实简历建立解析准确率基准。
4. 前端构建输出存在 bundle chunk size 提示，当前不阻塞 CI，后续可独立优化。

## 6. 关键代码与测试证据

- `backend/model_gateway.py`
- `backend/rewrite_sections.py`
- `backend/rewrite.py`
- `backend/tests/test_rewrite.py`
- `backend/tests/test_pdf_project_boundaries.py`
- `backend/tests/test_home.py`
- `backend/tests/test_model_gateway.py`

## 7. GitHub Actions

- 原始失败基线：[Run #6 / 47320637566](https://github.com/zdbss1990/xinlv/actions/runs/47320637566)
- 第一轮修复验证：[Run #7 / 47337904036](https://github.com/zdbss1990/xinlv/actions/runs/47337904036)
- Apply/Undo 排查：[Run #8 / 47338138675](https://github.com/zdbss1990/xinlv/actions/runs/47338138675)
- Apply/Undo 修复迭代：[Run #9 / 47338401495](https://github.com/zdbss1990/xinlv/actions/runs/47338401495)
- 最终通过：[Run #10 / 47338785252](https://github.com/zdbss1990/xinlv/actions/runs/47338785252)


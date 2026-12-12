# 真实 Chromium 验收截图

使用隔离账号及临时 SQLite；不包含个人资料。截图来自 `HOME-PANEL-RUN-BROWSER`，设置 `XINGLV_UI_EVIDENCE` 可复现。

| 确认稿 | 实际截图 | 检查 |
| --- | --- | --- |
| 09 岗位筛选 | [桌面](job-filters.png) / [窄屏](job-filters-narrow.png) | 内嵌表单、选择器、标签及应用 |
| 10 通勤 | [纵向表单](commute.png) | 起终点、图标对齐、分钟下拉、未配置提示 |
| 11 岗位结果 | [实际卡片](job-result.png) | 明确示例来源、通勤入口及地址草稿 |
| 01 附件 | [真实上传完成 Hover](attachment.png) | 文件类型、状态、右上关闭、无边框菜单 |

直接执行（开发验收目录会屏蔽所有 XINGLV_ 环境变量，避免继承真实服务凭据）：

```sh
XINGLV_UI_EVIDENCE=/tmp/xinglv-ui-evidence python backend/tests/workspace_browser.py
```

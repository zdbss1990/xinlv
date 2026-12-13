# 行履 UI 设计稿

设计稿按业务和确认顺序归档。图为设计参考，页面代码和技术规格记录实现细节。

| 设计稿 | 范围 | 当前状态 |
| --- | --- | --- |
| [登录](../account-login-modal.png) / [注册](../account-registration-modal.png) | 用户体系 | 参考现有流程 |
| [添加附件](01-attachment-entry.webp) | 工作台 | 已实现 |
| [删除确认](02-delete-confirmation.webp) | 简历 | 已实现 |
| [欢迎区与输入框](03-workspace-composer.webp) | 工作台 | 历史设计 |
| [筛选浮层](04-filter-popover.webp) | 工作台 | 历史设计 |
| [六种首页交互](05-home-scenarios.webp) | 工作台 | 场景参考 |
| [模式切换面板](06-mode-switch-panel.webp) | 工作台 | 已实现 |
| [确认及发送暂停继续](07-panel-and-run-button.webp) | 工作台 | 已实现 |
| [岗位筛选及核对通勤](08-job-and-commute.webp) | 工作台 | 本轮 UI 参考，结果为示意 |
| [简历改写比较](../resume-rewrite-comparison-reference.webp) / [改写流程](../resume-rewrite-ui-flow.png) | 简历 | 参考现有实现 |

上一版交互规则（筛选浮层与手输控件已由下方 v2 替代）：
- 岗位筛选前三项为工作地点、岗位名称及薪资范围，更多条件通过浮层应用。
- 通勤以出发地、目标办公地点、出行方式、可选时间上限组成，文字说明可选。图中通勤卡片的时间为示意。
- 同一对话达到三轮用户消息后，右侧显示紧凑消息定位条，悬停显示原话，点击跳到这一轮。

技术文档：[首页入口设计](../../engineering/Xinglv-Workspace-Entry-Design.md)。

## 历史：工作台原型 v2

以下三张为用户确认稿，覆盖旧稿中筛选浮层、手输薪资和通勤布局的设计。沿用行履蓝色主按钮和 Ant Design 组件，不照搬原型演示器黑色按钮。

- [09 岗位筛选确认稿](09-job-filter-confirmed.png)
- [10 核对通勤确认稿](10-commute-confirmed.png)
- [11 岗位结果确认稿](11-job-result-confirmed.png)
- 附件沿用 01 确认稿：卡片置于编辑器上方，真实上传和解析进度，Hover 关闭图标，更多操作无边框。
- 实际浏览器截图见 [验收证据](evidence-v2/README.md)，作为实现核对依据。

## V3 地域与通勤交互
沿用 v2 整体布局，工作地点改为标准级联下拉，出发地与目的地共用地图选点 Modal；确认回填、取消/X/Esc 放弃。业务 12px、控件 40px、工具栏 36px、图标 14px、圆角 6px。详见 [HOME-GEO-03](../../engineering/Xinglv-Workspace-Entry-Design.md#10-home-geo-03-地理位置与组件一致性-v3)。

[V3 实际验收截图](evidence-v3/README.md)。

[UI-008 控件细节验收](evidence-v4/README.md)。


## V4 四入口

当前有效入口仅为自由对话、岗位筛选、简历优化、面试准备。原独立通勤稿（08、10）已退役，仅保留历史设计参考。通勤仅归属于岗位筛选的可选条件，复用原地图选点；真实岗位结果联动待招聘连接器就绪。

- [自由对话](evidence-v5/free-chat.png)
- [岗位筛选（含可选通勤条件）](evidence-v5/job-search.png)
- [简历优化](evidence-v5/resume-optimize.png)
- [面试准备](evidence-v5/interview-prep.png)

以上为隔离 Chromium 实际运行截图，非真实外部地图或模型验收。

补充验收截图：[更多筛选](evidence-v5/job-filters.png)、[选点弹窗](evidence-v5/map-picker-sdk-fixture.png)、[手动地址及通勤条件](evidence-v5/commute.png)、[窄屏](evidence-v5/job-filters-narrow.png)、[附件](evidence-v5/attachment.png)、[示例岗位无可信地址](evidence-v5/job-result.png)。

## 系统架构图（非 UI 原型）
[Agent 架构图 V1](../architecture/v1/README.md)，与本目录 UI 确认稿分别管理。

### 简历改写 V9 生效稿

- [紧凑双栏 Diff](../architecture/acceptance/res-goal-12/scenario-01-comparison.png)
- [方案一 · 对话式快捷补充默认态](../architecture/acceptance/res-goal-12/scenario-01-facts-default.png)
- [方案一 · 单问题编辑态](../architecture/acceptance/res-goal-12/scenario-01-optional-facts.png)
- [跨模块返回工作台正式 PDF 预览](../architecture/acceptance/res-goal-12/scenario-01-restored-preview.png)

以上为实现后原尺寸真实 Chromium 图，替代旧简历改写比较/补充信息交互参考；旧图保留历史追溯。详细契约见 [V9](../../engineering/Xinglv-Resume-Delivery-Context-V1.md)。

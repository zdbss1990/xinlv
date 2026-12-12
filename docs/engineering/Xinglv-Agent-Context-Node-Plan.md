# 行履 Agent：入口确认后第一节点（评审稿）

基线：workspace-integration@1683577f86390c5d72e76fd42dd155e96582d01c。**拟议，未实施 LangGraph 节点。** 本轮只清理 UI，保持现有接口和数据库。

> V1 总纲已确认下一步先评审 Runtime 与资源契约，本页为后续节点设计草案，不作为下一批实施指令。见 [总体架构 V1](Xinglv-Agent-Architecture-V1.md)。

## 1. 产品目标（CTX-02）
四个入口已确定后，先确定本轮目标、指代和所需资料，不直接将整份个人档案送给模型。首阶段选「简历优化 → 对话追问」贯穿验收，也覆盖其他三个入口的依赖声明。缺资料要询问；不确定不得猜测。显式「这次」输入优先于长期偏好，不能自动覆盖或写入用户偏好。

## 2. 现状与边界
- `backend/chat_runtime.py::accept` 保存本轮选择、条件、附件、版本等，并通过 `profiles.interview_context` 对面试计划做精确批读；`build_input` 依据引用读取附件内容或有限历史。当前不是 LangGraph。
- `workspace_route_preview.py` 做入口候选评分；正式自由对话保持开放行为。入口相似度不是最终意图、事实、资料存在性或执行权限。
- 用户归属由 FastAPI 校验；节点不得接受客户端提供的 user_id 作为身份依据。保留 runs、nodes、events、checkpoints 及 SSE 契约。

## 3. 拟议工作流
```mermaid
flowchart TD
 A[已确认入口和原话] --> B[ContextRequirements 节点]
 B --> C{目标和资料依赖明确?}
 C -->|否| D[澄清并等待确认]
 C -->|是| E[输出 ContextRequirements 契约]
 E --> F[后续 ContextFetch 节点: 按需读取]
 F --> G[业务节点或工具调用]
```
本批实施边界建议到 E，不请求生成模型、不启动工具、无向量库改造。B 可以确定性处理已知入口及明确条件，模糊语义判定后续明确选择编码器或结构化模型；没有足够证据时输出 unresolved，不堆硬编码句式。LangGraph 负责节点、状态和条件边；LangChain 可负责后续结构化模型、检索和 Tool 适配；不要把两者混为一谈。

## 4. 拟议节点契约（内部对象，不新增公开 API）
输入：已鉴权主体、session_id、run_id、generation、confirmed_tag、user_text、conditions、显式资源引用及版本、当前会话允许使用的最小引用索引（不是完整消息）。
输出：`task_kind`、`explicit_parameters`、`required_resource_types`、`reference_candidates`、`profile_keys`、`history_scope`、`missing_fields`、`decision`（ready / clarify / unresolved）。
例如用户说「给刚才改完的简历总体评分」，候选为当前会话最新明确指向的改写产物。若未确认替换，不能将草稿当成正式版本；存在多个候选则追问。禁止把跨会话旧简历、JD 或临时语言设置带进本轮。后续读取节点必须重新核权，偏好精确批读最多一次，输出实际来源与版本。

## 5. 拟议开工验收（未执行）
| 规格 / 用例 | 断言 |
| --- | --- |
| CTX-02-A | 明确本轮文件，声明对应原始 PDF 或已确认版本，零模型调用 |
| CTX-02-B | 改完简历后追问评分，区分草稿与已生效版本 |
| CTX-02-C | 面试计划本轮英文覆盖中文，声明所需键，不加载无关偏好 |
| CTX-02-D | 新会话无附件，不继承上个会话 JD 或选区 |
| CTX-02-E | 两个候选、指代不明 → 澄清，不执行工具 |
| CTX-02-F | 入口未确认、越权、重复、旧 generation → 禁止业务执行，保留可追踪原因 |

Harness 后续登记独立用例；初始测试只断言节点输入输出、读取次数和决策，不跑付费模型。Checkpoint 仅恢复运行状态和引用，不替代业务资源版本或 SQLite 授权判断。

## 6. 影响范围
拟议新内部节点，不改当前 API、表或 Agent 工作流；先评审输入输出，再接入既有 Run/SSE。下一阶段 ContextFetch、上下文装配、Tool 调用分别独立验收。

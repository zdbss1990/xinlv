# 行履 Agent 工程约束

- 修改 Agent 前先阅读现有实现、依赖版本与官方 LangChain/LangGraph 文档，并落实 xinglv-delivery、xinglv-agent-harness Skill。
- 成熟开源能力优先：ChatModel、LCEL、Schema/Parser、Runnable retry、StateGraph、Send、Reducer、Subgraph、CachePolicy、Checkpointer。禁止重复实现模型通信、任务调度或缓存框架；只编写业务策略和权限/状态边界。
- 复用现有用户归属、Run/SSE、版本、幂等、SQLite 权威与 PDF 工具。真实模型评测不得缓存，不把接口测试或自评分当作质量验收。先隔离对照，真实候选与端到端应用达标后再启用默认新路径。
- 具体版本设计及验收见 docs/engineering/Xinglv-Resume-Delivery-Context-V1.md。

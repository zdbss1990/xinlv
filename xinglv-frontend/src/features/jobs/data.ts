export type Job = {
  id: string
  company: string
  title: string
  min: number
  max: number
  city: string
  district: string
  commute: number | null
  updated: string
  description: string
}

const fixtures = [
  ['douyin', '字节跳动', '高级产品经理（增长）', 30, 50, '北京', '海淀区', 40, '今天', '负责增长漏斗分析、策略实验与用户留存。'],
  ['meituan', '美团', '产品经理（到店业务）', 28, 40, '北京', '朝阳区', 35, '今天', '负责到店产品体验、指标分析与商家协同。'],
  ['baidu', '百度', '高级产品经理（AI 应用）', 32, 45, '北京', '海淀区', 45, '昨天', '定义 AI 应用场景、搭建评估流程并推进落地。'],
  ['jd', '京东', '产品经理（用户体验）', 26, 35, '北京', '亦庄', 50, '昨天', '分析用户反馈，优化关键购买场景。'],
  ['kuaishou', '快手', '资深产品经理（内容生态）', 30, 45, '北京', '朝阳区', 38, '昨天', '结合内容分发数据，改善创作者与用户体验。'],
  ['agent', '示例科技', 'AI 应用工程师', 24, 38, '北京', '海淀区', null, '今天', '开发 RAG 检索、Agent 工具调用与评测模块。'],
  ['frontend', '示例网络', '高级前端工程师', 28, 42, '上海', '浦东新区', null, '昨天', '维护 React 组件库，优化前端性能及稳定性。'],
  ['xinghe', '星河科技', 'AI 应用前端工程师', 28, 40, '北京', '海淀区', 35, '今天', '基于 React 和 TypeScript 开发高性能、可扩展的 AI 应用前端。对接 SSE 流式接口，实现对话与生成的实时展示。参与前端架构及通用组件建设。'],
  ['zhiyuan', '智源云图', 'Agent 前端工程师', 25, 35, '北京', '朝阳区', 40, '今天', '开发 AI 应用前端的 Agent 工作流、工具调用与流式交互。'],
  ['yunce', '云策科技', '高级 React 工程师', 30, 45, '北京', '海淀区', 30, '今天', '负责 AI 应用前端工程化、性能和组件方案。'],
  ['lingjing', '灵境智能', 'AI 产品前端工程师', 28, 38, '北京', '朝阳区', 45, '昨天', '负责 AI 应用前端的交互和组件系统。'],
  ['zhilian', '知链科技', '前端工程师（知识库）', 25, 32, '北京', '海淀区', 40, '昨天', '负责 AI 应用前端知识库检索、引用及文档预览。'],
  ['qiming', '启明数智', 'AI 应用工程师', 26, 36, '北京', '丰台区', 35, '昨天', '开发 AI 应用前端及检索集成。'],
] as const

export const jobs: Job[] = fixtures.map(([id, company, title, min, max, city, district, commute, updated, description]) => ({
  id, company, title, min, max, city, district, commute, updated, description,
}))

export const salary = (job: Job) => `${job.min}K – ${job.max}K`
export const applicationStates = ['待投递', '已投递', '已回复', '已约面', 'Offer', '已归档'] as const
export type ApplicationState = typeof applicationStates[number]
export type Application = { jobId: string; status: ApplicationState; next: string; events?: { text: string; time: string }[] }

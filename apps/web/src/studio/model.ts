import dagre from '@dagrejs/dagre'
import {
  MessageSquareText,
  UserRoundCheck,
  FileSearch,
  Tags,
  ListTodo,
  CirclePlus,
  ArrowRightLeft,
  SearchCheck,
  GitPullRequest,
  GitFork,
  Stamp,
  Send,
  FileCheck2,
  ClipboardList,
  CircleHelp,
  Sparkles,
  CheckCheck,
  ShieldAlert,
  ListChecks,
  BrainCircuit,
  WandSparkles,
  UserRoundPen,
} from 'lucide-react'
import type { components } from '../generated/api'
export type S = components['schemas']
export type Graph = S['Graph']
export type Step = S['GraphNode']
export type Kind = Step['kind']
export type Template = S['Template']
export type Release = S['Release']
export type Walk = S['Walk']
export type Instance = S['Instance']
export type Position = S['Position']
export type Selection = { id: string } | { edge: number }
export const kinds = {
  source: ['读取事项', FileCheck2, 'sky', 'Jira 快照'],
  facts: ['梳理现状', ClipboardList, 'green', '本地规则'],
  gaps: ['待确认信息', CircleHelp, 'amber', '本地规则'],
  draft: ['生成跟进草稿', Sparkles, 'purple', '模型起草'],
  review: ['人工确认', CheckCheck, 'blue', '人工节点'],
  summary: ['处理摘要', ClipboardList, 'purple', '本地汇总证据'],
  detail: ['查看 Jira 详情', FileSearch, 'sky', '描述与关联'],
  comment: ['发表评论', MessageSquareText, 'blue', 'Jira · 确认写入'],
  assign: ['转派负责人', UserRoundCheck, 'blue', 'Jira · 确认写入'],
  fix: ['创建或选用 Fix', CirclePlus, 'green', 'FMS · Task'],
  version: ['设置 Fix 版本', Tags, 'green', 'Fix Version/s'],
  transition: ['流转 Fix 状态', ArrowRightLeft, 'green', 'Jira 工作流'],
  workitem: ['建 GitLab 工作项', ListTodo, 'orange', '代码仓 · Issue'],
  jira: ['Jira 查询', SearchCheck, 'sky', '核对实时快照'],
  gitlab: ['GitLab 查询', GitPullRequest, 'orange', '核验关联 MR'],
  condition: ['条件判断', GitFork, 'amber', '分支规则'],
  approval: ['人工审批', Stamp, 'blue', '有效期 30 分钟'],
  feishu: ['飞书通知', Send, 'green', '逐次确认发送'],
  risk: ['风险检查', ShieldAlert, 'orange', '条件检查'],
  check: ['验收清单', ListChecks, 'green', '条件检查'],
  plan: ['模型分析', BrainCircuit, 'purple', '模型建议'],
  edit: ['润色草稿', WandSparkles, 'purple', '本地改写'],
  ask: ['人工补充', UserRoundPen, 'blue', '人工输入'],
} as const
export const fixed: Kind[] = ['source', 'review']
export const core: Kind[] = ['source', 'facts', 'gaps', 'draft', 'review']
export const deskKinds: Kind[] = [
  'detail',
  'comment',
  'assign',
  'fix',
  'version',
  'transition',
  'workitem',
]
export const canTarget: Kind[] = ['detail', 'comment', 'assign', 'workitem']
export const prefills: Partial<Record<Kind, string>> = {
  comment: '评论正文',
  assign: '负责人账号',
  fix: 'Fix 负责人账号',
  version: '版本名称',
  transition: '目标状态名称',
  workitem: '代码仓路径',
}
export function deskSetup(g: Graph, home: S['StudioHome']) {
  if (!g.nodes.some((n) => deskKinds.includes(n.kind))) return ''
  const git = g.nodes.some((n) => n.kind === 'workitem')
  return home.actions_blocked || home.jira_blocked || (git ? home.workitem_blocked : '')
}
export const prepare: Kind[] = [
  ...deskKinds,
  'summary',
  'jira',
  'gitlab',
  'condition',
  'risk',
  'check',
  'plan',
  'ask',
]
export const tail: Kind[] = ['approval', 'feishu']
export const available: Kind[] = [...prepare, 'edit', ...tail]
export const ruleLabels = {
  high: '高优先级',
  normal: '中低优先级',
  open: '尚未完成',
  done: '已完成',
  bug: '缺陷',
  requirement: '需求',
}
export const focusLabels = { risk: '排查风险', progress: '梳理进度', accept: '核对验收' }
export const stageNames = {
  PENDING: '等待上游',
  WAITING: '等待输入',
  CONSENT: '待授权',
  DONE: '已完成',
  SKIPPED: '已跳过',
  RUNNING: '执行中',
  UNKNOWN: '结果未知',
  FAILED: '已停止',
  CANCELLED: '已取消',
}
export const states = {
  WAITING: '待处理',
  SAVED: '已保存',
  RUNNING: '执行中',
  FAILED: '已停止',
  CANCELLED: '已取消',
  UNKNOWN: '结果未知',
}
export const initial: Selection = { id: 'review' }
export const fmt = { follow: '跟进进度', questions: '梳理问题', accept: '准备验收' }
export const conditions = { all: '始终执行', high: '仅高优先级', normal: '仅中低优先级' }
export const isDraft = (n: Step) => n.kind === 'draft' || n.kind === 'edit'
export const createNode = (kind: Kind, id: string): Step => ({
  id,
  kind,
  name: kinds[kind][0],
  ...(canTarget.includes(kind) ? { target: 'source' as const } : {}),
  ...(kind === 'condition' ? { rule: 'high' } : {}),
  ...(kind === 'ask' ? { question: '还需要补充哪些信息？' } : {}),
  ...(kind === 'draft'
    ? { format: 'follow', model: 'auto' }
    : kind === 'plan'
      ? { model: 'auto', focus: 'risk' }
      : {}),
  ...(kind === 'risk' || kind === 'check' ? { when: kind === 'risk' ? 'high' : 'all' } : {}),
})
export const width = 180,
  height = 82
export function arrange(g: Graph) {
  const network = new dagre.graphlib.Graph()
    .setGraph({ rankdir: 'LR', ranksep: 76, nodesep: 100, marginx: 20, marginy: 20 })
    .setDefaultEdgeLabel(() => ({}))
  g.nodes.forEach((n) => network.setNode(n.id, { width, height }))
  g.edges.forEach(([a, b]) => network.setEdge(a, b))
  dagre.layout(network)
  return {
    ...g,
    layout: Object.fromEntries(
      g.nodes.map((n) => {
        const { x, y } = network.node(n.id)
        return [n.id, { x: x - width / 2, y: y - height / 2 }]
      }),
    ),
  } as Graph
}
export function example(variant: 0 | 1 | 2 | 3): Graph {
  const nodes = core.map((k) => createNode(k, k))
  const edges: Graph['edges'] = [
    ['source', 'facts'],
    ['source', 'gaps'],
    ['facts', 'draft'],
    ['gaps', 'draft'],
    ['draft', 'review'],
  ]
  if (variant === 3) {
    nodes.push(
      createNode('jira', 'jira'),
      createNode('gitlab', 'gitlab'),
      createNode('condition', 'branch'),
      { ...createNode('plan', 'analyse'), focus: 'progress' },
      createNode('approval', 'approve'),
      createNode('feishu', 'notify'),
    )
    edges.splice(
      0,
      edges.length,
      ['source', 'jira'],
      ['jira', 'facts'],
      ['source', 'gaps'],
      ['source', 'gitlab'],
      ['gitlab', 'branch'],
      ['branch', 'analyse'],
      ['analyse', 'draft'],
      ['facts', 'draft'],
      ['gaps', 'draft'],
      ['draft', 'review'],
      ['review', 'approve'],
      ['approve', 'notify'],
    )
  } else if (variant === 1) {
    nodes.push(createNode('risk', 'risk'))
    edges.splice(2, 1, ['facts', 'risk'], ['risk', 'draft'])
  } else if (variant === 2) {
    nodes[3].format = 'accept'
    nodes[3].name = '起草验收计划'
    nodes.push(createNode('check', 'check'), {
      ...createNode('ask', 'ask'),
      question: '请补充候选版本、验证环境与验收依据。',
    })
    edges.splice(3, 1, ['gaps', 'check'], ['check', 'ask'], ['ask', 'draft'])
  }
  return arrange({ nodes, edges })
}
export function linkError(g: Graph, a: string, b: string) {
  const x = g.nodes.find((n) => n.id === a),
    y = g.nodes.find((n) => n.id === b)
  if (!x || !y || a === b || x.kind === 'feishu' || b === 'source') return '请检查连线方向'
  if (g.edges.some((e) => e[0] === a && e[1] === b)) return '已存在这条连线'
  if (x.kind === 'review' || tail.includes(x.kind) || tail.includes(y.kind)) {
    if (!(
      (x.kind === 'review' && y.kind === 'approval') ||
      (x.kind === 'approval' && y.kind === 'feishu')
    ))
      return '人工确认后依次连接审批、飞书通知'
  } else if (
    g.nodes.some((n) => n.kind === 'draft') &&
    isDraft(x) !== ['edit', 'review'].includes(y.kind)
  )
    return '检查和分析在起草前，润色在起草与确认之间'
  if (isDraft(x) && g.edges.some((e) => e[0] === a || e[1] === b))
    return '只保留一条草稿链，请先断开原连线'
  const seen = new Set<string>()
  function reaches(id: string): boolean {
    if (id === a) return true
    if (seen.has(id)) return false
    seen.add(id)
    return g.edges.some(([from, to]) => id === from && reaches(to))
  }
  return reaches(b) ? '连线形成循环，无法接回上游' : ''
}
export function problem(g: Graph) {
  const actions = g.nodes.filter((n) => deskKinds.includes(n.kind))
  const upstream = (id: string): Set<string> => {
    const prior = new Set<string>()
    const queue = [id]
    while (queue.length) {
      const current = queue.pop()
      for (const [a, b] of g.edges)
        if (b === current && !prior.has(a)) {
          prior.add(a)
          queue.push(a)
        }
    }
    return prior
  }
  for (const n of actions) {
    const before = upstream(n.id)
    for (const other of actions) {
      if (n.id === other.id) continue
      if (!before.has(other.id) && !upstream(other.id).has(n.id))
        return '工作台操作请放在同一条分支上，按先后顺序连接'
      if (
        n.kind === 'fix' &&
        before.has(other.id) &&
        (other.kind === 'fix' ||
          other.target === 'fix' ||
          ['version', 'transition'].includes(other.kind))
      )
        return '创建或选用 Fix 只能放一次，并排在其他 Fix 操作之前'
    }
  }
  if (!g.nodes.some((n) => n.kind === 'draft') && g.nodes.some((n) => n.kind === 'edit'))
    return '请先添加草稿，或移除润色步骤'
  const sink = g.nodes.some((n) => n.kind === 'feishu')
    ? 'feishu'
    : g.nodes.some((n) => n.kind === 'approval')
      ? 'approval'
      : 'review'
  for (const n of g.nodes) {
    if (
      n.kind === 'condition' &&
      g.edges.some(
        ([a, b]) =>
          a === n.id &&
          (core.includes(b as Kind) || g.edges.filter((e) => e[1] === b).length !== 1),
      )
    )
      return '请在条件与汇合点之间插入独立检查、模型或补充节点'
    if (!n.name.trim() || (n.kind === 'ask' && !n.question?.trim()))
      return '请填写节点名称和人工提问'
    if (
      (n.id !== 'source' && !g.edges.some((e) => e[1] === n.id)) ||
      (n.kind !== sink && !g.edges.some((e) => e[0] === n.id))
    )
      return '「' + n.name + '」存在断线'
  }
  return ''
}
export function parseFile(text: string) {
  const data = JSON.parse(text)
  if (
    !['seal.studio.demo/1', 'seal.studio/1'].includes(data.schema) ||
    data.definition?.template !== 'issue.follow'
  )
    throw Error('请选择 Seal 导出的工作流 JSON')
  const { nodes, edges } = data.definition
  if (!Array.isArray(nodes) || nodes.length > 15 || !Array.isArray(edges) || edges.length > 110)
    throw Error('草稿格式或规模超出限制')
  const keys = new Set()
  const demo = data.schema === 'seal.studio.demo/1'
  const graph: Graph = {
    nodes: nodes.map((n) => {
      if (
        !n ||
        typeof n.id !== 'string' ||
        !/^[a-zA-Z][a-zA-Z0-9_-]{0,39}$/.test(n.id) ||
        n.id in Object.prototype ||
        keys.has(n.id) ||
        typeof n.kind !== 'string' ||
        !Object.hasOwn(kinds, n.kind) ||
        ((core.includes(n.kind) || core.includes(n.id)) && n.id !== n.kind)
      )
        throw Error('节点不合法或重复')
      keys.add(n.id)
      const result = createNode(n.kind, n.id)
      if (typeof n.name !== 'string') throw Error('请核对节点名称')
      result.name = n.name
      if (canTarget.includes(n.kind) && n.target === 'fix') result.target = 'fix'
      if (prefills[result.kind] && typeof n.prefill === 'string') result.prefill = n.prefill
      if (result.model && typeof n.model === 'string')
        result.model = demo
          ? ({ gpt: 'openai_gpt', dsh: 'DSH', kimi: 'kimi_plan' }[n.model as string] ?? n.model)
          : n.model
      if (result.rule) {
        if (!Object.hasOwn(ruleLabels, n.rule)) throw Error('缺少有效的分支规则')
        result.rule = n.rule
      }
      if (n.kind === 'plan') {
        if (n.focus && !Object.hasOwn(focusLabels, n.focus)) throw Error('无效的分析重点')
        result.focus = n.focus
      }
      if (result.question && typeof n.question === 'string') result.question = n.question
      if (result.format && Object.hasOwn(fmt, n.format)) result.format = n.format
      if (result.when && Object.hasOwn(conditions, n.when)) result.when = n.when
      return result
    }),
    edges: [],
    layout: {},
  }
  if (fixed.some((k) => !keys.has(k))) throw Error('缺少必要的模板步骤')
  for (const e of edges) {
    if (!Array.isArray(e) || e.length !== 2 || linkError(graph, e[0], e[1]))
      throw Error('连线无效或存在循环')
    graph.edges.push([e[0], e[1]])
  }
  for (const n of graph.nodes) {
    const p = data.layout?.[n.id]
    if (
      !Number.isFinite(p?.x) ||
      !Number.isFinite(p?.y) ||
      Math.abs(p.x) > 50000 ||
      Math.abs(p.y) > 50000
    )
      return arrange(graph)
    graph.layout![n.id] = { x: p.x, y: p.y }
  }
  return graph
}
export function download(name: string, content: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }))
  a.download = 'Seal-' + name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1500)
}
export function encodeGraph(g: Graph) {
  const { layout, nodes, edges } = g
  return JSON.stringify(
    { schema: 'seal.studio/1', definition: { template: 'issue.follow', nodes, edges }, layout },
    null,
    2,
  )
}
export function nextNode(w: Walk) {
  const vals = Object.entries(w.steps)
  for (const state of ['RUNNING', 'UNKNOWN', 'FAILED', 'WAITING', 'CONSENT']) {
    const match = vals.find(([, s]) => s.status === state)
    if (match) return match[0]
  }
  if (w.state === 'SAVED') {
    const last =
      vals.find(([, s]) => s.status === 'DONE' && ['飞书', '模拟通知'].includes(s.engine || '')) ??
      vals.find(([, s]) => s.approver)
    if (last) return last[0]
  }
  if (w.state === 'CANCELLED')
    return vals.find(([, s]) => s.output?.includes('驳回'))?.[0] || 'review'
  return 'review'
}

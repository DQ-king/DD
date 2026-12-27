import type { components } from './generated/api'
import dayjs from 'dayjs'
import utc from 'dayjs/plugin/utc'
import tz from 'dayjs/plugin/timezone'
dayjs.extend(utc)
dayjs.extend(tz)

type Schema = components['schemas']
export type RecentResult = Schema['RecentResult']
export type Fact = Schema['Fact']
export type LocalView = Schema['LocalView']
export type Config = Schema['Capability']
export type Run = Schema['RunInfo']
export type Item = Schema['Item']
export type Ask = Schema['Question']
export type Answer = Schema['Answer']
export type Catalog = Schema['Catalog']
export type Directory = Schema['DirectoryView']
export type Decision = Schema['Decision']
export type Member = Schema['Member']
export type Profile = Schema['Profile']
export type Project = Schema['Project']
export type Trial = Schema['Trial']
export type TrialHead = Schema['TrialHead']
export type TrialRequest = Schema['TrialRequest']
export type Options = Schema['Options']
export type Sample = Schema['Sample']
export type Score = Schema['Summary']
export type Flow = Schema['Flow']
export type FlowStart = Schema['FlowStart']
export type FlowHead = Schema['FlowHead']
export type FlowOptions = Schema['FlowOptions']
export type FlowTransition = Schema['FlowTransition']
export type ConnectionOverview = Schema['ConnectionOverview']
export type Connection = Schema['Connection']
export type CheckResult = Schema['CheckResult']
type Start = Schema['RunRequest']
const base = '/api/v1'
const project = new URLSearchParams(location.search).get('project') || 'FEL2WD'
const pathFor = (path: string) =>
  /^\/(local|connections|settings|recent)(\/|$)/.test(path)
    ? base + path
    : base + path + (path.includes('?') ? '&' : '?') + 'project=' + encodeURIComponent(project)
export const dateOf = (time: string, zone: string, pattern = 'YYYY-MM-DD') =>
  dayjs(time).tz(zone).format(pattern)
export const active = (r?: Run) => r?.status === 'QUEUED' || r?.status === 'RUNNING'
export const states = {
  QUEUED: '排队中',
  RUNNING: '查询中',
  PARTIAL: '部分返回',
  FAILED: '失败',
  CANCELLED: '已取消',
  SUCCEEDED: '已完成',
}
export const reason = (error: unknown) =>
  error instanceof Error ? error.message : '请求失败，请重试'
async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response
  try {
    response = await fetch(pathFor(path), { signal: AbortSignal.timeout(60000), ...init })
  } catch {
    throw new Error('连接超时或网络中断，请重试。')
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}))
    throw new Error(problem.message || '暂时无法访问服务，请稍后重试。')
  }
  return await response.json()
}
function post<T>(path: string, body?: unknown, key?: string) {
  return api<T>(path, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Seal-Client': 'workspace',
      ...(key ? { 'Idempotency-Key': key } : {}),
    },
    body: JSON.stringify(body),
  })
}
export const client = {
  studio: () => api<Schema['StudioHome']>('/studio'),
  saveGraph: (body: Schema['SaveDraft']) => post<Schema['Template']>('/studio/drafts', body),
  publishGraph: (id: string, revision: number) =>
    post<Schema['Template']>('/studio/templates/' + encodeURIComponent(id) + '/publish', {
      revision,
    }),
  versions: (id: string) =>
    api<Schema['Release'][]>('/studio/templates/' + encodeURIComponent(id) + '/versions'),
  rehearse: (body: Schema['Rehearsal']) => post<Schema['Walk']>('/studio/simulate', body),
  startGraph: (body: Schema['StartGraph'], key: string) =>
    post<Schema['Instance']>('/studio/runs', body, key),
  graphRun: (id: string) => api<Schema['Instance']>('/studio/runs/' + encodeURIComponent(id)),
  step: (id: string, body: Schema['StepCommand']) =>
    post<Schema['Instance']>('/studio/runs/' + encodeURIComponent(id) + '/advance', body),
  flowOptions: (evidence: string) =>
    api<FlowOptions>('/flows/options?evidence=' + encodeURIComponent(evidence)),
  flows: () => api<FlowHead[]>('/flows'),
  flow: (id: string) => api<Flow>('/flows/' + encodeURIComponent(id)),
  beginFlow: (body: FlowStart, key: string) => post<Flow>('/flows', body, key),
  advanceFlow: (id: string, body: FlowTransition) =>
    post<Flow>('/flows/' + encodeURIComponent(id) + '/advance', body),
  recent: (key: string, signal: AbortSignal) =>
    api<RecentResult>('/recent/' + encodeURIComponent(key), {
      signal: AbortSignal.any([signal, AbortSignal.timeout(60000)]),
    }),
  local: () => api<LocalView>('/local'),
  saveLocal: (edit: Schema['LocalEdit']) => post<{ saved: boolean }>('/local', edit),
  modelIds: (id: string) => post<string[]>('/local/models/' + encodeURIComponent(id)),
  connections: () => api<ConnectionOverview>('/connections'),
  checkConnection: (service: Connection['id'], body: Schema['CheckRequest'], key: string) =>
    post<CheckResult>('/connections/' + service + '/check', body, key),
  evalOptions: () => api<Options>('/evaluations/options'),
  trials: () => api<TrialHead[]>('/evaluations'),
  trial: (id: string) => api<Trial>('/evaluations/' + id),
  evaluate: (body: TrialRequest, key: string) => post<Trial>('/evaluations', body, key),
  cancelTrial: (id: string) => post<Trial>('/evaluations/' + id + '/cancel'),
  fms: (revision: number) => post<Schema['Roster']>('/settings/fms', { revision }),
  settings: () => api<Directory>('/settings'),
  save: (c: Catalog) => post<Catalog>('/settings', c),
  simulate: (s: Schema['Simulation']) => post<Decision>('/routing/simulate', s),
  preflight: (q: Ask) => post<Decision>('/routing/question', q),
  config: () => api<Config>('/capabilities'),
  history: () => api<Run[]>('/runs'),
  get: (id: string) => api<Run>('/runs/' + id),
  timeline: (id: string) => api<Schema['EventInfo'][]>('/runs/' + id + '/timeline'),
  stream: (id: string) => new EventSource(pathFor('/runs/' + id + '/events')),
  async items(id: string, prior: Item[], count: number) {
    // Stored pages are append-only. Read exactly the rows covered by this status snapshot.
    if (prior.length === count) return prior
    const rows = prior.slice()
    while (rows.length < count) {
      const limit = Math.min(200, count - rows.length)
      const page: Schema['Items'] = await api(
        '/runs/' + id + '/items?limit=' + limit + '&cursor=' + rows.length,
      )
      if (!page.items.length) throw new Error('记录数与查询进度不符，请重新加载。')
      rows.push(...page.items)
    }
    return rows.sort(
      (a, b) =>
        Date.parse(b.created_at) - Date.parse(a.created_at) ||
        b.key.localeCompare(a.key, 'en', { numeric: true }),
    )
  },
  start: (input: Start['input'], key: string) =>
    post<Run>(
      '/runs',
      {
        task: 'jira.collect',
        scope: project === 'FEL2WD' ? 'uk_pof' : project,
        mode: 'read_only',
        input,
      } satisfies Start,
      key,
    ),
  act: (id: string, action: 'resume' | 'cancel', key: string) =>
    post<Run>('/runs/' + id + '/' + action, undefined, key),
  ask: (id: string, q: Ask) => post<Answer>('/runs/' + id + '/ask', q),
}

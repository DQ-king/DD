import { useEffect, useRef, useState } from 'react'
import { Drawer, Modal, Spin } from 'antd'
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCheck,
  ChevronRight,
  CircleCheck,
  CircleHelp,
  ClipboardList,
  Copy,
  Download,
  FileCheck2,
  History,
  ListChecks,
  LoaderCircle,
  MousePointer2,
  PauseCircle,
  Play,
  Search,
  ShieldCheck,
  Sparkles,
  SquarePen,
  Workflow,
} from 'lucide-react'
import {
  client,
  dateOf,
  reason,
  type Config,
  type Flow,
  type FlowHead,
  type FlowOptions,
  type FlowStart,
  type FlowTransition,
  type Item,
} from './client'
import { Avatar, Status, Priority } from './Issues'
import './workflow.css'

const nodes = [
  ['source', '核对来源', FileCheck2, '核对事项编号、来源、采集时间与证据。'],
  ['facts', '梳理现状', ClipboardList, '根据快照梳理当前进度、优先级与跟进重点。'],
  ['gaps', '待确认信息', CircleHelp, '列出还需要向负责人或项目经理核实的信息。'],
  ['draft', '处理草稿', SquarePen, '两项检查完成后，整理建议及下一步行动。'],
  ['review', '人工确认', CheckCheck, '核对、编辑并保存本地记录，原事项状态不变。'],
] as const
type NodeId = (typeof nodes)[number][0]
const statuses = {
  CHECKING: '待核对',
  DRAFT: '待起草',
  QUEUED: '等待模型',
  RUNNING: '生成中',
  REVIEW: '待确认',
  SAVED: '已保存',
  CANCELLED: '已取消',
  FAILED: '生成失败',
  UNKNOWN: '结果未知',
}
const working = (f?: Flow) => f?.state === 'RUNNING' || f?.state === 'QUEUED'
const ended = (f: Flow | FlowHead) => ['SAVED', 'CANCELLED', 'FAILED', 'UNKNOWN'].includes(f.state)
const nextStep = (f: Flow): NodeId =>
  f.state === 'CHECKING'
    ? f.times.facts
      ? 'gaps'
      : 'facts'
    : f.state === 'SAVED' || f.state === 'REVIEW'
      ? 'review'
      : 'draft'
const nodeReady = (f: Flow, id: NodeId) =>
  !ended(f) && !f.times[id] && (nextStep(f) === id || (f.state === 'CHECKING' && id === 'gaps'))
function remember(key: 'evidence' | 'flowId', id: string) {
  const url = new URL(location.href)
  url.searchParams.delete('flowId')
  url.searchParams.delete('evidence')
  url.searchParams.set(key, id)
  window.history.replaceState(null, '', url)
}
function diagramState(f: Flow | undefined, id: NodeId) {
  if (!f) return id === 'source' ? '入口' : '待发起'
  if (f.times[id]) return '已完成'
  if (working(f) && id === 'draft') return '生成中'
  if (ended(f))
    return f.state === 'CANCELLED' ? '已停止' : id === 'draft' ? statuses[f.state] : '未执行'
  return nodeReady(f, id) ? '待处理' : '等待中'
}
function Graph({
  flow,
  current,
  select,
}: {
  flow?: Flow
  current: NodeId
  select: (id: NodeId) => void
}) {
  const count = Object.keys(flow?.times || {}).length
  return (
    <section className="wf-card wf-diagram">
      <div className="wf-row wf-between wf-head">
        <h2>
          <Workflow size={17} />
          处理流程
        </h2>
        <span className="wf-row wf-progress">
          <span>
            <i style={{ width: count * 20 + '%' }} />
          </span>
          {count} / 5 步
        </span>
      </div>
      <div className="wf-board">
        <div className="wf-map">
          {[
            ['source', 'facts', 'upper'],
            ['source', 'gaps', 'lower'],
            ['facts', 'draft', 'upper'],
            ['gaps', 'draft', 'lower'],
            ['draft', 'review', 'straight'],
          ].map(([from, to, layout], i) => (
            <span
              key={i}
              aria-hidden
              className={'wf-link link-' + i + (flow?.times[from] ? ' taken' : '')}
            >
              <svg viewBox="0 0 100 100" preserveAspectRatio="none">
                <path
                  vectorEffect="non-scaling-stroke"
                  d={
                    layout === 'straight'
                      ? 'M0 50H100'
                      : (layout === 'upper') === (to !== 'draft')
                        ? 'M0 100H22C62 100 38 0 78 0H100'
                        : 'M0 0H22C62 0 38 100 78 100H100'
                  }
                />
                <path
                  vectorEffect="non-scaling-stroke"
                  d={
                    layout === 'straight'
                      ? 'M50 0V100'
                      : (layout === 'upper') === (to !== 'draft')
                        ? 'M100 0V12C100 62 0 38 0 88V100'
                        : 'M0 0V12C0 62 100 38 100 88V100'
                  }
                />
              </svg>
            </span>
          ))}
          {nodes.map(([id, title, Icon]) => {
            const done = !!flow?.times[id]
            const active = flow && nodeReady(flow, id)
            const running = working(flow) && id === 'draft'
            return (
              <button
                key={id}
                aria-pressed={id === current}
                aria-label={title}
                className={'wf-node n-' + id + (done ? ' done' : '') + (active ? ' ready' : '')}
                onClick={() => select(id)}
              >
                <i>
                  <Icon size={19} />
                </i>
                <span>
                  <b>{title}</b>
                  <small>
                    {done ? (
                      <CircleCheck size={12} />
                    ) : running ? (
                      <LoaderCircle size={12} className="wf-spinner" />
                    ) : null}
                    {diagramState(flow, id)}
                  </small>
                </span>
              </button>
            )
          })}
        </div>
      </div>
    </section>
  )
}

function describe(item: Item, cfg: Config) {
  return (
    item.key +
    ' · ' +
    item.type +
    ' · ' +
    cfg.source_name +
    '\n' +
    item.title +
    '\n采集时间　' +
    dateOf(item.observed_at, cfg.timezone, 'YYYY-MM-DD HH:mm:ss') +
    ' · ' +
    cfg.timezone +
    '\n证据编号　' +
    item.evidence_ref
  )
}
function contextText(context: Record<string, string>) {
  return Object.entries(context)
    .map(([k, v]) => k + '　' + (v || '无'))
    .join('\n')
}
function download(flow: Flow, cfg: Config) {
  const content = [
    'Seal · ' + flow.purpose,
    describe(flow.item, cfg),
    '处理方式　' + flow.engine + ' · 配置 v' + flow.revision,
    flow.recipient
      ? '已确认的模型接收范围　' + flow.recipient + '\n' + contextText(flow.approved_context)
      : '',
    '处理状态　' + statuses[flow.state] + ' · 仅保存到本地',
    flow.brief && !flow.recipient ? '补充说明　' + flow.brief : '',
    ...nodes
      .slice(1)
      .map(([key, name]) =>
        flow.times[key]
          ? name +
            ' · ' +
            dateOf(flow.times[key], cfg.timezone, 'YYYY-MM-DD HH:mm:ss') +
            '\n' +
            (key === 'review' ? flow.final : flow[key as 'facts' | 'gaps' | 'draft'])
          : '',
      ),
    flow.error,
  ]
    .filter(Boolean)
    .join('\n\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }))
  a.download = 'Seal-' + flow.item.key + '-' + flow.id.slice(0, 8) + '.txt'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

function Inspect({
  cfg,
  flow,
  item,
  id,
  select,
  busy,
  advance,
}: {
  cfg: Config
  flow?: Flow
  item: Item
  id: NodeId
  select: (id: NodeId) => void
  busy: boolean
  advance: (action: FlowTransition['action'], text?: string) => void
}) {
  const [edits, set] = useState<Partial<Record<NodeId, string>>>({})
  const [copied, copy] = useState(false)
  const [manualCopy, show] = useState(false)
  const [, name, Icon, hint] = nodes.find((n) => n[0] === id)!
  const done = flow?.times[id]
  const edit = flow && nodeReady(flow, id) && !working(flow)
  const content =
    id === 'source'
      ? describe(item, cfg)
      : !flow
        ? ''
        : id === 'review'
          ? flow.final || (flow.state === 'REVIEW' ? flow.draft : '')
          : flow[id]
  const value = edit ? (edits[id] ?? content) : content
  useEffect(() => {
    copy(false)
    show(false)
  }, [id, value])
  return (
    <section className="wf-card wf-inspect">
      <div className="wf-row wf-between">
        <h2>
          <Icon size={17} />
          {name}
        </h2>
        <small>
          {done ? '完成于 ' + dateOf(done, cfg.timezone, 'MM-DD HH:mm:ss') : diagramState(flow, id)}
        </small>
      </div>
      <p className="wf-muted">
        {id === 'review' && flow?.state === 'SAVED'
          ? '已保存到本地处理记录。未修改 Jira，也未发送消息。'
          : hint}
      </p>
      {id === 'draft' && edit && flow && (
        <details>
          <summary>查看两项核对结果</summary>
          <p className="wf-output">{flow.facts + '\n\n' + flow.gaps}</p>
        </details>
      )}
      {edit ? (
        <textarea
          aria-label={name + '内容'}
          rows={id === 'review' ? 7 : 5}
          value={value}
          maxLength={3000}
          placeholder="填写你的下一步行动、负责人和需要跟进的时间…"
          onChange={(e) => set({ ...edits, [id]: e.target.value })}
        />
      ) : value ? (
        <p className="wf-output">{value}</p>
      ) : working(flow) && id === 'draft' ? (
        <p>
          <Spin size="small" /> 正在请求已确认的模型…
        </p>
      ) : (
        <p className="wf-muted">{flow ? '该步骤尚未完成。' : '发起处理后，这里会显示步骤结果。'}</p>
      )}
      {manualCopy && (
        <textarea readOnly aria-label="手动复制" value={value} onFocus={(e) => e.target.select()} />
      )}
      <div className="wf-row wf-actions">
        {value && (
          <button
            className="link"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(value)
                copy(true)
              } catch {
                show(true)
              }
            }}
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}
            {copied ? '已复制' : '复制内容'}
          </button>
        )}
        {flow && edit && id !== 'source' && (
          <button
            className="btn wf-dark"
            disabled={busy || !value.trim()}
            onClick={() => advance(id === 'review' ? 'save' : id, value)}
          >
            {id === 'review' ? '确认并保存到本地' : id === 'draft' ? '提交草稿' : '确认这一步'}
            <ArrowRight size={15} />
          </button>
        )}
        {flow && !edit && !ended(flow) && nextStep(flow) !== id && (
          <button className="btn" onClick={() => select(nextStep(flow))}>
            回到当前步骤
            <ArrowRight size={14} />
          </button>
        )}
      </div>
    </section>
  )
}

function Launch({
  opts,
  onStart,
  busy,
}: {
  opts: FlowOptions
  onStart: (b: FlowStart) => void
  busy: boolean
}) {
  const [mode, choose] = useState<FlowStart['mode']>('assist')
  const [goal, aim] = useState<FlowStart['goal']>('follow')
  const [engine, model] = useState('auto')
  const [brief, setBrief] = useState('')
  const [confirm, ask] = useState(false)
  const pick = opts.choices.find((c) => c.id === (mode === 'manual' ? 'local' : engine))!
  function start() {
    ask(false)
    onStart({
      evidence: opts.item.evidence_ref,
      mode,
      goal,
      model: pick.id,
      recipient: pick.recipient,
      brief: brief.trim(),
      revision: opts.revision,
    })
  }
  return (
    <section className="wf-card wf-launch">
      <h2>发起处理</h2>
      <div className="wf-modes">
        <button aria-pressed={mode === 'assist'} onClick={() => choose('assist')}>
          <Sparkles size={15} />
          Seal 辅助
        </button>
        <button aria-pressed={mode === 'manual'} onClick={() => choose('manual')}>
          <MousePointer2 size={15} />
          手动逐步
        </button>
      </div>
      <label>
        处理目标
        <select value={goal} onChange={(e) => aim(e.target.value as FlowStart['goal'])}>
          {Object.entries(opts.goals).map(([k, v]) => (
            <option value={k} key={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      {mode === 'assist' && (
        <label>
          选择模型
          <select value={engine} onChange={(e) => model(e.target.value)}>
            {opts.choices.map((c) => (
              <option key={c.id} value={c.id} disabled={!!c.reason}>
                {c.label}
                {c.reason ? ' · ' + c.reason : ''}
              </option>
            ))}
          </select>
        </label>
      )}
      <input
        aria-label="补充说明"
        value={brief}
        onChange={(e) => setBrief(e.target.value)}
        maxLength={180}
        placeholder="补充说明（可选，请先脱敏）"
      />
      <p className="wf-muted">
        {mode === 'manual'
          ? '你来核对两项信息，再亲自编写处理草稿。'
          : pick.reason ||
            (pick.recipient
              ? '仅向所选模型发送确认过的信息，可能产生费用。'
              : '由本地规则起草建议，等待你确认。不调用外部模型。')}
      </p>
      {!opts.complete && <p role="alert">查询尚未完整，需先完成采集。</p>}
      <button
        className="btn wf-dark"
        disabled={busy || !opts.complete || !!pick.reason}
        onClick={() => (pick.recipient ? ask(true) : start())}
      >
        <Play size={15} />
        {opts.pending ? '新建处理记录' : '开始处理'}
      </button>
      <Modal
        title="确认模型接收范围"
        open={confirm}
        onOk={start}
        okText="确认并生成"
        cancelText="取消"
        onCancel={() => ask(false)}
        centered
      >
        <div className="wf-confirm">
          <p>
            仅向{' '}
            <b>
              {pick.label} · {pick.recipient}
            </b>{' '}
            请求一次处理建议。失败时不会切换或重发。
          </p>
          <p className="wf-output">
            {contextText({ ...opts.context, 目标: opts.goals[goal], 补充说明: brief.trim() })}
          </p>
          <p>
            以上内容将连同固定的起草指令发送。不会自动附加标题、人员、编号、链接和历史记录。请检查补充说明，移除敏感内容。
          </p>
        </div>
      </Modal>
    </section>
  )
}

export default function WorkflowPage({
  useTemplate,
  cfg,
  items,
  loading,
  back,
  query,
}: {
  cfg: Config
  useTemplate: (item: Item) => void
  items: Item[]
  loading: boolean
  back: () => void
  query: () => void
}) {
  const [target, setTarget] = useState(() => {
    const params = new URLSearchParams(location.search)
    return { fid: params.get('flowId') || '', evidence: params.get('evidence') || '' }
  })
  const [opts, load] = useState<FlowOptions>()
  const [flow, setFlow] = useState<Flow>()
  const [node, select] = useState<NodeId>('source')
  const [drawer, open] = useState<'history' | 'choose'>()
  const [heads, list] = useState<FlowHead[]>([])
  const [term, search] = useState('')
  const [busy, lock] = useState(false)
  const [error, warn] = useState('')
  const [cancel, stop] = useState(false)
  const receipt = useRef<{ body: string; key: string } | undefined>(undefined)
  const evidence = target.evidence || (!loading ? items[0]?.evidence_ref : '')
  const item = flow?.item || opts?.item
  const refreshHistory = () =>
    client
      .flows()
      .then(list)
      .catch((e) => warn(reason(e)))
  useEffect(() => {
    void refreshHistory()
  }, [drawer])
  useEffect(() => {
    let ignore = false
    if (target.fid) {
      client
        .flow(target.fid)
        .then((f) => {
          if (!ignore) {
            setFlow(f)
            select(nextStep(f))
          }
        })
        .catch((e) => !ignore && warn(reason(e)))
    } else if (evidence) {
      client
        .flowOptions(evidence)
        .then((o) => {
          if (!ignore) load(o)
        })
        .catch((e) => !ignore && warn(reason(e)))
    }
    return () => {
      ignore = true
    }
  }, [target, target.fid ? '' : evidence])
  const polling = working(flow)
  useEffect(() => {
    if (!polling || !flow) return
    let ignore = false
    const id = flow.id
    let timer: number
    const read = async () => {
      try {
        const current = await client.flow(id)
        if (ignore) return
        setFlow(current)
        warn('')
        if (!working(current)) {
          select(nextStep(current))
          return
        }
      } catch (e) {
        if (!ignore) warn(reason(e))
      }
      if (!ignore) timer = window.setTimeout(read, 1100)
    }
    timer = window.setTimeout(read, 600)
    return () => {
      ignore = true
      clearTimeout(timer)
    }
  }, [polling, flow?.id])

  function switchTo(id: string, isHistory = false) {
    if (busy) return
    setTarget(isHistory ? { fid: id, evidence: '' } : { fid: '', evidence: id })
    remember(isHistory ? 'flowId' : 'evidence', id)
    setFlow(undefined)
    load(undefined)
    select('source')
    warn('')
    open(undefined)
    search('')
    window.scrollTo(0, 0)
  }
  async function begin(body: FlowStart) {
    if (busy) return
    lock(true)
    warn('')
    try {
      const json = JSON.stringify(body)
      if (receipt.current?.body !== json) receipt.current = { body: json, key: crypto.randomUUID() }
      const f = await client.beginFlow(body, receipt.current.key)
      receipt.current = undefined
      remember('flowId', f.id)
      setFlow(f)
      select(nextStep(f))
      void refreshHistory()
    } catch (e) {
      warn(reason(e))
    } finally {
      lock(false)
    }
  }
  async function advance(action: FlowTransition['action'], text = '') {
    if (!flow || busy) return
    lock(true)
    warn('')
    try {
      const update = await client.advanceFlow(flow.id, { action, version: flow.version, text })
      setFlow(update)
      select(nextStep(update))
      void refreshHistory()
    } catch (e) {
      warn(reason(e))
    } finally {
      lock(false)
      stop(false)
    }
  }
  const filtered = items.filter((it) =>
    (it.key + ' ' + it.title + ' ' + it.assignee).toLowerCase().includes(term.toLowerCase()),
  )
  const existing = opts?.pending
  return (
    <div className="wf">
      <div className="wf-row wf-between wf-toolbar">
        <button className="wf-small" onClick={back}>
          <ArrowLeft size={15} />
          事项列表
        </button>
        <div className="wf-row">
          <button
            className="btn"
            disabled={busy}
            onClick={() => {
              search('')
              open('choose')
            }}
          >
            <ListChecks size={15} />
            切换事项
          </button>
          <button className="btn" disabled={busy} onClick={() => open('history')}>
            <History size={15} />
            处理记录
          </button>
        </div>
      </div>
      {error && (
        <div className="wf-alert wf-row" role="alert">
          {error}
          <button className="link" onClick={() => location.reload()}>
            刷新状态
          </button>
        </div>
      )}
      {!item &&
        !error &&
        (!loading && !target.fid && !evidence ? (
          <div className="empty">
            本次查询没有可处理的事项
            <button className="btn" onClick={query}>
              查询 Jira
            </button>
          </div>
        ) : (
          <div className="empty">
            <Spin />
          </div>
        ))}
      {item && (
        <>
          <div className="wf-row wf-title">
            <span>{item.key}</span>
            <h1>{item.title}</h1>
          </div>
          <div className="wf-row wf-meta">
            <Status item={item} />
            <Priority item={item} />
            <span className="wf-row">
              <Avatar name={item.assignee} />
              {item.assignee}
            </span>
            <small>
              {item.type}　·　{cfg.source_name}　·　
              {dateOf(item.observed_at, cfg.timezone, 'MM-DD HH:mm')} 快照
            </small>
          </div>
          {flow?.error && (
            <div className="wf-alert" role="alert">
              {flow.error}
            </div>
          )}
          {!flow && existing && (
            <div className={'wf-row wf-resume' + (existing.same_facts ? '' : ' changed')}>
              <span>
                上次「{existing.purpose}」尚未完成 ·{' '}
                {dateOf(existing.updated, cfg.timezone, 'MM-DD HH:mm')}
                {!existing.same_facts &&
                  '。两次快照内容不同，建议按当前快照重新处理。旧记录保留在「处理记录」。'}
              </span>
              {existing.same_facts && (
                <button
                  className="link"
                  disabled={busy}
                  onClick={() => switchTo(existing.id, true)}
                >
                  继续处理
                  <ArrowRight size={14} />
                </button>
              )}
            </div>
          )}
          <Graph flow={flow} current={node} select={select} />
          {!flow && (
            <div className="wf-row wf-custom">
              <small>上方为内置五步。自定义节点、批量处理和飞书通知请进入工作流。</small>
              <button className="link" onClick={() => useTemplate(item)}>
                <Workflow size={15} /> 使用已发布工作流 <ArrowRight size={14} />
              </button>
            </div>
          )}
          <div className="wf-bottom">
            <Inspect
              cfg={cfg}
              key={flow?.id || 'preview'}
              flow={flow}
              item={item}
              id={node}
              select={select}
              busy={busy}
              advance={advance}
            />
            {flow ? (
              <section className="wf-card wf-summary">
                <div className="wf-row wf-between">
                  <h2>处理记录</h2>
                  <span className={'wf-tag ' + flow.state}>{statuses[flow.state]}</span>
                </div>
                <dl>
                  <dt>处理目标</dt>
                  <dd>{flow.purpose}</dd>
                  <dt>处理方式</dt>
                  <dd>{flow.engine}</dd>
                  {flow.brief && !flow.recipient && (
                    <>
                      <dt>补充说明</dt>
                      <dd>{flow.brief}</dd>
                    </>
                  )}
                  <dt>更新时间</dt>
                  <dd>{dateOf(flow.updated, cfg.timezone, 'MM-DD HH:mm:ss')}</dd>
                </dl>
                {flow.recipient && (
                  <details>
                    <summary>查看已确认的模型接收范围</summary>
                    <p className="wf-output">
                      {flow.recipient + '\n' + contextText(flow.approved_context)}
                    </p>
                  </details>
                )}
                <div className="wf-row wf-shield">
                  <ShieldCheck size={16} />
                  仅记录本次处理，不改变 Jira 状态
                </div>
                <div className="wf-row wf-buttons">
                  {!ended(flow) ? (
                    <button className="btn" onClick={() => stop(true)} disabled={busy}>
                      <PauseCircle size={14} />
                      取消处理
                    </button>
                  ) : (
                    <button
                      className="btn wf-dark"
                      onClick={() => switchTo(flow.item.evidence_ref)}
                    >
                      <Play size={14} />
                      重新发起
                    </button>
                  )}
                  <button className="btn" onClick={() => download(flow, cfg)}>
                    <Download size={14} />
                    导出记录
                  </button>
                </div>
              </section>
            ) : (
              opts && (
                <Launch key={opts.item.evidence_ref} opts={opts} busy={busy} onStart={begin} />
              )
            )}
          </div>
        </>
      )}
      <Drawer
        width={460}
        title={drawer === 'history' ? '处理记录' : '切换事项'}
        open={!!drawer}
        onClose={() => open(undefined)}
      >
        <div className="wf-picker">
          {drawer === 'history' ? (
            <>
              <p className="wf-muted">{cfg.project_name} · 最近 60 条处理记录</p>
              {!heads.length && <div className="empty">暂无处理记录</div>}
              {heads.map((h) => (
                <button
                  key={h.id}
                  className="wf-choice"
                  onClick={() => {
                    if (h.id === flow?.id) open(undefined)
                    else switchTo(h.id, true)
                  }}
                >
                  <span className="wf-row wf-between">
                    {h.key}
                    <span className="wf-tag">{statuses[h.state]}</span>
                  </span>
                  <b>{h.title}</b>
                  <small>
                    {h.purpose} · {dateOf(h.updated, cfg.timezone, 'MM-DD HH:mm:ss')}
                  </small>
                </button>
              ))}
            </>
          ) : (
            <>
              <label className="wf-row wf-search">
                <Search size={15} />
                <input
                  value={term}
                  onChange={(e) => search(e.target.value)}
                  placeholder="搜索本次查询的编号、标题或负责人"
                  aria-label="搜索待处理事项"
                />
              </label>
              {!filtered.length && <div className="empty">没有匹配的事项</div>}
              {filtered.map((i) => (
                <button
                  key={i.evidence_ref}
                  className="wf-choice"
                  onClick={() => {
                    if (item?.evidence_ref === i.evidence_ref) open(undefined)
                    else switchTo(i.evidence_ref)
                  }}
                >
                  <span className="wf-row wf-between">
                    {i.key} <ChevronRight size={14} />
                  </span>
                  <b>{i.title}</b>
                  <small>
                    {i.assignee} · {i.status}
                  </small>
                </button>
              ))}
            </>
          )}
        </div>
      </Drawer>
      <Modal
        title="取消这次处理？"
        okText="确认取消"
        cancelText="继续处理"
        centered
        open={cancel}
        onOk={() => advance('cancel')}
        confirmLoading={busy}
        onCancel={() => stop(false)}
      >
        <p>保留已完成的步骤，未提交的修改会丢失。原事项状态不变。已发出的模型请求仍可能计费。</p>
      </Modal>
    </div>
  )
}

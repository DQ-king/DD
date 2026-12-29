import { useEffect, useState, useRef } from 'react'
import { Modal, Drawer, Spin } from 'antd'
import {
  ArrowLeft,
  ArrowRight,
  Boxes,
  CheckCheck,
  ChevronRight,
  Copy,
  Download,
  FileUp,
  FolderOpen,
  History,
  PanelRight,
  PauseCircle,
  Play,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  BookOpen,
  MessageSquareText,
  ListTodo,
  Tags,
  Layers,
  Waypoints,
  GitPullRequest,
  Workflow,
  X,
} from 'lucide-react'
import { client, dateOf, reason, type Config, type Item } from '../client'
import {
  deskSetup,
  deskKinds,
  type Kind,
  type Graph,
  type Instance,
  type Template,
  arrange,
  createNode,
  type S,
  example,
  nextNode,
  download,
  parseFile,
  states,
  stageNames,
  kinds,
} from './model'
import { RunPanel, type Action } from './Inspector'
import Canvas from './Canvas'
import Editor from './Editor'
import Launch, { type LaunchTarget } from './Launch'
import './studio.css'

const seeds = [
  {
    name: '事项跟进',
    hint: '并行核对现状与待确认信息，起草跟进留言。',
    icon: Waypoints,
    graph: example(0),
  },
  {
    name: '高优风险跟进',
    hint: '仅对高优先级事项检查交付风险。',
    icon: ShieldCheck,
    graph: example(1),
  },
  {
    name: '验收准备',
    hint: '整理验收清单，等待你补充版本和证据。',
    icon: CheckCheck,
    graph: example(2),
  },
  {
    name: '交付跟进',
    hint: '核对 Jira 和 MR，按条件分析，审批后通知。',
    icon: GitPullRequest,
    graph: example(3),
  },
]
function actionTemplate(actions: Kind[]) {
  const nodes = (['source', ...actions, 'summary', 'review'] as Kind[]).map((k) => createNode(k, k))
  for (const n of nodes) {
    if (n.kind === 'workitem') n.target = 'fix'
  }
  return arrange({ nodes, edges: nodes.slice(1).map((n, i) => [nodes[i].id, n.id]) })
}
const deskSeeds = [
  {
    name: '评论与转派',
    icon: MessageSquareText,
    hint: '查看详情、评论、转交负责人',
    graph: actionTemplate(['detail', 'comment', 'assign']),
  },
  {
    name: 'FMS 修复交付',
    icon: ListTodo,
    hint: '创建 Fix、设版本、建工作项、改状态',
    graph: actionTemplate(['fix', 'version', 'workitem', 'transition']),
  },
  {
    name: 'Fix 版本与状态',
    icon: Tags,
    hint: '选择已关联的 Fix 并更新',
    graph: actionTemplate(['version', 'transition']),
  },
]
function MiniGraph({ g }: { g: Graph }) {
  const layout = g.layout!
  const w = Math.max(...Object.values(layout).map((p) => p.x)) + 180,
    h = Math.max(...Object.values(layout).map((p) => p.y)) + 82
  return (
    <svg className="st-preview" aria-hidden viewBox="0 0 320 92">
      {g.edges.map(([a, b]) => {
        const x = 30 + (260 * (layout[a].x - 20)) / (w - 200),
          y = 22 + (48 * (layout[a].y - 20)) / (h - 102)
        const x1 = 30 + (260 * (layout[b].x - 20)) / (w - 200),
          y1 = 22 + (48 * (layout[b].y - 20)) / (h - 102)
        return (
          <path
            key={a + b}
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            opacity=".5"
            d={`M${x},${y}C${(x + x1) / 2},${y} ${(x + x1) / 2},${y1} ${x1},${y1}`}
          />
        )
      })}
      {g.nodes.map((n) => {
        const p = layout[n.id],
          Icon = kinds[n.kind][1]
        return (
          <g
            key={n.id}
            transform={`translate(${30 + (260 * (p.x - 20)) / (w - 200)},${22 + (48 * (p.y - 20)) / (h - 102)})`}
          >
            <rect
              x="-16"
              y="-16"
              width="32"
              height="32"
              rx="9"
              fill="white"
              stroke="currentColor"
              strokeOpacity=".32"
            />
            <Icon x={-8} y={-8} size={16} strokeWidth={1.8} />
          </g>
        )
      })}
    </svg>
  )
}
function remember(key?: string, id?: string) {
  const url = new URL(location.href)
  for (const key of ['template', 'instance']) url.searchParams.delete(key)
  if (key && id) url.searchParams.set(key, id)
  window.history.replaceState(null, '', url)
}
type Settings = { cfg: Config; items: Item[] }
type Edit = { name: string; graph: Graph; template?: Template }
function reminder() {
  const graph = example(0)
  graph.nodes.find((n) => n.kind === 'draft')!.model = 'local'
  graph.nodes.push(createNode('approval', 'approve'), createNode('feishu', 'notify'))
  graph.edges.push(['review', 'approve'], ['approve', 'notify'])
  return arrange(graph)
}
function availability(g: Graph, home: S['StudioHome'], cfg: Config) {
  const has = (kind: string) => g.nodes.some((n) => n.kind === kind)
  const why =
    deskSetup(g, home) ||
    ((has('jira') || has('feishu')) && home.jira_blocked) ||
    (has('gitlab') && home.gitlab_blocked) ||
    (has('feishu') && home.notification_blocked)
  if (why) return why
  if (g.nodes.some((n) => deskKinds.includes(n.kind)))
    return cfg.source === 'fixture' ? '模拟工作台操作' : '逐项预览与确认'
  if ((has('jira') || has('gitlab') || has('feishu')) && cfg.source === 'fixture')
    return '模拟业务数据'
  const blocked = g.nodes.some(
    (n) => n.model && !home.engines.some((m) => m.id === n.model && !m.reason),
  )
  if (blocked) return '可手动运行 · 模型待配置'
  if (has('feishu')) return '通知需审批 · ' + home.destination
  if (has('gitlab') || has('jira')) return '可发起 · 需授权读取'
  return '可发起 · 本地定稿'
}
function exportRun(run: Instance, tz: string) {
  const text = [
    run.release.name + ' · v' + run.release.number,
    run.item.key + '　' + run.item.title,
    '证据编号　' + run.item.evidence_ref,
    '运行状态　' + states[run.state],
    ...run.release.graph.nodes.map((n) => {
      const s = run.steps[n.id]
      return [
        n.name + ' · ' + stageNames[s.status],
        s.engine,
        s.ended ? dateOf(s.ended, tz, 'YYYY-MM-DD HH:mm:ss') : '',
        s.recipient && s.started ? '接收方　' + s.recipient : '',
        s.message_id ? '消息编号　' + s.message_id : '',
        s.approver ? '审批人　' + s.approver : '',
        s.output,
      ]
        .filter(Boolean)
        .join('\n')
    }),
  ]
  download(run.item.key + '-' + run.id.slice(0, 7) + '.txt', text.join('\n\n'))
}
function Runner({
  first,
  close,
  tz,
  restart,
}: {
  first: Instance
  close: () => void
  tz: string
  restart: (t: LaunchTarget) => void
}) {
  const [run, load] = useState(first),
    [selected, pick] = useState(nextNode(first)),
    [panel, show] = useState(true)
  const [error, warn] = useState(''),
    [busy, lock] = useState(false),
    [cancel, stop] = useState(false)
  const active = run.state === 'RUNNING',
    alive = active || run.state === 'WAITING'
  function accept(r: Instance) {
    load((old) => (old.revision <= r.revision ? r : old))
    pick(nextNode(r))
    warn('')
  }
  useEffect(() => {
    if (!active) return
    let done = false,
      timer: number
    async function poll() {
      try {
        const current = await client.graphRun(first.id)
        if (done) return
        if (current.state !== 'RUNNING') {
          accept(current)
          return
        }
      } catch (e) {
        if (!done) warn(reason(e))
      }
      if (!done) timer = window.setTimeout(poll, 1200)
    }
    timer = window.setTimeout(poll, 650)
    return () => {
      done = true
      clearTimeout(timer)
    }
  }, [active, first.id])
  async function command(cmd: Action) {
    if (busy) return
    lock(true)
    warn('')
    const s = cmd.node ? run.steps[cmd.node] : undefined
    try {
      accept(
        await client.step(run.id, {
          action: cmd.action,
          node: cmd.node,
          text: cmd.text || '',
          revision: run.revision,
          recipient: s?.recipient || '',
          fields: s?.fields || {},
        }),
      )
    } catch (e) {
      warn(reason(e))
    } finally {
      lock(false)
      stop(false)
    }
  }
  return (
    <div className="st-full">
      <div className="st-bar">
        <button className="icon" aria-label="返回工作流记录" onClick={close}>
          <ArrowLeft size={18} />
        </button>
        <img src="/seal.svg" width={32} alt="Seal" />
        <b className="st-cut">{run.release.name}</b>
        <span className="st-tag">v{run.release.number}</span>
        <div className="st-space" />
        {alive &&
          !run.release.graph.nodes.some(
            (n) => n.kind === 'feishu' && run.steps[n.id].status === 'RUNNING',
          ) && (
            <button className="btn" disabled={busy} onClick={() => stop(true)}>
              <PauseCircle size={15} />
              取消运行
            </button>
          )}
        <button className="btn" onClick={() => exportRun(run, tz)}>
          <Download size={15} />
          导出记录
        </button>
      </div>
      <div className="st-context">
        <b>{run.item.key}</b>
        <strong>{run.item.title}</strong>
        <small>
          {run.mode === 'manual' ? '手动逐步' : 'Seal 辅助'} ·{' '}
          {dateOf(run.item.observed_at, tz, 'MM-DD HH:mm')} 快照
        </small>
      </div>
      {run.state === 'FAILED' && Object.values(run.steps).some((s) => s.refreshable) && (
        <div className="st-warn">
          <span>{Object.values(run.steps).find((s) => s.refreshable)?.output}</span>
          <button
            className="btn"
            disabled={busy}
            onClick={async () => {
              lock(true)
              try {
                restart({
                  previous: run,
                  target: await client.refreshEvidence(run.item.evidence_ref),
                })
              } catch (e) {
                warn(reason(e))
              } finally {
                lock(false)
              }
            }}
          >
            <RefreshCw size={15} />
            刷新 Jira 并重新准备
          </button>
        </div>
      )}
      {error && (
        <div role="alert" className="st-warn">
          {error}
          <button onClick={() => location.reload()}>刷新状态</button>
        </div>
      )}
      <div className="st-work two">
        <div className="st-minibar">
          <button className="btn" onClick={() => show(true)}>
            <PanelRight size={15} />
            查看步骤
          </button>
        </div>
        <Canvas
          graph={run.release.graph}
          walk={run}
          selection={{ id: selected }}
          select={(s) => {
            if ('id' in s) {
              pick(s.id)
              show(true)
            }
          }}
          engines={[]}
          frame={0}
        />
        <div className={'st-panel st-info ' + (panel ? 'shown' : '')}>
          <RunPanel
            graph={run.release.graph}
            selected={selected}
            select={pick}
            walk={run}
            close={() => show(false)}
            action={command}
            updated={accept}
            busy={busy}
            tz={tz}
          />
        </div>
      </div>
      <Modal
        open={cancel}
        title="取消本次运行？"
        okText="确认取消"
        cancelText="继续处理"
        centered
        confirmLoading={busy}
        onOk={() => command({ action: 'cancel' })}
        onCancel={() => stop(false)}
      >
        已完成的工作台写入不会撤销。保留已完成的步骤。已发送的模型请求仍可能计费，迟到的结果会被丢弃。
      </Modal>
    </div>
  )
}
export default function Studio({ cfg, items }: Settings) {
  const [home, set] = useState<S['StudioHome']>(),
    [error, warn] = useState(''),
    [editing, edit] = useState<Edit>(),
    [tab, switchTab] = useState<'library' | 'history'>('library')
  const [launch, open] = useState<LaunchTarget>()
  const [run, show] = useState<Instance>(),
    [filter, search] = useState('')
  const [target, bind] = useState<Item>()
  const [deleting, remove] = useState<Template>(),
    [busy, lock] = useState(false)
  const [guide, explain] = useState(false)
  const [batch, focusBatch] = useState('')
  const file = useRef<HTMLInputElement>(null)
  const params = new URLSearchParams(location.search)
  const refresh = () =>
    client
      .studio()
      .then((h) => {
        set(h)
        warn('')
      })
      .catch((e) => warn(reason(e)))
  useEffect(() => {
    let done = false
    const p = new URLSearchParams(location.search)
    async function init() {
      try {
        const h = await client.studio()
        if (done) return
        const rid = p.get('instance'),
          tid = p.get('template'),
          ref = p.get('evidence')
        set(h)
        if (rid) {
          const r = await client.graphRun(rid)
          if (!done) show(r)
          return
        }
        if (ref) {
          const opts = await client.flowOptions(ref)
          if (!done) bind(opts.item)
        }
        if (tid && !done) {
          const t = h.templates.find((a) => a.id === tid)
          if (t) edit({ graph: t.graph, name: t.name, template: t })
          else warn('此模板已不在当前项目范围。')
        }
      } catch (e) {
        if (!done) warn(reason(e))
      }
    }
    void init()
    return () => {
      done = true
    }
  }, [])
  function openDraft(name: string, graph: Graph, template?: Template) {
    if (!template) {
      const base = name
      let i = 2
      while (home?.templates.some((t) => t.name === name)) name = base.slice(0, 54) + ' ' + i++
    }
    remember('template', template?.id)
    edit({ name, graph, template })
  }
  function leave() {
    remember()
    edit(undefined)
    show(undefined)
    void refresh()
  }
  async function read(rid: string) {
    try {
      const r = await client.graphRun(rid)
      show(r)
      remember('instance', rid)
    } catch (e) {
      warn(reason(e))
    }
  }
  function saved(t: Template) {
    remember('template', t.id)
    set((h) => (h ? { ...h, templates: [t, ...h.templates.filter((a) => a.id !== t.id)] } : h))
  }
  function prepare(t: Template) {
    open({ template: t, target })
  }
  async function confirmDelete() {
    if (!deleting || busy) return
    lock(true)
    try {
      await client.removeGraph(deleting)
      set((old) =>
        old ? { ...old, templates: old.templates.filter((t) => t.id !== deleting.id) } : old,
      )
      warn('')
    } catch (e) {
      warn(reason(e))
    } finally {
      lock(false)
      remove(undefined)
    }
  }
  const dialog = launch && home && (
    <Launch
      launch={launch}
      cfg={cfg}
      home={home}
      items={items}
      cancel={() => open(undefined)}
      started={(r) => {
        remember('instance', r.id)
        open(undefined)
        edit(undefined)
        focusBatch('')
        show(r)
      }}
      batched={(runs) => {
        remember()
        open(undefined)
        edit(undefined)
        switchTab('history')
        search('')
        focusBatch(runs[0].batch || '')
        set({ ...home, history: [...runs, ...home.history].slice(0, 60) })
        void refresh()
      }}
    />
  )
  if (run)
    return (
      <>
        <Runner
          key={run.id}
          first={run}
          restart={open}
          close={() => {
            switchTab('history')
            leave()
          }}
          tz={cfg.timezone}
        />
        {dialog}
      </>
    )
  if (editing && home)
    return (
      <>
        <Editor
          template={editing.template}
          start={editing}
          engines={home.engines}
          tz={cfg.timezone}
          close={leave}
          saved={saved}
          launch={prepare}
        />
        {dialog}
      </>
    )
  const match = (s: string) => s.toLowerCase().includes(filter.trim().toLowerCase())
  const templates = home?.templates.filter((t) => match(t.name)) || [],
    runs =
      home?.history.filter(
        (t) => (!batch || t.batch === batch) && match(t.name + t.key + t.title),
      ) || []
  return (
    <div className="st-library">
      <div className="st-row st-top">
        <div>
          <h1>工作流模板</h1>
          <p>编排处理步骤，发布后即可在 {cfg.project_name} 中复用。</p>
        </div>
        <div className="st-buttons">
          <button className="btn" onClick={() => explain(true)}>
            <BookOpen size={16} />
            配置指南
          </button>
          <input
            hidden
            type="file"
            ref={file}
            accept=".json"
            onChange={async (e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (!f) return
              try {
                if (f.size > 60000) throw Error('草稿文件过大')
                openDraft('导入的工作流', parseFile(await f.text()))
              } catch (e) {
                warn(reason(e))
              }
            }}
          />
          <button className="btn" onClick={() => file.current?.click()}>
            <FileUp size={16} />
            导入草稿
          </button>
          <button className="btn primary" onClick={() => openDraft('新建事项跟进', example(0))}>
            <Plus size={16} />
            新建工作流
          </button>
        </div>
      </div>
      {error && (
        <div className="st-warn" role="alert">
          {error}
          <button onClick={refresh}>
            <RefreshCw size={15} />
          </button>
        </div>
      )}
      {!home && !error && <Spin />}
      {target && (
        <div className="st-context">
          <b>{target.key}</b>
          <strong>{target.title}</strong>
          <small>请选择已发布模板，或先从示例创建并发布。</small>
          <button
            aria-label="取消选择事项"
            onClick={() => {
              bind(undefined)
              params.delete('evidence')
              window.history.replaceState(null, '', '?' + params)
            }}
          >
            <X size={16} />
          </button>
        </div>
      )}
      <div className="st-cards">
        {seeds.map(({ name, graph, hint, icon: Icon }, i) => (
          <button
            key={name}
            className={'st-seed seed' + i}
            onClick={() => openDraft(name, graph)}
            aria-label={'从模板创建 ' + name}
          >
            <MiniGraph g={graph} />
            <div>
              <h3>
                <Icon size={17} />
                {name}
                <ArrowRight size={16} />
              </h3>
              <p>{hint}</p>
              {home && <small className="st-availability">{availability(graph, home, cfg)}</small>}
            </div>
          </button>
        ))}
      </div>
      <section className="st-desk-seeds" aria-label="工作台操作模板">
        {deskSeeds.map(({ name, graph, hint, icon: Icon }) => (
          <button
            key={name}
            aria-label={'从模板创建 ' + name}
            onClick={() => openDraft(name, graph)}
          >
            <span className="st-desk-icon">
              <Icon size={17} />
            </span>
            <div>
              <strong>{name}</strong>
              <small>{hint}</small>
              {home && <small>{availability(graph, home, cfg)}</small>}
            </div>
            <ChevronRight size={16} />
          </button>
        ))}
      </section>
      <section className="st-box">
        <div className="st-row st-listtop">
          <div className="st-tabs">
            <button
              aria-pressed={tab === 'library'}
              onClick={() => {
                search('')
                focusBatch('')
                switchTab('library')
              }}
            >
              <Boxes size={17} />
              我的工作流 <small>{home?.templates.length || 0}</small>
            </button>
            <button
              aria-pressed={tab === 'history'}
              onClick={() => {
                search('')
                switchTab('history')
              }}
            >
              <History size={17} />
              运行历史
            </button>
          </div>
          <div className="st-buttons">
            <div className="st-search">
              <Search size={15} />
              <input
                value={filter}
                placeholder={tab === 'library' ? '搜索工作流' : '搜索事项或工作流'}
                aria-label="搜索工作流"
                onChange={(e) => search(e.target.value)}
              />
            </div>
            <button className="icon" aria-label="刷新工作流" onClick={refresh}>
              <RefreshCw size={16} />
            </button>
          </div>
        </div>
        {tab === 'history' && batch && (
          <div className="st-row st-batch">
            <Layers size={15} />
            本批次 · {runs.length} 项
            <button className="link" onClick={() => focusBatch('')}>
              查看全部记录
            </button>
          </div>
        )}
        {tab === 'library' ? (
          templates.length ? (
            templates.map((t) => (
              <div key={t.id} className="st-listrow">
                <span className="st-pict purple">
                  <Workflow size={19} />
                </span>
                <div className="st-namecell">
                  <b>{t.name}</b>
                  {home && (
                    <small className="st-availability">
                      {!t.latest
                        ? '发布后可运行'
                        : t.changed
                          ? '运行沿用上次发布的版本'
                          : availability(t.graph, home, cfg)}
                    </small>
                  )}
                  <p>
                    {t.graph.nodes.length} 个节点 · 更新于{' '}
                    {dateOf(t.updated, cfg.timezone, 'MM-DD HH:mm')}
                  </p>
                </div>
                <span className={'st-tag ' + (t.latest ? 'ok' : '')}>
                  {t.latest ? 'v' + t.latest + (t.changed ? ' · 有草稿' : ' 已发布') : '草稿'}
                </span>
                <div className="st-buttons">
                  <button
                    className="icon"
                    title="删除工作流"
                    aria-label={'删除工作流 ' + t.name}
                    onClick={() => remove(t)}
                  >
                    <Trash2 size={15} />
                  </button>
                  <button
                    className="icon"
                    title="复制为新模板"
                    aria-label={'复制 ' + t.name}
                    onClick={() => openDraft(t.name.slice(0, 52) + ' 副本', t.graph)}
                  >
                    <Copy size={15} />
                  </button>
                  <button className="btn" onClick={() => openDraft(t.name, t.graph, t)}>
                    编辑
                  </button>
                  <button
                    className="btn"
                    disabled={!t.latest}
                    onClick={() => open({ template: t, target, batch: true })}
                  >
                    <Layers size={14} />
                    批量运行
                  </button>
                  <button className="btn primary" disabled={!t.latest} onClick={() => prepare(t)}>
                    <Play size={14} />
                    运行
                  </button>
                </div>
              </div>
            ))
          ) : (
            <Empty
              text={filter ? '没有匹配的工作流' : '还没有保存的工作流'}
              sub={filter ? '试试其他名称。' : '选择上方模板，自定义你的第一条处理流程。'}
            />
          )
        ) : runs.length ? (
          runs.map((r) => (
            <button key={r.id} className="st-listrow" onClick={() => read(r.id)}>
              <span className="st-pict green">
                <History size={18} />
              </span>
              <div className="st-namecell">
                <b>
                  {r.key} · {r.title}
                </b>
                <p>
                  {r.batch && '批次 ' + r.batch.slice(0, 6) + ' · '}
                  {r.name} · v{r.number} · {dateOf(r.updated, cfg.timezone, 'MM-DD HH:mm')}
                </p>
              </div>
              <span className={'st-tag ' + (r.state === 'SAVED' ? 'ok' : '')}>
                {states[r.state]}
              </span>
              <ChevronRight size={16} />
            </button>
          ))
        ) : (
          <Empty
            text="暂无匹配的运行记录"
            sub="这里显示最近 60 次正式运行。模拟试运行不会写入历史。"
          />
        )}
      </section>
      <Modal
        open={!!deleting}
        title="删除工作流？"
        centered
        okText="确认删除"
        okButtonProps={{ danger: true }}
        cancelText="取消"
        confirmLoading={busy}
        onOk={confirmDelete}
        onCancel={() => {
          if (!busy) remove(undefined)
        }}
      >
        「{deleting?.name}
        」将从我的工作流移除，已发布版本不能再发起新任务。已有运行和审批记录保留。需要备份时请先进入编辑页导出草稿。
      </Modal>
      <Drawer open={guide} onClose={() => explain(false)} title="配置指南" width={460}>
        <div className="st-dialog st-guide">
          <h3>{cfg.project_name} · 运行条件</h3>
          {home && (
            <>
              <p>
                Jira　
                {cfg.source === 'fixture'
                  ? '模拟查询'
                  : home.jira_blocked || '已配置，执行时核对事项'}
              </p>
              <p>
                GitLab　
                {cfg.source === 'fixture'
                  ? '模拟查询'
                  : home.gitlab_blocked || home.repositories.join('、')}
              </p>
              <p>飞书　{home.notification_blocked || home.destination}</p>
            </>
          )}
          <h3>1　选择起点</h3>
          <p>
            「事项处理」内置的五步流程可直接用。想定制步骤，先点示例创建草稿。只想发群提醒时，可以使用下方模板，无需
            MR 或外部模型。
          </p>
          <button
            className="btn primary"
            onClick={() => {
              explain(false)
              openDraft('飞书提醒', reminder())
            }}
          >
            从飞书提醒创建
          </button>
          <h3>2　调整节点</h3>
          <p>
            点节点修改名称和参数。用「节点类型」替换检查或分析，点「删除节点」或按 Delete
            去掉步骤。点连线的加号可以插入新步骤。入口和定稿保留。
          </p>
          <p>
            可直接使用「评论与转派」「FMS 修复交付」「Fix
            版本与状态」。在节点库的「工作台操作」里按顺序添加步骤，拖到起草前的连线上。选用同一 Fix
            后，版本、状态和指向 Fix 的操作会沿用该编号。
          </p>
          <h3>3　验证并发布</h3>
          <p>
            试运行只用模拟样本。退出后点发布。运行时选单条或批量选择本项目的查询结果。草稿修改后要重新发布才会生效。
          </p>
          <h3>4　核对结果</h3>
          <p>
            Seal
            辅助会推进本地步骤，手动逐步可以自行填写。读取真实系统、调用外部模型以及发送通知需按提示确认。到「运行历史」继续处理每条事项。
          </p>
        </div>
      </Drawer>
      {dialog}
    </div>
  )
}
function Empty({ text, sub }: { text: string; sub: string }) {
  return (
    <div className="st-empty">
      <FolderOpen size={33} strokeWidth={1.4} />
      <h3>{text}</h3>
      <p>{sub}</p>
    </div>
  )
}

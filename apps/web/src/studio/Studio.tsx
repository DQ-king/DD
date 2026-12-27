import { useEffect, useState, useRef } from 'react'
import { Modal, Select, Spin } from 'antd'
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
  Waypoints,
  GitPullRequest,
  Workflow,
  X,
} from 'lucide-react'
import { client, dateOf, reason, type Config, type Item } from '../client'
import {
  type Graph,
  type Instance,
  type Template,
  type Release,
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
type Launch = { t: Template; versions: Release[] }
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
function Runner({ first, close, tz }: { first: Instance; close: () => void; tz: string }) {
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
        保留已完成的步骤。已发送的模型请求仍可能计费，迟到的结果会被丢弃。
      </Modal>
    </div>
  )
}
export default function Studio({ cfg, items }: Settings) {
  const [home, set] = useState<S['StudioHome']>(),
    [error, warn] = useState(''),
    [editing, edit] = useState<Edit>(),
    [tab, switchTab] = useState<'library' | 'history'>('library')
  const [launch, open] = useState<Launch>(),
    [release, version] = useState(''),
    [mode, choose] = useState<'manual' | 'assist'>('assist'),
    [launchErr, fail] = useState('')
  const [run, show] = useState<Instance>(),
    [busy, lock] = useState(false),
    [filter, search] = useState('')
  const [target, bind] = useState<Item>(),
    [evidence, pick] = useState('')
  const [repo, setRepo] = useState(''),
    [iid, setIid] = useState('')
  const file = useRef<HTMLInputElement>(null)
  const receipt = useRef<{ payload: string; key: string } | null>(null)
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
  const options = target
    ? [target, ...items.filter((a) => a.evidence_ref !== target.evidence_ref)]
    : items
  async function prepare(t: Template) {
    fail('')
    pick(target?.evidence_ref || '')
    version(t.release_id || '')
    choose('assist')
    setRepo(home?.repositories[0] || '')
    setIid(cfg.source === 'fixture' ? '42' : '')
    open({ t, versions: [] })
    try {
      const versions = await client.versions(t.id)
      open((l) => (l?.t.id === t.id ? { ...l, versions } : l))
    } catch (e) {
      fail(reason(e))
    }
  }
  async function start() {
    if (busy || !evidence || !release) return
    lock(true)
    fail('')
    try {
      const body = {
          evidence,
          release,
          mode,
          ...(hasMR ? { repo, iid: Number(iid) } : { repo: '' }),
        },
        payload = JSON.stringify(body)
      if (receipt.current?.payload !== payload)
        receipt.current = { payload, key: crypto.randomUUID() }
      const r = await client.startGraph(body, receipt.current.key)
      receipt.current = null
      remember('instance', r.id)
      open(undefined)
      edit(undefined)
      show(r)
    } catch (e) {
      fail(reason(e))
    } finally {
      lock(false)
    }
  }
  const launchVersion = launch?.versions.find((v) => v.id === release)
  const selection = options.find((i) => i.evidence_ref === evidence)
  const routes =
    launchVersion?.graph.nodes
      .filter((n) => n.model)
      .map((n) => ({ n, m: home?.engines.find((m) => m.id === n.model) })) ?? []
  const hasMR = launchVersion?.graph.nodes.some((n) => n.kind === 'gitlab')
  const hasSend = launchVersion?.graph.nodes.some((n) => n.kind === 'feishu')
  const noModel = mode === 'assist' && routes.some(({ m }) => !m || !!m.reason)
  const disabled =
    noModel ||
    (hasSend && !!home?.notification_blocked) ||
    (hasMR && (!repo || !/^[1-9]\d{0,9}$/.test(iid) || Number(iid) > 2147483647))
  const dialog = (
    <Modal
      open={!!launch}
      title="运行已发布工作流"
      okText="开始运行"
      cancelText="取消"
      centered
      confirmLoading={busy}
      onOk={start}
      okButtonProps={{ disabled: !selection || !launchVersion || disabled }}
      onCancel={() => {
        if (!busy) open(undefined)
      }}
    >
      <div className="st-dialog">
        <label>
          工作流版本
          <select value={release} onChange={(e) => version(e.target.value)}>
            {launch?.versions.map((v) => (
              <option key={v.id} value={v.id}>
                {v.name} · v{v.number}
                {v.number === launch.t.latest ? '（最新）' : ''}
              </option>
            ))}
          </select>
        </label>
        <label htmlFor="st-issue">选择事项</label>
        <Select
          id="st-issue"
          showSearch
          style={{ width: '100%' }}
          optionFilterProp="label"
          value={evidence || undefined}
          onChange={pick}
          placeholder="按事项编号、标题或负责人搜索"
          options={options.map((i) => ({
            label: i.key + ' · ' + i.title + ' · ' + i.assignee,
            value: i.evidence_ref,
          }))}
          notFoundContent="请先在事项列表完成一次查询"
        />
        {selection && (
          <p>
            {cfg.source_name} · {dateOf(selection.observed_at, cfg.timezone, 'YYYY-MM-DD HH:mm')}{' '}
            快照 · {selection.priority}优先级
          </p>
        )}
        {hasMR && (
          <>
            <label>
              代码仓
              <select value={repo} onChange={(e) => setRepo(e.target.value)}>
                {!home?.repositories.length && <option value="">暂无授权仓库</option>}
                {home?.repositories.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </label>
            <label>
              MR 编号
              <input
                inputMode="numeric"
                placeholder="填写数字 IID"
                value={iid}
                maxLength={10}
                onChange={(e) => setIid(e.target.value)}
              />
            </label>
          </>
        )}
        {hasSend && (
          <div className="st-note">
            {home?.notification_blocked || '飞书接收群　' + home?.destination}
          </div>
        )}
        <label>
          处理方式
          <select value={mode} onChange={(e) => choose(e.target.value as 'assist' | 'manual')}>
            <option value="assist">Seal 辅助</option>
            <option value="manual">手动逐步 · 不调用模型</option>
          </select>
        </label>
        {mode === 'assist' &&
          routes.map(({ n, m }) => (
            <div className="st-row" key={n.id}>
              {n.name}
              <span>{m?.reason || m?.label || '模型不可用'}</span>
            </div>
          ))}
        <div className="st-note">
          <ShieldCheck size={16} />
          {noModel
            ? '当前路由不可用，请切换手动逐步或检查模型授权。'
            : cfg.source === 'fixture'
              ? 'Jira、GitLab 和飞书使用模拟数据。外部模型仍需逐次授权。'
              : '只读查询与外部模型逐次授权。真实通知须审批后另行确认。'}
        </div>
        {launchErr && (
          <p className="st-red" role="alert">
            {launchErr}
          </p>
        )}
      </div>
    </Modal>
  )
  if (run)
    return (
      <Runner
        first={run}
        close={() => {
          switchTab('history')
          leave()
        }}
        tz={cfg.timezone}
      />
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
    runs = home?.history.filter((t) => match(t.name + t.key + t.title)) || []
  return (
    <div className="st-library">
      <div className="st-row st-top">
        <div>
          <h1>工作流模板</h1>
          <p>编排处理步骤，发布后即可在 {cfg.project_name} 中复用。</p>
        </div>
        <div className="st-buttons">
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
            </div>
          </button>
        ))}
      </div>
      <section className="st-box">
        <div className="st-row st-listtop">
          <div className="st-tabs">
            <button
              aria-pressed={tab === 'library'}
              onClick={() => {
                search('')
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
        {tab === 'library' ? (
          templates.length ? (
            templates.map((t) => (
              <div key={t.id} className="st-listrow">
                <span className="st-pict purple">
                  <Workflow size={19} />
                </span>
                <div className="st-namecell">
                  <b>{t.name}</b>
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
                    title="复制为新模板"
                    aria-label={'复制 ' + t.name}
                    onClick={() => openDraft(t.name.slice(0, 52) + ' 副本', t.graph)}
                  >
                    <Copy size={15} />
                  </button>
                  <button className="btn" onClick={() => openDraft(t.name, t.graph, t)}>
                    编辑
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

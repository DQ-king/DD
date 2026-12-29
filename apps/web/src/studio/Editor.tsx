import { useState, useRef, useEffect } from 'react'
import { Modal, Drawer, message } from 'antd'
import {
  ArrowLeft,
  Boxes,
  Download,
  FolderOpen,
  LayoutGrid,
  Lightbulb,
  PanelRight,
  Play,
  Redo2,
  Save,
  Square,
  Undo2,
  Upload,
  History,
  X,
  ArrowRight,
  CheckCircle2,
} from 'lucide-react'
import { client, reason, dateOf } from '../client'
import Canvas, { type Changes } from './Canvas'
import { Fields, RunPanel, Tiles, type Action } from './Inspector'
import {
  arrange,
  available,
  core,
  fixed,
  createNode,
  download,
  encodeGraph,
  example,
  initial,
  isDraft,
  tail,
  kinds,
  linkError,
  nextNode,
  problem,
  type Graph,
  type Kind,
  type Template,
  type Selection,
  type S,
  type Release,
} from './model'
type Draft = { name: string; graph: Graph }
type Props = {
  template?: Template
  start: Draft
  engines: S['FlowChoice'][]
  tz: string
  close: () => void
  saved: (t: Template) => void
  launch: (t: Template) => void
}
export default function Editor({ template, start, engines, tz, close, saved, launch }: Props) {
  const [t, record] = useState(template),
    [doc, set] = useState(start),
    [original, baseline] = useState(template ? JSON.stringify(start) : '')
  const [sel, choose] = useState<Selection>(
      start.graph.nodes.some((n) => n.kind === 'draft') ? { id: 'draft' } : initial,
    ),
    [frame, fit] = useState(0),
    [pending, pick] = useState<Kind>(),
    [panel, open] = useState<'tools' | 'config'>()
  const [notice, explain] = useState(''),
    [busy, lock] = useState(false),
    [publish, request] = useState(false),
    [versions, history] = useState<Release[]>()
  const [test, simulate] = useState<{ walk: S['Walk']; body: S['Rehearsal'] }>()
  const undo = useRef<Draft[]>([]),
    redo = useRef<Draft[]>([])
  const g = doc.graph,
    dirty = original !== JSON.stringify(doc),
    err = problem(g)
  function select(s: Selection) {
    choose(s)
    open('config')
    pick(undefined)
  }
  function changed(next: Draft) {
    undo.current.push(doc)
    if (undo.current.length > 75) undo.current.shift()
    redo.current = []
    set(next)
    explain('')
    pick(undefined)
  }
  function changeGraph(graph: Graph, focus: Selection = initial) {
    changed({ ...doc, graph: arrange(graph) })
    choose(focus)
    fit((f) => f + 1)
  }
  function travel(forward: boolean) {
    if (test || busy) return
    const from = forward ? redo : undo,
      to = forward ? undo : redo
    if (!from.current.length) return
    to.current.push(doc)
    set(from.current.pop()!)
    choose(initial)
    pick(undefined)
    fit((f) => f + 1)
    explain('')
  }
  function back() {
    if (!dirty || window.confirm('离开后会丢失未保存的草稿改动，确认离开？')) close()
  }
  useEffect(() => {
    function before(e: BeforeUnloadEvent) {
      if (dirty) {
        e.preventDefault()
        e.returnValue = true
      }
    }
    function key(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        pick(undefined)
        open(undefined)
      }
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement ||
        e.target instanceof HTMLSelectElement ||
        (e.target instanceof HTMLElement && e.target.isContentEditable) ||
        busy ||
        test ||
        publish ||
        versions
      )
        return
      if ((e.key === 'Delete' || e.key === 'Backspace') && !e.defaultPrevented) {
        e.preventDefault()
        remove()
        return
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') {
        e.preventDefault()
        travel(e.shiftKey)
      }
    }
    window.addEventListener('beforeunload', before)
    window.addEventListener('keydown', key)
    return () => {
      window.removeEventListener('beforeunload', before)
      window.removeEventListener('keydown', key)
    }
  })
  const edit: Changes = {
    pending,
    move: (id, p) => {
      changed({ ...doc, graph: { ...g, layout: { ...g.layout, [id]: p } } })
      choose({ id })
    },
    layout: () => changeGraph(g, sel),
    connect: (a, b) => {
      const error = linkError(g, a, b)
      if (error) return explain(error)
      changed({ ...doc, graph: { ...g, edges: [...g.edges, [a, b]] } })
      choose({ id: b })
    },
    insert: (k, i, pos) => {
      pick(undefined)
      if (!available.includes(k) || g.nodes.length >= 15) return explain('每张流程图最多 15 个步骤')
      const id = 's' + crypto.randomUUID().slice(0, 12),
        node = createNode(k, id)
      if (
        k === 'workitem' &&
        g.nodes.some((n) => ['fix', 'version', 'transition'].includes(n.kind))
      )
        node.target = 'fix'
      const edges = g.edges.slice(),
        nodes = [...g.nodes, node]
      if (['jira', 'gitlab', ...tail].includes(k) && g.nodes.some((n) => n.kind === k))
        return explain('每种查询、审批或通知只能添加一次')
      if (tail.includes(k)) {
        const approval = g.nodes.find((n) => n.kind === 'approval')
        if (k === 'feishu' && !approval) {
          if (nodes.length >= 15) return explain('添加通知需要同时添加审批，请预留两个节点位置')
          const gate = createNode('approval', 's' + crypto.randomUUID().slice(0, 12))
          nodes.push(gate)
          edges.push(['review', gate.id], [gate.id, id])
        } else if (k === 'approval') {
          edges.push(['review', id])
        } else edges.push([approval!.id, id])
        changeGraph({ nodes, edges }, { id })
      } else if (i >= 0) {
        const [a, b] = edges[i]
        if (['review', ...tail].includes(g.nodes.find((n) => n.id === a)!.kind))
          return explain('审批与发送之间不允许插入或更改内容')
        if (isDraft(g.nodes.find((n) => n.id === a)!) !== (k === 'edit'))
          return explain('润色放在起草之后，分析与检查放在起草之前')
        if (
          k === 'condition' &&
          (core.some((key) => key === b) || edges.filter((e) => e[1] === b).length > 1)
        ) {
          if (nodes.length >= 15) return explain('请为条件和分支步骤预留两个位置')
          const check = createNode('risk', 's' + crypto.randomUUID().slice(0, 12))
          check.when = 'all'
          nodes.push(check)
          edges.splice(i, 1, [a, id], [id, check.id], [check.id, b])
        } else edges.splice(i, 1, [a, id], [id, b])
        changeGraph({ nodes, edges }, { id })
      } else if (pos) {
        changed({ ...doc, graph: { nodes, edges, layout: { ...g.layout, [id]: pos } } })
        choose({ id })
      }
      open(undefined)
    },
  }
  function remove() {
    if ('edge' in sel) {
      changed({ ...doc, graph: { ...g, edges: g.edges.filter((_, i) => i !== sel.edge) } })
      choose(initial)
    } else {
      const id = sel.id
      if (
        g.nodes.find((n) => n.id === id)?.kind === 'approval' &&
        g.nodes.some((n) => n.kind === 'feishu')
      )
        return explain('请先移除飞书通知，再移除审批')
      const kind = g.nodes.find((n) => n.id === id)!.kind
      if (fixed.includes(kind)) return explain('事项入口与人工确认是运行起点和定稿步骤，可以改名。')
      if (kind === 'draft' && g.nodes.some((n) => n.kind === 'edit'))
        return explain('请先删除润色节点，再删除草稿。')
      const parents = g.edges.filter((e) => e[1] === id).map((e) => e[0])
      const children = g.edges.filter((e) => e[0] === id).map((e) => e[1])
      const edges = g.edges.filter((e) => !e.includes(id))
      for (const a of parents)
        for (const b of children) {
          if (!edges.some((e) => e[0] === a && e[1] === b)) edges.push([a, b])
        }
      changeGraph({ nodes: g.nodes.filter((n) => n.id !== id), edges })
    }
    open(undefined)
  }
  function replace(k: Kind) {
    if (!('id' in sel)) return
    const id = core.includes(k) ? k : 's' + crypto.randomUUID().slice(0, 12)
    const nodes = g.nodes.map((n) => (n.id === sel.id ? createNode(k, id) : n))
    const edges: Graph['edges'] = g.edges.map(([a, b]) => [
      a === sel.id ? id : a,
      b === sel.id ? id : b,
    ])
    changeGraph({ nodes, edges }, { id })
  }
  function restore(k: Kind) {
    if (g.nodes.length >= 15) return explain('每张流程图最多 15 个步骤')
    const nodes = [...g.nodes, createNode(k, k)]
    const edges = g.edges.slice()
    if (k === 'draft') {
      for (let i = 0; i < edges.length; i++)
        if (edges[i][1] === 'review') edges[i] = [edges[i][0], 'draft']
      edges.push(['draft', 'review'])
    } else {
      edges.push(['source', k], [k, nodes.some((n) => n.id === 'draft') ? 'draft' : 'review'])
    }
    changeGraph({ nodes, edges }, { id: k })
    open('config')
  }
  function chooseKind(k: Kind) {
    if (tail.includes(k)) edit.insert(k, -1)
    else if ('edge' in sel) edit.insert(k, sel.edge)
    else {
      pick(pending === k ? undefined : k)
      open(undefined)
      explain('')
    }
  }
  async function save(andPublish = false) {
    if (busy) return
    lock(true)
    explain('')
    try {
      let res = t
      if (dirty || !res) {
        res = await client.saveGraph({
          id: t?.id,
          name: doc.name.trim(),
          revision: t?.revision || 0,
          graph: g,
        })
        record(res)
        baseline(JSON.stringify(doc))
        saved(res)
      }
      if (andPublish) {
        res = await client.publishGraph(res.id, res.revision)
        saved(res)
        record(res)
      }
      message.success(andPublish ? '已发布 v' + res.latest : '草稿已保存')
    } catch (e) {
      explain(reason(e))
    } finally {
      lock(false)
      request(false)
    }
  }
  async function run(body: S['Rehearsal']) {
    if (busy) return
    lock(true)
    explain('')
    try {
      const walk = await client.rehearse(body)
      simulate({ walk, body })
      select({ id: nextNode(walk) })
    } catch (e) {
      explain(reason(e))
    } finally {
      lock(false)
    }
  }
  function step(cmd: Action) {
    if (test && cmd.node)
      void run({
        ...test.body,
        answers: { ...test.body.answers, [cmd.node]: cmd.text ?? cmd.action },
      })
  }
  const publishable = !!doc.name.trim() && !err && !busy && (dirty || t?.changed)
  const selected = 'id' in sel ? sel.id : 'review'
  const spare = () => open(undefined)
  return (
    <div className="st-full">
      <div className="st-bar st-editbar">
        <button
          className="icon"
          aria-label="返回模板库"
          title="返回模板库"
          disabled={busy}
          onClick={back}
        >
          <ArrowLeft size={18} />
        </button>
        <img src="/seal.svg" alt="Seal" width={32} />
        <span className="st-bar-label">工作流设计</span>
        <em />
        <input
          className="st-name"
          value={doc.name}
          aria-label="模板名称"
          maxLength={60}
          disabled={busy || !!test}
          onChange={(e) => changed({ ...doc, name: e.target.value })}
        />
        <span className="st-tag">
          {t?.latest ? 'v' + t.latest + ' · ' : ''}
          {test ? '试运行' : dirty ? '未保存' : t?.changed ? '草稿' : '已发布'}
        </span>
        <div className="st-space" />
        {!test && (
          <>
            <button
              className="icon"
              aria-label="撤销"
              title="撤销"
              disabled={!undo.current.length || busy}
              onClick={() => travel(false)}
            >
              <Undo2 size={17} />
            </button>
            <button
              className="icon"
              aria-label="重做"
              title="重做"
              disabled={!redo.current.length || busy}
              onClick={() => travel(true)}
            >
              <Redo2 size={17} />
            </button>
            <button
              className="icon"
              title="导出草稿"
              aria-label="导出草稿"
              onClick={() => download(doc.name + '.json', encodeGraph(g))}
            >
              <Download size={17} />
            </button>
            {t?.latest ? (
              <button
                className="icon"
                title="历史版本"
                aria-label="历史版本"
                onClick={() =>
                  client
                    .versions(t.id)
                    .then(history)
                    .catch((e) => explain(reason(e)))
                }
              >
                <History size={18} />
              </button>
            ) : null}
            <em />
            <button
              className="btn st-save"
              aria-label="保存草稿"
              disabled={!dirty || !doc.name.trim() || busy}
              onClick={() => save()}
            >
              <Save size={15} />
              <span>保存草稿</span>
            </button>
          </>
        )}
        <button
          className="btn"
          disabled={busy}
          onClick={() => {
            if (test) {
              simulate(undefined)
              choose(initial)
              spare()
            } else if (err) explain(err)
            else run({ graph: g, sample: 'high' })
          }}
        >
          {test ? (
            <>
              <Square size={14} />
              退出试运行
            </>
          ) : (
            <>
              <Play size={15} />
              试运行
            </>
          )}
        </button>
        {!test &&
          (!dirty && !t?.changed && t?.release_id ? (
            <button className="btn primary" onClick={() => launch(t)}>
              运行
              <ArrowRight size={15} />
            </button>
          ) : (
            <button className="btn primary" disabled={!publishable} onClick={() => request(true)}>
              <Upload size={15} />
              发布
            </button>
          ))}
      </div>
      {!!err && !notice && !test && <div className="st-warn">{err}</div>}
      {notice && (
        <div role="alert" className="st-warn">
          {notice}
          <button onClick={() => explain('')}>
            <X size={16} />
          </button>
        </div>
      )}
      <div className={'st-work ' + (test ? 'two' : '') + (busy ? ' locked' : '')}>
        <div className="st-minibar">
          {!test && (
            <button className="btn" onClick={() => open('tools')}>
              <Boxes size={16} /> 节点库
            </button>
          )}
          <button className="btn" onClick={() => open('config')}>
            <PanelRight size={16} />
            {test ? '试运行详情' : '节点配置'}
          </button>
        </div>
        {!test && (
          <div className={'st-panel st-tools ' + (panel === 'tools' ? 'shown' : '')}>
            <div className="st-panel-title">
              <Boxes size={18} />
              <b>节点库</b>
              <button className="icon st-mini" onClick={spare}>
                <X size={16} />
              </button>
            </div>
            <div className="st-scroll">
              {core
                .filter((k) => !g.nodes.some((n) => n.kind === k))
                .map((k) => (
                  <button key={k} className="btn" onClick={() => restore(k)}>
                    添加{kinds[k][0]}
                  </button>
                ))}
              {[
                [
                  '工作台操作',
                  ['detail', 'comment', 'assign', 'fix', 'version', 'transition', 'workitem'],
                ],
                ['数据查询', ['jira', 'gitlab']],
                ['规则与检查', ['condition', 'risk', 'check']],
                ['分析与起草', ['summary', 'plan', 'edit', 'ask']],
                ['定稿之后', ['approval', 'feishu']],
              ].map(([name, ks]) => (
                <div className="st-group" key={String(name)}>
                  <small>{name}</small>
                  <Tiles list={ks as Kind[]} choose={chooseKind} active={pending} />
                </div>
              ))}
              <div className="st-lesson">
                <b>
                  <Lightbulb size={15} /> 添加通知
                </b>
                <p>点击「飞书通知」会自动补上审批。试运行只使用示例数据。</p>
                <button
                  className="link"
                  onClick={() => {
                    changeGraph(example(3), { id: 'branch' })
                    spare()
                  }}
                >
                  载入示例 <ArrowRight size={14} />
                </button>
              </div>
            </div>
            <div className="st-actions">
              <button className="link" onClick={back}>
                <FolderOpen size={15} />
                模板库
              </button>
              <button
                className="link"
                onClick={() => {
                  changeGraph(example(0))
                  spare()
                }}
              >
                <LayoutGrid size={14} />
                重置
              </button>
            </div>
          </div>
        )}
        <Canvas
          graph={g}
          selection={sel}
          select={select}
          edit={test ? undefined : edit}
          frame={frame}
          walk={test?.walk}
          engines={engines}
        />
        <div className={'st-panel st-info ' + (panel === 'config' ? 'shown' : '')}>
          {test ? (
            <RunPanel
              key={test.body.sample}
              graph={g}
              walk={test.walk}
              sample={test.body.sample}
              selected={selected}
              select={(id) => select({ id })}
              close={spare}
              busy={busy}
              action={step}
              restart={(sample) => run({ graph: g, sample })}
              tz={tz}
            />
          ) : (
            <Fields
              graph={g}
              sel={sel}
              engines={engines}
              close={spare}
              select={select}
              update={(n) =>
                changed({
                  ...doc,
                  graph: { ...g, nodes: g.nodes.map((a) => (a.id === n.id ? n : a)) },
                })
              }
              insert={edit.insert}
              remove={remove}
              replace={replace}
            />
          )}
        </div>
      </div>
      <Modal
        open={publish}
        centered
        title="发布工作流"
        okText="确认发布"
        cancelText="取消"
        onCancel={() => request(false)}
        confirmLoading={busy}
        onOk={() => save(true)}
      >
        <div className="st-dialog">
          <h3>{doc.name}</h3>
          <p>
            {g.nodes.length} 个节点 · {g.edges.length}{' '}
            条连线。发布前会保存并校验当前草稿。只移动节点不会创建新执行版本。
          </p>
          {g.nodes
            .filter((n) => n.model)
            .map((n) => (
              <div key={n.id} className="st-row">
                {n.name}
                <span>{engines.find((m) => m.id === n.model)?.label || '未登记模型'}</span>
              </div>
            ))}
          <div className="st-note">
            <CheckCircle2 size={16} />
            发布不会启动任务。已发起的运行保持原版本。
          </div>
        </div>
      </Modal>
      <Drawer open={!!versions} title="历史版本" onClose={() => history(undefined)} width={400}>
        <p>恢复为当前编辑内容，保存并发布后才影响新运行。</p>
        {versions?.map((v) => (
          <div className="st-rev" key={v.id}>
            <div className="st-row">
              <b>
                v{v.number} · {v.name}
              </b>
              <small>{dateOf(v.created, tz, 'MM-DD HH:mm')}</small>
            </div>
            <p>{v.graph.nodes.map((n) => kinds[n.kind][0]).join(' · ')}</p>
            <button
              className="btn"
              onClick={() => {
                changed({ name: v.name, graph: v.graph })
                fit((f) => f + 1)
                choose(initial)
                history(undefined)
              }}
            >
              恢复为草稿
            </button>
          </div>
        ))}
      </Drawer>
    </div>
  )
}

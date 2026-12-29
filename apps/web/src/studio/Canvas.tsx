import { useEffect, useState, useRef, type DragEvent } from 'react'
import {
  ReactFlow,
  ReactFlowProvider,
  Background,
  BaseEdge,
  EdgeLabelRenderer,
  getBezierPath,
  Handle,
  Position,
  useReactFlow,
  useViewport,
  useUpdateNodeInternals,
  MarkerType,
  type Node,
  type NodeProps,
  type Edge,
  type EdgeProps,
  type XYPosition,
} from '@xyflow/react'
import {
  CheckCircle2,
  LockKeyhole,
  Plus,
  Minus,
  Scan,
  LayoutGrid,
  MousePointerClick,
  AlertCircle,
} from 'lucide-react'
import {
  available,
  deskKinds,
  ruleLabels,
  kinds,
  stageNames,
  problem,
  width,
  height,
  conditions,
  type S,
  type Graph,
  type Selection,
  type Step,
  type Kind,
  type Walk,
} from './model'
import '@xyflow/react/dist/style.css'

export function Pict({ kind }: { kind: Kind }) {
  const [, Icon, tone] = kinds[kind]
  return (
    <i className={'st-pict ' + tone}>
      <Icon size={18} />
    </i>
  )
}
type Block = Node<
  {
    step: Step
    selected: boolean
    inbound: Position
    outbound: Position
    compact: boolean
    desc: string
    status?: S['Stage']['status']
  },
  'block'
>
function BlockNode({ data }: NodeProps<Block>) {
  const n = data.step
  const update = useUpdateNodeInternals()
  useEffect(() => update(n.id), [n.id, update, data.inbound, data.outbound])
  return (
    <div
      className={
        'st-node ' +
        (data.selected ? 'marked ' : '') +
        (data.status || '') +
        (data.compact ? ' compact' : '')
      }
      data-kind={n.kind}
      data-step={n.id}
    >
      {n.kind !== 'source' && <Handle type="target" position={data.inbound} />}
      <Pict kind={n.kind} />
      <div>
        <b title={n.name}>{n.name}</b>
        <small>{data.desc}</small>
      </div>
      {data.status === 'DONE' ? (
        <CheckCircle2 size={13} className="st-pin" />
      ) : (
        ['source', 'review'].includes(n.id) && <LockKeyhole size={11} className="st-pin" />
      )}
      {n.kind !== 'feishu' && <Handle type="source" position={data.outbound} />}
    </div>
  )
}
type Link = Edge<{ index: number; select?: () => void; active: boolean; taken: boolean }, 'link'>
function LinkEdge(props: EdgeProps<Link>) {
  const [d, x, y] = getBezierPath(props)
  const data = props.data!
  return (
    <>
      <BaseEdge
        path={d}
        markerEnd={props.markerEnd}
        id={props.id}
        interactionWidth={28}
        style={{
          stroke: data.active ? '#6560ea' : data.taken ? '#27ac92' : '#9badcb',
          strokeWidth: data.active ? 2.6 : 1.8,
        }}
      />
      {data.select && (
        <EdgeLabelRenderer>
          <button
            data-link={data.index}
            className={'st-plus nodrag nopan ' + (data.active ? 'marked' : '')}
            aria-label={'编辑连线 ' + (data.index + 1)}
            style={{ transform: `translate(-50%,-50%) translate(${x}px,${y}px)` }}
            onClick={data.select}
          >
            <Plus size={15} />
          </button>
        </EdgeLabelRenderer>
      )}
    </>
  )
}
const nodeTypes = { block: BlockNode },
  edgeTypes = { link: LinkEdge }
export type Changes = {
  move: (id: string, p: XYPosition) => void
  connect: (a: string, b: string) => void
  insert: (kind: Kind, edge: number, pos?: XYPosition) => void
  layout: () => void
  pending?: Kind
}
type Options = {
  graph: Graph
  engines: S['FlowChoice'][]
  selection: Selection
  select: (s: Selection) => void
  edit?: Changes
  walk?: Walk
  frame: number
}
// Long desk workflows have a single execution path. Fold the display only,
// keeping the graph and any custom drag offsets in the original coordinates.
function deskPath(g: Graph) {
  if (
    g.nodes.length < 5 ||
    !g.nodes.some((n) => deskKinds.includes(n.kind)) ||
    g.edges.length !== g.nodes.length - 1
  )
    return []
  const path = ['source']
  while (path.length < g.nodes.length) {
    const next = g.edges.filter(([a]) => a === path.at(-1))
    if (next.length !== 1 || path.includes(next[0][1])) return []
    path.push(next[0][1])
  }
  return path
}
function Board({ graph: g, engines, selection, select, edit, walk, frame }: Options) {
  const ref = useRef<HTMLDivElement>(null)
  const flow = useReactFlow<Block, Link>()
  const { zoom } = useViewport()
  const [vertical, turn] = useState(false)
  const [moving, move] = useState<{ id: string; p: XYPosition }>()
  const highlighted = useRef<Element[]>([])
  const fit = () => void flow.fitView({ padding: 0.09, maxZoom: 1.1, minZoom: 0.1 })
  useEffect(() => {
    const observer = new ResizeObserver(([e]) => {
      turn(e.contentRect.width < 650)
      requestAnimationFrame(fit)
    })
    observer.observe(ref.current!)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    const f = requestAnimationFrame(fit)
    return () => cancelAnimationFrame(f)
  }, [frame, vertical])
  // Fold the signed-off steps below the preparation graph on wide screens.
  // The editor still stores ordinary left-to-right coordinates, including manual offsets.
  const path = vertical ? [] : deskPath(g)
  const columns = path.length > 9 ? 4 : 3
  const bend = g.edges.find(([, b]) => b === 'review')?.[0]
  const folding =
    !vertical &&
    !path.length &&
    !!bend &&
    g.nodes.some((n) => n.kind === 'approval') &&
    !!g.layout?.[bend]
  const tailKinds: Kind[] = ['review', 'approval', 'feishu']
  const base = Math.max(
    ...g.nodes.filter((n) => !tailKinds.includes(n.kind)).map((n) => g.layout?.[n.id]?.y || 0),
  )
  function offset(id: string) {
    const index = path.indexOf(id)
    if (index >= 0) {
      const row = Math.floor(index / columns),
        col = index % columns
      return { x: ((row % 2 ? columns - 1 - col : col) - index) * (width + 76), y: row * 166 }
    }
    const k = g.nodes.find((n) => n.id === id)?.kind
    const i = k ? tailKinds.indexOf(k) : -1
    if (!folding || i < 0) return { x: 0, y: 0 }
    return { x: -(width + 76) * (1 + i * 2), y: base + 180 - (g.layout?.[bend!]?.y || 0) }
  }
  const nodes: Block[] = g.nodes.map((n) => {
    const p = g.layout?.[n.id] || { x: 0, y: 0 },
      status = walk?.steps[n.id]?.status
    const shift = offset(n.id)
    const index = path.indexOf(n.id)
    const reverse =
      index >= 0 ? Math.floor(index / columns) % 2 === 1 : folding && tailKinds.includes(n.kind)
    const desc = status
      ? stageNames[status]
      : n.model
        ? n.model === 'auto'
          ? '自动路由'
          : engines.find((e) => e.id === n.model)?.label || '模型已移除'
        : n.rule
          ? ruleLabels[n.rule]
          : n.when
            ? conditions[n.when]
            : n.target === 'fix'
              ? '关联 Fix'
              : kinds[n.kind][3]
    return {
      id: n.id,
      type: 'block',
      position:
        moving?.id === n.id
          ? moving.p
          : vertical
            ? { x: p.y * 1.23, y: p.x * 0.56 }
            : { x: p.x + shift.x, y: p.y + shift.y },
      width,
      height,
      ariaLabel: n.name,
      data: {
        step: n,
        inbound:
          vertical || (index > 0 && index % columns === 0) || (folding && n.kind === 'review')
            ? Position.Top
            : reverse
              ? Position.Right
              : Position.Left,
        outbound:
          vertical || (index >= 0 && index % columns === columns - 1) || (folding && n.id === bend)
            ? Position.Bottom
            : reverse
              ? Position.Left
              : Position.Right,
        compact: zoom < 0.65,
        desc,
        selected: 'id' in selection && selection.id === n.id,
        status,
      },
    }
  })
  function selectEdge(i: number) {
    if (!edit) return
    if (edit.pending) edit.insert(edit.pending, i)
    else select({ edge: i })
  }
  const edges: Link[] = g.edges.map(([a, b], index) => ({
    id: 'line' + index,
    source: a,
    target: b,
    type: 'link',
    markerEnd: {
      type: MarkerType.ArrowClosed,
      width: 14,
      height: 14,
      color: walk?.steps[a]?.status === 'DONE' && !walk.steps[a].bypass ? '#27ac92' : '#9badcb',
    },
    data: {
      index,
      select: edit ? () => selectEdge(index) : undefined,
      active: 'edge' in selection && selection.edge === index,
      taken:
        walk?.steps[a]?.status === 'DONE' &&
        !walk.steps[a].bypass &&
        walk.steps[b].status !== 'SKIPPED',
    },
  }))
  function dropTarget(e: DragEvent) {
    const matched = (e.target as Element).closest<HTMLElement>('[data-link],.react-flow__edge')
    if (matched?.dataset.link) return Number(matched.dataset.link)
    return matched?.dataset.id ? Number(matched.dataset.id.slice(4)) : -1
  }
  // Updating React Flow's edge data during a native drag can replace the
  // portalled label under the cursor. Keep the target mounted until drop.
  function highlight(index: number) {
    for (const el of highlighted.current) el.removeAttribute('data-drop')
    highlighted.current = []
    if (index < 0 || !ref.current) return
    const targets = ref.current.querySelectorAll(
      `[data-link="${index}"], .react-flow__edge[data-id="line${index}"]`,
    )
    for (const el of targets) {
      el.setAttribute('data-drop', 'true')
      highlighted.current.push(el)
    }
  }
  function toGraph(p: XYPosition, id?: string) {
    const shift = offset(id || '')
    return vertical ? { x: p.y / 0.56, y: p.x / 1.23 } : { x: p.x - shift.x, y: p.y - shift.y }
  }
  const error = problem(g)
  return (
    <div
      className="st-board"
      ref={ref}
      onDragOver={(e) => {
        if (edit) {
          e.preventDefault()
          e.dataTransfer.dropEffect = 'copy'
          highlight(dropTarget(e))
        }
      }}
      onDragLeave={() => highlight(-1)}
      onDrop={(e) => {
        e.preventDefault()
        highlight(-1)
        const k = e.dataTransfer.getData('application/seal-node') as Kind
        if (!edit || !available.includes(k)) return
        const p = flow.screenToFlowPosition({ x: e.clientX, y: e.clientY })
        edit.insert(k, dropTarget(e), toGraph({ x: p.x - width / 2, y: p.y - height / 2 }))
      }}
    >
      <ReactFlow<Block, Link>
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        fitView
        fitViewOptions={{ padding: 0.09, maxZoom: 1.1 }}
        minZoom={0.1}
        maxZoom={2.2}
        nodesConnectable={!!edit}
        nodesDraggable={!!edit}
        deleteKeyCode={null}
        onNodeClick={(_, n) => select({ id: n.id })}
        onNodeDrag={(_, n) => move({ id: n.id, p: n.position })}
        onNodeDragStop={(_, n) => {
          move(undefined)
          edit?.move(n.id, toGraph(n.position, n.id))
        }}
        onEdgeClick={(_, e) => selectEdge(e.data!.index)}
        onConnect={(e) => edit?.connect(e.source, e.target)}
      >
        <Background gap={18} size={1.2} color="#d4dbef" />
      </ReactFlow>
      <div className="st-boardtop">
        <span className={'st-glass ' + (error ? 'st-err' : '')}>
          {error ? <AlertCircle size={15} /> : <CheckCircle2 size={15} />}{' '}
          {error ? '连线待检查' : walk ? '运行路径' : '连线完整'}
          <em />
          {g.nodes.length} 个节点 · {g.edges.length} 条连线
        </span>
        {edit && (
          <button className="st-glass" onClick={edit.layout}>
            <LayoutGrid size={15} />
            自动布局
          </button>
        )}
      </div>
      {edit && (
        <div className="st-hint">
          <MousePointerClick size={15} />
          {edit.pending
            ? '点选一条连线插入「' + kinds[edit.pending][0] + '」'
            : error || '拖动节点调整布局，点连线上的 ＋ 插入步骤'}
        </div>
      )}
      <div className="st-zoom st-glass">
        <button aria-label="缩小" onClick={() => flow.zoomOut()}>
          <Minus size={16} />
        </button>
        <button onClick={() => flow.zoomTo(1)}>{Math.round(zoom * 100)}%</button>
        <button aria-label="放大" onClick={() => flow.zoomIn()}>
          <Plus size={16} />
        </button>
        <em />
        <button aria-label="适应画布" onClick={fit}>
          <Scan size={16} />
        </button>
      </div>
    </div>
  )
}
export default function Canvas(props: Options) {
  return (
    <ReactFlowProvider>
      <Board {...props} />
    </ReactFlowProvider>
  )
}

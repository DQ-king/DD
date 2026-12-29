import { useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronRight,
  GripVertical,
  LockKeyhole,
  ShieldCheck,
  Unlink,
  Trash2,
  Settings2,
  FlaskConical,
  RefreshCw,
  PauseCircle,
  ClipboardCheck,
  X,
  AlertCircle,
} from 'lucide-react'
import DeskStep from './DeskStep'
import { Pict } from './Canvas'
import {
  canTarget,
  deskKinds,
  prefills,
  conditions,
  ruleLabels,
  focusLabels,
  prepare,
  tail,
  core,
  fixed,
  fmt,
  isDraft,
  kinds,
  stageNames,
  states,
  type Graph,
  type Step,
  type Kind,
  type Selection,
  type S,
  type Walk,
} from './model'
import { dateOf } from '../client'

export function Tiles({
  list,
  choose,
  active,
}: {
  list: Kind[]
  choose: (k: Kind) => void
  active?: Kind
}) {
  return (
    <>
      {list.map((k) => (
        <button
          key={k}
          draggable
          className={'st-tile ' + (active === k ? 'active' : '')}
          data-tool={k}
          onDragStart={(e) => {
            e.dataTransfer.setData('application/seal-node', k)
            e.dataTransfer.effectAllowed = 'copy'
          }}
          onClick={() => choose(k)}
        >
          <Pict kind={k} />
          {kinds[k][0]}
          <GripVertical size={16} />
        </button>
      ))}
    </>
  )
}
function PanelTitle({
  name,
  close,
  icon,
}: {
  name: string
  close: () => void
  icon: React.ReactNode
}) {
  return (
    <div className="st-panel-title">
      {icon}
      <b>{name}</b>
      <button className="icon st-mini" onClick={close} aria-label="关闭面板">
        <X size={16} />
      </button>
    </div>
  )
}
function Head({ node, caption }: { node: Step; caption: string }) {
  return (
    <div className="st-head">
      <Pict kind={node.kind} />
      <div>
        <b>{node.name || kinds[node.kind][0]}</b>
        <small>{caption}</small>
      </div>
    </div>
  )
}
export function Fields({
  graph: g,
  engines,
  sel,
  select,
  close,
  update,
  insert,
  remove,
  replace,
}: {
  graph: Graph
  engines: S['FlowChoice'][]
  sel: Selection
  select: (s: Selection) => void
  close: () => void
  update: (n: Step) => void
  insert: (k: Kind, i: number) => void
  remove: () => void
  replace: (k: Kind) => void
}) {
  const node = (id: string) => g.nodes.find((n) => n.id === id)!
  const dep = (id: string) => (
    <button key={id} className="st-dep" onClick={() => select({ id })}>
      <Pict kind={node(id).kind} />
      {node(id).name}
      <ChevronRight size={15} />
    </button>
  )
  if ('edge' in sel) {
    const [a, b] = g.edges[sel.edge]
    return (
      <>
        <PanelTitle name="编辑连线" close={close} icon={<Unlink size={17} />} />
        <div className="st-scroll">
          <label>上游节点</label>
          {dep(a)}
          <label>下游节点</label>
          {dep(b)}
          <hr />
          {node(a).kind === 'review' || tail.includes(node(a).kind) ? (
            <p>确认后的定稿会直接进入审批与通知，不允许插入改写步骤。</p>
          ) : (
            <>
              <label>在连线上插入</label>
              <Tiles
                list={isDraft(node(a)) ? ['edit'] : prepare}
                choose={(k) => insert(k, sel.edge)}
              />
              <p>插入后自动接好前后两条连线。</p>
            </>
          )}
        </div>
        <div className="st-actions">
          <button className="btn st-red" onClick={remove}>
            <Unlink size={15} />
            断开连线
          </button>
        </div>
      </>
    )
  }
  const n = node(sel.id),
    k = n.kind,
    parents = g.edges.filter((e) => e[1] === n.id).map((e) => e[0]),
    children = g.edges.filter((e) => e[0] === n.id).map((e) => e[1])
  const opt = engines.find((m) => m.id === n.model)
  return (
    <>
      <PanelTitle name="节点配置" close={close} icon={<Settings2 size={18} />} />
      <div className="st-scroll" key={n.id}>
        <Head
          node={n}
          caption={kinds[k][3] + ' · ' + (core.includes(k) ? '模板步骤' : '自定义步骤')}
        />
        <label>
          节点名称
          <input
            maxLength={30}
            value={n.name}
            onChange={(e) => update({ ...n, name: e.target.value })}
          />
        </label>
        {([...prepare, 'facts', 'gaps'] as Kind[]).includes(k) && (
          <label>
            节点类型
            <select value={k} onChange={(e) => replace(e.target.value as Kind)}>
              {([...prepare, 'facts', 'gaps'] as Kind[])
                .filter(
                  (t) =>
                    t === k ||
                    !['facts', 'gaps', 'jira', 'gitlab'].includes(t) ||
                    !g.nodes.some((x) => x.kind === t),
                )
                .map((t) => (
                  <option key={t} value={t}>
                    {kinds[t][0]}
                  </option>
                ))}
            </select>
          </label>
        )}
        {deskKinds.includes(k) && (
          <>
            {canTarget.includes(k) && (
              <label>
                处理对象
                <select
                  value={n.target || 'source'}
                  onChange={(e) => update({ ...n, target: e.target.value as Step['target'] })}
                >
                  <option value="source">当前 Jira</option>
                  <option value="fix">关联的 FMS Fix</option>
                </select>
              </label>
            )}
            {prefills[k] && (
              <label>
                预填{prefills[k]}（可选）
                <textarea
                  className="st-input"
                  rows={k === 'comment' ? 4 : 2}
                  maxLength={500}
                  placeholder="留空，运行时填写"
                  value={n.prefill || ''}
                  onChange={(e) => update({ ...n, prefill: e.target.value })}
                />
              </label>
            )}
            <p>
              {k === 'detail'
                ? '运行时核对实时描述和关联。正文不写入历史，也不会传给模型。'
                : k === 'fix'
                  ? '创建 FMS Task 并关联原单，或选用已关联的 Fix。后续步骤沿用确认的编号。'
                  : k === 'version' || k === 'transition'
                    ? '处理已确定的 Fix。预填名称需要与 Jira 选项唯一匹配，运行时可修改。'
                    : '默认值会随模板保存，请勿填写凭据。'}
            </p>
            <div className="st-note">
              真实操作逐项打开核对，预览后由你确认写入。请将工作台操作依次串联在起草前。
            </div>
          </>
        )}
        {k === 'summary' && (
          <p>
            按流程顺序汇总上游已完成的核验与操作，保留编号和结果。直接连接人工确认即可编辑这份摘要。省略评论正文、描述和模型建议。
          </p>
        )}
        {n.model && (
          <>
            <label>
              使用模型
              <select value={n.model} onChange={(e) => update({ ...n, model: e.target.value })}>
                {!opt && <option value={n.model}>未登记 · {n.model}</option>}
                {engines.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.label}
                  </option>
                ))}
              </select>
            </label>
            <p>
              {!opt
                ? '此模型已不在配置中，请更换。'
                : opt.reason ||
                  (opt.recipient
                    ? '运行时须逐次确认接收方和字段。'
                    : '按本地规则处理，数据留在 Seal。')}
            </p>
          </>
        )}
        {k === 'plan' && (
          <label>
            分析重点
            <select
              value={n.focus || 'risk'}
              onChange={(e) => update({ ...n, focus: e.target.value as Step['focus'] })}
            >
              {Object.entries(focusLabels).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
        )}
        {n.rule && (
          <>
            <label>
              分支条件
              <select
                value={n.rule}
                onChange={(e) => update({ ...n, rule: e.target.value as Step['rule'] })}
              >
                {Object.entries(ruleLabels).map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            <div className="st-rule">
              <b>命中</b>继续执行下游分支
              <br />
              <b>未命中</b>跳到下一个汇合点
              <br />
              <b>未知</b>停止运行，等待核实
            </div>
            <p>直接插入基础步骤之间时，会附带一个可替换的风险检查。</p>
          </>
        )}
        {k === 'jira' && (
          <p>核对 Jira 身份与业务字段。若有变化，可在运行详情刷新单条快照后重新发起。</p>
        )}
        {k === 'gitlab' && (
          <p>
            启动时指定代码仓和 MR 编号。个人版接受手动关联。只读核实仓库、状态和 head
            SHA，模型只可使用状态。
          </p>
        )}
        {k === 'approval' && (
          <p>
            只允许本次发起人审批定稿。驳回会终止流程，通过后仍需单独确认发送。审批有效期 30 分钟。
          </p>
        )}
        {k === 'feishu' && (
          <div className="st-note">
            <ShieldCheck size={16} />
            审批后核对群名称、事项编号与完整正文，再单独确认发送。接收群由服务端限定，试运行和示例项目不会外发。
          </div>
        )}
        {n.when && (
          <label>
            执行条件
            <select
              value={n.when}
              onChange={(e) => update({ ...n, when: e.target.value as Step['when'] })}
            >
              {Object.entries(conditions).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
        )}
        {n.format && (
          <label>
            起草目标
            <select
              value={n.format}
              onChange={(e) => update({ ...n, format: e.target.value as Step['format'] })}
            >
              {Object.entries(fmt).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
        )}
        {k === 'ask' && (
          <label>
            向你提问
            <textarea
              maxLength={120}
              rows={3}
              value={n.question || ''}
              onChange={(e) => update({ ...n, question: e.target.value })}
            />
          </label>
        )}
        {k === 'source' && <p>运行时绑定一份已完成查询的事项快照。不会在模板里保存工单。</p>}
        {k === 'edit' && <p>在本地为上游草稿补充礼貌用语。不会将原文发送给模型。</p>}
        {k === 'risk' && <p>按优先级添加风险核对项。条件不符会跳过，优先级未知时暂停本次处理。</p>}
        {parents.length > 0 && (
          <>
            <hr />
            <div className="st-row">
              <b>输入来源</b>
              <small>{parents.length > 1 ? '等待全部分支' : '上游节点'}</small>
            </div>
            {parents.map(dep)}
          </>
        )}
        {children.length > 0 && k !== 'draft' && (
          <>
            <hr />
            <b>后续步骤</b>
            {children.map(dep)}
          </>
        )}
        {(k === 'draft' || k === 'review') && (
          <div className="st-note">
            <ShieldCheck size={15} />
            {g.nodes.some((n) => n.kind === 'approval')
              ? '定稿后进入审批，审批通过后才能执行后续步骤。'
              : '草稿保存到本地台账。不会修改 Jira 或发送消息。'}
          </div>
        )}
      </div>
      <div className="st-actions">
        {fixed.includes(k) ? (
          <small>
            <LockKeyhole size={13} /> {k === 'source' ? '事项入口，可重命名' : '定稿确认，可重命名'}
          </small>
        ) : (
          <button className="btn st-red" onClick={remove}>
            <Trash2 size={15} />
            删除节点
          </button>
        )}
      </div>
    </>
  )
}
export type Action = { action: S['StepCommand']['action']; node?: string; text?: string }
export function RunPanel({
  updated,
  graph,
  walk,
  selected,
  select,
  close,
  busy,
  action,
  sample,
  restart,
  tz,
}: {
  graph: Graph
  updated?: (r: S['Instance']) => void
  walk: Walk
  selected: string
  select: (id: string) => void
  close: () => void
  busy: boolean
  action: (cmd: Action) => void
  sample?: S['Rehearsal']['sample']
  restart?: (s: S['Rehearsal']['sample']) => void
  tz: string
}) {
  const [edits, set] = useState<Record<string, string>>({})
  const n = graph.nodes.find((n) => n.id === selected)!,
    s = walk.steps[selected],
    sim = !!sample,
    desk = deskKinds.includes(n.kind),
    approval = n.kind === 'approval',
    send = n.kind === 'feishu',
    read = ['jira', 'gitlab'].includes(n.kind),
    mock = sim || !!s.simulated,
    expired = !sim && (approval || send) && !!(walk as S['Instance']).needs_approval,
    hasGate = graph.nodes.some((n) => n.kind === 'approval')
  const done = Object.values(walk.steps).filter(
    (s) => s.status === 'SKIPPED' || s.status === 'DONE',
  ).length
  const pending = graph.nodes.filter(
    (a) => ['CONSENT', 'WAITING'].includes(walk.steps[a.id].status) && a.id !== selected,
  )
  const open = walk.state === 'WAITING',
    value = edits[n.id] ?? s.output,
    accept = n.id === 'review'
  return (
    <>
      <PanelTitle
        name={sim ? '模拟试运行' : '运行详情'}
        close={close}
        icon={sim ? <FlaskConical size={18} /> : <ClipboardCheck size={18} />}
      />
      <div className="st-scroll" key={selected + s.status}>
        {sample && (
          <label>
            推演样本
            <select
              disabled={busy}
              value={sample}
              onChange={(e) => {
                set({})
                restart?.(e.target.value as S['Rehearsal']['sample'])
              }}
            >
              <option value="high">高优先级 · 缺陷</option>
              <option value="normal">普通优先级 · 需求</option>
              <option value="unknown">优先级未知</option>
            </select>
          </label>
        )}
        <div className="st-track">
          <div className="st-row">
            <span>{sim && walk.state === 'SAVED' ? '推演完成' : states[walk.state]}</span>
            {done} / {graph.nodes.length} 步
          </div>
          <div>
            <i style={{ width: (100 * done) / graph.nodes.length + '%' }} />
          </div>
        </div>
        <Head node={n} caption={stageNames[s.status] + (s.engine ? ' · ' + s.engine : '')} />
        {s.ended && <p>结束于 {dateOf(s.ended, tz, 'MM-DD HH:mm:ss')}</p>}
        {n.question && <b>{n.question}</b>}
        {(send || approval) && !!s.fields?.['正文'] && (
          <div className="st-envelope">
            <small>{s.recipient ? (mock ? '模拟接收群' : '飞书接收群') : '本地审批'}</small>
            <b>{s.recipient || '仅保存定稿'}</b>
            <div>
              {s.fields['事项']}
              <br />
              {s.fields['正文']}
            </div>
            {s.approver && <p>审批人　{s.approver}</p>}
            {open && s.expires && (
              <p>
                {expired
                  ? '本次审批已失效，请重新审批。'
                  : '审批有效至 ' + dateOf(s.expires, tz, 'MM-DD HH:mm:ss')}
              </p>
            )}
            {s.message_id && <p>消息编号　{s.message_id}</p>}
          </div>
        )}
        {read && s.recipient && (
          <div className="st-note">
            <strong>只读 · {s.recipient}</strong>
            {Object.entries(s.fields || {}).map(([k, v]) => (
              <div key={k}>
                {k}　{v}
              </div>
            ))}
            {n.kind === 'jira'
              ? '实时核对快照，不修改工单。'
              : s.manual_mr
                ? '使用你指定的关联，核验状态和提交版本。'
                : '读取 MR 元数据核对事项引用，不获取代码。'}
          </div>
        )}
        {n.model && s.recipient && !!s.fields && Object.keys(s.fields).length > 0 && (
          <div className="st-note">
            <strong>{s.recipient}</strong>
            {Object.entries(s.fields).map(([k, v]) => (
              <div key={k}>
                {k}　{v}
              </div>
            ))}
            <p>
              仅发送上述字段与固定起草指令。不会附加标题、姓名或人工补充。一次请求可能产生费用。
            </p>
          </div>
        )}
        {desk && s.ticket && (
          <div className="st-note">
            处理对象　<strong>{s.ticket}</strong>
          </div>
        )}
        {desk && s.work_item && (
          <a className="link" href={s.work_item} target="_blank" rel="noreferrer">
            查看 GitLab 工作项 ↗
          </a>
        )}
        {open && s.status === 'WAITING' && !approval && !desk ? (
          <textarea
            className="st-input"
            aria-label="步骤内容"
            disabled={busy}
            rows={accept || s.output ? 11 : 4}
            placeholder="在此补充…"
            value={value}
            maxLength={accept || n.kind === 'draft' ? 32000 : 1500}
            onChange={(e) => set({ ...edits, [n.id]: e.target.value })}
          />
        ) : s.output ? (
          <div className="st-output">{s.output}</div>
        ) : (
          <p>
            {s.status === 'RUNNING'
              ? '正在执行已确认的请求…'
              : s.status === 'PENDING'
                ? '等待上游步骤完成。'
                : ''}
          </p>
        )}
        {open && pending.length > 0 && (
          <>
            <hr />
            <b>等待处理</b>
            {pending.map((a) => (
              <button key={a.id} className="st-dep" onClick={() => select(a.id)}>
                <Pict kind={a.kind} />
                {a.name}
                <ArrowRight size={15} />
              </button>
            ))}
          </>
        )}
        {walk.state === 'UNKNOWN' && (
          <p className="st-red">
            <AlertCircle size={14} /> 结果未知，请核实远端记录。不会自动重发。
          </p>
        )}
        <div className="st-note">
          <ShieldCheck size={15} />
          {sim
            ? '本地推演，不访问外部系统，不保存运行记录。'
            : desk
              ? mock
                ? '本地模拟，不修改 Jira 或 GitLab。'
                : n.kind === 'detail'
                  ? '打开并查看实时描述与关联，只读核对。'
                  : '打开工作台，核对目标与实时数据。预览并确认后才写入。'
              : send
                ? mock
                  ? '仅模拟通知，不发送真实消息。'
                  : '发送前会复核 Jira 和已查询的 MR，发送后核对消息编号、接收群和正文。'
                : approval
                  ? '审批只针对以上定稿，通过后不会自动发送。'
                  : '本步不修改原始事项。未提交的输入在刷新后会丢失。'}
        </div>
      </div>
      <div className="st-actions">
        {desk &&
        updated &&
        ((open && s.status === 'WAITING') ||
          (walk.state === 'UNKNOWN' && s.status === 'UNKNOWN')) ? (
          mock ? (
            <button
              className="btn primary"
              disabled={busy}
              onClick={() => action({ action: 'simulate_action', node: n.id })}
            >
              模拟执行此步
            </button>
          ) : (
            <DeskStep
              key={n.id + ':' + (walk as S['Instance']).revision}
              node={n}
              run={walk as S['Instance']}
              updated={updated}
              disabled={busy}
            />
          )
        ) : open && expired && ['CONSENT', 'WAITING'].includes(s.status) ? (
          <button
            className="btn primary"
            disabled={busy}
            onClick={() => action({ action: 'renew', node: n.id })}
          >
            重新申请审批
          </button>
        ) : open && approval && s.status === 'WAITING' ? (
          <>
            <button
              className="btn st-red"
              disabled={busy}
              onClick={() => action({ action: 'reject', node: n.id })}
            >
              驳回
            </button>
            <button
              className="btn primary"
              disabled={busy}
              onClick={() => action({ action: 'approve', node: n.id })}
            >
              {sim ? '模拟通过' : '审批通过'}
            </button>
          </>
        ) : walk.state === 'UNKNOWN' && send && s.message_id ? (
          <button
            className="btn"
            disabled={busy}
            onClick={() => action({ action: 'reconcile', node: n.id })}
          >
            只读对账
          </button>
        ) : open && s.status === 'WAITING' ? (
          <button
            className="btn primary"
            disabled={
              !value.trim() || busy || value.length > (accept || n.kind === 'draft' ? 32000 : 1500)
            }
            onClick={() => action({ action: 'submit', node: n.id, text: value })}
          >
            <Check size={16} />
            {accept
              ? hasGate
                ? '确认定稿并送审'
                : sim
                  ? '模拟确认'
                  : '确认并保存到本地'
              : '提交并继续'}
          </button>
        ) : open && s.status === 'CONSENT' ? (
          <button
            className="btn primary"
            disabled={busy}
            onClick={() =>
              action({
                action: send ? 'send' : read ? 'confirm_read' : 'confirm_model',
                node: n.id,
              })
            }
          >
            {send
              ? mock
                ? '模拟发送'
                : '确认发送到飞书'
              : read
                ? '确认只读查询'
                : '确认并请求此模型'}
          </button>
        ) : sim ? (
          <button
            className="btn"
            disabled={busy}
            onClick={() => {
              set({})
              restart?.(sample!)
            }}
          >
            <RefreshCw size={15} />
            重新推演
          </button>
        ) : (
          <small>
            {open ? (
              <>
                <PauseCircle size={14} /> 请点击待处理节点
              </>
            ) : (
              states[walk.state]
            )}
          </small>
        )}
      </div>
    </>
  )
}

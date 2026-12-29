import { useRef, useState } from 'react'
import { Drawer, Spin } from 'antd'
import { ArrowUpRight, RefreshCw, ShieldCheck } from 'lucide-react'
import { client, reason, type JiraEdit, type JiraPreview } from '../client'
import { draft, EditFields } from '../JiraDrawer'
import { kinds, type Instance, type Kind, type Step, type S } from './model'

type Result = S['DeskResponse']
const actions: Partial<Record<Kind, JiraEdit['action']>> = {
  comment: 'follow',
  assign: 'follow',
  fix: 'create',
  version: 'version',
  transition: 'transition',
  workitem: 'gitlab',
}
function initial(node: Step, data: Result) {
  const verb = actions[node.kind],
    item = data.item
  if (
    !verb ||
    !item ||
    (node.kind === 'fix' && item.fix) ||
    (node.kind === 'workitem' && item.work_item)
  )
    return
  const value = draft(item, verb)
  const preset = node.prefill?.trim() || ''
  if (node.kind === 'comment') {
    value.owner = ''
    value.comment = preset
  }
  if (node.kind === 'assign' || node.kind === 'fix') value.owner = preset
  if (node.kind === 'workitem' && preset) value.repo = preset
  if (preset && (verb === 'version' || verb === 'transition')) {
    const names = verb === 'version' ? data.choices?.versions : data.choices?.status_names
    const matches = Object.entries(names || {}).filter(([, name]) => name === preset)
    if (matches.length === 1) value[verb] = matches[0][0]
  }
  return value
}

export default function DeskStep({
  node,
  run,
  updated,
  disabled,
}: {
  node: Step
  run: Instance
  updated: (run: Instance) => void
  disabled: boolean
}) {
  const [open, show] = useState(false),
    [busy, lock] = useState(false)
  const [data, set] = useState<Result>(),
    [edit, update] = useState<JiraEdit>(),
    [preview, review] = useState<JiraPreview>()
  const [error, warn] = useState(''),
    [fix, pick] = useState('')
  const top = useRef<HTMLHeadingElement>(null)
  const unknown = run.state === 'UNKNOWN'
  const item = data?.item
  const reuse = node.kind === 'fix' && !!item?.fix
  const existing = node.kind === 'workitem' && !!item?.work_item
  const read = node.kind === 'detail' || reuse || existing
  const blocked =
    !read &&
    item &&
    (item.pending
      ? '该事项存在待核验操作，请先在工作台核验。'
      : node.kind === 'fix'
        ? item.create_block
        : '')
  const only = node.kind === 'comment' || node.kind === 'assign' ? node.kind : undefined
  async function request(operation: S['DeskCommand']['operation'], target = fix) {
    if (busy) return
    show(true)
    lock(true)
    warn('')
    if (operation === 'load' || operation === 'reconcile') {
      pick(target)
      set(undefined)
      update(undefined)
      review(undefined)
    }
    try {
      const response = await client.deskStep(run.id, node.id, {
        operation,
        revision: run.revision,
        fix: target,
        snapshot: item?.snapshot || '',
        ...(operation === 'preview' ? { edit } : {}),
        ...(operation === 'confirm' && edit && preview
          ? { approval: { confirmed: true, edit, preview } }
          : {}),
      })
      if (response.run) {
        show(false)
        updated(response.run)
      } else if (response.preview) {
        review(response.preview)
        requestAnimationFrame(() => top.current?.focus())
      } else {
        set(response)
        update(initial(node, response))
      }
    } catch (e) {
      warn(reason(e))
      if (operation === 'confirm' || operation === 'ack' || operation === 'reconcile') {
        review(undefined)
        set(undefined)
        update(undefined)
        // A lost response can hide a successful commit. Read the run before
        // offering any new edit, never retry a remote operation.
        try {
          const live = await client.graphRun(run.id)
          if (live.revision !== run.revision) {
            show(false)
            updated(live)
          }
        } catch {
          warn('暂时无法核对执行结果，请刷新运行记录，勿重复提交。')
        }
      }
    } finally {
      lock(false)
    }
  }
  return (
    <>
      <button
        className="btn primary"
        disabled={disabled || busy}
        onClick={() => request(unknown ? 'reconcile' : 'load', '')}
      >
        {unknown ? '只读核验' : node.kind === 'detail' ? '查看 Jira 详情' : '打开工作台操作'}
      </button>
      <Drawer
        open={open}
        width={550}
        closable={!busy}
        keyboard={!busy}
        rootClassName="jd"
        onClose={() => {
          if (!busy) show(false)
        }}
        title={node.name}
        extra={
          !unknown && (
            <button
              className="icon"
              aria-label="重新读取"
              disabled={busy}
              onClick={() => request('load', fix)}
            >
              <RefreshCw size={16} />
            </button>
          )
        }
      >
        <div className="jd-meta">
          <span>{run.item.key}</span>
          {kinds[node.kind][0]} · {run.release.name}
        </div>
        {!preview && !!data?.fixes?.length && (
          <div className="jd-form">
            <label>
              选择关联 Fix
              <select value={fix} disabled={busy} onChange={(e) => request('load', e.target.value)}>
                <option value="">
                  {node.kind === 'fix' ? '查看原单及建单条件' : '请选择要处理的 Fix'}
                </option>
                {data.fixes.map((key) => (
                  <option key={key} value={key}>
                    {key}
                  </option>
                ))}
              </select>
            </label>
            <p>选中后请核对标题和关联关系。后续 Fix 操作将沿用该编号。</p>
          </div>
        )}
        {item && !preview && (
          <div className="jd-summary">
            <h2>
              {item.key}　{item.title}
            </h2>
            <div className="jd-actions">
              <span>
                {item.kind} · {item.status} ·{' '}
                {item.owner ? item.members[item.owner] || item.owner : '未分配'}
              </span>
              <a href={item.url} target="_blank" rel="noreferrer">
                原文 <ArrowUpRight size={14} />
              </a>
            </div>
            {item.fix && <p>Fix Version/s　{item.versions.join('、') || '未设置'}</p>}
            <h3>描述</h3>
            <div className="jd-description">{item.description || '暂无描述'}</div>
            {Object.keys(item.related).length > 0 && (
              <p>
                Issue Links　
                {Object.entries(item.related)
                  .map(([k, v]) => v + ' ' + k)
                  .join('、')}
              </p>
            )}
            {existing && (
              <a className="link" href={item.work_item} target="_blank" rel="noreferrer">
                查看已有工作项 ↗
              </a>
            )}
          </div>
        )}
        {blocked ? (
          <div className="jd-note">{blocked}</div>
        ) : item && read ? (
          <button className="btn primary" disabled={busy} onClick={() => request('ack')}>
            {reuse ? '使用此 Fix' : existing ? '核验并使用已有工作项' : '已核对，继续'}
          </button>
        ) : preview ? (
          <section className="jd-preview">
            <h3 ref={top} tabIndex={-1}>
              <ShieldCheck size={17} />
              核对本次变更
            </h3>
            {preview.lines.map((line, i) => (
              <div key={i}>{line}</div>
            ))}
            <p>
              Jira 账号 {preview.actor} · {new Date(preview.expires * 1000).toLocaleTimeString()}{' '}
              前有效
            </p>
            <div className="jd-actions">
              <button className="btn" disabled={busy} onClick={() => review(undefined)}>
                返回编辑
              </button>
              <button className="btn primary" disabled={busy} onClick={() => request('confirm')}>
                {busy
                  ? '正在写入并核验…'
                  : node.kind === 'workitem'
                    ? '确认写入 GitLab'
                    : '确认写入 Jira'}
              </button>
            </div>
          </section>
        ) : (
          item &&
          edit && (
            <form
              className="jd-form"
              onSubmit={(e) => {
                e.preventDefault()
                void request('preview')
              }}
            >
              <EditFields
                key={item.key}
                only={only}
                item={item}
                choices={data?.choices || { kind: '', members: item.members }}
                edit={edit}
                change={(v) => update({ ...edit, ...v })}
              />
              {node.prefill &&
                (node.kind === 'version' || node.kind === 'transition') &&
                !edit.version &&
                !edit.transition && <p>预填的「{node.prefill}」没有唯一匹配，请手动选择。</p>}
              <div className="jd-actions">
                <button type="submit" className="btn primary" disabled={busy}>
                  预览变更
                </button>
              </div>
            </form>
          )
        )}
        {error && (
          <div role="alert" className="jd-note">
            {error}
          </div>
        )}
        {busy && <Spin />}
      </Drawer>
    </>
  )
}

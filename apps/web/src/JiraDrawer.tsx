import { useEffect, useRef, useState } from 'react'
import { Drawer, Spin } from 'antd'
import { ArrowUpRight, ArrowLeft, Link2, RefreshCw, ShieldCheck } from 'lucide-react'
import {
  client,
  reason,
  type JiraDetail,
  type JiraChoices,
  type JiraEdit,
  type JiraPreview,
  type JiraResult,
} from './client'
import './jira.css'

type Action = JiraEdit['action']
const labels: Record<Action, string> = {
  follow: '评论与分配',
  create: '创建 Fix',
  version: '设置版本',
  transition: '流转状态',
}
function draft(item: JiraDetail, action: Action): JiraEdit {
  return {
    snapshot: item.snapshot,
    action,
    owner: action === 'follow' ? item.owner : '',
    comment: '',
    title: action === 'create' ? item.title : '',
    description: action === 'create' ? '来源 ' + item.key + '\n' + item.description : '',
    link: '',
    version: '',
    transition: '',
    gate_confirmed: false,
  }
}

function Choices({
  label,
  options = {},
  value,
  change,
  placeholder = '请选择',
}: {
  label: string
  options?: Record<string, string>
  value: string
  change: (v: string) => void
  placeholder?: string
}) {
  return (
    <label>
      {label}
      <select aria-label={label} value={value} onChange={(e) => change(e.target.value)} required>
        <option value="" disabled>
          {Object.keys(options).length ? placeholder : '暂无可选项'}
        </option>
        {Object.entries(options).map(([k, v]) => (
          <option value={k} key={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  )
}

function EditFields({
  choices,
  edit,
  change,
}: {
  choices: JiraChoices
  edit: JiraEdit
  change: (v: Partial<JiraEdit>) => void
}) {
  const { action } = edit
  const people = Object.fromEntries(
    Object.entries(choices.members || {}).map(([id, name]) => [id, name + ' · ' + id]),
  )
  return (
    <>
      {action === 'create' && (
        <>
          <label>
            Fix 标题
            <input
              required
              maxLength={255}
              value={edit.title}
              onChange={(e) => change({ title: e.target.value })}
            />
          </label>
          <label>
            Fix 描述
            <textarea
              rows={4}
              required
              maxLength={16000}
              value={edit.description}
              onChange={(e) => change({ description: e.target.value })}
            />
          </label>
          <Choices
            label="Issue Links · 从新 Fix 指向原单"
            value={edit.link}
            options={choices.links}
            change={(link) => change({ link })}
          />
        </>
      )}
      {(action === 'follow' || action === 'create') && (
        <Choices
          label={action === 'create' ? 'Fix 负责人' : '负责人'}
          options={people}
          value={edit.owner}
          change={(owner) => change({ owner })}
        />
      )}
      {action === 'follow' && (
        <label>
          评论
          <textarea
            rows={4}
            placeholder="可单独评论、单独转派，或一起提交"
            value={edit.comment}
            maxLength={4000}
            onChange={(e) => change({ comment: e.target.value })}
          />
        </label>
      )}
      {action === 'version' && (
        <>
          <Choices
            label="Fix Version/s"
            options={choices.versions}
            value={edit.version}
            change={(version) => change({ version })}
          />
          <p>从 FMS 选择唯一版本，确认后会替换现有版本。</p>
        </>
      )}
      {action === 'transition' && (
        <>
          <Choices
            label="目标状态"
            options={choices.transitions}
            value={edit.transition}
            change={(transition) => change({ transition, gate_confirmed: false })}
          />
          {edit.transition && (
            <label className="jd-gate">
              <input
                type="checkbox"
                required
                checked={edit.gate_confirmed}
                onChange={(e) => change({ gate_confirmed: e.target.checked })}
              />
              我已核实，{choices.gates?.[edit.transition]}
            </label>
          )}
          <p>GitLab 前置条件需手动核实。仅显示目标唯一且符合流程的选项，DONE 只读。</p>
        </>
      )}
    </>
  )
}

export function JiraDrawer({
  project,
  initial,
  close,
  changed,
}: {
  project: string
  initial: string
  close: () => void
  changed: () => void
}) {
  const [key, go] = useState(initial)
  const [refresh, reload] = useState(0)
  const [item, setItem] = useState<JiraDetail>()
  const [edit, setEdit] = useState<JiraEdit>()
  const [choices, setChoices] = useState<JiraChoices>()
  const [preview, setPreview] = useState<JiraPreview>()
  const [result, setResult] = useState<JiraResult>()
  const [busy, setBusy] = useState(false)
  const [error, warn] = useState('')

  const title = useRef<HTMLDivElement>(null)
  const previewTitle = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (preview) previewTitle.current?.focus()
    else if (item) title.current?.focus({ preventScroll: true })
  }, [item, preview])
  useEffect(() => {
    function dismiss(e: KeyboardEvent) {
      if (e.key === 'Escape' && !busy && !e.defaultPrevented) close()
    }
    document.addEventListener('keydown', dismiss)
    return () => document.removeEventListener('keydown', dismiss)
  }, [busy, close])

  function clear() {
    setEdit(undefined)
    setPreview(undefined)
    setChoices(undefined)
    warn('')
    setResult(undefined)
  }
  function load(next: string) {
    clear()
    setItem(undefined)
    go(next)
    reload((n) => n + 1)
  }
  useEffect(() => {
    let current = true
    client
      .jira(project, key)
      .then((data) => {
        if (current) setItem(data)
      })
      .catch((e) => {
        if (current) warn(reason(e))
      })
    return () => {
      current = false
    }
  }, [project, key, refresh])

  async function choose(action: Action) {
    if (!item || busy) return
    clear()
    setEdit(draft(item, action))
    if (action === 'follow') {
      setChoices({ kind: '', members: item.members })
      return
    }
    setBusy(true)
    try {
      setChoices(await client.jiraChoices(project, key, action))
    } catch (e) {
      warn(reason(e))
    } finally {
      setBusy(false)
    }
  }
  async function submit() {
    if (!item || busy) return
    setBusy(true)
    warn('')
    const sending = !!preview
    try {
      let response: JiraResult
      if (item.pending) response = await client.checkJira(project, key)
      else if (edit && preview) response = await client.confirmJira(project, key, edit, preview)
      else if (edit) {
        setPreview(await client.previewJira(project, key, edit))
        return
      } else return
      load(response.state === 'VERIFIED' && response.target ? response.target : key)
      setResult(response)
      if (response.state !== 'REJECTED') changed()
    } catch (e) {
      if (sending) {
        setPreview(undefined)
        setEdit(undefined)
        setItem(undefined)
        reload((n) => n + 1)
        changed()
        warn(reason(e) + ' 请先核对最新 Jira，勿重复提交。')
      } else warn(reason(e))
    } finally {
      setBusy(false)
    }
  }
  const actions: Action[] = item?.fix ? ['follow', 'version', 'transition'] : ['follow', 'create']
  return (
    <Drawer
      open
      width={556}
      keyboard={false}
      rootClassName="jd"
      title={
        <div className="jd-title" ref={title} tabIndex={-1}>
          {key !== initial && (
            <button
              className="icon"
              aria-label="返回原事项"
              disabled={busy}
              onClick={() => load(initial)}
            >
              <ArrowLeft size={16} />
            </button>
          )}
          {key}
        </div>
      }
      onClose={() => {
        if (!busy) close()
      }}
      closable={!busy}
      extra={
        <div className="jd-actions">
          <button className="icon" disabled={busy} aria-label="刷新详情" onClick={() => load(key)}>
            <RefreshCw size={16} />
          </button>
          {item && (
            <a href={item.url} rel="noreferrer" target="_blank">
              原文 <ArrowUpRight size={15} />
            </a>
          )}
        </div>
      }
    >
      {result && (
        <div className={'jd-note ' + (result.state === 'VERIFIED' ? 'ok' : '')} role="status">
          {result.target} {result.message}
        </div>
      )}
      {!item && !error && <Spin />}
      {item && (
        <>
          <div className="jd-summary">
            <div className="jd-meta">
              {item.kind}
              <span>{item.status}</span>
              {item.members[item.owner]} · {item.owner}
            </div>
            <h2>{item.title}</h2>
            {(item.fix || item.versions.length > 0) && (
              <p>
                Fix Version/s　<strong>{item.versions.join('、') || '未设置'}</strong>
              </p>
            )}
            <h3>描述</h3>
            <div className="jd-description" tabIndex={0}>
              {item.description || '暂无描述'}
            </div>
            {Object.keys(item.related).length > 0 && (
              <>
                <h3>Issue Links</h3>
                <div className="jd-actions">
                  {Object.entries(item.related).map(([other, link]) => (
                    <button key={other} className="btn" disabled={busy} onClick={() => load(other)}>
                      <Link2 size={14} />
                      {link} · {other}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
          {item.pending ? (
            <div className="jd-note">
              上次操作仍在执行或结果未知。请先核验，Seal 不会重发。
              <button className="btn" disabled={busy} onClick={submit}>
                只读核验
              </button>
            </div>
          ) : !item.writable ? (
            <p>
              {project === 'FEL2WD'
                ? '当前只读。可在本机配置的 Jira 页启用英国 POF 手动写入，需先授权 FEL2WD 和 FMS 并配置关联。'
                : '此项目仅支持查看。'}
            </p>
          ) : preview ? (
            <section className="jd-preview">
              <h3 tabIndex={-1} ref={previewTitle}>
                <ShieldCheck size={17} />
                确认写入 Jira
              </h3>
              {preview.lines.map((line, i) => (
                <div key={i}>{line}</div>
              ))}
              <p>
                使用 {preview.actor} 提交 · {new Date(preview.expires * 1000).toLocaleTimeString()}{' '}
                前有效
              </p>
              <div className="jd-actions">
                <button className="btn" disabled={busy} onClick={() => setPreview(undefined)}>
                  返回编辑
                </button>
                <button className="btn primary" disabled={busy} onClick={submit}>
                  {busy ? '正在写入并核验…' : '确认写入 Jira'}
                </button>
              </div>
            </section>
          ) : (
            <>
              <div className="jd-actions">
                {actions.map((a) => (
                  <button
                    key={a}
                    className={'btn ' + (edit?.action === a ? 'selected' : '')}
                    disabled={busy || (a === 'create' && !!item.create_block)}
                    onClick={() => {
                      if (a !== edit?.action || !choices) void choose(a)
                    }}
                  >
                    {labels[a]}
                  </button>
                ))}
              </div>
              {!item.fix && item.create_block && <p>{item.create_block}</p>}
              {edit && choices && (
                <form
                  className="jd-form"
                  onSubmit={(e) => {
                    e.preventDefault()
                    void submit()
                  }}
                >
                  <fieldset disabled={busy}>
                    <EditFields
                      edit={edit}
                      choices={choices}
                      change={(v) => {
                        warn('')
                        setEdit({ ...edit, ...v })
                      }}
                    />
                  </fieldset>
                  <div className="jd-actions">
                    <button className="btn" type="button" disabled={busy} onClick={clear}>
                      取消
                    </button>
                    <button className="btn primary" type="submit" disabled={busy}>
                      {busy ? '核验中…' : '预览变更'}
                    </button>
                  </div>
                </form>
              )}
              {busy && !choices && <Spin />}
            </>
          )}
        </>
      )}
      {error && (
        <div role="alert" className="jd-note">
          {error}
        </div>
      )}
    </Drawer>
  )
}

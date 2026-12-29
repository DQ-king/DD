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
  gitlab: '建 GitLab 工作项',
  version: '设置版本',
  transition: '流转状态',
}
export function draft(item: JiraDetail, action: Action): JiraEdit {
  return {
    snapshot: item.snapshot,
    action,
    owner: action === 'follow' ? item.owner : '',
    comment: '',
    title: action === 'create' || action === 'gitlab' ? item.title : '',
    repo: action === 'gitlab' ? item.repos?.[0] || '' : '',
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
  optional = false,
}: {
  label: string
  options?: Record<string, string>
  value: string
  change: (v: string) => void
  placeholder?: string
  optional?: boolean
}) {
  return (
    <label>
      {label}
      <select
        aria-label={label}
        value={value}
        onChange={(e) => change(e.target.value)}
        required={!optional}
      >
        <option value="" disabled={!optional}>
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

export function EditFields({
  only,
  item,
  choices,
  edit,
  change,
}: {
  only?: 'comment' | 'assign'
  item: JiraDetail
  choices: JiraChoices
  edit: JiraEdit
  change: (v: Partial<JiraEdit>) => void
}) {
  const { action } = edit
  const [custom, setCustom] = useState(!!edit.owner && !choices.members?.[edit.owner])
  const people = Object.fromEntries(
    Object.entries(choices.members || {}).map(([id, name]) => [id, name + ' · ' + id]),
  )
  return (
    <>
      {action === 'gitlab' && (
        <>
          <label>
            GitLab 代码仓
            <input
              required
              list="jd-repos"
              value={edit.repo}
              placeholder="group/project"
              maxLength={200}
              onChange={(e) => change({ repo: e.target.value })}
            />
            <datalist id="jd-repos">
              {item.repos?.map((r) => (
                <option key={r} value={r} />
              ))}
            </datalist>
          </label>
          <label>
            工作项标题
            <input
              required
              value={edit.title}
              maxLength={252 - item.key.length}
              onChange={(e) => change({ title: e.target.value })}
            />
          </label>
          <p>
            在代码仓创建 Issue，标题会加上 [{item.key}]，正文只附 Jira
            链接。提交前检查目标仓库中已有的同编号标题。
          </p>
        </>
      )}
      {action === 'create' && (
        <>
          <p className="jd-target">FMS · Task　关联原单 {item.key}</p>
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
      {((action === 'follow' && only !== 'comment') || action === 'create') && (
        <>
          {custom || !Object.keys(people).length ? (
            <label>
              {item.account_field === 'accountId' ? 'Jira accountId' : 'Jira 用户名'}
              <input
                value={edit.owner}
                maxLength={150}
                required={action === 'create' || only === 'assign'}
                placeholder="输入目标账号"
                onChange={(e) => change({ owner: e.target.value })}
              />
            </label>
          ) : (
            <Choices
              label={action === 'create' ? 'Fix 负责人' : '负责人'}
              options={people}
              value={edit.owner}
              optional={action === 'follow' && only !== 'assign'}
              placeholder={action === 'follow' && only !== 'assign' ? '保留原负责人' : '请选择'}
              change={(owner) => change({ owner })}
            />
          )}
          {!!Object.keys(people).length && (
            <button
              type="button"
              className="link"
              onClick={() => {
                setCustom(!custom)
                change({ owner: custom && action === 'follow' ? item.owner : '' })
              }}
            >
              {custom ? '从项目成员选择' : '手动输入 Jira 账号'}
            </button>
          )}
        </>
      )}
      {action === 'follow' && only !== 'assign' && (
        <label>
          评论
          <textarea
            rows={4}
            required={only === 'comment'}
            placeholder={
              only === 'comment' ? '填写要发布的 Jira 评论' : '可单独评论、单独转派，或一起提交'
            }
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
          {edit.transition && choices.gates?.[edit.transition] && (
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
          <p>流转选项来自 Jira。请核对业务条件，Seal 不会自动完成事项。</p>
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
    if (action === 'follow' || action === 'gitlab') {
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
        warn(reason(e) + ' 请先核对远端结果，勿重复提交。')
      } else warn(reason(e))
    } finally {
      setBusy(false)
    }
  }
  const actions: Action[] = item?.fix ? ['follow', 'version', 'transition'] : ['follow', 'create']
  if (item?.gitlab && !item.work_item) actions.push('gitlab')
  const writingGitLab = edit?.action === 'gitlab'
  const confirmLabel = writingGitLab ? '确认写入 GitLab' : '确认写入 Jira'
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
              {item.owner
                ? item.members[item.owner] === item.owner
                  ? item.owner
                  : item.members[item.owner] + ' · ' + item.owner
                : '未分配'}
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
            {item.work_item && (
              <p className="jd-actions">
                <a href={item.work_item} target="_blank" rel="noreferrer">
                  查看 GitLab 工作项 <ArrowUpRight size={14} />
                </a>
              </p>
            )}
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
              {item.pending === 'gitlab' ? 'GitLab' : 'Jira'} 操作仍在执行或结果未知。请先核验，Seal
              不会重发。
              <button className="btn" disabled={busy} onClick={submit}>
                只读核验
              </button>
            </div>
          ) : !item.writable ? (
            <p>此部署仅提供查看功能。</p>
          ) : preview ? (
            <section className="jd-preview">
              <h3 tabIndex={-1} ref={previewTitle}>
                <ShieldCheck size={17} />
                {confirmLabel}
              </h3>
              {preview.lines.map((line, i) => (
                <div key={i}>{line}</div>
              ))}
              <p>
                Jira 账号 {preview.actor} · {new Date(preview.expires * 1000).toLocaleTimeString()}{' '}
                前有效
              </p>
              <div className="jd-actions">
                <button className="btn" disabled={busy} onClick={() => setPreview(undefined)}>
                  返回编辑
                </button>
                <button className="btn primary" disabled={busy} onClick={submit}>
                  {busy ? '正在写入并核验…' : confirmLabel}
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
                      key={edit.action}
                      item={item}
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

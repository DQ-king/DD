import { useEffect, useRef, useState } from 'react'
import { Modal, Select } from 'antd'
import { ShieldCheck, RefreshCw } from 'lucide-react'
import { client, type Config, dateOf, type Item, reason } from '../client'
import { deskKinds, deskSetup } from './model'
import type { Instance, Release, S, Template } from './model'

type Binding = { repo: string; iid: string }
export type LaunchTarget = {
  template?: Template
  previous?: Instance
  target?: Item
  batch?: boolean
}
type Props = {
  launch: LaunchTarget
  cfg: Config
  home: S['StudioHome']
  items: Item[]
  cancel: () => void
  started: (run: Instance) => void
  batched: (runs: S['RunHead'][]) => void
}

export default function Launch({ launch, cfg, home, items, cancel, started, batched }: Props) {
  const { template, previous, target } = launch
  const [versions, setVersions] = useState<Release[]>(previous ? [previous.release] : [])
  const [release, version] = useState(previous?.release.id || template?.release_id || '')
  const [batch, bulk] = useState(!!launch.batch)
  const [mode, choose] = useState<'manual' | 'assist'>(previous?.mode || 'assist')
  const [ids, pick] = useState<string[]>(target ? [target.evidence_ref] : [])
  const [live, setLive] = useState<Item[]>([])
  const [bindings, bind] = useState<Record<string, Binding>>({})
  const [busy, lock] = useState(false),
    [error, warn] = useState('')
  const receipt = useRef<{ payload: string; key: string } | null>(null)
  useEffect(() => {
    if (!template) return
    let stale = false
    client
      .versions(template.id)
      .then((v) => {
        if (!stale) setVersions(v)
      })
      .catch((e) => {
        if (!stale) warn(reason(e))
      })
    return () => {
      stale = true
    }
  }, [template])
  const options = Array.from(
    new Map([...items, ...(target ? [target] : []), ...live].map((i) => [i.key, i])).values(),
  )
  const selected = ids
    .map((id) => options.find((o) => o.evidence_ref === id))
    .filter((i): i is Item => !!i)
  const current = versions.find((v) => v.id === release)
  const has = (kind: string) => current?.graph.nodes.some((n) => n.kind === kind)
  const hasMR = has('gitlab'),
    hasSend = has('feishu')
  const routes =
    current?.graph.nodes
      .filter((n) => n.model)
      .map((n) => ({ n, m: home.engines.find((m) => m.id === n.model) })) || []
  const noModel = mode === 'assist' && routes.some(({ m }) => !m || !!m.reason)
  const block =
    (current && deskSetup(current.graph, home)) ||
    ((hasSend || has('jira')) && home.jira_blocked) ||
    (hasMR && home.gitlab_blocked) ||
    (hasSend && home.notification_blocked)
  const prior = previous && Object.values(previous.steps).find((s) => s.iid)
  function binding(i: Item): Binding {
    return (
      bindings[i.key] || {
        repo: prior?.repo || home.repositories[0] || '',
        iid: prior?.iid ? String(prior.iid) : cfg.source === 'fixture' ? '42' : '',
      }
    )
  }
  const invalid =
    hasMR &&
    selected.some((i) => {
      const { repo, iid } = binding(i)
      return (
        !home.repositories.includes(repo) ||
        !/^\d{1,10}$/.test(iid) ||
        Number(iid) < 1 ||
        Number(iid) > 2147483647
      )
    })
  const disabled =
    !!block ||
    noModel ||
    !!invalid ||
    !current ||
    selected.length !== (batch ? ids.length : 1) ||
    selected.length < (batch ? 2 : 1) ||
    selected.length > 30
  async function refresh(i: Item) {
    lock(true)
    warn('')
    try {
      const fresh = await client.refreshEvidence(i.evidence_ref)
      setLive((old) => [...old.filter((o) => o.key !== fresh.key), fresh])
      pick([fresh.evidence_ref])
    } catch (e) {
      warn(reason(e))
    } finally {
      lock(false)
    }
  }
  async function submit() {
    if (busy || disabled) return
    lock(true)
    warn('')
    const targets = selected.map((i) => ({
      evidence: i.evidence_ref,
      repo: hasMR ? binding(i).repo : '',
      iid: hasMR ? Number(binding(i).iid) : undefined,
    }))
    const body = { release, mode, items: targets }
    const payload = JSON.stringify(body)
    if (receipt.current?.payload !== payload)
      receipt.current = { payload, key: crypto.randomUUID() }
    try {
      if (batch) batched(await client.startBatch(body, receipt.current.key))
      else started(await client.startGraph({ release, mode, ...targets[0] }, receipt.current.key))
    } catch (e) {
      warn(reason(e))
    } finally {
      lock(false)
    }
  }
  return (
    <Modal
      open
      centered
      width={560}
      title="运行已发布工作流"
      okText={batch ? '开始批量运行' : '开始运行'}
      cancelText="取消"
      confirmLoading={busy}
      onOk={submit}
      okButtonProps={{ disabled: disabled || busy }}
      onCancel={() => {
        if (!busy) cancel()
      }}
    >
      <div className="st-dialog st-launch">
        {!previous && (
          <div className="st-tabs">
            <button
              disabled={busy}
              aria-pressed={!batch}
              onClick={() => {
                bulk(false)
                pick(ids.slice(0, 1))
                warn('')
              }}
            >
              单个事项
            </button>
            <button
              disabled={busy}
              aria-pressed={batch}
              onClick={() => {
                bulk(true)
                warn('')
              }}
            >
              批量运行
            </button>
          </div>
        )}
        <label>
          工作流版本
          <select value={release} disabled={busy} onChange={(e) => version(e.target.value)}>
            {versions.map((v) => (
              <option key={v.id} value={v.id}>
                {v.name} · v{v.number}
                {v.number === template?.latest ? '（最新）' : ''}
              </option>
            ))}
          </select>
        </label>
        {!previous && (
          <>
            <label htmlFor="st-issue">{batch ? '选择多个事项' : '选择事项'}</label>
            <Select
              id="st-issue"
              disabled={busy}
              showSearch
              style={{ width: '100%' }}
              mode={batch ? 'multiple' : undefined}
              maxCount={batch ? 30 : undefined}
              maxTagCount={2}
              optionFilterProp="label"
              value={batch ? ids : ids[0]}
              onChange={(v) => pick(Array.isArray(v) ? v : [v])}
              placeholder="按事项编号、标题或负责人搜索"
              options={options.map((i) => ({
                label: i.key + ' · ' + i.title + ' · ' + i.assignee,
                value: i.evidence_ref,
              }))}
              notFoundContent="请先在事项列表完成一次查询"
            />
          </>
        )}
        {batch ? (
          <>
            <div className="st-row st-pick">
              <b>已选 {selected.length} / 30</b>
              <button
                className="link"
                disabled={busy}
                onClick={() => pick(options.slice(0, 30).map((i) => i.evidence_ref))}
              >
                {options.length > 30 ? '选择前 30 项' : '全选当前结果'}
              </button>
              <button disabled={busy} className="link" onClick={() => pick([])}>
                清空
              </button>
            </div>
            <p>
              同一项目选 2 到 30 条，每条独立执行。需确认的节点会分别等待，批量启动不会发送消息。
            </p>
          </>
        ) : null}
        {selected.map((i) => {
          const { repo, iid } = binding(i)
          return (
            <div className="st-target" key={i.key}>
              <b>
                {i.key} · {i.title}
              </b>
              <p>
                {i.assignee} · {i.status} · {i.priority}优先级 ·{' '}
                {dateOf(i.observed_at, cfg.timezone, 'MM-DD HH:mm')} 快照
              </p>
              {!batch && cfg.source === 'jira' && (
                <button disabled={busy} className="link" onClick={() => refresh(i)}>
                  <RefreshCw size={13} /> 刷新此事项
                </button>
              )}
              {hasMR && (
                <div className="st-binding">
                  <label>
                    代码仓
                    <select
                      value={repo}
                      disabled={busy}
                      onChange={(e) =>
                        bind({ ...bindings, [i.key]: { repo: e.target.value, iid } })
                      }
                    >
                      {!home.repositories.length && <option value="">暂无授权仓库</option>}
                      {home.repositories.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    MR 编号
                    <input
                      disabled={busy}
                      inputMode="numeric"
                      placeholder="数字 IID"
                      value={iid}
                      maxLength={10}
                      onChange={(e) =>
                        bind({ ...bindings, [i.key]: { repo, iid: e.target.value } })
                      }
                    />
                  </label>
                </div>
              )}
            </div>
          )
        })}
        {previous && <p>已读取最新 Jira。重新发起将生成独立记录，原定稿和审批不会沿用。</p>}
        {current?.graph.nodes.some((n) => deskKinds.includes(n.kind)) && (
          <div className="st-note">
            {cfg.source === 'fixture'
              ? '工作台操作仅模拟，不写入外部系统。'
              : '每个工作台操作会等待你打开核对。逐项预览并确认后才会写入，取消流程不会撤销已完成的变更。'}
          </div>
        )}
        {hasMR && cfg.local_config && (
          <p>使用你指定的 MR，标题和描述无需包含 Jira 编号。请核对每一行的对应关系。</p>
        )}
        {hasSend && !block && <div className="st-note">飞书接收群　{home.destination}</div>}
        {block && (
          <div role="alert" className="st-warn">
            {block}
          </div>
        )}
        <label>
          处理方式
          <select
            disabled={busy}
            value={mode}
            onChange={(e) => choose(e.target.value as 'manual' | 'assist')}
          >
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
        {error && (
          <p role="alert" className="st-red">
            {error}
          </p>
        )}
      </div>
    </Modal>
  )
}

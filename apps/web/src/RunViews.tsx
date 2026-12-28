import { useState } from 'react'
import dayjs from 'dayjs'
import { Modal, Select } from 'antd'
import { ShieldCheck, ChevronRight, History } from 'lucide-react'
import { active, dateOf, states, reason, type Config } from './client'
import type { Store } from './workspace'
const labelList = (values: string[] | null | undefined, map: Record<string, string>) =>
  values?.map((k) => map[k]).join('、') || '全部'
export function QueryModal({
  cfg,
  store,
  close,
  success,
}: {
  cfg: Config
  store: Store
  close: () => void
  success: () => void
}) {
  const minimum = cfg.first_day ?? undefined
  const since = (n: number) => {
    const day = dayjs(cfg.today)
      .subtract(n - 1, 'day')
      .format('YYYY-MM-DD')
    return minimum && day < minimum ? minimum : day
  }
  const [from, setFrom] = useState(since(7))
  const [through, setThrough] = useState(cfg.today)
  const [kinds, setKinds] = useState<string[]>([])
  const [owners, setOwners] = useState<string[]>([])
  const [error, setError] = useState('')
  const options = (m: Record<string, string>) =>
    Object.entries(m).map(([value, label]) => ({ value, label }))
  async function send() {
    setError('')
    if (
      !from ||
      !through ||
      through < from ||
      through > cfg.today ||
      dayjs(through).diff(dayjs(from), 'day') > 365
    ) {
      setError('请选择截至今天、最多 366 天的有效范围')
      return
    }
    try {
      await store.submit('start', {
        from,
        through,
        ...(kinds.length ? { kinds } : {}),
        ...(owners.length ? { assignees: owners } : {}),
      })
      success()
    } catch (e) {
      setError(reason(e))
    }
  }
  return (
    <Modal open title="查询 Jira" onCancel={close} footer={null} width={485}>
      <div className="form">
        <p className="soft">
          <ShieldCheck size={17} /> {cfg.project_name} · {cfg.project} · {cfg.source_name} · 只读
        </p>
        <div className="form-title">
          创建日期 <span className="muted">含起止日 · {cfg.timezone}</span>
        </div>
        <div className="shortcuts">
          {[1, 7, 30].map((n) => (
            <button
              key={n}
              className={'btn ' + (from === since(n) && through === cfg.today ? 'selected' : '')}
              onClick={() => {
                setFrom(since(n))
                setThrough(cfg.today)
              }}
            >
              {n === 1 ? '今天' : '近 ' + n + ' 天'}
            </button>
          ))}
        </div>
        <div className="dates">
          <input
            type="date"
            min={minimum}
            max={cfg.today}
            aria-label="开始日期"
            value={from}
            onChange={(e) => setFrom(e.target.value)}
          />{' '}
          至{' '}
          <input
            type="date"
            min={minimum}
            max={cfg.today}
            aria-label="结束日期"
            value={through}
            onChange={(e) => setThrough(e.target.value)}
          />
        </div>
        <label>
          事项类型
          <Select
            mode="multiple"
            options={options(cfg.kinds)}
            disabled={!Object.keys(cfg.kinds).length}
            placeholder={Object.keys(cfg.kinds).length ? '所有已授权类型' : '全部 Jira 类型'}
            value={kinds}
            onChange={setKinds}
            allowClear
            optionFilterProp="label"
          />
        </label>
        <label>
          负责人
          <Select
            mode="multiple"
            options={options(cfg.people)}
            placeholder="所有已授权负责人"
            value={owners}
            onChange={setOwners}
            allowClear
            optionFilterProp="label"
          />
        </label>
        {!Object.keys(cfg.people).length && (
          <p className="error">请先检查项目的 Jira 授权并选择项目成员。</p>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <div className="actions">
          <button className="btn" onClick={close}>
            取消
          </button>
          <button
            className="btn primary"
            disabled={store.busy || !Object.keys(cfg.people).length}
            onClick={send}
          >
            {store.busy ? '正在提交' : '开始查询'}
          </button>
        </div>
      </div>
    </Modal>
  )
}
export function RunBar({ store, history }: { store: Store; history: () => void }) {
  const { run: r, busy, submit } = store
  const [error, setError] = useState('')
  if (!r || r.complete) return null
  const action = active(r) ? 'cancel' : 'resume'
  return (
    <section className="notice" role="status">
      <b>{states[r.status]}</b>
      <span>{r.missing[0] || '已核验 ' + r.pages + ' 页，请稍候…'}</span>
      {active(r) || r.resumable ? (
        <button
          className="link"
          disabled={busy}
          onClick={() => {
            setError('')
            void submit(action).catch((e) => setError(reason(e)))
          }}
        >
          {active(r) ? '取消查询' : '继续查询'}
        </button>
      ) : null}
      <button className="link" onClick={history}>
        查看记录
      </button>
      {error && <span className="error">{error}</span>}
    </section>
  )
}
export function HistoryView({ store, cfg, show }: { store: Store; cfg: Config; show: () => void }) {
  const { run, runs, choose, events } = store
  const stamp = (s: string, fmt = 'MM-DD HH:mm:ss') => dateOf(s, cfg.timezone, fmt)
  if (!run) return <div className="paper empty">还没有运行记录</div>
  return (
    <div className="history">
      <section className="paper">
        <h2>
          <History size={18} /> 最近查询
        </h2>
        <div className="runlist">
          {runs.map((r) => (
            <button
              className={r.run_id === run.run_id ? 'current' : ''}
              key={r.run_id}
              onClick={() => choose(r)}
            >
              <b>{stamp(r.started_at)}</b>
              <span>
                {states[r.status]} · {r.counts.distinct} 项
              </span>
              <small>
                {r.input.issue_key
                  ? '单项核验 · ' + r.input.issue_key
                  : r.input.from + ' 至 ' + r.input.through}
              </small>
            </button>
          ))}
        </div>
      </section>
      <section className="paper log">
        <div className="toolbar">
          <h2>运行详情</h2>
          <button className="link" onClick={show}>
            查看事项 <ChevronRight size={15} />
          </button>
        </div>
        <dl className="facts">
          <dt>状态</dt>
          <dd>
            {states[run.status]} · {run.pages} 页 · {run.counts.distinct} 项
          </dd>
          <dt>去重结果</dt>
          <dd>
            首次收录 {run.counts.first_seen} 项，已有 {run.counts.known} 项
          </dd>
          <dt>创建日期</dt>
          <dd>
            {run.input.from} 至 {run.input.through}
          </dd>
          {run.input.issue_key && (
            <>
              <dt>指定事项</dt>
              <dd>{run.input.issue_key}</dd>
            </>
          )}
          <dt>查询截止</dt>
          <dd>
            {stamp(run.cutoff, 'YYYY-MM-DD HH:mm:ss')} · {cfg.timezone}
          </dd>
          <dt>类型</dt>
          <dd>{labelList(run.input.kinds, cfg.kinds)}</dd>
          <dt>负责人</dt>
          <dd>{labelList(run.input.assignees, cfg.people)}</dd>
          <dt>运行编号</dt>
          <dd className="small">{run.run_id}</dd>
        </dl>
        <h3>执行时间线</h3>
        <ol>
          {events.map((e) => (
            <li key={e.seq}>
              <time>{stamp(e.at, 'HH:mm:ss')}</time>
              {e.message}
            </li>
          ))}
        </ol>
      </section>
    </div>
  )
}

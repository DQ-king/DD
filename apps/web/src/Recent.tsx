import { useEffect, useMemo, useState } from 'react'
import {
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  Search,
  TriangleAlert,
} from 'lucide-react'
import { Spin } from 'antd'
import { client, dateOf, reason, type Config, type RecentResult } from './client'
import { Overview } from './Overview'
import { Priority, Status, type Category } from './Issues'
import './recent.css'

type Result = RecentResult | { error: string }
const pageSize = 30

export default function Recent({
  cfg,
  filter,
  select,
}: {
  cfg: Config
  filter: string
  select: (k: string) => void
}) {
  const [results, setResults] = useState<Record<string, Result>>({})
  const [refresh, reload] = useState(0)
  const [category, change] = useState<Category>('all')
  const [term, search] = useState('')
  const [page, jump] = useState(0)
  const keys = useMemo(() => Object.keys(cfg.projects), [cfg.projects])
  useEffect(() => {
    const controller = new AbortController()
    const queue = [...keys]
    setResults({})
    async function worker() {
      while (!controller.signal.aborted) {
        const key = queue.shift()
        if (!key) return
        const result = await client
          .recent(key, controller.signal)
          .catch((e) => ({ error: reason(e) }))
        if (!controller.signal.aborted) setResults((old) => ({ ...old, [key]: result }))
      }
    }
    const start = window.setTimeout(() => {
      for (let i = 0; i < Math.min(3, keys.length); i++) void worker()
    }, 0)
    return () => {
      window.clearTimeout(start)
      controller.abort()
    }
  }, [keys, refresh])
  useEffect(() => {
    jump(0)
  }, [filter, category, term, refresh])
  const visible = filter === '*' ? keys : [filter]
  const success = visible.flatMap((k) => {
    const r = results[k]
    return r && 'items' in r ? [r] : []
  })
  const errors = visible.flatMap((k) => {
    const r = results[k]
    return r && 'error' in r ? [cfg.projects[k] + ' · ' + k + '　' + r.error] : []
  })
  const loading = visible.length - success.length - errors.length
  const busy = Object.keys(results).length < keys.length
  const all = useMemo(
    () =>
      Object.values(results)
        .flatMap((r) => ('items' in r ? r.items.map((f) => ({ ...f, project: r.project })) : []))
        .sort(
          (a, b) =>
            Date.parse(b.created_at) - Date.parse(a.created_at) ||
            b.key.localeCompare(a.key, 'en', { numeric: true }),
        ),
    [results],
  )
  const items = useMemo(
    () => all.filter((f) => filter === '*' || filter === f.project),
    [all, filter],
  )
  const q = term.trim().toLowerCase()
  const rows = items.filter(
    (f) =>
      (category === 'all' || category === f.category) &&
      (!q ||
        [f.key, f.title, f.assignee, f.type, f.status, cfg.projects[f.project]].some((s) =>
          s.toLowerCase().includes(q),
        )),
  )
  const pages = Math.ceil(rows.length / pageSize)
  const latest = success
    .map((r) => r.cutoff)
    .sort()
    .at(-1)
  const range = latest && {
    cutoff: latest,
    complete: !errors.length && !loading,
    input: { from: success.map((r) => r.start).sort()[0], through: success[0].through },
  }
  return (
    <div className="body recent">
      <Overview
        cfg={cfg}
        items={items}
        category={category}
        change={change}
        run={range || undefined}
        board={{
          summary: (
            <p>
              近 3 天新建 · 全部负责人及未分配
              <br />
              <span role="status">
                {loading
                  ? '正在查询 ' + loading + ' 个项目'
                  : '已读取 ' + success.length + ' / ' + visible.length + ' 个项目'}
                {errors.length > 0 && ' · ' + errors.length + ' 个项目未能读取'}
              </span>
            </p>
          ),
          tools: (
            <div className="prompt">
              <select
                aria-label="筛选 Jira 项目"
                value={filter}
                onChange={(e) => select(e.target.value)}
              >
                <option value="*">全部项目</option>
                {keys.map((k) => (
                  <option key={k} value={k}>
                    {cfg.projects[k]} · {k}
                  </option>
                ))}
              </select>
              <Search size={17} />
              <input
                type="search"
                aria-label="搜索近期 Jira"
                placeholder="搜索事项或负责人"
                value={term}
                onChange={(e) => search(e.target.value)}
              />
            </div>
          ),
        }}
      />
      <section className="paper recent-list">
        <div className="recent-head">
          <div>
            <h2>近期 Jira {success.length > 0 && <span>{rows.length}</span>}</h2>
            <small>
              {range && range.input.from.slice(5) + ' 至 ' + range.input.through.slice(5) + ' · '}
              {cfg.timezone} · 只读
              {latest && ' · ' + dateOf(latest, cfg.timezone, 'HH:mm') + ' 更新'}
            </small>
          </div>
          <button className="btn" disabled={busy} onClick={() => reload((n) => n + 1)}>
            <RefreshCw size={15} />
            {busy ? '查询中…' : '刷新'}
          </button>
        </div>
        {errors.length > 0 && (
          <div className="recent-error" role="alert">
            <b>
              <TriangleAlert size={15} />
              统计仅包含读取成功的项目
            </b>
            {errors.map((s) => (
              <div key={s}>{s}</div>
            ))}
          </div>
        )}
        {rows.length > 0 ? (
          <>
            <div className="recent-row recent-label">
              <span>项目 / 编号</span>
              <span>事项</span>
              <span>状态</span>
              <span>优先级</span>
              <span>负责人</span>
              <span>创建时间</span>
            </div>
            {rows.slice(page * pageSize, (page + 1) * pageSize).map((f) => (
              <a
                className="recent-row"
                key={f.key}
                href={f.url ?? undefined}
                rel="noopener noreferrer"
                target="_blank"
                title={f.title + ' · 在 Jira 中打开'}
              >
                <span>
                  {f.key}
                  <small>{cfg.projects[f.project]}</small>
                </span>
                <span>
                  {f.title} <ArrowUpRight size={13} />
                  <small>{f.type}</small>
                </span>
                <span>
                  <Status item={f} />
                </span>
                <span>
                  <Priority item={f} />
                </span>
                <span>{f.assignee}</span>
                <time>{dateOf(f.created_at, cfg.timezone, 'MM-DD HH:mm')}</time>
              </a>
            ))}
            {pages > 1 && (
              <div className="recent-pages">
                <button
                  className="icon"
                  aria-label="上一页"
                  disabled={!page}
                  onClick={() => jump(page - 1)}
                >
                  <ChevronLeft size={16} />
                </button>
                {page + 1} / {pages}
                <button
                  className="icon"
                  aria-label="下一页"
                  disabled={page + 1 >= pages}
                  onClick={() => jump(page + 1)}
                >
                  <ChevronRight size={16} />
                </button>
              </div>
            )}
          </>
        ) : (
          <div className="empty">
            {loading ? (
              <Spin />
            ) : !success.length ? (
              '暂无可核实的数据'
            ) : items.length ? (
              '没有匹配的事项'
            ) : (
              '已读取的项目近 3 天没有新建事项'
            )}
          </div>
        )}
      </section>
      <small>
        点击事项可打开 Jira
        原文。全员查询不会进入成员台账。要处理事项，请在「事项列表」选择项目并查询。
      </small>
    </div>
  )
}

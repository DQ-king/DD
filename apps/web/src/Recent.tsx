import { useEffect, useMemo, useRef, useState } from 'react'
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
import { labels, Priority, Status, type Category } from './Issues'
import './recent.css'

type Result = RecentResult | { error: string }
const pageSize = 30

export default function Recent({
  cfg,
  filter,
  select,
  configure,
  connections,
}: {
  cfg: Config
  filter: string
  select: (k: string) => void
  configure: () => void
  connections: () => void
}) {
  const [results, setResults] = useState<Record<string, Result>>({})
  const [refresh, reload] = useState(0)
  const [retry, retryFailed] = useState(0)
  const [category, change] = useState<Category>('all')
  const [term, search] = useState('')
  const [owner, setOwner] = useState('')
  const [pending, setPending] = useState('')
  const [problem, setProblem] = useState('')
  const current = useRef<AbortController | null>(null)
  function clearFilters() {
    setOwner('')
    search('')
    change('all')
  }
  useEffect(clearFilters, [filter])
  useEffect(() => {
    setProblem('')
    setPending('')
    return () => {
      current.current?.abort()
      current.current = null
    }
  }, [filter, refresh])
  async function processItem(item: RecentResult['items'][number] & { project: string }) {
    const result = results[item.project]
    if (!result || !('items' in result) || current.current) return
    const operation = new AbortController()
    current.current = operation
    setPending(item.key)
    setProblem('')
    try {
      const evidence = await client.prepareRecent(result, item, operation.signal)
      if (operation.signal.aborted) return
      const params = new URLSearchParams({ project: item.project, view: 'flow', evidence })
      location.assign('/?' + params)
    } catch (e) {
      if (operation.signal.aborted) return
      setProblem(item.key + ' · ' + reason(e))
      current.current = null
      setPending('')
    }
  }
  const [page, jump] = useState(0)
  const keys = useMemo(() => Object.keys(cfg.projects), [cfg.projects])
  const cache = useRef<Record<string, Result>>({})
  useEffect(() => {
    cache.current = {}
    setResults({})
  }, [keys, refresh])
  useEffect(() => {
    const controller = new AbortController()
    const queue = (filter === '*' ? keys : [filter]).filter((key) => !cache.current[key])
    async function worker() {
      while (!controller.signal.aborted) {
        const key = queue.shift()
        if (!key) return
        const result = await client
          .recent(key, controller.signal)
          .catch((e) => ({ error: reason(e) }))
        if (!controller.signal.aborted) {
          cache.current[key] = result
          setResults({ ...cache.current })
        }
      }
    }
    const start = window.setTimeout(() => {
      for (let i = 0; i < Math.min(3, keys.length); i++) void worker()
    }, 0)
    return () => {
      window.clearTimeout(start)
      controller.abort()
    }
  }, [keys, refresh, filter, retry])
  useEffect(() => {
    jump(0)
  }, [filter, category, term, refresh, owner])
  const visible = filter === '*' ? keys : [filter]
  const success = visible.flatMap((k) => {
    const r = results[k]
    return r && 'items' in r ? [r] : []
  })
  const people = new Map<string, string>()
  for (const result of success) {
    for (const [account, name] of Object.entries(result.people)) people.set(account, name)
  }
  const errors = visible.flatMap((k) => {
    const r = results[k]
    return r && 'error' in r ? [cfg.projects[k] + ' · ' + k + '　' + r.error] : []
  })
  const loading = visible.length - success.length - errors.length
  const busy = loading > 0
  function retryErrors() {
    for (const key of visible) {
      const result = cache.current[key]
      if (result && 'error' in result) delete cache.current[key]
    }
    setResults({ ...cache.current })
    retryFailed((n) => n + 1)
  }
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
    () =>
      all.filter(
        (f) => (filter === '*' || filter === f.project) && (!owner || f.account === owner),
      ),
    [all, filter, owner],
  )
  const q = term.trim().toLowerCase()
  const filtered = !!q || !!owner || category !== 'all'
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
              近 3 天新建 · {owner ? people.get(owner) || '已选成员' : '已配置的项目成员'}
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
              {cfg.timezone} · Jira 只读
              {latest && ' · ' + dateOf(latest, cfg.timezone, 'HH:mm') + ' 更新'}
            </small>
          </div>
          <div className="recent-controls">
            <select
              aria-label="筛选负责人"
              value={owner}
              onChange={(e) => setOwner(e.target.value)}
            >
              <option value="">全部项目成员</option>
              {owner && !people.has(owner) && (
                <option value={owner}>{busy ? '核验成员中…' : '已选成员不在结果中'}</option>
              )}
              {Array.from(people)
                .sort((a, b) => a[1].localeCompare(b[1], 'zh'))
                .map(([id, name]) => (
                  <option key={id} value={id}>
                    {name} · {id}
                  </option>
                ))}
            </select>
            <button
              className="btn"
              disabled={busy || !!pending}
              onClick={() => reload((n) => n + 1)}
            >
              <RefreshCw size={15} />
              {busy ? '查询中…' : '刷新'}
            </button>
          </div>
        </div>
        {filtered && (
          <div className="recent-filters">
            <span>
              {[
                owner && (people.get(owner) || '已选成员'),
                category !== 'all' && labels[category],
                q && '搜索「' + term.trim() + '」',
              ]
                .filter(Boolean)
                .join(' · ')}
            </span>
            <button className="link" onClick={clearFilters}>
              清除筛选
            </button>
          </div>
        )}
        {problem && (
          <div className="recent-error" role="alert">
            {problem}
          </div>
        )}
        {errors.length > 0 && (
          <div className="recent-error" role="alert">
            <b>
              <TriangleAlert size={15} />
              {success.length ? '统计仅包含读取成功的项目' : '暂时无法核实项目数据'}
            </b>
            {errors.map((s) => (
              <div key={s}>{s}</div>
            ))}
            <div className="recent-recovery">
              <button className="link" disabled={busy || !!pending} onClick={retryErrors}>
                重试失败项目
              </button>
              <button className="link" onClick={configure}>
                检查项目成员
              </button>
              <button className="link" onClick={connections}>
                检查连接
              </button>
            </div>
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
              <span>操作</span>
            </div>
            {rows.slice(page * pageSize, (page + 1) * pageSize).map((f) => (
              <div className="recent-entry" key={f.key}>
                <a
                  className="recent-row"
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
                <button
                  className="recent-process"
                  disabled={!!pending}
                  onClick={() => processItem(f)}
                  aria-label={'处理 ' + f.key}
                  title="核验最新 Jira 并进入事项处理"
                >
                  {pending === f.key ? '核验中…' : '处理'}
                </button>
              </div>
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
            ) : filtered ? (
              '没有匹配的事项'
            ) : (
              '已读取的项目近 3 天没有新建事项'
            )}
          </div>
        )}
      </section>
      <small>
        点击标题查看 Jira 原文。点击「处理」将重新核验该事项并保存本地快照，可选择手动处理或 Seal
        辅助。
      </small>
    </div>
  )
}

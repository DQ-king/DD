import { useEffect, useMemo, useRef, useState } from 'react'
import {
  PanelRightOpen,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  Search,
  TriangleAlert,
} from 'lucide-react'
import { Spin } from 'antd'
import { client, dateOf, reason, type Config, type RecentResult } from './client'
import { Overview } from './Overview'
import { BoardDates, dateLabel, savedRange, withBoardDates } from './Dates'
import { labels, Priority, Status, type Category } from './Issues'
import './recent.css'
import { JiraDrawer } from './JiraDrawer'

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
  const [showFix, setFix] = useState(
    () => new URLSearchParams(location.search).get('board') === 'fix',
  )
  const [created, setCreated] = useState(() => savedRange(cfg.today))
  const [updated, setUpdated] = useState(() => savedRange(cfg.today, true))
  const [unlimited, setUnlimited] = useState(
    () => !updated && new URLSearchParams(location.search).get('fixDays') === '0',
  )
  const [match, chooseMatch] = useState(() => {
    const value = new URLSearchParams(location.search).get('fixMatch')
    return cfg.fix_reporter && (value === 'reported' || value === 'linked') ? value : 'combined'
  })
  const [version, setVersion] = useState('')
  const [opened, open] = useState<{ project: string; key: string }>()
  const canFix = cfg.fix_board
  const fix = canFix && showFix
  const includeReported = fix && cfg.fix_reporter && match !== 'linked'
  const days = fix && unlimited ? 0 : 90
  const period = fix ? updated : created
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
    setVersion('')
    search('')
    change('all')
  }
  useEffect(clearFilters, [filter, fix])
  useEffect(() => {
    const url = new URL(location.href)
    if (fix) url.searchParams.set('board', 'fix')
    else url.searchParams.delete('board')
    if (fix && match !== 'combined') url.searchParams.set('fixMatch', match)
    else url.searchParams.delete('fixMatch')
    history.replaceState(history.state, '', url)
  }, [fix, match])
  useEffect(() => {
    if (!canFix) setFix(false)
    open(undefined)
  }, [filter, canFix])
  useEffect(() => {
    setProblem('')
    setPending('')
    return () => {
      current.current?.abort()
      current.current = null
    }
  }, [filter, refresh, fix, days, period, match])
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
      location.assign(withBoardDates('/?' + params))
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
  }, [keys, refresh, fix, days, period, match])
  useEffect(() => {
    const controller = new AbortController()
    const queue = (!fix && filter === '*' ? keys : [filter]).filter((key) => !cache.current[key])
    async function worker() {
      while (!controller.signal.aborted) {
        const key = queue.shift()
        if (!key) return
        const result = await (
          fix
            ? client.fixes(key, days, controller.signal, period, match)
            : client.recent(key, controller.signal, period)
        ).catch((e) => ({ error: reason(e) }))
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
  }, [keys, refresh, filter, retry, fix, days, period, match])
  useEffect(() => {
    jump(0)
  }, [filter, category, term, refresh, owner, version, days, fix, period, match])
  const visible = !fix && filter === '*' ? keys : [filter]
  const success = visible.flatMap((k) => {
    const r = results[k]
    return r && 'items' in r ? [r] : []
  })
  const limited = period && success.filter((r) => r.start > period.from)
  const people = new Map<string, string>()
  for (const result of success) {
    for (const [account, name] of Object.entries(result.people)) people.set(account, name)
  }
  const errors = visible.flatMap((k) => {
    const r = results[k]
    return r && 'error' in r
      ? [(k === '*' ? '全部项目' : cfg.projects[k] + ' · ' + k) + '　' + r.error]
      : []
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
  const fixScope = fix ? filter : undefined
  const all = useMemo(
    () =>
      (fixScope ? [results[fixScope]] : Object.values(results))
        .flatMap((r) =>
          r && 'items' in r
            ? r.items.map((f) => ({
                ...f,
                project:
                  r.project === '*' ? f.origins?.[0]?.split('-')[0] || cfg.project : r.project,
              }))
            : [],
        )
        .sort(
          (a, b) =>
            Date.parse(b.updated_at || b.created_at) - Date.parse(a.updated_at || a.created_at) ||
            b.key.localeCompare(a.key, 'en', { numeric: true }),
        ),
    [results, fixScope, cfg.project],
  )
  const versions = [...new Set(all.flatMap((i) => i.versions || []))].sort((a, b) =>
    b.localeCompare(a, 'zh', { numeric: true }),
  )
  const items = useMemo(
    () =>
      all.filter(
        (f) =>
          (filter === '*' || filter === f.project) &&
          (!owner || f.account === owner) &&
          (!fix ||
            !version ||
            (version === '-' ? !f.versions?.length : f.versions?.includes(version.slice(1)))),
      ),
    [all, filter, owner, fix, version],
  )
  const q = term.trim().toLowerCase()
  const exact = q.match(/(?:^|\/browse\/)([a-z][a-z0-9_]{1,23})-([0-9]{1,24})$/i)
  const direct = exact && exact[1].toUpperCase()
  const directProject =
    direct === 'FMS' && canFix
      ? filter === '*'
        ? cfg.project
        : filter
      : cfg.local_config && direct && !keys.includes(direct) && filter === '*'
        ? cfg.project
        : direct
  const canOpen =
    directProject && keys.includes(directProject) && (filter === '*' || directProject === filter)
  const filtered = !!version || !!q || !!owner || category !== 'all'
  const rows = items.filter(
    (f) =>
      (category === 'all' || category === f.category) &&
      (!q ||
        [
          f.key,
          f.title,
          f.assignee,
          f.type,
          f.status,
          ...(f.origins || []),
          ...(f.versions || []),
          fix && !f.origins?.length ? 'FMS' : cfg.projects[f.project],
        ].some((s) => s.toLowerCase().includes(q))),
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
        updated={fix}
        category={category}
        change={change}
        run={range || undefined}
        board={{
          summary: (
            <p>
              {fix
                ? (filter === '*' ? '全部项目' : cfg.projects[filter]) +
                  ' · ' +
                  (period ? '指定日期更新的 Fix' : days ? '近 90 天更新的 Fix' : '全部 Fix')
                : period
                  ? '指定日期新建'
                  : '近 3 天新建'}{' '}
              ·{' '}
              {owner
                ? people.get(owner) || '已选成员'
                : includeReported
                  ? match === 'reported'
                    ? '报告人 ' + cfg.fix_reporter
                    : '成员关联及本人报告'
                  : '已配置的项目成员'}
              <br />
              <span role="status">
                {fix
                  ? loading
                    ? '正在核对 FMS 关联'
                    : includeReported
                      ? filter === '*' || filter === 'FMS'
                        ? '含未关联现场项目的报告任务'
                        : '仅显示已关联本项目的任务'
                      : '仅统计关联原单的 FMS Task 和历史 Bugfix'
                  : loading
                    ? '正在查询 ' + loading + ' 个项目'
                    : '已读取 ' + success.length + ' / ' + visible.length + ' 个项目'}
                {!fix && errors.length > 0 && ' · ' + errors.length + ' 个项目未能读取'}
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
                placeholder={fix ? '搜索 Fix、原单或版本' : '搜索事项或输入 Jira 编号'}
                value={term}
                onChange={(e) => search(e.target.value)}
              />
            </div>
          ),
        }}
      />
      {canFix && (
        <div className="jd-switch">
          <button aria-pressed={!fix} disabled={!!pending} onClick={() => setFix(false)}>
            近期 Jira
          </button>
          <button aria-pressed={fix} disabled={!!pending} onClick={() => setFix(true)}>
            FMS Fix
          </button>
        </div>
      )}
      <section className="paper recent-list">
        <div className="recent-head">
          <div>
            <h2>
              {fix ? (includeReported ? 'FMS 修复任务' : '关联 Fix') : '近期 Jira'}{' '}
              {success.length > 0 && <span>{rows.length}</span>}
            </h2>
            <small>
              {range && !period && (!fix || !!days) && dateLabel(range.input) + ' · '}
              {cfg.timezone} · Jira 实况
              {latest && ' · ' + dateOf(latest, cfg.timezone, 'HH:mm') + ' 更新'}
            </small>
          </div>
          <div className="recent-controls">
            <BoardDates
              cfg={cfg}
              fix={fix}
              range={period}
              all={fix && unlimited}
              disabled={!!pending}
              apply={(r, all) => {
                if (fix) {
                  setUpdated(r)
                  setUnlimited(!!all)
                } else setCreated(r)
                reload((n) => n + 1)
              }}
            />
            {fix && cfg.fix_reporter && (
              <select
                aria-label="Fix 来源"
                value={match}
                onChange={(e) => {
                  chooseMatch(e.target.value)
                  setOwner('')
                  setVersion('')
                }}
              >
                <option value="combined">成员关联 + 本人报告</option>
                <option value="reported">Reporter · {cfg.fix_reporter}</option>
                <option value="linked">仅成员关联</option>
              </select>
            )}
            {fix && (
              <select
                aria-label="筛选 Fix Version"
                value={version}
                onChange={(e) => setVersion(e.target.value)}
              >
                <option value="">全部 Fix Version</option>
                <option value="-">未设置版本</option>
                {versions.map((v) => (
                  <option key={v} value={'=' + v}>
                    {v}
                  </option>
                ))}
                {version.startsWith('=') && !versions.includes(version.slice(1)) && (
                  <option value={version}>{version.slice(1)} · 暂无</option>
                )}
              </select>
            )}
            <select
              aria-label="筛选负责人"
              value={owner}
              onChange={(e) => setOwner(e.target.value)}
            >
              <option value="">{includeReported ? '全部负责人' : '全部项目成员'}</option>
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
        {limited && limited.length > 0 && (
          <div className="recent-filters" role="status">
            {limited.map((r) => r.project + ' 仅可从 ' + r.start + ' 起查询').join(' · ')}
          </div>
        )}
        {filtered && (
          <div className="recent-filters">
            <span>
              {[
                owner && (people.get(owner) || '已选成员'),
                category !== 'all' && labels[category],
                version && (version === '-' ? '未设置版本' : version.slice(1)),
                q && '搜索「' + term.trim() + '」',
              ]
                .filter(Boolean)
                .join(' · ')}
            </span>
            {canOpen && (
              <button
                className="link"
                onClick={() => open({ project: directProject, key: direct + '-' + exact![2] })}
              >
                直接打开 {direct}-{exact![2]}
              </button>
            )}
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
              <span>{fix ? '更新时间' : '创建时间'}</span>
              <span>操作</span>
            </div>
            {rows.slice(page * pageSize, (page + 1) * pageSize).map((f) => (
              <div className="recent-entry" key={f.key}>
                <a
                  className="recent-row"
                  href={f.url ?? undefined}
                  rel="noopener noreferrer"
                  target="_blank"
                  title={f.title + ' · 查看 Jira 详情'}
                  onClick={(e) => {
                    if (!e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
                      e.preventDefault()
                      open({ project: f.project, key: f.key })
                    }
                  }}
                >
                  <span>
                    {f.key}
                    <small>
                      {fix && !f.origins?.length ? 'FMS · 未关联现场' : cfg.projects[f.project]}
                    </small>
                  </span>
                  <span>
                    {f.title} <PanelRightOpen size={13} />
                    <small>
                      {fix
                        ? [
                            f.type,
                            ...(f.origins || []),
                            ...(f.reporter ? ['Reporter ' + f.reporter] : []),
                          ].join(' · ')
                        : f.type}
                    </small>
                    {fix && <em>{f.versions?.join(' · ') || '未设置版本'}</em>}
                  </span>
                  <span>
                    <Status item={f} />
                  </span>
                  <span>
                    <Priority item={f} />
                  </span>
                  <span>{f.assignee}</span>
                  <time>{dateOf(f.updated_at || f.created_at, cfg.timezone, 'MM-DD HH:mm')}</time>
                </a>
                <button
                  className="recent-process"
                  disabled={!!pending}
                  onClick={() => (fix ? open({ project: f.project, key: f.key }) : processItem(f))}
                  aria-label={'处理 ' + f.key}
                  title={fix ? '查看并处理 Fix' : '核验最新 Jira 并进入事项处理'}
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
            ) : fix ? (
              '没有符合条件的 Fix'
            ) : period ? (
              '所选日期内没有新建事项'
            ) : (
              '已读取的项目近 3 天没有新建事项'
            )}
          </div>
        )}
      </section>
      <small>
        点击标题查看描述和关联事项。
        {fix
          ? '按更新时间统计，每个 Fix 只计一次。'
          : '点击「处理」可另行启动手动流程或 Seal 辅助。'}
      </small>
      {opened && (
        <JiraDrawer
          key={opened.key}
          initial={opened.key}
          project={opened.project}
          close={() => open(undefined)}
          changed={() => reload((n) => n + 1)}
        />
      )}
    </div>
  )
}

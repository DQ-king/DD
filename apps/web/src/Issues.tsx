import { useState } from 'react'
import {
  Bug,
  Check,
  ChevronsUp,
  ChevronsDown,
  Equal,
  Star,
  Search,
  SlidersHorizontal,
  ChevronLeft,
  ChevronRight,
  ArrowUpRight,
  Bookmark,
  ListFilter,
  ArrowDownUp,
  Workflow,
} from 'lucide-react'
import { Drawer, Select, Popover } from 'antd'
import { dateOf, type Config, type Item } from './client'

export type Category = 'all' | Item['category']
export const labels = { all: '全部事项', todo: '待处理', doing: '进行中', done: '已完成' }
const tones = ['#e3e8ff', '#ffe7d4', '#d8efe9', '#f6dcf2', '#d8eafd']
export function Avatar({ name }: { name: string }) {
  const tint = tones[['陈远', '沈悦', '李明哲', '苏晓', '林夏'].indexOf(name)]
  return (
    <span
      className="avatar"
      style={{ backgroundColor: tint || tones[name.charCodeAt(0) % tones.length] }}
    >
      {name[0]}
    </span>
  )
}
function Kind({ item }: { item: Item }) {
  const bug = /bug|缺陷/i.test(item.type),
    task = /task|任务/i.test(item.type)
  const Icon = bug ? Bug : task ? Check : Bookmark
  return (
    <span
      className={'type ' + (bug ? 'bug' : task ? 'task' : 'story')}
      title={item.type}
      aria-label={item.type}
    >
      <Icon size={13} strokeWidth={task ? 3.3 : 2.5} />
    </span>
  )
}
export function Status({ item }: { item: Pick<Item, 'status' | 'category'> }) {
  return (
    <span className={'badge ' + item.category}>
      <i />
      {item.status}
    </span>
  )
}
export function Priority({ item }: { item: Pick<Item, 'priority' | 'rank'> }) {
  const Icon = { high: ChevronsUp, medium: Equal, low: ChevronsDown, other: ArrowDownUp }[item.rank]
  return (
    <span className={'priority ' + item.rank}>
      <Icon strokeWidth={2.6} size={16} />
      {item.priority}
    </span>
  )
}
interface Favorite {
  saved: string[]
  toggle: (item: Item) => void
}
function StarButton({ item, saved, toggle }: { item: Item } & Favorite) {
  const selected = saved.includes(item.case_id)
  return (
    <button
      className={'icon star ' + (selected ? 'on' : '')}
      aria-pressed={selected}
      aria-label={(selected ? '取消收藏 ' : '收藏 ') + item.key}
      onClick={(e) => {
        e.stopPropagation()
        toggle(item)
      }}
    >
      <Star size={17} fill={selected ? 'currentColor' : 'none'} />
    </button>
  )
}
export function Detail({
  item,
  close,
  cfg,
  processItem,
  ...favorite
}: { item: Item; close: () => void; cfg: Config; processItem: (item: Item) => void } & Favorite) {
  const stamp = (time: string) => dateOf(time, cfg.timezone, 'YYYY-MM-DD HH:mm:ss')
  return (
    <Drawer
      open
      onClose={close}
      title="事项详情"
      footer={
        <button className="btn primary issue-handle" onClick={() => processItem(item)}>
          <Workflow size={16} />
          处理此事项
        </button>
      }
      width={445}
      extra={<StarButton item={item} {...favorite} />}
    >
      <div className="key">
        <Kind item={item} />
        {item.key}
      </div>
      <h2 className="subject">{item.title}</h2>
      <dl className="facts">
        <dt>类型</dt>
        <dd>{item.type}</dd>
        <dt>当前状态</dt>
        <dd>
          <Status item={item} />
        </dd>
        <dt>优先级</dt>
        <dd>
          <Priority item={item} />
        </dd>
        <dt>负责人</dt>
        <dd>
          <Avatar name={item.assignee} />
          {item.assignee}
        </dd>
        <dt>创建时间</dt>
        <dd>{stamp(item.created_at)}</dd>
      </dl>
      <h3>查询证据</h3>
      <dl className="facts">
        <dt>来源</dt>
        <dd>
          {cfg.source_name} · {cfg.project}
        </dd>
        <dt>采集时间</dt>
        <dd>{stamp(item.observed_at)}</dd>
        <dt>本地台账</dt>
        <dd>
          第 {item.page} 页 · {item.first_seen ? '首次收录' : '此前已收录'}
        </dd>
        <dt>证据编号</dt>
        <dd className="small">{item.evidence_ref}</dd>
      </dl>
      <p className="muted">时间按 {cfg.timezone} 显示。此处保留查询时的快照。</p>
      {item.url && (
        <a className="btn primary" href={item.url} rel="noreferrer" target="_blank">
          在 Jira 中打开 <ArrowUpRight size={16} />
        </a>
      )}
    </Drawer>
  )
}
const size = 8
export function Issues({
  title,
  items,
  favorites,
  open,
  processItem,
  cfg,
  category,
  change,
  home,
  query,
}: {
  title: string
  items: Item[]
  favorites: Favorite
  open: (item: Item) => void
  processItem: (item: Item) => void
  cfg: Config
  category: Category
  change: (c: Category) => void
  home: boolean
  query: () => void
}) {
  const [term, setTerm] = useState('')
  const [owner, setOwner] = useState<string>()
  const [kind, setKind] = useState<string>()
  const [rank, setRank] = useState<string>()
  const [page, setPage] = useState(1)
  const [desc, setDesc] = useState(true)
  const filters = [category !== 'all' ? labels[category] : null, owner, kind, rank].filter(Boolean)
  const matches = items.filter(
    (i) =>
      (category === 'all' || category === i.category) &&
      (!owner || i.assignee === owner) &&
      (!kind || i.type === kind) &&
      (!rank || i.priority === rank) &&
      (i.title + ' ' + i.key).toLowerCase().includes(term.trim().toLowerCase()),
  )
  if (!desc) matches.reverse()
  const pages = Math.max(1, Math.ceil(matches.length / size)),
    current = Math.min(pages, page)
  function clear() {
    setPage(1)
    setTerm('')
    setRank(undefined)
    setKind(undefined)
    setOwner(undefined)
    change('all')
  }
  const drop = (
    label: string,
    values: string[],
    value: string | undefined,
    select: (v: string | undefined) => void,
  ) => (
    <label key={label}>
      {label}
      <Select
        aria-label={label}
        allowClear
        placeholder="全部"
        value={value}
        onChange={(v) => {
          select(v)
          setPage(1)
        }}
        options={Array.from(new Set(values)).map((value) => ({ value, label: value }))}
      />
    </label>
  )
  const panel = (
    <div className="form compact">
      <label>
        状态
        <Select
          value={category}
          onChange={(c) => {
            change(c)
            setPage(1)
          }}
          options={Object.entries(labels).map(([value, label]) => ({ value, label }))}
        />
      </label>
      {drop('负责人', Object.values(cfg.people), owner, setOwner)}
      {drop(
        '类型',
        Object.keys(cfg.kinds).length
          ? Object.values(cfg.kinds)
          : [...new Set(items.map((i) => i.type))],
        kind,
        setKind,
      )}
      {drop(
        '优先级',
        items.map((x) => x.priority),
        rank,
        setRank,
      )}
      <button className="btn" onClick={clear}>
        重置筛选
      </button>
    </div>
  )
  return (
    <section className="paper issues">
      <div className="toolbar">
        <div className="title">
          <h2>{title}</h2>
          {!home && <span className="count">{matches.length}</span>}
        </div>
        <div className="tools">
          <label className="search">
            <Search size={16} />
            <input
              aria-label="搜索事项"
              placeholder="搜索编号或标题"
              value={term}
              onChange={(e) => {
                setTerm(e.target.value)
                setPage(1)
              }}
            />
            {term && (
              <button aria-label="清空搜索" onClick={() => setTerm('')}>
                ×
              </button>
            )}
          </label>
          <Popover trigger="click" placement="bottomRight" content={panel}>
            <button className={'btn filter ' + (filters.length ? 'selected' : '')}>
              <SlidersHorizontal size={15} />
              筛选{filters.length || ''}
            </button>
          </Popover>
        </div>
      </div>
      {filters.length > 0 && (
        <div className="filters">
          {filters.join(' · ')}
          <button className="link" onClick={clear}>
            清除筛选
          </button>
        </div>
      )}
      <div className="grid header">
        <span>事项编号</span>
        <span>标题</span>
        <span>状态</span>
        <span>优先级</span>
        <span>负责人</span>
        <button
          className="sort"
          onClick={() => {
            setPage(1)
            setDesc(!desc)
          }}
          title={desc ? '当前从新到旧' : '当前从旧到新'}
        >
          创建时间
          <ArrowDownUp size={13} />
        </button>
        <span>操作</span>
      </div>
      {matches.slice((current - 1) * size, current * size).map((i) => (
        <article key={i.case_id} className="grid row" onClick={() => open(i)}>
          <span className="key">
            <Kind item={i} />
            {i.key}
          </span>
          <button className="item-title" title={i.title}>
            {i.title}
          </button>
          <span className="status">
            <Status item={i} />
          </span>
          <Priority item={i} />
          <span className="owner">
            <Avatar name={i.assignee} />
            {i.assignee}
          </span>
          <time>{dateOf(i.created_at, cfg.timezone, 'MM-DD HH:mm')}</time>
          <div className="issue-actions">
            <button
              className="issue-process"
              aria-label={'处理 ' + i.key}
              onClick={(e) => {
                e.stopPropagation()
                processItem(i)
              }}
            >
              处理
            </button>
            <StarButton item={i} {...favorites} />
          </div>
        </article>
      ))}
      {!matches.length && (
        <div className="empty">
          <ListFilter size={28} />
          <h3>
            {term || filters.length
              ? '没有匹配的事项'
              : title === '我的收藏'
                ? '本次查询中还没有收藏'
                : '本次查询没有事项'}
          </h3>
          {term || filters.length ? (
            <button className="link" onClick={clear}>
              重置筛选
            </button>
          ) : title === '我的收藏' ? (
            <span>点击事项旁的星标即可收藏</span>
          ) : (
            <button className="link" onClick={query}>
              调整查询条件
            </button>
          )}
        </div>
      )}
      <footer>
        <span>共 {matches.length} 项</span>
        <div className="pages">
          <button
            aria-label="上一页"
            className="icon"
            disabled={current === 1}
            onClick={() => setPage(current - 1)}
          >
            <ChevronLeft size={16} />
          </button>
          {current} / {pages}
          <button
            aria-label="下一页"
            className="icon"
            disabled={current === pages}
            onClick={() => setPage(current + 1)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
      </footer>
    </section>
  )
}

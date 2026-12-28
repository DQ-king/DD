import { useEffect, useState } from 'react'
import { Drawer, Spin } from 'antd'
import {
  ArrowRight,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  FilePenLine,
  Inbox,
  RefreshCw,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react'
import { client, dateOf, reason, type Config, type InboxResult } from './client'
import './inbox.css'

type Entry = InboxResult['entries'][number]
const icons = {
  unknown: TriangleAlert,
  approval: ShieldCheck,
  confirm: ClipboardCheck,
  draft: FilePenLine,
}
const size = 20

function target(entry: Entry) {
  const params = new URLSearchParams({ project: entry.project, view: entry.source })
  params.set(entry.source === 'flow' ? 'flowId' : 'instance', entry.id)
  return '/?' + params
}

function PendingEntry({ entry, cfg }: { entry: Entry; cfg: Config }) {
  const Icon = icons[entry.kind]
  const stamp = (value: string) => dateOf(value, cfg.timezone, 'YYYY-MM-DD HH:mm')
  const updated = stamp(entry.updated)
  return (
    <a className={'ib-row ib-' + entry.kind} href={target(entry)}>
      <div className="ib-symbol">
        <Icon size={18} />
      </div>
      <div className="ib-info">
        <div className="ib-meta">
          <span>{entry.key}</span>
          <span>{cfg.projects[entry.project] || entry.project}</span>
          <time dateTime={entry.updated} title={'更新于 ' + updated}>
            {updated.slice(5)}
          </time>
        </div>
        <strong>{entry.title}</strong>
        <div className="ib-name">
          {entry.source === 'flow' ? '事项处理' : '工作流'} · {entry.name}
        </div>
        <div className="ib-time">
          快照 {stamp(entry.observed)}
          {entry.expires && ' · 有效期至 ' + stamp(entry.expires)}
        </div>
        <div className="ib-action">
          <span>{entry.reason}</span>
          <b>
            {entry.action} <ArrowRight size={14} />
          </b>
        </div>
      </div>
    </a>
  )
}

export function WorkInbox({ cfg, project }: { cfg: Config; project: string }) {
  const [open, show] = useState(() => new URLSearchParams(location.search).get('setup') === 'inbox')
  const [filter, select] = useState(project)
  const [offset, page] = useState(0)
  const [data, setData] = useState<InboxResult>()
  const [loading, load] = useState(true)
  const [error, warn] = useState('')
  const [refresh, refreshNow] = useState(0)
  const retry = () => refreshNow((n) => n + 1)

  function toggle(value: boolean) {
    show(value)
    select(project)
    page(0)
    setData(undefined)
    warn('')
    load(true)
    const url = new URL(location.href)
    if (value) url.searchParams.set('setup', 'inbox')
    else url.searchParams.delete('setup')
    history.replaceState(history.state, '', url)
  }

  useEffect(() => {
    const controller = new AbortController()
    let reading = false
    async function read() {
      if (reading || controller.signal.aborted) return
      reading = true
      try {
        const result = await client.inbox(filter, offset, open ? size : 0, controller.signal)
        if (controller.signal.aborted) return
        if (offset && offset >= result.total) {
          page(Math.max(0, Math.ceil(result.total / size) - 1) * size)
          return
        }
        setData(result)
        warn('')
      } catch (e) {
        if (!controller.signal.aborted) {
          setData(undefined)
          warn(reason(e))
        }
      } finally {
        if (!controller.signal.aborted) load(false)
        reading = false
      }
    }
    const visible = () => {
      if (!document.hidden) void read()
    }
    const initial = window.setTimeout(read, 0)
    const timer = window.setInterval(visible, open ? 30000 : 120000)
    window.addEventListener('pageshow', visible)
    document.addEventListener('visibilitychange', visible)
    return () => {
      controller.abort()
      window.clearTimeout(initial)
      window.clearInterval(timer)
      window.removeEventListener('pageshow', visible)
      document.removeEventListener('visibilitychange', visible)
    }
  }, [open, filter, offset, refresh])

  function change(key: string, start: number) {
    setData(undefined)
    warn('')
    load(true)
    select(key)
    page(start)
  }

  return (
    <>
      <button
        className="ib-trigger"
        aria-label="待我处理"
        title={error || '待我处理'}
        onClick={() => toggle(true)}
      >
        <Inbox size={17} />
        <span>待我处理</span>
        {error ? (
          <b className="ib-attention">!</b>
        ) : (
          data &&
          data.total > 0 && (
            <b className={data.attention ? 'ib-attention' : ''}>
              {data.total > 99 ? '99+' : data.total}
            </b>
          )
        )}
      </button>
      <Drawer
        open={open}
        width={500}
        title="待我处理"
        rootClassName="ib-drawer"
        onClose={() => toggle(false)}
        extra={
          <button
            className="icon"
            aria-label="刷新待办"
            disabled={loading}
            onClick={() => {
              load(true)
              retry()
            }}
          >
            <RefreshCw size={16} />
          </button>
        }
      >
        <div className="ib-tools">
          <select
            aria-label="筛选待办项目"
            value={filter}
            onChange={(e) => change(e.target.value, 0)}
          >
            <option value="*">全部项目</option>
            {Object.entries(cfg.projects).map(([key, name]) => (
              <option key={key} value={key}>
                {name} · {key}
              </option>
            ))}
          </select>
          <small>本地记录 · 不限创建日期</small>
        </div>
        {error ? (
          <div className="empty" role="alert">
            {error}
            <button className="link" onClick={retry}>
              重试
            </button>
          </div>
        ) : !data ? (
          <div className="empty">
            <Spin />
          </div>
        ) : !data.total ? (
          <div className="empty ib-empty">
            <CheckCheck size={32} />
            <strong>没有待处理的记录</strong>
            <span>需要你继续的草稿、工作流和通知会出现在这里。</span>
          </div>
        ) : (
          <>
            <div className="ib-summary" role="status">
              <strong>{data.total} 条待办</strong>
              <span>涉及 {data.issues} 个事项</span>
              {!!data.attention && <span>{data.attention} 条审批或通知</span>}
            </div>
            <div className="ib-list">
              {data.entries.map((entry) => (
                <PendingEntry key={entry.source + entry.id} entry={entry} cfg={cfg} />
              ))}
            </div>
            {data.total > size && (
              <div className="ib-pages">
                <button
                  className="icon"
                  aria-label="上页待办"
                  disabled={!offset}
                  onClick={() => change(filter, offset - size)}
                >
                  <ChevronLeft size={16} />
                </button>
                {offset / size + 1} / {Math.ceil(data.total / size)}
                <button
                  className="icon"
                  aria-label="下页待办"
                  disabled={offset + size >= data.total}
                  onClick={() => change(filter, offset + size)}
                >
                  <ChevronRight size={16} />
                </button>
              </div>
            )}
            <p className="ib-note">
              时间按 {cfg.timezone}{' '}
              显示。每次运行列出一个当前步骤。打开记录只会查看进度，不会批准、发送或调用模型。
            </p>
          </>
        )}
      </Drawer>
    </>
  )
}

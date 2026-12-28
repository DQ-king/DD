import { useState, useId, useMemo } from 'react'
import DeskSeal from './DeskSeal'
import dayjs from 'dayjs'
import {
  ArrowUp,
  Sparkles,
  Layers,
  CircleCheckBig,
  CircleDashed,
  CircleDotDashed,
} from 'lucide-react'
import { dateOf, type Run, type Fact, type Config } from './client'
import { labels, type Category } from './Issues'

function Spark({ values }: { values: number[] }) {
  const id = 'shade' + useId().replace(/:/g, '')
  const max = Math.max(1, ...values)
  const y = values.map((n) => 35 - (29 * n) / max)
  const step = 108 / (y.length - 1)
  let d = 'M0 ' + y[0]
  for (let i = 1; i < y.length; i++) {
    const mid = (i - 0.5) * step
    d += ' C' + mid + ' ' + y[i - 1] + ' ' + mid + ' ' + y[i] + ' ' + i * step + ' ' + y[i]
  }
  return (
    <svg viewBox="0 0 109 44" className="spark" aria-hidden>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop stopColor="currentColor" stopOpacity=".22" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path fill={'url(#' + id + ')'} d={d + ' L108 44 L0 44Z'} />
      <path fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" d={d} />
    </svg>
  )
}
const icons = { all: Layers, todo: CircleDashed, doing: CircleDotDashed, done: CircleCheckBig }
export function Overview({
  items,
  run,
  cfg,
  category,
  change,
  ask,
  board,
  updated = false,
}: {
  updated?: boolean
  board?: { tools: React.ReactNode; summary: React.ReactNode }
  items: Fact[]
  run?: Pick<Run, 'input' | 'cutoff' | 'complete'>
  cfg: Config
  category: Category
  change: (c: Category) => void
  ask?: (text: string) => void
}) {
  const [draft, setDraft] = useState('')
  const hour = new Date().getHours()
  const greet =
    hour < 5
      ? '夜深了'
      : hour < 11
        ? '早上好'
        : hour < 14
          ? '中午好'
          : hour < 18
            ? '下午好'
            : '晚上好'
  const stamps = useMemo(
    () => items.map((i) => dateOf((updated && i.updated_at) || i.created_at, cfg.timezone)),
    [items, cfg.timezone, updated],
  )
  const count = stamps.filter((stamp) => stamp === cfg.today).length
  const high = items.filter((i) => i.rank === 'high' && i.category !== 'done').length
  const today =
    run &&
    dateOf(run.cutoff, cfg.timezone) === cfg.today &&
    run.input.through >= cfg.today &&
    run.input.from <= cfg.today
  const end = run ? dayjs(run.input.through) : dayjs(cfg.today)
  const len = run ? Math.min(7, end.diff(dayjs(run.input.from), 'day') + 1) : 7
  const days = Array.from({ length: len }, (_, i) =>
    end.subtract(len - i - 1, 'day').format('YYYY-MM-DD'),
  )
  return (
    <>
      <section className="hero">
        <DeskSeal />
        <div className="welcome">
          <h1>
            {greet}，{cfg.operator}
          </h1>
          {board ? (
            board.summary
          ) : !run ? (
            <p>从{cfg.project_name}开始，查询你关注的 Jira 事项。</p>
          ) : (
            <p>
              {!run.complete ? '已核实' : today ? '今天新增' : '本次查询共'}{' '}
              <strong>{today && run.complete ? count : items.length}</strong> 个事项，
              <span className="follow">
                {high ? (
                  <>
                    <strong>{high}</strong> 个高优先级事项待跟进
                  </>
                ) : run.complete ? (
                  '暂无高优先级事项待跟进'
                ) : (
                  '本次查询尚不完整'
                )}
              </span>
            </p>
          )}
          {board ? (
            board.tools
          ) : (
            <form
              className="prompt"
              onSubmit={(e) => {
                e.preventDefault()
                ask?.(draft.trim())
                setDraft('')
              }}
            >
              <Sparkles size={20} fill="#e4dfff" />
              <input
                value={draft}
                maxLength={260}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="问 Seal，帮我梳理今天的工作…"
                aria-label="问 Seal"
              />
              <button aria-label="发送问题">
                <ArrowUp size={19} strokeWidth={2.3} />
              </button>
            </form>
          )}
        </div>
      </section>
      <section className="stats" aria-label="本次查询统计">
        {(Object.keys(icons) as Category[]).map((status) => {
          const Icon = icons[status]
          const counts = new Map<string, number>()
          let num = 0
          items.forEach((item, i) => {
            if (status === 'all' || item.category === status) {
              num++
              counts.set(stamps[i], (counts.get(stamps[i]) || 0) + 1)
            }
          })
          const values = days.map((day) => counts.get(day) || 0)
          return (
            <button
              key={status}
              className={
                'paper stat ' + status + (category === status && status !== 'all' ? ' picked' : '')
              }
              aria-pressed={status === category}
              onClick={() => change(status === category ? 'all' : status)}
              title={
                labels[status] +
                (updated ? '，按更新日统计' : '，按创建日统计') +
                '，趋势显示所选范围的最后 ' +
                len +
                ' 天\n' +
                days.map((d, i) => d + '  ' + values[i] + ' 项').join('\n')
              }
            >
              <span className="stat-label">
                <i>
                  <Icon size={18} strokeWidth={2.2} />
                </i>
                {labels[status]}
              </span>
              <b>{run ? num : '—'}</b>
              {len > 1 && run && <Spark values={values} />}
            </button>
          )
        })}
      </section>
    </>
  )
}

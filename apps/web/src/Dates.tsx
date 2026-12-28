import { useState } from 'react'
import { Modal } from 'antd'
import { CalendarDays, ChevronDown } from 'lucide-react'
import dayjs from 'dayjs'
import type { Config, Range } from './client'
import './dates.css'

export function recentDates(today: string, days: number, minimum = '1970-01-01'): Range {
  const from = dayjs(today)
    .subtract(days - 1, 'day')
    .format('YYYY-MM-DD')
  return { from: from < minimum ? minimum : from, through: today }
}

export function dateProblem({ from, through }: Range, today: string, minimum = '1970-01-01') {
  if (
    ![from, through].every(
      (d) => /^\d{4}-\d{2}-\d{2}$/.test(d) && dayjs(d).format('YYYY-MM-DD') === d,
    )
  )
    return '请填写完整的开始日期和结束日期'
  if (from < minimum) return '开始日期不能早于 ' + minimum
  if (through < from) return '结束日期不能早于开始日期'
  if (through > today) return '结束日期不能晚于今天'
  if (dayjs(through).diff(dayjs(from), 'day') > 365) return '单次查询最多 366 天'
  return ''
}

export function dateLabel({ from, through }: Range) {
  if (from === through) return from
  return from + ' 至 ' + (from.slice(0, 4) === through.slice(0, 4) ? through.slice(5) : through)
}

export function savedRange(today: string, fix = false): Range | undefined {
  const params = new URLSearchParams(location.search)
  const prefix = fix ? 'fix' : 'board'
  const r = {
    from: params.get(prefix + 'From') || '',
    through: params.get(prefix + 'Through') || '',
  }
  if (!dateProblem(r, today)) return r
}

function rememberRange(range: Range | undefined, fix: boolean, unlimited: boolean) {
  const url = new URL(location.href)
  const prefix = fix ? 'fix' : 'board'
  if (fix) {
    if (unlimited) url.searchParams.set('fixDays', '0')
    else url.searchParams.delete('fixDays')
  }
  if (range) {
    url.searchParams.set(prefix + 'From', range.from)
    url.searchParams.set(prefix + 'Through', range.through)
  } else {
    url.searchParams.delete(prefix + 'From')
    url.searchParams.delete(prefix + 'Through')
  }
  history.replaceState(history.state, '', url)
}

export function withBoardDates(path: string) {
  const source = new URLSearchParams(location.search)
  const target = new URL(path, location.origin)
  for (const key of ['boardFrom', 'boardThrough', 'fixFrom', 'fixThrough']) {
    const value = source.get(key)
    if (value && /^\d{4}-\d{2}-\d{2}$/.test(value)) target.searchParams.set(key, value)
  }
  if (source.get('fixDays') === '0') target.searchParams.set('fixDays', '0')
  if (source.get('board') === 'fix') target.searchParams.set('board', 'fix')
  return target.pathname + target.search
}

export function DateFields({
  cfg,
  range,
  change,
  minimum,
  fix = false,
  inherit,
}: {
  cfg: Config
  range: Range
  change: (r: Range) => void
  minimum?: string
  fix?: boolean
  inherit?: Range
}) {
  return (
    <>
      <div className="form-title">
        {fix ? '更新日期' : '创建日期'} <span className="muted">含起止日 · {cfg.timezone}</span>
      </div>
      <div className="date-presets">
        {(fix ? [7, 30, 90, 365] : [1, 3, 7, 30]).map((n) => {
          const value = recentDates(cfg.today, n, minimum)
          const selected =
            range.from === value.from &&
            range.through === value.through &&
            dayjs(cfg.today).diff(dayjs(value.from), 'day') === n - 1
          return (
            <button
              type="button"
              key={n}
              className={'btn ' + (selected ? 'selected' : '')}
              aria-pressed={selected}
              onClick={() => change(value)}
            >
              {n === 1 ? '今天' : '近 ' + n + ' 天'}
            </button>
          )
        })}
      </div>
      <div className="dates">
        <input
          type="date"
          min={minimum || '1970-01-01'}
          max={cfg.today}
          aria-label="开始日期"
          value={range.from}
          onChange={(e) => change({ ...range, from: e.target.value })}
        />
        至
        <input
          type="date"
          min={minimum || '1970-01-01'}
          max={cfg.today}
          aria-label="结束日期"
          value={range.through}
          onChange={(e) => change({ ...range, through: e.target.value })}
        />
      </div>
      {inherit && (range.from !== inherit.from || range.through !== inherit.through) && (
        <button type="button" className="link" onClick={() => change(inherit)}>
          沿用工作台日期 · {dateLabel(inherit)}
        </button>
      )}
    </>
  )
}

export function BoardDates({
  cfg,
  fix,
  range,
  all,
  apply,
  disabled,
}: {
  cfg: Config
  fix: boolean
  range?: Range
  all: boolean
  apply: (r?: Range, all?: boolean) => void
  disabled: boolean
}) {
  const [open, show] = useState(false)
  const defaults = recentDates(cfg.today, fix ? 90 : 3)
  const [draft, setDraft] = useState(range || defaults)
  const error = dateProblem(draft, cfg.today)
  const label = fix ? 'Fix 更新时间' : 'Jira 创建日期'
  function save(value?: Range, unlimited = false) {
    const next =
      value?.from === defaults.from && value.through === defaults.through ? undefined : value
    rememberRange(next, fix, unlimited)
    apply(next, unlimited)
    show(false)
  }
  return (
    <>
      <button
        className="btn board-dates"
        aria-label={'选择 ' + label}
        disabled={disabled}
        onClick={() => {
          setDraft(range || defaults)
          show(true)
        }}
      >
        <CalendarDays size={15} />
        {range ? dateLabel(range) : all ? '全部时间' : fix ? '近 90 天' : '近 3 天'}
        <ChevronDown size={14} />
      </button>
      <Modal
        open={open}
        title={'选择 ' + label}
        onCancel={() => show(false)}
        footer={null}
        width={470}
      >
        <div className="form">
          <DateFields cfg={cfg} range={draft} change={setDraft} fix={fix} />
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          <div className="actions date-actions">
            <button className="link" onClick={() => save(undefined, fix)}>
              {fix ? '全部时间' : '恢复近 3 天'}
            </button>
            <button className="btn" onClick={() => show(false)}>
              取消
            </button>
            <button className="btn primary" disabled={!!error} onClick={() => save(draft)}>
              应用日期
            </button>
          </div>
        </div>
      </Modal>
    </>
  )
}

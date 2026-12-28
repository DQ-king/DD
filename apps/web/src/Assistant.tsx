import { useState, useEffect, useRef } from 'react'
import { Drawer, Select } from 'antd'
import { ArrowUp, ChevronRight } from 'lucide-react'
import {
  client,
  reason,
  type Config,
  type Item,
  type Ask,
  type Answer,
  type Run,
  active,
  dateOf,
  states,
} from './client'

type Turn = { q: string; source: string; data?: Answer; error?: string }
function describe(r: Run, cfg: Config) {
  const year = cfg.today.slice(0, 4)
  const compact = r.input.from.startsWith(year) && r.input.through.startsWith(year)
  const label =
    r.input.issue_key ||
    (compact
      ? r.input.from.slice(5) + ' 至 ' + r.input.through.slice(5)
      : r.input.from + ' 至 ' + r.input.through)
  return [
    label,
    r.counts.distinct + ' 项',
    dateOf(
      r.cutoff,
      cfg.timezone,
      r.cutoff.startsWith(year) ? 'MM-DD HH:mm:ss' : 'YYYY-MM-DD HH:mm:ss',
    ),
    r.complete ? '' : states[r.status],
  ]
    .filter(Boolean)
    .join(' · ')
}
export function Assistant({
  cfg,
  run: initial,
  runs,
  chooseProject,
  onProject,
  start,
  close,
  detail,
  query,
}: {
  cfg: Config
  run?: Run
  runs: Run[]
  chooseProject: boolean
  onProject: (key: string) => void
  start: string
  close: () => void
  detail: (item: Item) => void
  query: () => void
}) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [snapshot, pick] = useState('')
  const run = chooseProject
    ? undefined
    : snapshot
      ? runs.find((r) => r.run_id === snapshot)
      : initial
  const [busy, setBusy] = useState(false)
  const [text, setText] = useState(start)
  const [model, setModel] = useState<Ask['model']>('auto')
  const modelNames: Record<string, string> = { ...cfg.model_names, auto: '自动路由' }
  const once = useRef(false)
  const input = useRef<HTMLInputElement>(null)
  const end = useRef<HTMLDivElement>(null)
  const ready = !!run && !active(run)
  async function send(prompt: string) {
    const q = prompt.trim()
    if (!run || !ready || !q || busy) return
    const source = describe(run, cfg)
    // The send button becomes disabled. Keep keyboard focus inside the drawer.
    if (document.activeElement?.closest('.chat')) input.current?.focus({ preventScroll: true })
    setBusy(true)
    setText('')
    try {
      const request: Ask = { question: q, model }
      const plan = await client.preflight(request)
      if (plan.external.length) {
        const ok = window.confirm(
          [
            '发送本次问题原文以识别意图？',
            ...plan.external,
            '仅在临时故障时按顺序尝试备用模型。请确认问题不含敏感信息。',
          ].join('\n'),
        )
        if (!ok) {
          setText(q)
          return
        }
        request.confirmed_revision = plan.revision
      }
      const data = await client.ask(run.run_id, request)
      setTurns((t) => [...t, { q, source, data }])
    } catch (e) {
      setTurns((t) => [...t, { q, source, error: reason(e) }])
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    if (!once.current && ready) {
      once.current = true
      if (start) void send(start)
    }
  }, [ready])
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest' })
  }, [turns, busy])
  return (
    <Drawer
      open
      width={475}
      title="Seal 助手"
      onClose={close}
      rootClassName="chat"
      extra={
        !chooseProject && (
          <Select
            aria-label="分析方式"
            variant="filled"
            disabled={busy}
            value={model}
            options={['auto', ...cfg.models].map((value) => ({ value, label: modelNames[value] }))}
            onChange={setModel}
          />
        )
      }
    >
      {chooseProject ? (
        <div className="messages">
          <img src="/seal.svg" alt="" width={44} />
          <h2>想了解哪个项目？</h2>
          <p className="muted">
            问答一次使用一个项目的查询快照。选择项目后，可以核对时间范围或重新查询 Jira。
          </p>
          <div className="ask-projects">
            {Object.entries(cfg.projects).map(([key, name]) => (
              <button key={key} onClick={() => onProject(key)}>
                <span>
                  {name} · {key}
                </span>
                <ChevronRight size={16} />
              </button>
            ))}
          </div>
        </div>
      ) : (
        <>
          {cfg.jira_home && (
            <section className="ask-scope" aria-label="问答范围">
              <div>
                <strong>
                  {cfg.project_name} · {cfg.project}
                </strong>
                <button className="link" disabled={busy} onClick={query}>
                  新建查询
                </button>
              </div>
              {run && (
                <>
                  <select
                    aria-label="选择问答快照"
                    value={run.run_id}
                    disabled={busy}
                    onChange={(e) => pick(e.target.value)}
                  >
                    {runs.map((r) => (
                      <option
                        key={r.run_id}
                        value={r.run_id}
                        disabled={active(r) && r.run_id !== initial?.run_id}
                      >
                        {describe(r, cfg)}
                      </option>
                    ))}
                  </select>
                  <small>
                    {run.input.issue_key
                      ? '仅此一项 · ' + run.input.issue_key
                      : [
                          run.input.assignees?.map((id) => cfg.people[id] || id).join('、') ||
                            '全部已配置成员',
                          run.input.kinds?.map((id) => cfg.kinds[id] || id).join('、') ||
                            '全部授权类型',
                        ].join(' · ')}
                    {!run.complete && !active(run) && ' · 快照不完整'}
                  </small>
                </>
              )}
            </section>
          )}
          <div className="messages">
            <img src="/seal.svg" alt="" width={44} />
            <h2>今天想了解什么？</h2>
            {!run ? (
              cfg.jira_home ? (
                <p className="muted">
                  这个项目还没有台账快照。点击「新建查询」，选择日期和成员后即可分析。
                </p>
              ) : (
                <button className="link" onClick={query}>
                  先查询 Jira，开始分析
                </button>
              )
            ) : (
              <>
                <p className="muted">
                  根据 {run.input.from} 至 {run.input.through}{' '}
                  的台账回答，每个问题独立分析。页面筛选不影响问答范围。
                </p>
                <div className="suggestions">
                  {[
                    '有哪些高优先级事项？',
                    '汇总项目进展',
                    '今天新增了什么？',
                    '哪些缺陷需要关注？',
                  ].map((q) => (
                    <button key={q} disabled={!ready || busy} onClick={() => void send(q)}>
                      {q}
                    </button>
                  ))}
                </div>
              </>
            )}
            {turns.map(({ q, source, data, error }, i) => (
              <div key={i}>
                <div className="bubble">{q}</div>
                {error && (
                  <p className="error">
                    {error}{' '}
                    <button className="link" onClick={() => setText(q)}>
                      重新编辑
                    </button>
                  </p>
                )}
                {data && (
                  <div className="reply">
                    <small>Seal · {modelNames[data.model] || data.model}</small>
                    {cfg.jira_home && <small className="ask-citation">{source}</small>}
                    <details className="decision-log">
                      <summary>路由依据 · v{data.revision}</summary>
                      {data.route?.map((entry, index) => (
                        <div key={index}>{entry}</div>
                      ))}
                    </details>
                    <p>{data.answer}</p>
                    {data.evidence.map((i) => (
                      <button key={i.case_id} onClick={() => detail(i)}>
                        <span>
                          {i.key} · {i.status} · {i.assignee}
                          <br />
                          {i.title}
                        </span>
                        <ChevronRight size={16} />
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {(busy || active(run)) && <p>正在读取事项…</p>}
            <div ref={end} />
          </div>
          {model !== 'local' && model !== 'auto' && (
            <small className="warning">
              将把问题原文发给 {modelNames[model!]} 识别意图，请勿输入敏感信息。
            </small>
          )}
          <form
            className="prompt"
            onSubmit={(e) => {
              e.preventDefault()
              void send(text)
            }}
          >
            <input
              ref={input}
              value={text}
              disabled={!run}
              aria-label="继续提问"
              onChange={(e) => setText(e.target.value)}
              placeholder="输入问题…"
              maxLength={260}
            />
            <button disabled={!ready || busy || !text.trim()} aria-label="发送">
              <ArrowUp size={18} />
            </button>
          </form>
        </>
      )}
    </Drawer>
  )
}

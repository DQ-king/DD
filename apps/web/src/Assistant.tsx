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
} from './client'

type Turn = { q: string; data?: Answer; error?: string }
export function Assistant({
  cfg,
  run,
  start,
  close,
  detail,
  query,
}: {
  cfg: Config
  run?: Run
  start: string
  close: () => void
  detail: (item: Item) => void
  query: () => void
}) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [busy, setBusy] = useState(false)
  const [text, setText] = useState(start)
  const [model, setModel] = useState<Ask['model']>('auto')
  const modelNames: Record<string, string> = { ...cfg.model_names, auto: '自动路由' }
  const once = useRef(false)
  const end = useRef<HTMLDivElement>(null)
  const ready = !!run && !active(run)
  async function send(prompt: string) {
    const q = prompt.trim()
    if (!run || !ready || !q || busy) return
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
      setTurns((t) => [...t, { q, data }])
    } catch (e) {
      setTurns((t) => [...t, { q, error: reason(e) }])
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
        <Select
          aria-label="分析方式"
          variant="filled"
          disabled={busy}
          value={model}
          options={['auto', ...cfg.models].map((value) => ({ value, label: modelNames[value] }))}
          onChange={setModel}
        />
      }
    >
      <div className="messages">
        <img src="/seal.svg" alt="" width={44} />
        <h2>今天想了解什么？</h2>
        {cfg.jira_home && (
          <p className="muted">
            当前台账 · {cfg.project_name} · {cfg.project}
            {run?.input.issue_key && ' · ' + run.input.issue_key}
          </p>
        )}
        {!run ? (
          <button className="link" onClick={query}>
            先查询 Jira，开始分析
          </button>
        ) : (
          <>
            <p className="muted">
              根据 {run.input.from} 至 {run.input.through}{' '}
              的查询结果回答，每个问题独立分析。可以按姓名或事项编号提问。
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
        {turns.map(({ q, data, error }, i) => (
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
          value={text}
          aria-label="继续提问"
          onChange={(e) => setText(e.target.value)}
          placeholder="输入问题…"
          maxLength={260}
        />
        <button disabled={!ready || busy || !text.trim()} aria-label="发送">
          <ArrowUp size={18} />
        </button>
      </form>
    </Drawer>
  )
}

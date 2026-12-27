import { useState, useEffect, useRef } from 'react'
import { Drawer, Modal, Spin } from 'antd'
import {
  Play,
  Plus,
  ChevronRight,
  History,
  ArrowUpRight,
  Download,
  RotateCcw,
  X,
  Check,
  Terminal,
  BookOpenText,
  Cpu,
  ShieldCheck,
  Pause,
  SlidersHorizontal,
  Lightbulb,
} from 'lucide-react'
import {
  client,
  reason,
  dateOf,
  type Config,
  type Options,
  type Trial,
  type TrialHead,
  type Sample,
  type TrialRequest,
  type Score,
} from './client'
import './evaluation.css'

const states = {
  QUEUED: '排队中',
  RUNNING: '运行中',
  SUCCEEDED: '已完成',
  PARTIAL: '部分失败',
  CANCELLED: '已取消',
  UNKNOWN: '结果未知',
  STOPPED: '已停止',
}
const running = (row?: TrialHead) => row?.status === 'RUNNING' || row?.status === 'QUEUED'
const money = (cost: number | null) =>
  cost === null
    ? '—'
    : cost === 0
      ? '¥0'
      : cost < 0.000001
        ? '< ¥0.000001'
        : '¥' + Number(cost.toFixed(6))
function delay(n?: number | null) {
  if (n == null) return '—'
  if (n < 0.01) return '< 0.01 ms'
  if (n >= 1000) return (n / 1000).toFixed(2) + ' s'
  return Number(n.toFixed(2)) + ' ms'
}
function download(run: Trial, labels: Options['labels']) {
  const a = document.createElement('a')
  const url = URL.createObjectURL(
    new Blob([JSON.stringify({ labels, ...run }, null, 2)], { type: 'application/json' }),
  )
  a.href = url
  a.download = 'Seal-' + run.project + '-' + run.id.slice(0, 8) + '.json'
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
type Candidate = Options['candidates'][number]
function ModelBadge({ model }: { model: Candidate }) {
  const Icon = model.id === 'local' ? Terminal : model.id === 'lexicon' ? BookOpenText : Cpu
  return (
    <span className={'ev-symbol ' + model.provider + (model.id === 'lexicon' ? ' lexicon' : '')}>
      <Icon size={17} />
    </span>
  )
}

function MetricRow({ score }: { score: Score }) {
  const m = score.model
  return (
    <tr>
      <td>
        <div className="ev-person">
          <ModelBadge model={m} />
          <span>
            <b>{m.name}</b>
            <small>{m.model}</small>
          </span>
        </div>
      </td>
      <td>
        <div className="ev-meter">
          <span>
            <i style={{ width: (score.accuracy ?? 0) + '%' }} />
          </span>
          <b>{score.accuracy === null ? '—' : score.accuracy + '%'}</b>
        </div>
      </td>
      <td data-label="命中 / 已处理">
        {score.correct} / {score.attempted}
      </td>
      <td data-label="异常">{score.failed}</td>
      <td data-label="P50 延迟">{delay(score.p50)}</td>
      <td data-label="P95 延迟">{delay(score.p95)}</td>
      <td data-label="Token 入 / 出">
        {score.input_tokens == null ? '—' : score.input_tokens + ' / ' + score.output_tokens}
      </td>
      <td data-label="估算费用">{money(score.cost)}</td>
    </tr>
  )
}

function Report({ run, labels }: { run: Trial; labels: Options['labels'] }) {
  const [mode, filter] = useState('all')
  const [index, open] = useState<number>()
  const active = running(run)
  const detail = (i: number, id: string) =>
    run.results.find((r) => r.index === i && r.model_id === id)
  const diffs = run.samples.map((q, i) => {
    const outcomes = run.scores.map((s) => detail(i, s.model.id))
    return {
      q,
      i,
      outcomes,
      fail: outcomes.some((o) => o && (o.error || o.actual !== q.expected)),
      diff: new Set(outcomes.map((o) => o?.actual || o?.error).filter(Boolean)).size > 1,
    }
  })
  const rows = diffs.filter((r) => mode === 'all' || (mode === 'missed' ? r.fail : r.diff))
  const hits = run.scores.filter((s) => s.accuracy != null).map((s) => s.correct)
  const top = Math.max(...hits)
  const best = run.scores.filter((s) => s.correct === top)
  const summary =
    run.status === 'SUCCEEDED'
      ? best.length === 1
        ? best[0].model.name + ' 命中 ' + top + ' / ' + run.samples.length + ' 条样本。'
        : '本次最高命中数为 ' + top + '，有 ' + best.length + ' 个候选并列。'
      : ''
  return (
    <>
      <section className="ev-box">
        <div className="ev-title">
          <h2>对比结果</h2>
          <span className={'ev-status ' + run.status}>{states[run.status]}</span>
          <small>
            {run.finished} / {run.total} 项
          </small>
        </div>
        {active && <progress value={run.finished} max={run.total} />}
        {run.reason && <p className="ev-problem">{run.reason}</p>}
        <div className="ev-scroll">
          <table className="ev-metrics">
            <thead>
              <tr>
                {[
                  '模型',
                  '准确率',
                  '命中 / 已处理',
                  '异常',
                  'P50 延迟',
                  'P95 延迟',
                  'Token 入 / 出',
                  '估算费用',
                ].map((title) => (
                  <th key={title}>{title}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {run.scores.map((score) => (
                <MetricRow key={score.model.id} score={score} />
              ))}
            </tbody>
          </table>
        </div>
        {summary && (
          <div className="ev-insight">
            <Lightbulb size={17} />
            <span>
              {summary} {diffs.filter((r) => r.fail).length} 条样本存在误判。
              {run.scores.every((s) => s.model.provider === 'local')
                ? '本次仅比较本地规则，未调用外部模型。'
                : '成绩仅适用于这组意图样本。'}
            </span>
          </div>
        )}
      </section>
      <section className="ev-box">
        <div className="ev-title">
          <h2>逐条对照</h2>
          <div className="ev-modes">
            {[
              ['all', '全部', diffs.length],
              ['diff', '有分歧', diffs.filter((r) => r.diff).length],
              ['missed', '未命中', diffs.filter((r) => r.fail).length],
            ].map(([k, title, count]) => (
              <button key={k} aria-pressed={mode === k} onClick={() => filter(String(k))}>
                {title} {count}
              </button>
            ))}
          </div>
        </div>
        <div className="ev-scroll">
          <table className="ev-details">
            <thead>
              <tr>
                <th>问题</th>
                <th>期望意图</th>
                {run.scores.map((s) => (
                  <th key={s.model.id}>{s.model.name}</th>
                ))}
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map(({ q, i, outcomes }) => (
                <tr key={i} onClick={() => open(i)}>
                  <td>
                    <button>{q.question}</button>
                  </td>
                  <td data-label="期望意图">{labels[q.expected]}</td>
                  {outcomes.map((o, n) => (
                    <td key={n} data-label={run.scores[n].model.name}>
                      {!o ? (
                        '—'
                      ) : (
                        <span className={'ev-result ' + (o.actual === q.expected ? 'ok' : 'bad')}>
                          {o.actual === q.expected ? <Check size={15} /> : <X size={14} />}
                          {o.actual ? labels[o.actual] : '异常'}
                        </span>
                      )}
                    </td>
                  ))}
                  <td>
                    <ChevronRight size={15} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!rows.length && <p className="ev-none">当前筛选下没有样本</p>}
      </section>
      <small className="ev-foot">
        延迟按有效分类统计。异常包含失败与跳过，均计入未命中。破折号表示待完成、缺少用量或未配置单价。
      </small>
      <Drawer title="样本明细" width={435} open={index != null} onClose={() => open(undefined)}>
        {index !== undefined && (
          <>
            <h2>{run.samples[index].question}</h2>
            <p className="muted">期望意图 · {labels[run.samples[index].expected]}</p>
            {run.scores.map(({ model: m }) => {
              const o = detail(index, m.id)
              return (
                <section key={m.id} className="ev-item">
                  <div className="ev-person">
                    <ModelBadge model={m} />
                    <b>{m.name}</b>
                  </div>
                  <p>{o?.actual ? '识别为「' + labels[o.actual] + '」' : o?.error || '暂无结果'}</p>
                  <small>
                    {m.model} · {delay(o?.duration_ms)} · 输入 {o?.input_tokens ?? '—'} / 输出{' '}
                    {o?.output_tokens ?? '—'} Token
                  </small>
                </section>
              )
            })}
            <p className="muted">
              配置 v{run.revision} · {run.version} · {run.id.slice(0, 8)}
            </p>
          </>
        )}
      </Drawer>
    </>
  )
}

export default function Evaluation({ cfg, configure }: { cfg: Config; configure: () => void }) {
  const [opts, load] = useState<Options>()
  const [history, list] = useState<TrialHead[]>([])
  const [historyOpen, showHistory] = useState(false)
  const [trial, show] = useState<Trial>()
  const [samples, setSamples] = useState<Sample[]>([])
  const [checked, select] = useState(['local', 'lexicon'])
  const [editing, edit] = useState(false)
  const [confirmation, confirm] = useState(false)
  const [text, error] = useState('')
  const [busy, setBusy] = useState(false)
  const receipt = useRef<{ key: string; body: string } | undefined>(undefined)
  const active = running(trial)
  const stamp = (s: string) => dateOf(s, cfg.timezone, 'MM-DD HH:mm')
  useEffect(() => {
    let disposed = false
    Promise.all([client.evalOptions(), client.trials()])
      .then(async ([opt, rows]) => {
        const current = rows.length ? await client.trial(rows[0].id) : undefined
        if (!disposed) {
          load(opt)
          list(rows)
          setSamples(opt.samples)
          show(current)
        }
      })
      .catch((e) => !disposed && error(reason(e)))
    return () => {
      disposed = true
    }
  }, [])
  useEffect(() => {
    if (!active || !trial) return
    let stopped = false
    let timer: number
    const id = trial.id
    const refresh = async () => {
      try {
        const row = await client.trial(id)
        if (stopped) return
        error('')
        show(row)
        if (!running(row)) {
          list(await client.trials())
          return
        }
      } catch (e) {
        if (!stopped) error(reason(e))
      }
      if (!stopped) timer = window.setTimeout(refresh, 850)
    }
    timer = window.setTimeout(refresh, 480)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [active, trial?.id])
  const candidates = opts?.candidates.filter((c) => checked.includes(c.id) && !c.reason) || []
  const external = candidates.filter((c) => c.provider !== 'local')
  const invalid =
    samples.some((s) => !s.question.trim()) ||
    new Set(samples.map((s) => s.question.trim().toLowerCase())).size !== samples.length
  function toggle(id: string) {
    select(checked.includes(id) ? checked.filter((k) => k !== id) : [...checked, id])
  }
  function prepare(reuse?: Trial) {
    error('')
    show(undefined)
    if (opts) {
      setSamples(reuse ? reuse.samples : opts.samples)
      select(
        reuse
          ? reuse.scores
              .map((s) => s.model.id)
              .filter((k) => opts.candidates.some((c) => c.id === k && !c.reason))
          : ['local', 'lexicon'],
      )
    }
    window.scrollTo(0, 0)
  }
  async function execute() {
    if (!opts || busy || active) return
    error('')
    setBusy(true)
    try {
      const body: TrialRequest = {
        samples,
        models: candidates.map((c) => c.id),
        revision: opts.revision,
        confirmed: Object.fromEntries(external.map((c) => [c.id, c.provider + '/' + c.model])),
      }
      const json = JSON.stringify(body)
      if (receipt.current?.body !== json) receipt.current = { body: json, key: crypto.randomUUID() }
      const row = await client.evaluate(body, receipt.current.key)
      receipt.current = undefined
      show(row)
      list((old) => [row, ...old.filter((h) => h.id !== row.id)].slice(0, 30))
      window.scrollTo(0, 0)
    } catch (e) {
      error(reason(e))
    } finally {
      confirm(false)
      setBusy(false)
    }
  }
  async function viewTrial(id: string) {
    try {
      error('')
      show(await client.trial(id))
      showHistory(false)
    } catch (e) {
      error(reason(e))
    }
  }
  async function stop() {
    if (!trial) return
    try {
      setBusy(true)
      show(await client.cancelTrial(trial.id))
      list(await client.trials())
    } catch (e) {
      error(reason(e))
    } finally {
      setBusy(false)
    }
  }
  if (!opts)
    return (
      <div className="empty">
        {text ? (
          <>
            <p>{text}</p>
            <button className="btn" onClick={() => location.reload()}>
              重新加载
            </button>
          </>
        ) : (
          <Spin />
        )}
      </div>
    )
  const names = opts.labels
  const pageTitle = trial ? '评测报告' : '新建评测'
  return (
    <div className="evaluation">
      <div className="ev-heading">
        <div>
          <div className="ev-crumb">
            {cfg.project_name} <ChevronRight size={14} /> 事项意图识别
          </div>
          <h1>{pageTitle}</h1>
        </div>
        <div className="ev-buttons">
          <button className="btn" disabled={active || busy} onClick={() => showHistory(true)}>
            <History size={16} />
            评测记录
          </button>
          {trial ? (
            <>
              {active ? (
                <button className="btn" disabled={busy} onClick={stop}>
                  <Pause size={16} />
                  停止评测
                </button>
              ) : (
                <>
                  <button className="btn" onClick={() => download(trial, names)}>
                    <Download size={16} />
                    导出
                  </button>
                  <button className="btn ev-dark" onClick={() => prepare()}>
                    <Plus size={16} />
                    新建评测
                  </button>
                </>
              )}
            </>
          ) : (
            <button
              className="btn ev-dark"
              disabled={busy || invalid || !candidates.length}
              onClick={() => (external.length ? confirm(true) : void execute())}
            >
              <Play size={14} fill="currentColor" />
              开始评测
            </button>
          )}
        </div>
      </div>
      {text && (
        <div className="ev-problem" role="alert">
          {text}
        </div>
      )}
      {trial ? (
        <>
          <div className="ev-info">
            <span>
              {stamp(trial.created)}　·　{trial.samples.length} 条样本　·　{trial.models.length}{' '}
              个候选　·　配置 v{trial.revision}
            </span>
            {!active && (
              <button className="link" onClick={() => prepare(trial)}>
                <RotateCcw size={14} />
                复用这组样本
              </button>
            )}
          </div>
          <Report key={trial.id} run={trial} labels={names} />
        </>
      ) : (
        <>
          <p className="ev-lead">
            用同一组问题对比识别准确率、延迟与费用。各模型独立作答，评测期间不切换备用模型。
          </p>
          <div className="ev-layout">
            <div>
              <section className="ev-box ev-candidates">
                <div className="ev-title">
                  <h2>选择模型</h2>
                  <small>已选 {candidates.length} / 4</small>
                </div>
                {opts.candidates.map((c) => {
                  const picked = checked.includes(c.id) && !c.reason
                  return (
                    <button
                      key={c.id}
                      aria-pressed={picked}
                      className="ev-choice"
                      disabled={!!c.reason || (!picked && candidates.length >= 4)}
                      onClick={() => toggle(c.id)}
                    >
                      <ModelBadge model={c} />
                      <span>
                        <b>{c.name}</b>
                        <small>{c.reason || c.model}</small>
                      </span>
                      {c.reason ? (
                        <span className="ev-locked">未就绪</span>
                      ) : (
                        <i>{picked && <Check size={13} strokeWidth={3} />}</i>
                      )}
                    </button>
                  )
                })}
                <button className="ev-configure" onClick={configure}>
                  <SlidersHorizontal size={15} />
                  管理模型与计价
                  <ArrowUpRight size={14} />
                </button>
              </section>
              <section className="ev-hint">
                <ShieldCheck size={19} />
                <div>
                  <b>{external.length ? '待确认外部调用' : '仅在本地运行'}</b>
                  <p>
                    {external.length
                      ? '最多发送 ' +
                        external.length * samples.length +
                        ' 次样本请求，可能产生费用。'
                      : '扩展词表是一套实验规则。两套本地规则均不消耗模型 Token。'}{' '}
                    不读取 Jira 内容，不自动修改路由。
                  </p>
                </div>
              </section>
            </div>
            <section className="ev-box ev-suite">
              <div className="ev-title">
                <h2>测试样本</h2>
                <small>{samples.length} 条</small>
                <button className="btn" onClick={() => edit(true)}>
                  编辑样本
                </button>
              </div>
              <div className="ev-examples">
                {samples.map((q, i) => (
                  <div key={i}>
                    <small>{String(i + 1).padStart(2, '0')}</small>
                    <span>{q.question}</span>
                    <span className="ev-label">{names[q.expected]}</span>
                  </div>
                ))}
              </div>
            </section>
          </div>
          {invalid && <p className="ev-problem">请先补全问题并去除重复样本。</p>}
        </>
      )}
      <Drawer
        width={580}
        title="编辑样本"
        open={editing}
        onClose={() => edit(false)}
        extra={
          <button className="link" onClick={() => setSamples(opts.samples)}>
            恢复内置样本
          </button>
        }
        footer={
          <div className="ev-buttons">
            <button
              className="btn"
              disabled={samples.length >= 20}
              onClick={() => setSamples([{ question: '', expected: 'overview' }, ...samples])}
            >
              <Plus size={14} />
              新增问题
            </button>
            <button className="btn ev-dark" onClick={() => edit(false)}>
              完成编辑
            </button>
          </div>
        }
      >
        <p className="ev-lead">
          每条问题标注一个期望意图，最多 20
          条。开始后会将样本保存在项目评测记录中。请使用脱敏短句，勿填写账号、代码和密钥。
        </p>
        {samples.map((q, i) => (
          <div className="ev-edit" key={i}>
            <input
              aria-label={'问题 ' + (i + 1)}
              value={q.question}
              maxLength={180}
              placeholder="输入脱敏问题"
              onChange={(e) =>
                setSamples(
                  samples.map((s, n) => (n === i ? { ...s, question: e.target.value } : s)),
                )
              }
            />
            <select
              aria-label={'意图 ' + (i + 1)}
              value={q.expected}
              onChange={(e) =>
                setSamples(
                  samples.map((s, n) =>
                    n === i ? { ...s, expected: e.target.value as Sample['expected'] } : s,
                  ),
                )
              }
            >
              {Object.entries(names).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <button
              className="icon"
              aria-label={'移除样本 ' + (i + 1)}
              disabled={samples.length === 1}
              onClick={() => setSamples(samples.filter((_, n) => n !== i))}
            >
              <X size={15} />
            </button>
          </div>
        ))}
      </Drawer>
      <Drawer width={410} title="评测记录" open={historyOpen} onClose={() => showHistory(false)}>
        <p className="muted">{cfg.project_name} · 最近 30 次</p>
        {!history.length && <div className="empty">还没有评测记录</div>}
        {history.map((h) => (
          <button key={h.id} className="ev-history" onClick={() => void viewTrial(h.id)}>
            <b>
              {stamp(h.created)} · {states[h.status]}
            </b>
            <span>{h.models.join(' / ')}</span>
            <small>
              已处理 {h.finished} / {h.total} 项
            </small>
          </button>
        ))}
      </Drawer>
      <Modal
        title="确认评测范围"
        open={confirmation}
        onCancel={() => confirm(false)}
        onOk={execute}
        okText="确认发送并评测"
        cancelText="取消"
        confirmLoading={busy}
      >
        <p>
          将向下列模型逐条发送当前 {samples.length} 条问题原文，共计最多{' '}
          {samples.length * external.length} 次调用。请先核对内容和费用，不包含期望标签或 Jira
          事项。
        </p>
        {external.map((m) => (
          <div key={m.id} className="ev-item">
            {m.name} · {m.provider} / {m.model}
          </div>
        ))}
      </Modal>
    </div>
  )
}

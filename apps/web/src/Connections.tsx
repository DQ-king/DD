import { useEffect, useRef, useState } from 'react'
import { Drawer, Modal, Spin } from 'antd'
import {
  ArrowUpRight,
  Check,
  ChevronRight,
  CircleCheck,
  CircleDashed,
  Copy,
  Download,
  History,
  Pause,
  Play,
  RefreshCw,
  Sparkles,
  ShieldCheck,
  Unplug,
  XCircle,
} from 'lucide-react'
import {
  client,
  dateOf,
  reason,
  type Config,
  type ConnectionOverview,
  type Connection,
  type CheckResult,
} from './client'
import './connections.css'

type Id = Connection['id']
type Configure = (section: 'projects' | 'models' | 'people') => void
const groups: { title: string; ids: Id[] }[] = [
  { title: '业务系统', ids: ['jira', 'gitlab', 'feishu'] },
  { title: '模型服务', ids: ['openai_gpt', 'gemini', 'DSH', 'kimi'] },
]
const verdict = {
  RUNNING: '检测中',
  VERIFIED: '通过',
  DENIED: '权限受限',
  UNAVAILABLE: '不可用',
  UNCONFIRMED: '未确认',
  UNKNOWN: '结果未知',
}
const labels: Record<Id, string> = {
  jira: 'Jira',
  gitlab: 'GitLab',
  feishu: '飞书',
  openai_gpt: 'OpenAI',
  gemini: 'Gemini',
  DSH: 'DSH',
  kimi: 'Kimi',
}
function Mark({ id }: { id: Id }) {
  const art = {
    jira: (
      <g fill="#1868ea">
        <path d="M11 3h16a2 2 0 0 1 2 2v16c-4.6 0-7-2.8-7-7v-4h-4c-4.1 0-7-2.7-7-7Z" />
        <path
          d="M6 10h13a2 2 0 0 1 2 2v13c-4.5 0-7-2.6-7-7v-1h-1c-4.3 0-7-2.8-7-7Z"
          opacity=".84"
        />
        <path d="M2 18h9a2 2 0 0 1 2 2v9C7 29 2 24 2 18Z" opacity=".68" />
      </g>
    ),
    gitlab: (
      <>
        <path
          d="M2 16 6 4q.7-1.8 1.6.2L11 12h10l3.4-7.8q.9-2 1.6-.2l4 12q1 4-2.2 6L16 30 4.2 22Q1 20 2 16"
          fill="#e64425"
        />
        <path d="M2 16q-1 4 2.2 6L16 30l11.8-8Q31 20 30 16l-9-4-5 18-5-18Z" fill="#fc7434" />
        <path d="m4 21 12 9 12-9-12 6Z" fill="#ffb526" />
      </>
    ),
    feishu: (
      <>
        <path d="M2 8 14 3q4-1 6 2l5 7-8 5Z" fill="#3fc8ab" />
        <path d="m3 9 11 6q4 2 6 5l4 7H13Q9 27 8 23Z" fill="#2573e7" />
        <path d="M30 6 11 18q-3 2-2 6l3 4L30 11Z" fill="#33b5f1" />
      </>
    ),
    openai_gpt: (
      <g
        transform="translate(16,16)"
        stroke="#1c2029"
        fill="none"
        strokeWidth="2.1"
        strokeLinejoin="round"
      >
        {[0, 60, 120, 180, 240, 300].map((a) => (
          <path
            key={a}
            transform={'rotate(' + a + ')'}
            d="M-4 2.3v-9.4a7 7 0 0 1 13-1.8l1.3 2.3L4-2.3 0-4.6 -4-2.3"
          />
        ))}
      </g>
    ),
    gemini: (
      <>
        <defs>
          <linearGradient id="seal-gemini" x1="0" y1="1" x2="1" y2="0">
            <stop stopColor="#147cef" />
            <stop offset=".56" stopColor="#8571ed" />
            <stop offset="1" stopColor="#e16ea4" />
          </linearGradient>
        </defs>
        <path
          d="M16 1C17.4 10.2 21.8 14.6 31 16C21.8 17.4 17.4 21.8 16 31C14.6 21.8 10.2 17.4 1 16C10.2 14.6 14.6 10.2 16 1Z"
          fill="url(#seal-gemini)"
        />
      </>
    ),
    DSH: (
      <path
        d="M2 11c3-3 7-2 11 2l8 7q4-2 4-7-4 1-5-3 5-1 7 1 1-3 4-4 2 5-3 7 0 11-11 11C10 25 5 18 2 11m6 1q2 8 10 9l-6-7Z"
        fill="#3867ed"
        fillRule="evenodd"
      />
    ),
    kimi: (
      <>
        <path fill="#171b24" d="M5 5h5v9L20 5h7L15 16l12 11h-7l-10-9v9H5Z" />
        <path d="M23 3h6v6h-6Z" fill="#5b64ff" />
      </>
    ),
  }
  return (
    <span className={'co-mark ' + id} aria-hidden>
      <svg viewBox="0 0 32 32" width="26" height="26">
        {art[id]}
      </svg>
    </span>
  )
}

function ready(c: Connection) {
  return !c.paused && c.fields.every((f) => f.ok) && c.targets.some((t) => !t.blocked)
}
function state(c: Connection) {
  if (c.paused) return '已暂停'
  if (c.fields.some((f) => !f.ok)) return '待配置'
  return ready(c) ? '可检测' : '受限'
}
function Report({ row, zone, old = false }: { row: CheckResult; zone: string; old?: boolean }) {
  return (
    <div className={'co-report ' + row.status}>
      <div>
        <b>{verdict[row.status]}</b> {old && <small>历史配置</small>}
        <time>
          {dateOf(row.created, zone, 'MM-DD HH:mm:ss')}{' '}
          {row.duration_ms != null && ' · ' + row.duration_ms + ' ms'}
        </time>
      </div>
      <p>{row.message}</p>
    </div>
  )
}
function template(c: Connection, auth: string) {
  let fields = [...c.fields, ...(c.workflow_fields || [])]
  if (c.id === 'jira') {
    fields = fields
      .filter((f) => f.key !== 'SEAL_JIRA_ACCOUNT' && f.key !== 'SEAL_ALLOWED_JIRA_PROJECTS')
      .map((f) =>
        f.key === 'SEAL_JIRA_AUTH_MODE'
          ? { ...f, example: auth }
          : f.key === 'SEAL_JIRA_TOKEN'
            ? { ...f, hint: auth === 'bearer' ? 'Data Center PAT' : 'Jira Cloud API Token' }
            : f,
      )
    if (auth === 'basic')
      fields.push({ key: 'SEAL_JIRA_ACCOUNT', hint: 'Jira Cloud 登录邮箱', ok: false, example: '' })
    if (c.fields.some((f) => f.key === 'SEAL_ALLOWED_JIRA_PROJECTS'))
      fields.push({
        key: 'SEAL_ALLOWED_JIRA_PROJECTS',
        hint: '允许访问的项目键',
        ok: false,
        example: '["FEL2WD"]',
      })
  }
  return [
    '# ' + c.name + ' · 仅供参考，请合并到服务端 .env 并替换示例，勿提交版本库。',
    ...fields.map((f) => '# ' + f.hint + '\n' + f.key + '=' + f.example),
  ].join('\n')
}
function download(c: Connection, auth: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([template(c, auth) + '\n'], { type: 'text/plain' }))
  a.download = 'seal-' + c.id + '.env.example'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 500)
}

function Manage({
  cfg,
  c,
  overview,
  local,
  configure,
  close,
  refresh,
}: {
  cfg: Config
  c: Connection
  local: (tab: string) => void
  overview: ConnectionOverview
  configure: Configure
  close: () => void
  refresh: () => Promise<void>
}) {
  const [name, choose] = useState(c.targets.find((t) => !t.blocked)?.name || c.targets[0].name)
  const [question, ask] = useState<'toggle' | 'check'>()
  const [busy, setBusy] = useState(false)
  const [warning, warn] = useState('')
  const [copied, copy] = useState(false)
  const [auth, setAuth] = useState(
    c.fields.find((f) => f.key === 'SEAL_JIRA_AUTH_MODE')?.example || 'basic',
  )
  const [fallback, show] = useState(false)
  const pending = useRef<{ stamp: string; key: string } | undefined>(undefined)
  const preset = c.fields.find(
    (f) => f.key === 'SEAL_JIRA_URL' || f.key === 'SEAL_GITLAB_URL',
  )?.example
  const selection = c.targets.find((t) => t.name === name) || c.targets[0]
  const label = selection.label || selection.name
  const missing = c.fields.filter((f) => !f.ok).length
  const prior = overview.history.find(
    (r) => r.snapshot === c.snapshot && r.target === selection.name,
  )
  const model = groups[1].ids.includes(c.id)
  const block = c.paused
    ? '所有项目已暂停此连接'
    : missing
      ? '请先补齐 ' + missing + ' 项服务端配置'
      : selection.blocked
  const display =
    c.id === 'jira'
      ? '暂停后所有项目停止新的真实查询，已有台账与模拟数据仍可查看。'
      : model
        ? '暂停后，所有项目的问答、路由和评测都将跳过该供应商。'
        : '暂停后，所有项目无法发起该服务的外部检测。'
  async function submit() {
    if (busy) return
    setBusy(true)
    warn('')
    try {
      if (question === 'toggle') {
        const { catalog } = await client.settings()
        if (catalog.revision !== overview.revision)
          throw new Error('配置已变更，请关闭面板并刷新配置。')
        const paused = catalog.paused_connections || []
        catalog.paused_connections = c.paused ? paused.filter((x) => x !== c.id) : [...paused, c.id]
        await client.save(catalog)
        location.reload()
        return
      }
      const stamp = c.snapshot + selection.name
      if (pending.current?.stamp !== stamp) pending.current = { stamp, key: crypto.randomUUID() }
      await client.checkConnection(
        c.id,
        { target: selection.name, snapshot: c.snapshot, confirmed: true },
        pending.current.key,
      )
      pending.current = undefined
      await refresh()
    } catch (e) {
      warn(reason(e))
    } finally {
      setBusy(false)
      ask(undefined)
    }
  }
  const links: ['people' | 'projects' | 'models', string][] = model
    ? [
        ['models', '管理模型'],
        ['projects', '项目授权'],
      ]
    : c.id === 'feishu'
      ? [['people', '人员映射']]
      : [['projects', '项目配置']]
  return (
    <Drawer
      className="connection-drawer"
      open
      width={495}
      title={
        <div className="co-line">
          <Mark id={c.id} />
          {c.name}
          <span className="co-pill">{state(c)}</span>
        </div>
      }
      onClose={close}
      closable={!busy}
      maskClosable={!busy}
      keyboard={!busy}
      footer={
        <div className="co-line co-foot">
          <button className="co-link" disabled={busy} onClick={() => ask('toggle')}>
            {c.paused ? <Play size={14} /> : <Pause size={14} />}
            {c.paused ? '恢复连接' : '暂停连接'}
          </button>
          <button
            className="btn co-primary"
            disabled={!!block || busy || prior?.status === 'RUNNING'}
            onClick={() => ask('check')}
          >
            <Unplug size={15} />
            {busy ? '处理中…' : '测试连接'}
          </button>
        </div>
      }
    >
      <section className="co-section">
        <h3>检测范围</h3>
        <p>{c.action}</p>
        <div className="co-scope">
          <span>服务地址</span>
          <b>{c.host || (preset ? preset.replace('https://', '') + ' · 预设' : '待填写')}</b>
          <span>检测目标</span>
          {c.targets.length === 1 ? (
            <b>{label}</b>
          ) : (
            <select
              value={selection.name}
              aria-label="检测目标"
              onChange={(e) => {
                choose(e.target.value)
                warn('')
              }}
            >
              {c.targets.map((t) => (
                <option key={t.name} value={t.name}>
                  {t.label || t.name}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="co-line">
          {links.map(([key, title]) => (
            <button
              className="co-link"
              key={key}
              onClick={() => {
                close()
                configure(key)
              }}
            >
              {title}
              <ArrowUpRight size={14} />
            </button>
          ))}
        </div>
        {prior && <Report row={prior} zone={cfg.timezone} />}
        {block && (
          <div className="co-note">
            <CircleDashed size={16} />
            <span>
              {block}
              {selection.blocked && block !== selection.blocked && !c.paused
                ? '。' + selection.blocked
                : ''}
            </span>
          </div>
        )}
        {warning && (
          <div role="alert" className="co-note co-warn">
            {warning}
          </div>
        )}
      </section>
      <section className="co-section">
        <div className="co-line co-between">
          <h3>服务端配置</h3>
          <small>
            已就绪 {c.fields.length - missing} / {c.fields.length}
          </small>
        </div>
        {cfg.local_config ? (
          <button
            className="btn local-edit"
            onClick={() => {
              close()
              local(c.id)
            }}
          >
            {model ? '配置 API Key 与模型' : '编辑本机连接'}
            <ArrowUpRight size={15} />
          </button>
        ) : (
          <p>
            在 Seal 后端的 .env 或密钥服务中配置，重启后刷新。模板只含字段和示例，不含当前凭据。
          </p>
        )}
        {model && (
          <p>
            SEAL_MODEL_ENABLED
            是全局开关。读取模型目录不需要项目授权，发送问题和事项内容前仍会检查项目权限。
          </p>
        )}
        <div className="co-fields">
          {c.fields.map((f) => (
            <div key={f.key} className="co-line">
              {f.ok ? <CircleCheck className="co-green" size={16} /> : <CircleDashed size={16} />}
              <div>
                <code>{f.key}</code>
                <small>{f.hint}</small>
              </div>
              <span>{f.ok ? '就绪' : '待配置'}</span>
            </div>
          ))}
        </div>
        {!!c.workflow_fields?.length && (
          <>
            <h3>工作流通知 · 可选</h3>
            <p>
              仅英国 POF
              的真实模式可发送。需单独开启通知，逐次审批并确认接收群。测试连接只验证应用身份。
            </p>
            <div className="co-fields">
              {c.workflow_fields.map((f) => (
                <div key={f.key} className="co-line">
                  {f.ok ? (
                    <CircleCheck className="co-green" size={16} />
                  ) : (
                    <CircleDashed size={16} />
                  )}
                  <div>
                    <code>{f.key}</code>
                    <small>{f.hint}</small>
                  </div>
                  <span>{f.ok ? '就绪' : '待配置'}</span>
                </div>
              ))}
            </div>
          </>
        )}
        {c.id === 'jira' && (
          <label className="co-line co-between" style={{ marginBottom: 14 }}>
            <small>导出模板 · 不更改当前配置</small>
            <select
              aria-label="Jira 模板类型"
              value={auth}
              onChange={(e) => {
                setAuth(e.target.value)
                copy(false)
              }}
            >
              <option value="bearer">Data Center</option>
              <option value="basic">Cloud</option>
            </select>
          </label>
        )}
        <div className="co-line">
          <button
            className="btn"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(template(c, auth))
                copy(true)
              } catch {
                show(true)
              }
            }}
          >
            {copied ? <Check size={14} /> : <Copy size={14} />}
            {copied ? '已复制' : '复制模板'}
          </button>
          <button className="btn" onClick={() => download(c, auth)}>
            <Download size={14} />
            下载模板
          </button>
        </div>
        {fallback && (
          <textarea
            readOnly
            value={template(c, auth)}
            aria-label="手动复制模板"
            onFocus={(e) => e.target.select()}
          />
        )}
      </section>
      <Modal
        open={!!question}
        centered
        onCancel={() => ask(undefined)}
        onOk={submit}
        confirmLoading={busy}
        closable={!busy}
        maskClosable={!busy}
        keyboard={!busy}
        cancelButtonProps={{ disabled: busy }}
        cancelText="取消"
        title={
          question === 'check'
            ? '确认检测 ' + c.name
            : (c.paused ? '恢复' : '暂停') + ' ' + c.name + ' 连接'
        }
        okText={question === 'check' ? '确认检测' : c.paused ? '确认恢复' : '确认暂停'}
      >
        <div className="co-confirm">
          <p>全局连接 · 所有项目共用</p>
          {question === 'check' ? (
            <>
              <b>
                {c.host} / {label}
              </b>
              <p>{c.action}</p>
            </>
          ) : (
            <p>
              {c.paused ? '恢复后仍需满足原有的服务端授权和项目限制。不会自动发送请求。' : display}
            </p>
          )}
        </div>
      </Modal>
    </Drawer>
  )
}

export default function Connections({
  cfg,
  configure,
  local,
}: {
  cfg: Config
  configure: Configure
  local: (tab: string) => void
}) {
  const [data, load] = useState<ConnectionOverview>()
  const [current, open] = useState<Id>()
  const [history, browse] = useState(false)
  const [filter, narrow] = useState('')
  const [error, warn] = useState('')
  const [busy, setBusy] = useState(false)
  const [stamp, mark] = useState('')
  const [applied, notify] = useState(
    () => new URLSearchParams(location.search).get('applied') === '1',
  )
  useEffect(() => {
    if (!applied) return
    const url = new URL(location.href)
    url.searchParams.delete('applied')
    window.history.replaceState(null, '', url)
    const timer = window.setTimeout(() => notify(false), 6500)
    return () => window.clearTimeout(timer)
  }, [applied])
  const seq = useRef(0)
  async function refresh() {
    const index = ++seq.current
    setBusy(true)
    warn('')
    try {
      const payload = await client.connections()
      if (index === seq.current) {
        load(payload)
        mark(dateOf(new Date().toISOString(), cfg.timezone, 'HH:mm:ss'))
      }
    } catch (e) {
      if (index === seq.current) warn(reason(e))
    } finally {
      if (index === seq.current) setBusy(false)
    }
  }
  useEffect(() => {
    void refresh()
    return () => {
      seq.current++
    }
  }, [])
  const selected = data?.services.find((s) => s.id === current)
  const events = data?.history.filter((r) => !filter || r.service === filter) || []
  return (
    <div className="connections">
      <div className="co-top">
        <div>
          <small>
            工作台设置 <ChevronRight size={13} /> 全局连接
          </small>
          <h1>连接管理中心</h1>
        </div>
        <div className="co-line">
          <>
            <button className="btn" onClick={() => configure('projects')}>
              项目与仓库
            </button>
            <button className="btn" onClick={() => configure('people')}>
              FMS 人员
            </button>
          </>
          <button className="btn" onClick={() => browse(true)} disabled={!data}>
            <History size={16} />
            检测记录
          </button>
          <button
            className={cfg.local_config ? 'btn' : 'btn co-primary'}
            onClick={refresh}
            disabled={busy}
          >
            <RefreshCw size={15} />
            {busy ? '刷新中…' : '刷新配置'}
          </button>
          {cfg.local_config && (
            <button className="btn co-primary" onClick={() => local('workspace')}>
              本机配置
            </button>
          )}
        </div>
      </div>
      {new URLSearchParams(location.search).get('applied') === 'mismatch' && (
        <div className="co-note co-warn" role="alert">
          SEAL_MODEL_ENABLED 读回值与保存值不同，请检查启动终端中的同名环境变量。
        </div>
      )}
      {applied && (
        <div className="co-note" role="status">
          <CircleCheck size={16} />
          本机配置已重载。可直接测试连接，发送项目内容仍需项目授权。
        </div>
      )}
      <p className="co-lead">
        {cfg.local_config
          ? cfg.setup_required
            ? '首次使用请打开「本机配置」，设置口令并添加服务。'
            : '所有项目共用本机 .env 中的凭据。'
          : cfg.project === 'FEL2WD' && cfg.source === 'fixture'
            ? '演示环境 · 英国 POF 的 Jira 和 GitLab 地址已预填在配置模板中。'
            : '所有项目共用服务端的凭据。'}
        检测记录与暂停状态全局共享。测试连接前会请你确认。
      </p>
      {error && (
        <div className="co-note co-warn" role="alert">
          <XCircle size={16} />
          {error}
        </div>
      )}
      {!data && busy && (
        <div className="empty">
          <Spin />
        </div>
      )}
      {data && (
        <>
          {cfg.local_config && (
            <div className="co-global">
              <Sparkles size={18} />
              <div>
                <b>外部模型服务</b>
                <small>SEAL_MODEL_ENABLED · 所有供应商共用</small>
              </div>
              <span>
                {data.services.some((s) =>
                  s.fields.some((f) => f.key === 'SEAL_MODEL_ENABLED' && f.ok),
                )
                  ? '已开启'
                  : '已关闭'}
              </span>
              <button className="btn" onClick={() => local('workspace')}>
                设置开关
              </button>
            </div>
          )}
          {groups.map(({ title, ids }) => (
            <section className="co-group" key={title}>
              <div className="co-caption">
                <h2>{title}</h2>
                <span>配置状态</span>
                <span>最近检测</span>
                <span />
              </div>
              {ids.map((id) => {
                const c = data.services.find((c) => c.id === id)!
                const last = data.history.find((r) => r.snapshot === c.snapshot)
                return (
                  <button
                    key={id}
                    className="co-row"
                    aria-label={'管理 ' + c.name}
                    onClick={() => open(id)}
                  >
                    <span className="co-line">
                      <Mark id={id} />
                      <span>
                        <b>{c.name}</b>
                        <small>{c.description}</small>
                      </span>
                    </span>
                    <span className={'co-pill ' + (ready(c) ? 'ready' : c.paused ? 'paused' : '')}>
                      <i />
                      {state(c)}
                    </span>
                    <span className="co-last">
                      {last ? (
                        <>
                          <span className={'co-verdict ' + last.status}>
                            {verdict[last.status]}
                          </span>
                          <small>
                            {dateOf(last.created, cfg.timezone, 'MM-DD HH:mm')} · {last.target}
                          </small>
                        </>
                      ) : (
                        <span>未检测</span>
                      )}
                    </span>
                    <span className="co-more">
                      管理 <ChevronRight size={15} />
                    </span>
                  </button>
                )
              })}
            </section>
          ))}
          <div className="co-bottom">
            <span>
              <ShieldCheck size={16} />
              凭据保留在服务端，检测不写入业务数据
            </span>
            <span aria-live="polite">
              上次刷新 {stamp} · 配置 v{data.revision}
            </span>
          </div>
          {selected && (
            <Manage
              key={selected.id}
              cfg={cfg}
              c={selected}
              overview={data}
              local={local}
              configure={configure}
              close={() => open(undefined)}
              refresh={refresh}
            />
          )}
          <Drawer width={470} title="检测记录" open={history} onClose={() => browse(false)}>
            <div className="co-line co-between">
              <small>全部项目 · 最近 60 条</small>
              <select
                aria-label="筛选检测服务"
                value={filter}
                onChange={(e) => narrow(e.target.value)}
              >
                <option value="">全部服务</option>
                {data.services.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </div>
            {!events.length && (
              <div className="co-empty">
                <History size={28} />
                <b>暂无检测记录</b>
                <span>在服务的管理面板中发起检测，结果会保存在这里。</span>
              </div>
            )}
            {events.map((r) => (
              <section className="co-entry" key={r.id}>
                <div className="co-line">
                  <Mark id={r.service} />
                  <b>{labels[r.service]}</b>
                  <small>{r.target}</small>
                </div>
                <Report
                  row={r}
                  zone={cfg.timezone}
                  old={!data.services.some((s) => s.snapshot === r.snapshot)}
                />
              </section>
            ))}
          </Drawer>
        </>
      )}
    </div>
  )
}

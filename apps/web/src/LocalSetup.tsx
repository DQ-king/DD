import { useEffect, useState } from 'react'
import { Modal, Spin, Switch } from 'antd'
import {
  ArrowRight,
  Check,
  Database,
  FolderGit2,
  KeyRound,
  LockKeyhole,
  MessageCircle,
  Settings2,
  Sparkles,
} from 'lucide-react'
import { client, reason, type Config, type LocalView } from './client'
import './local.css'

const sections = [
  ['workspace', '工作台', Settings2],
  ['jira', 'Jira', Database],
  ['gitlab', 'GitLab', FolderGit2],
  ['feishu', '飞书', MessageCircle],
  ['openai_gpt', 'OpenAI', Sparkles],
  ['gemini', 'Gemini', Sparkles],
  ['kimi', 'Kimi', Sparkles],
  ['DSH', 'DSH', Sparkles],
] as const

const providers: Record<string, string> = {
  openai_gpt: 'openai',
  gemini: 'gemini',
  kimi: 'kimi',
  DSH: 'dsh',
}
const gitRepos = ['project-code/pof/fms', 'project-code/pof/fms/task_executor', 'project-hub/pof']
type Values = LocalView['values']

async function waitForService(
  previous: string,
  first: boolean,
  enabled: boolean,
  selectGemini: boolean,
) {
  for (let attempt = 0; attempt < 100; attempt++) {
    await new Promise((resolve) => setTimeout(resolve, 500))
    try {
      const response = await fetch('/api/v1/local', {
        cache: 'no-store',
        credentials: first ? 'omit' : 'same-origin',
        signal: AbortSignal.timeout(2500),
      })
      const next: LocalView | null = response.ok ? await response.json() : null
      if (response.status === 401 || (next && next.revision !== previous)) {
        const applied = next && next.values.model_enabled !== enabled ? 'mismatch' : '1'
        location.replace(
          '/?view=connections&applied=' + applied + (selectGemini ? '&setup=gemini' : ''),
        )
        return
      }
    } catch {
      /* The listener closes briefly during the local restart. */
    }
  }
  throw new Error('已保存。服务仍在重载，请稍后刷新或查看终端里的连接状态。')
}

export default function LocalSetup({
  initial,
  close,
  cfg,
}: {
  initial: string
  close: () => void
  cfg: Config
}) {
  const [tab, select] = useState(initial)
  const [info, load] = useState<LocalView>()
  const [draft, edit] = useState<Record<string, string | boolean>>({})
  const [clear, remove] = useState<string[]>([])
  const [error, warn] = useState('')
  const [busy, progress] = useState('')
  const [ids, found] = useState<string[]>([])
  const [fetching, fetchIds] = useState(false)
  useEffect(() => {
    const active = document.querySelector('.ls-frame nav button.chosen')
    if (active && window.innerWidth <= 660)
      active.scrollIntoView({ inline: 'nearest', block: 'nearest' })
  }, [tab])
  const [confirm, setConfirm] = useState('')
  useEffect(() => {
    client
      .local()
      .then(load)
      .catch((e) => warn(reason(e)))
  }, [])
  const fields = info?.values || {}
  const locked = (key: string) => !!info?.locked.includes(key)
  const saved = (key: string) => !!info?.saved.includes(key)
  const value = (key: string) => draft[key] ?? fields[key]

  function update(key: string, input: string | boolean) {
    edit((old) => ({ ...old, [key]: input }))
    warn('')
  }
  const changes: Values = {}
  for (const [key, input] of Object.entries(draft)) {
    if (clear.includes(key)) continue
    const before = fields[key]
    if (before === undefined && !input) continue
    const next = Array.isArray(before)
      ? [
          ...new Set(
            String(input)
              .split(/[,，\n]/)
              .map((v) => v.trim())
              .filter(Boolean),
          ),
        ]
      : input
    if (JSON.stringify(before) !== JSON.stringify(next)) changes[key] = next
  }
  const dirty = !!(Object.keys(changes).length || clear.length)
  function go(next: string) {
    select(next)
    found([])
    warn('')
  }
  function cancel() {
    if (!busy && (!dirty || window.confirm('放弃未保存的本机配置？'))) close()
  }
  async function save() {
    if (!info || busy) return
    if (!saved('access_key') && !draft.access_key) {
      go('workspace')
      warn('首次保存前，请设置工作台登录口令。')
      return
    }
    if (draft.access_key && draft.access_key !== confirm) {
      go('workspace')
      warn('两次输入的工作台口令不一致。')
      return
    }
    warn('')
    progress(
      value('pof_team') &&
        (!dirty || Object.keys(changes).some((k) => k.startsWith('pof_') || k === 'jira_token'))
        ? '正在核验 Jira 账号和项目…'
        : '正在保存…',
    )
    try {
      await client.saveLocal({ revision: info.revision, changes, clear })
      progress('已保存，正在重载本机服务…')
      edit({})
      setConfirm('')
      await waitForService(
        info.revision,
        !saved('access_key'),
        !!value('model_enabled'),
        !!changes.gemini_key && !!value('model_enabled') && !value('gemini_model'),
      )
    } catch (e) {
      warn(reason(e))
      progress('')
    }
  }
  async function getIds() {
    fetchIds(true)
    warn('')
    try {
      found(await client.modelIds(tab))
    } catch (e) {
      warn(reason(e))
    } finally {
      fetchIds(false)
    }
  }
  function field(key: string, label: string, placeholder = '', secret = false) {
    const list = Array.isArray(fields[key])
    const deleting = clear.includes(key)
    const initial = fields[key]
    const content = String(
      draft[key] ?? (Array.isArray(initial) ? initial.join('\n') : (initial ?? '')),
    )
    return (
      <div className="ls-field" key={key}>
        <label htmlFor={'ls-' + key}>
          {label}
          {locked(key) ? (
            <small>由环境变量管理</small>
          ) : (
            secret && saved(key) && <small>{deleting ? '待移除' : '已保存'}</small>
          )}
        </label>
        {list ? (
          <textarea
            id={'ls-' + key}
            rows={3}
            placeholder={placeholder}
            value={content}
            disabled={locked(key)}
            onChange={(e) => update(key, e.target.value)}
          />
        ) : (
          <div className="ls-line">
            <input
              id={'ls-' + key}
              type={secret ? 'password' : 'text'}
              disabled={locked(key) || deleting}
              value={deleting ? '' : content}
              placeholder={
                deleting ? '保存后移除' : secret && saved(key) ? '留空保留原值' : placeholder
              }
              autoComplete={secret ? 'new-password' : 'off'}
              spellCheck={false}
              onChange={(e) => update(key, e.target.value)}
            />
            {secret && saved(key) && key !== 'access_key' && !locked(key) && (
              <button
                className="ls-action"
                onClick={() => remove(deleting ? clear.filter((k) => k !== key) : [...clear, key])}
              >
                {deleting ? '撤销' : '移除'}
              </button>
            )}
          </div>
        )}
      </div>
    )
  }
  function toggle(key: string, label: string, detail: string) {
    return (
      <div className="ls-toggle">
        <div>
          <strong>{label}</strong>
          <p>
            {locked(key)
              ? '启动环境中的 SEAL_' +
                key.toUpperCase() +
                ' 覆盖了 .env。请在启动终端取消该变量后重启。'
              : detail}
          </p>
        </div>
        <Switch
          aria-label={label}
          checked={!!value(key)}
          disabled={locked(key)}
          onChange={(on) => update(key, on)}
        />
      </div>
    )
  }
  const provider = providers[tab]
  const title = sections.find(([id]) => id === tab)?.[1]
  const first = cfg.setup_required
  const keyName = provider + '_key'
  return (
    <Modal
      className="local-setup"
      width={826}
      centered
      open
      maskClosable={false}
      onCancel={cancel}
      closable={!busy}
      footer={null}
      title={
        <div className="ls-title">
          <img src="/seal.svg" width="30" alt="" />
          本机配置
        </div>
      }
    >
      <div className="ls-frame">
        <nav aria-label="本机服务">
          {sections.map(([id, label, Icon], index) => (
            <div key={id}>
              {(index === 1 || index === 4) && (
                <small>{index === 1 ? '业务连接' : '模型供应商'}</small>
              )}
              <button
                className={tab === id ? 'chosen' : ''}
                disabled={!!busy || fetching}
                onClick={() => go(id)}
              >
                <Icon size={16} />
                {label}
                {saved(
                  (
                    {
                      workspace: 'access_key',
                      jira: 'jira_token',
                      gitlab: 'gitlab_token',
                      feishu: 'feishu_app_secret',
                    } as Record<string, string>
                  )[id] || providers[id] + '_key',
                ) && <Check size={13} />}
              </button>
            </div>
          ))}
        </nav>
        <fieldset key={tab} disabled={!!busy || fetching} className="ls-content">
          {!info ? (
            !error && <Spin />
          ) : (
            <>
              <h2>{tab === 'workspace' ? '本机工作台' : title}</h2>
              {tab === 'workspace' && (
                <>
                  <p>
                    登录用户名 <b>seal</b>。
                    {first ? '首次保存后，用下方口令登录。' : '修改口令后需要重新登录。'}
                  </p>
                  {field('access_key', '工作台口令', '至少 16 位英文、数字或符号', true)}
                  {(!saved('access_key') || draft.access_key) && (
                    <div className="ls-field">
                      <label htmlFor="ls-confirm">确认口令</label>
                      <input
                        id="ls-confirm"
                        type="password"
                        autoComplete="new-password"
                        value={confirm}
                        onChange={(e) => setConfirm(e.target.value)}
                      />
                    </div>
                  )}
                  {toggle(
                    'model_enabled',
                    '启用模型服务',
                    'SEAL_MODEL_ENABLED · 全局开关。可先检查凭据，发送项目内容另需项目授权。',
                  )}
                  <div className="ls-next">
                    <button onClick={() => go('jira')}>
                      配置 Jira <ArrowRight size={14} />
                    </button>
                    <button onClick={() => go('openai_gpt')}>
                      添加模型凭据 <ArrowRight size={14} />
                    </button>
                  </div>
                </>
              )}
              {tab === 'jira' && (
                <>
                  <p>{info.jira_site} · 所有项目共用一份凭据</p>
                  {info.notice && <p className="ls-warning">{info.notice}</p>}
                  {info.managed_jira ? (
                    <p>当前 Jira 项目与用户范围由 .env 管理。</p>
                  ) : (
                    toggle(
                      'pof_team',
                      '英国 POF 团队接入',
                      '启用项目工作台，额外核验 FEL2WD 权限和试点事项类型。',
                    )
                  )}
                  {!info.managed_jira &&
                    !value('pof_team') &&
                    toggle(
                      'jira_board',
                      '启用 Jira 项目工作台',
                      '读取 FMS 组成员，按项目建立真实 Jira 台账，无需开通英国 POF 试点。',
                    )}
                  {field(
                    'jira_token',
                    info.managed_jira ? 'Jira Token' : 'Jira Data Center PAT',
                    '输入个人访问令牌',
                    true,
                  )}
                  {toggle(
                    'jira_write_enabled',
                    '允许英国 POF 手动写入 Jira',
                    '仅 FEL2WD 与关联的 FMS Bugfix。每次先预览，再由你确认写入。启用前请核对 Jira 账号与权限。',
                  )}
                  {info.jira_limited || info.managed_jira ? (
                    <>
                      {field(
                        'allowed_jira_projects',
                        'Jira 项目白名单（每行一个项目键）',
                        'FEL2WD',
                      )}
                      <p>工作台只查询已保存且获授权的项目。显式空白名单会限制访问。</p>
                    </>
                  ) : (
                    <p>工作台和工作流使用已登记的项目键，仍受 Jira 账号权限限制。</p>
                  )}
                  {!info.managed_jira && !!value('pof_team') && (
                    <>
                      {field(
                        'pof_types',
                        '指定事项类型 ID（可选）',
                        '每行一个，留空自动识别缺陷、任务和需求',
                      )}
                      {!!value('pof_team') &&
                        toggle(
                          'pof_verify',
                          '启动时核验事项采集',
                          '启动或修改 Jira 配置后按已选成员查询两轮、核对去重，并为一条未完成事项起草本地跟进记录。',
                        )}
                      <p>工作台默认显示全部项目近 3 天的事项，只统计各项目已选成员负责的事项。</p>
                    </>
                  )}
                </>
              )}
              {tab === 'gitlab' && (
                <>
                  <div className="ls-line">
                    <p>工作项直接使用代码仓库，文档仓用于归档。</p>
                    <button
                      className="ls-action"
                      disabled={locked('gitlab_url') || locked('allowed_gitlab_projects')}
                      onClick={() => {
                        update('gitlab_url', 'https://fde.westwell.cc')
                        update('allowed_gitlab_projects', gitRepos.join('\n'))
                      }}
                    >
                      填入 POF 预设
                    </button>
                  </div>
                  {field('gitlab_url', 'GitLab 服务地址', 'https://fde.westwell.cc')}
                  {field('gitlab_token', '访问令牌', '需要 read_api 权限', true)}
                  {field(
                    'allowed_gitlab_projects',
                    '允许访问的仓库（每行一个）',
                    gitRepos.join('\n'),
                  )}
                  <p>项目中登记的仓库也需在上方名单内。修改地址时请更换令牌。</p>
                </>
              )}
              {tab === 'feishu' && (
                <>
                  <p>使用飞书自建应用。在连接管理中心可单独验证应用身份。</p>
                  {field('feishu_app_id', 'App ID', '输入应用 ID', true)}
                  {field('feishu_app_secret', 'App Secret', '输入应用密钥', true)}
                  {toggle(
                    'feishu_send_enabled',
                    '允许工作流发送通知',
                    '每次发送仍需审批和确认目标群。',
                  )}
                  {!!value('feishu_send_enabled') && (
                    <>
                      {field('feishu_chat_name', '目标群名称')}
                      {field('feishu_chat_id', '目标群 chat_id', 'oc_…')}
                      {field(
                        'allowed_feishu_chats',
                        '允许发送的群 ID（每行一个）',
                        '需包含目标群 ID',
                      )}
                    </>
                  )}
                </>
              )}
              {provider && (
                <>
                  <p>
                    {provider === 'openai'
                      ? 'Responses API · api.openai.com'
                      : provider === 'gemini'
                        ? 'Google Gemini Developer API'
                        : '兼容 OpenAI Chat Completions 的服务'}{' '}
                    · 所有项目共用该供应商凭据
                  </p>
                  {toggle(
                    'model_enabled',
                    '启用模型服务',
                    'SEAL_MODEL_ENABLED · 对所有项目与供应商生效。',
                  )}
                  {(provider === 'dsh' || provider === 'kimi') &&
                    field(provider + '_url', '服务地址', 'https://…/v1')}
                  {provider === 'dsh' && (
                    <div className="ls-line">
                      <label>
                        <input
                          type="checkbox"
                          checked={!!value('dsh_allow_loopback')}
                          disabled={locked('dsh_allow_loopback')}
                          onChange={(e) => update('dsh_allow_loopback', e.target.checked)}
                        />{' '}
                        允许本机 HTTP 服务
                      </label>
                      <button
                        className="ls-action"
                        disabled={locked('dsh_url') || locked('dsh_allow_loopback')}
                        onClick={() => {
                          update('dsh_url', 'http://127.0.0.1:8822/v1')
                          update('dsh_allow_loopback', true)
                        }}
                      >
                        使用本机 8822
                      </button>
                    </div>
                  )}
                  {field(keyName, 'API Key', '粘贴 ' + title + ' 的 API Key', true)}
                  {provider === 'gemini' && (
                    <p>
                      <a
                        className="ls-action"
                        href="https://aistudio.google.com/apikey"
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        在 Google AI Studio 获取 API Key ↗
                      </a>{' '}
                      · 密钥只发送至 generativelanguage.googleapis.com。
                    </p>
                  )}
                  {field(
                    provider + '_model',
                    '默认模型 ID',
                    provider === 'gemini'
                      ? '可先留空，保存密钥后从 Google 读取模型'
                      : '按供应商提供的模型 ID 填写',
                  )}
                  {saved(keyName) && (
                    <div className="ls-line">
                      <button
                        className="ls-action"
                        disabled={
                          !!changes[keyName] ||
                          clear.includes(keyName) ||
                          !!changes[provider + '_url'] ||
                          !fields.model_enabled ||
                          !value('model_enabled') ||
                          fetching
                        }
                        onClick={getIds}
                      >
                        {fetching ? '读取中…' : '从已保存的服务获取模型'}
                      </button>
                      {ids.length > 0 && (
                        <select
                          value=""
                          aria-label="选择默认模型"
                          disabled={locked(provider + '_model')}
                          onChange={(e) => update(provider + '_model', e.target.value)}
                        >
                          <option disabled value="">
                            选择模型 · {ids.length}
                          </option>
                          {ids.map((id) => (
                            <option key={id}>{id}</option>
                          ))}
                        </select>
                      )}
                    </div>
                  )}
                  {field(
                    provider + '_models',
                    '其他允许的模型 ID（可选）',
                    '每行一个，保存后可在「模型管理」选择',
                  )}
                  <p>
                    {provider === 'gemini' && '请选择支持文本和 JSON 输出的 Gemini 型号。'}
                    已保存的模型档案可在「模型管理」切换
                    ID，再到「模型路由」指定任务的首选与备用模型。
                  </p>
                </>
              )}
            </>
          )}
        </fieldset>
      </div>
      {error && (
        <div className="ls-warning" role="alert">
          {error}
        </div>
      )}
      <div className="ls-footer">
        <small>
          <LockKeyhole size={14} />
          {busy || '凭据以明文保存在本机 .env，保存后自动重载。'}
        </small>
        <button className="btn" onClick={cancel} disabled={!!busy}>
          取消
        </button>
        <button
          className="btn primary"
          onClick={save}
          disabled={!!busy || fetching || !info || (!dirty && !info.notice)}
        >
          <KeyRound size={15} />
          {!dirty && info?.notice ? '重新连接' : '保存并应用'}
        </button>
      </div>
    </Modal>
  )
}

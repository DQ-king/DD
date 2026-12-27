import { useEffect, useState } from 'react'
import FmsPicker from './FmsPicker'
import { Modal, Spin, Switch } from 'antd'
import {
  Waypoints,
  Users,
  FolderKanban,
  Boxes,
  ArrowDown,
  ArrowUp,
  Plus,
  X,
  Check,
  LockKeyhole,
  FlaskConical,
  ChevronRight,
  ShieldCheck,
} from 'lucide-react'
import {
  client,
  reason,
  type Config,
  type Member,
  type Project,
  type Catalog,
  type Directory,
  type Decision,
  type Profile,
} from './client'

const tabs = [
  ['routes', '模型路由', Waypoints],
  ['models', '模型管理', Boxes],
  ['projects', '项目管理', FolderKanban],
  ['people', '人员管理', Users],
] as const
type Tab = (typeof tabs)[number][0]
const roles: Member['role'][] = ['协调人', '研发项目经理', 'FDE', '产品经理', '测试', '其他']
const vendor = {
  openai_gpt: 'OpenAI',
  gemini: 'Google · Gemini',
  DSH: 'DSH',
  kimi: 'Kimi · Moonshot',
}
const options = (pairs: Record<string, string>) =>
  Object.entries(pairs).map(([key, label]) => (
    <option key={key} value={key}>
      {label}
    </option>
  ))
function replaceAt<T>(items: T[], i: number, value: T) {
  return items.map((v, n) => (n === i ? value : v))
}

function Routes({
  initialTask,
  info,
  data,
  set,
  project,
  edit,
}: {
  initialTask: string
  info: Directory
  data: Catalog
  set: (d: Catalog) => void
  project: Project
  edit: (tab: Tab) => void
}) {
  const [task, choose] = useState(initialTask)
  const [global, all] = useState(false)
  const [fault, simulateFault] = useState(false)
  const [connected, simulateReady] = useState(false)
  const [decision, show] = useState<Decision>()
  const [error, warn] = useState('')
  const scope = global ? '*' : project.key
  const selected = data.rules.find((r) => r.task === task && r.project === scope)
  const models: Record<string, string> = Object.fromEntries([
    ...data.profiles.map((p) => [p.id, p.name]),
    ['local', '本地分析'],
  ])
  const parent = task.startsWith('jira.') ? 'jira.ask' : task
  const inherited = (global ? ['*'] : [project.key, '*'])
    .flatMap((k) =>
      [task, parent].map((t) => data.rules.find((r) => r.project === k && r.task === t)),
    )
    .find(Boolean)
  const order = selected?.order || inherited?.order || ['local']
  const fixed = Boolean(info.fixed[task])
  const live = info.live.includes(task)
  function update(list?: string[]) {
    const rules = data.rules.filter((r) => r.task !== task || r.project !== scope)
    if (list) rules.push({ project: scope, task, order: list })
    set({ ...data, rules })
  }
  function move(i: number, to: number) {
    const list = order.slice()
    list.splice(to, 0, ...list.splice(i, 1))
    update(list)
  }
  useEffect(() => {
    let stopped = false
    warn('')
    show(undefined)
    const timer = window.setTimeout(async () => {
      try {
        const request = { catalog: data, project: project.key, task, assume_connected: connected }
        let plan = await client.simulate(request)
        if (fault && plan.selected && plan.selected !== 'local')
          plan = await client.simulate({ ...request, unavailable: [plan.selected] })
        if (!stopped) show(plan)
      } catch (e) {
        if (!stopped) warn(reason(e))
      }
    }, 160)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [project.key, task, data, connected, fault])
  const next = [...new Set(['openai_gpt', 'DSH', 'local', ...Object.keys(models)])].find(
    (id) => models[id] && !order.includes(id),
  )
  const flash = data.profiles.find((p) => p.provider === 'DSH' && p.model === 'deepseek-v4-flash')
  const kimi = data.profiles.find((p) => p.provider === 'kimi' && p.model === 'kimi-k3.1-pro')
  const suggested = Object.entries({
    'jira.ask': flash,
    chat: flash,
    summary: flash,
    notification: flash,
    plan: kimi,
  })
    .filter(([task, p]) => p && !data.rules.some((r) => r.task === task && r.project === scope))
    .map(([task, p]) => ({ task, project: scope, order: [p!.id] }))
  const custom = selected !== undefined
  return (
    <div className="routing-columns">
      <section className="route-form">
        <div className="config-heading">
          <h2>按事项分配模型</h2>
          <span className={'route-tag ' + (live ? 'green' : '')}>{live ? '已接入' : '仅规划'}</span>
        </div>
        <p>先匹配项目规则，再查找全局规则。未设置时使用本地分析。</p>
        <div className="route-pair">
          <label>
            任务类型
            <select
              aria-label="任务类型"
              value={task}
              onChange={(e) => {
                choose(e.target.value)
                simulateFault(false)
              }}
            >
              <optgroup label="已接入任务">
                {options(
                  Object.fromEntries(
                    Object.entries(info.tasks).filter(([k]) => info.live.includes(k)),
                  ),
                )}
              </optgroup>
              <optgroup label="后续能力 · 可预设">
                {options(
                  Object.fromEntries(
                    Object.entries(info.tasks).filter(([k]) => !info.live.includes(k)),
                  ),
                )}
              </optgroup>
              <optgroup label="固定策略">{options(info.fixed)}</optgroup>
            </select>
          </label>
          <label>
            规则范围
            <select
              aria-label="规则范围"
              value={global ? 'all' : 'project'}
              disabled={fixed}
              onChange={(e) => all(e.target.value === 'all')}
            >
              <option value="project">仅 {project.name}</option>
              <option value="all">所有项目</option>
            </select>
          </label>
        </div>
        {fixed ? (
          <div className="locked-rule">
            <LockKeyhole size={20} />
            {task === 'jira.collect'
              ? '采集、计数和权限校验固定由代码执行。'
              : '代码修改和评审只允许 kimi_pro。暂未接入时停止，禁止换用其他模型。'}
          </div>
        ) : (
          <>
            <div className="config-heading">
              <h3>调用顺序</h3>
              {custom ? (
                <button className="link" onClick={() => update()}>
                  {global ? '移除全局规则' : '清除项目规则'}
                </button>
              ) : (
                <button className="link" onClick={() => update([...order])}>
                  固定当前顺序
                </button>
              )}
            </div>
            {order.map((id, i) => (
              <div className="route-line" key={id}>
                <b>{i === 0 ? '首选' : '备用 ' + i}</b>
                <select
                  aria-label={i === 0 ? '首选模型' : '备用模型 ' + i}
                  value={id}
                  onChange={(e) => update(replaceAt(order, i, e.target.value))}
                >
                  {Object.entries(models).map(([value, name]) => (
                    <option
                      disabled={value !== id && order.includes(value)}
                      key={value}
                      value={value}
                    >
                      {name}
                    </option>
                  ))}
                </select>
                <button
                  className="icon"
                  aria-label={'上移 ' + models[id]}
                  disabled={!i}
                  onClick={() => move(i, i - 1)}
                >
                  <ArrowUp size={16} />
                </button>
                <button
                  className="icon"
                  aria-label={'下移 ' + models[id]}
                  disabled={i === order.length - 1}
                  onClick={() => move(i, i + 1)}
                >
                  <ArrowDown size={16} />
                </button>
                <button
                  className="icon"
                  aria-label={'移除 ' + models[id]}
                  disabled={order.length === 1}
                  onClick={() => update(order.filter((m) => m !== id))}
                >
                  <X size={16} />
                </button>
              </div>
            ))}
            {next && order.length < 4 && (
              <button className="add-backup" onClick={() => update([...order, next])}>
                <Plus size={15} />
                添加备用模型
              </button>
            )}
            {order.slice(0, -1).includes('local') && (
              <p className="note-alert">本地分析不会调用下一个模型，建议将它放在最后。</p>
            )}
            {!custom && (
              <p>
                当前沿用
                {inherited
                  ? '「' +
                    (inherited.project === '*' ? '全局' : project.name) +
                    ' · ' +
                    info.tasks[inherited.task] +
                    '」'
                  : '默认本地规则'}
                ，调整顺序后单独保存。
              </p>
            )}
            <p className="explain-route">
              {task === 'issue.plan'
                ? '发起时选择首个可用模型。确认后只请求该模型，失败不切换。'
                : '仅超时、限流或服务暂时不可用时尝试下一个。权限拒绝或输出不合规时停止。'}
            </p>
            {suggested.length > 0 && (
              <details className="rules-summary">
                <summary>参考分工 · 加入未配置的任务</summary>
                <p>按当前范围填入草稿，不添加备用模型，不覆盖已有规则。保存前请核对授权。</p>
                {suggested.map((rule) => (
                  <p key={rule.task}>
                    {info.tasks[rule.task]} → {models[rule.order[0]]}
                  </p>
                ))}
                <button
                  className="btn"
                  onClick={() => set({ ...data, rules: [...data.rules, ...suggested] })}
                >
                  加入 {suggested.length} 条草稿
                </button>
              </details>
            )}
            {data.rules.length > 0 && (
              <details className="rules-summary">
                <summary>查看全部自定义规则（{data.rules.length}）</summary>
                {data.rules.map((r) => (
                  <div key={r.project + ':' + r.task}>
                    <b>
                      {r.project === '*' ? '全局' : r.project} · {info.tasks[r.task]}
                    </b>
                    <p>{r.order.map((id) => models[id]).join(' → ')}</p>
                  </div>
                ))}
              </details>
            )}
          </>
        )}
      </section>
      <section className="trial">
        <h3>
          <FlaskConical size={18} /> 路由预演
        </h3>
        <p>使用当前草稿计算，无需保存，不调用模型。</p>
        {error ? (
          <div className="error">{error}</div>
        ) : decision ? (
          <div aria-live="polite">
            <div className="trial-result">
              <small>
                {connected || fault ? '模拟选择' : '按当前配置'} · {decision.label}
              </small>
              <strong>
                {decision.candidates.find((c) => c.id === decision.selected)?.name || '暂停执行'}
              </strong>
              <small>命中 {decision.source}</small>
            </div>
            <ol>
              {decision.candidates.map((c, i) => (
                <li key={c.id}>
                  <span className={c.id === decision.selected ? 'chosen' : ''}>
                    {c.id === decision.selected ? <Check size={13} /> : i + 1}
                  </span>
                  <div>
                    <b>{c.name}</b>
                    <p>{c.reason}</p>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        ) : (
          <Spin />
        )}
        {!fixed && (
          <>
            <label className="test-option">
              <input
                type="checkbox"
                checked={connected}
                onChange={(e) => simulateReady(e.target.checked)}
              />
              假设模型已接通
            </label>
            <label className="test-option">
              <input
                type="checkbox"
                checked={fault}
                onChange={(e) => simulateFault(e.target.checked)}
              />
              模拟首个外部模型故障
            </label>
            {!project.allow_remote ? (
              <button className="link" onClick={() => edit('projects')}>
                此项目仅限本地 · 管理项目
                <ChevronRight size={14} />
              </button>
            ) : (
              <button className="link" onClick={() => edit('models')}>
                查看模型配置
                <ChevronRight size={14} />
              </button>
            )}
          </>
        )}
        {!live && <p className="note-alert">任务尚未接入，保存仅预设未来路由。</p>}
      </section>
    </div>
  )
}

function Models({
  info,
  data,
  set,
}: {
  info: Directory
  data: Catalog
  set: (d: Catalog) => void
}) {
  function add() {
    const profile: Profile = {
      id: 'model_' + crypto.randomUUID().replaceAll('-', ''),
      name: '自定义模型 ' + (data.profiles.length + 1),
      provider: 'openai_gpt',
      enabled: false,
      model: '',
      note: '',
    }
    set({ ...data, profiles: [profile, ...data.profiles] })
  }
  return (
    <>
      <div className="config-heading">
        <h2>模型与能力</h2>
        <button className="btn" onClick={add}>
          <Plus size={15} />
          新增模型
        </button>
      </div>
      <p>
        所有项目共享供应商凭据和模型 ID。可从下方已授权的 ID 中选择。
        {!info.remote_enabled && '目前外部模型总开关已关闭。'}
      </p>
      {data.profiles.map((m, i) => {
        const allowed = info.allowed[m.provider]
        const status = !m.enabled
          ? '已停用'
          : !info.remote_enabled
            ? '外部调用关闭'
            : !info.connected[m.provider]
              ? '未配凭据'
              : !allowed.includes(m.model)
                ? 'ID 未授权'
                : '已配置'
        const inUse = data.rules.some((r) => r.order.includes(m.id))
        function change(patch: Partial<Profile>) {
          set({ ...data, profiles: replaceAt(data.profiles, i, { ...m, ...patch }) })
        }
        return (
          <section className="setting-block" key={m.id}>
            <div className="config-heading">
              <span className={'route-tag ' + (status === '已配置' ? 'green' : '')}>{status}</span>
              <Switch
                aria-label={'启用 ' + m.name}
                checked={m.enabled}
                onChange={(enabled) => change({ enabled })}
              />
              <button
                className="icon"
                disabled={inUse}
                title={inUse ? '请先从路由中移除' : '移除模型'}
                aria-label={'移除模型 ' + m.name}
                onClick={() =>
                  set({ ...data, profiles: data.profiles.filter((p) => p.id !== m.id) })
                }
              >
                <X size={16} />
              </button>
            </div>
            <div className="model-line">
              <label>
                显示名称
                <input
                  value={m.name}
                  maxLength={60}
                  onChange={(e) => change({ name: e.target.value })}
                />
              </label>
              <label>
                供应商
                <select
                  value={m.provider}
                  onChange={(e) =>
                    change({ provider: e.target.value as Profile['provider'], model: '' })
                  }
                >
                  {options(vendor)}
                </select>
              </label>
              <label>
                模型 ID
                <input
                  autoComplete="off"
                  value={m.model}
                  list={'ids' + i}
                  placeholder="填写服务端允许的模型 ID"
                  maxLength={150}
                  onChange={(e) => change({ model: e.target.value.trim() })}
                />
                <datalist id={'ids' + i}>
                  {allowed.map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </datalist>
              </label>
            </div>
            <label>
              适用场景与局限
              <input
                value={m.note}
                placeholder="例如：周报归纳效果好，长文档响应较慢"
                maxLength={120}
                onChange={(e) => change({ note: e.target.value })}
              />
            </label>
            {allowed.length > 0 && (
              <small>
                允许的 ID ·{' '}
                {allowed.map((id) => (
                  <button
                    type="button"
                    className="model-choice"
                    key={id}
                    onClick={() => change({ model: id })}
                  >
                    {id}
                  </button>
                ))}
              </small>
            )}
            <details className="rules-summary">
              <summary>评测计价 · 元 / 百万 Token</summary>
              <div className="route-pair">
                {(['input_price', 'output_price'] as const).map((k) => (
                  <label key={k}>
                    {k === 'input_price' ? '输入单价' : '输出单价'}
                    <input
                      type="number"
                      min={0}
                      step="any"
                      placeholder="留空则不估算"
                      value={m[k] ?? ''}
                      onChange={(e) =>
                        change({ [k]: e.target.value === '' ? null : Number(e.target.value) })
                      }
                    />
                  </label>
                ))}
              </div>
            </details>
          </section>
        )
      })}
      <p className="policy-note">
        <ShieldCheck size={17} /> 本地分析始终可用。kimi_pro 由代码评审和修改专用策略管理。
      </p>
    </>
  )
}

function Projects({
  project,
  data,
  set,
  pick,
  info,
  operator,
}: {
  project: Project
  data: Catalog
  set: (c: Catalog) => void
  pick: (id: string) => void
  info: Directory
  operator: string
}) {
  const [key, code] = useState('')
  const [name, rename] = useState('')
  const jira = !!info.jira_home
  function change(p: Partial<Project>) {
    set({
      ...data,
      projects: data.projects.map((item) => (item.key === project.key ? { ...item, ...p } : item)),
    })
  }
  const invalid =
    !/^[A-Z][A-Z0-9_]{1,23}$/.test(key) ||
    !name.trim() ||
    data.projects.some((p) => p.key === key || p.name === name.trim())
  return (
    <>
      <div className="config-heading">
        <h2>当前项目</h2>
        <span className="route-tag">
          {jira
            ? info.jira_auth_mode === 'bearer'
              ? 'Jira Data Center · 只读'
              : 'Jira Cloud · 只读'
            : '模拟数据 · 只读'}
        </span>
      </div>
      <div className="route-pair">
        <label>
          项目名称
          <input
            value={project.name}
            maxLength={60}
            onChange={(e) => change({ name: e.target.value })}
          />
        </label>
        <label>
          项目键
          <input readOnly value={project.key} />
        </label>
      </div>
      <div className="config-heading">
        <h3>交付关联</h3>
        <small>仅登记，不授予写入权限</small>
      </div>
      <div className="route-pair">
        <label>
          Bugfix 项目键
          <input
            value={project.bugfix_key ?? ''}
            placeholder="如 FMS"
            onChange={(e) => change({ bugfix_key: e.target.value.toUpperCase() || null })}
          />
        </label>
        <label>
          默认代码仓库
          <select
            aria-label="默认代码仓库"
            value={project.code_repos?.[0] || ''}
            disabled={!project.code_repos?.length}
            onChange={(e) =>
              change({
                code_repos: [
                  e.target.value,
                  ...(project.code_repos || []).filter((path) => path !== e.target.value),
                ],
              })
            }
          >
            {!project.code_repos?.length && <option value="">先填写代码仓库</option>}
            {project.code_repos?.map((repo, i) => (
              <option key={i} value={repo}>
                {repo}
              </option>
            ))}
          </select>
        </label>
        <label>
          文档仓库
          <input
            value={project.docs_repo}
            placeholder="group/project"
            onChange={(e) => change({ docs_repo: e.target.value.trim() })}
          />
        </label>
        <label>
          代码仓库（每行一个）
          <textarea
            className="repo-list"
            rows={2}
            placeholder="group/project"
            value={(project.code_repos ?? []).join('\n')}
            onChange={(e) =>
              change({ code_repos: e.target.value ? e.target.value.split('\n') : [] })
            }
            onBlur={() =>
              change({ code_repos: project.code_repos?.map((s) => s.trim()).filter(Boolean) })
            }
          />
        </label>
      </div>
      <p>工作项直接使用代码仓库。默认仓库会排在列表首位，文档仓库仅用于归档。</p>
      {project.code_repos?.some((path) => path.startsWith(project.code_repos?.[0] + '/')) && (
        <p>
          默认路径下还登记了子仓。请在 GitLab
          连接检测中确认默认路径是具体项目。如果它是群组，请选择下属代码仓库。
        </p>
      )}
      <div className="setting-block external-setting">
        <div>
          <h3>允许使用外部模型</h3>
          <p>仅在服务端授权后可用。每次发送问题原文前仍需确认，Jira 记录不会自动附加。</p>
        </div>
        <Switch
          checked={project.allow_remote}
          aria-label="允许使用外部模型"
          onChange={(allow_remote) => change({ allow_remote })}
        />
      </div>
      <div className="config-heading">
        <h3>添加项目</h3>
      </div>
      <p>
        工作台、事项列表和工作流共用项目的 Jira 数据。请填写真实项目键。
        {info.team &&
          (info.roster?.source === 'group' && info.default_members.length
            ? '新项目默认选中 FMS 组的 ' +
              info.default_members.length +
              ' 位活跃成员，可在人员管理中调整。'
            : '请到人员管理刷新 FMS 名单，确认项目成员后再查询。')}
      </p>
      <div className="route-pair">
        <label>
          新项目名称
          <input
            placeholder="例如，墨西哥"
            maxLength={60}
            value={name}
            onChange={(e) => rename(e.target.value)}
          />
        </label>
        <label>
          新项目键
          <input
            placeholder="如 MEX，以大写字母开头"
            maxLength={24}
            value={key}
            onChange={(e) => code(e.target.value.toUpperCase())}
          />
        </label>
      </div>
      <div className="config-heading">
        <button
          disabled={invalid}
          onClick={() => {
            set({
              ...data,
              projects: [
                ...data.projects,
                {
                  key,
                  name: name.trim(),
                  allow_remote: false,
                  code_repos: [],
                  docs_repo: '',
                  members: jira
                    ? info.default_members
                    : [
                        {
                          account: 'owner',
                          name: operator,
                          role: '协调人',
                          gitlab_username: '',
                          feishu_open_id: '',
                        },
                      ],
                },
              ],
            })
            pick(key)
            rename('')
            code('')
          }}
          className="btn"
        >
          <Plus size={16} />
          添加到草稿
        </button>
        {invalid && key && <small>名称和键需唯一。键限 2–24 位字母、数字或下划线。</small>}
      </div>
    </>
  )
}

function People({
  load,
  info,
  data,
  project,
  set,
}: {
  load: (d: Directory) => void
  info: Directory
  data: Catalog
  project: Project
  set: (c: Catalog) => void
}) {
  const jira = !!info.jira_home
  function update(members: Member[]) {
    set({
      ...data,
      projects: data.projects.map((p) => (p.key === project.key ? { ...p, members } : p)),
    })
  }
  const [limit, showMore] = useState(100)
  const free = Object.keys(info.jira_members).find(
    (id) => !project.members.some((m) => m.account === id),
  )
  return (
    <>
      {(info.team || !jira) && (
        <FmsPicker
          project={project.key}
          info={info}
          members={project.members}
          update={update}
          load={load}
        />
      )}
      <div className="config-heading">
        <h2>项目成员 · {project.members.length}</h2>
        <button
          className="btn"
          disabled={jira && !free}
          onClick={() =>
            update([
              {
                account: jira ? free! : '',
                name: jira ? info.jira_members[free!] : '',
                role: 'FDE',
                gitlab_username: '',
                feishu_open_id: '',
              },
              ...project.members,
            ])
          }
        >
          <Plus size={15} />
          添加人员
        </button>
      </div>
      <p>
        {jira && !project.members.length && '尚未选择人员，工作台和事项列表将不查询此项目。'}
        角色用于记录分工。
        {jira ? 'Jira 账号只能从服务端白名单选择。' : '使用唯一标识，例如 lin 或 fde_01。'}{' '}
        变更成员、标识或姓名后将切换至独立台账，需重新查询。原快照保留。
      </p>
      {project.members.slice(0, limit).map((m, i) => {
        const change = (v: Partial<Member>) => update(replaceAt(project.members, i, { ...m, ...v }))
        return (
          <div className="member-line" key={i}>
            <label>
              姓名
              <input
                maxLength={60}
                value={m.name}
                placeholder="显示名"
                onChange={(e) => change({ name: e.target.value })}
              />
            </label>
            <label>
              人员标识
              {jira && info.team ? (
                <input readOnly value={m.account} />
              ) : jira ? (
                <select
                  value={m.account}
                  onChange={(e) =>
                    change({ account: e.target.value, name: info.jira_members[e.target.value] })
                  }
                >
                  {options(info.jira_members)}
                </select>
              ) : (
                <input
                  value={m.account}
                  maxLength={150}
                  placeholder="唯一账号 ID"
                  onChange={(e) => change({ account: e.target.value.trim() })}
                />
              )}
            </label>
            <label>
              角色
              <select
                value={m.role}
                onChange={(e) => change({ role: e.target.value as Member['role'] })}
              >
                {roles.map((r) => (
                  <option key={r}>{r}</option>
                ))}
              </select>
            </label>
            <button
              className="icon"
              aria-label={'移除成员 ' + m.name}
              disabled={!jira && project.members.length === 1}
              onClick={() => update(project.members.filter((_, n) => n !== i))}
            >
              <X size={16} />
            </button>
            <details className="account-map">
              <summary>
                跨平台身份 · {m.gitlab_username || m.feishu_open_id ? '已登记' : '待补充'}
              </summary>
              <div className="route-pair">
                <label>
                  GitLab 用户名
                  <input
                    value={m.gitlab_username}
                    placeholder="不含 @"
                    onChange={(e) => change({ gitlab_username: e.target.value.trim() })}
                  />
                </label>
                <label>
                  飞书 open_id
                  <input
                    value={m.feishu_open_id}
                    placeholder="ou_…"
                    onChange={(e) => change({ feishu_open_id: e.target.value.trim() })}
                  />
                </label>
              </div>
              <small>仅用于身份对应，不开启通知、审批或系统访问。</small>
            </details>
          </div>
        )
      })}
      {project.members.length > limit && (
        <button className="btn" onClick={() => showMore(limit + 100)}>
          显示更多成员 · 还剩 {project.members.length - limit} 人
        </button>
      )}
    </>
  )
}

export default function Center({
  local,
  initialProject,
  initialTask = 'jira.ask',
  cfg,
  close,
  initialTab,
}: {
  cfg: Config
  close: () => void
  initialProject: string
  local: () => void
  initialTab: Tab
  initialTask?: string
}) {
  const [tab, edit] = useState<Tab>(initialTab)
  const [info, load] = useState<Directory>()
  const [data, set] = useState<Catalog>()
  const [key, pick] = useState(initialProject)
  const [error, warn] = useState('')
  const [saving, busy] = useState(false)
  const project = data?.projects.find((p) => p.key === key)
  const dirty = !!info && JSON.stringify(info.catalog) !== JSON.stringify(data)
  useEffect(() => {
    client
      .settings()
      .then((d) => {
        load(d)
        set(d.catalog)
      })
      .catch((e) => warn(reason(e)))
  }, [])
  function cancel() {
    if (!saving && (!dirty || window.confirm('要放弃尚未保存的配置吗？'))) close()
  }
  async function save() {
    if (!data || saving) return
    busy(true)
    warn('')
    try {
      await client.save(data)
      const url = new URL(location.href)
      const previous = info?.catalog.projects.find((p) => p.key === key)
      if (
        key !== cfg.project ||
        JSON.stringify(previous?.members) !== JSON.stringify(project?.members)
      ) {
        url.searchParams.delete('flowId')
        url.searchParams.delete('evidence')
      }
      url.searchParams.delete('setup')
      url.searchParams.set('project', key)
      location.assign(url.href)
    } catch (e) {
      warn(reason(e))
      busy(false)
    }
  }
  return (
    <Modal
      open
      onCancel={cancel}
      title={
        <div className="center-heading">
          <img width="34" src="/seal.svg" alt="" />
          配置中心
        </div>
      }
      footer={null}
      className="control-center"
      width={946}
      centered
      maskClosable={false}
    >
      {info && data && project ? (
        <>
          <div className="center-top">
            <div className="center-tabs">
              {tabs.map(([id, name, Icon]) => (
                <button
                  className={tab === id ? 'chosen' : ''}
                  key={id}
                  onClick={() => {
                    warn('')
                    edit(id)
                  }}
                >
                  <Icon size={16} />
                  {name}
                </button>
              ))}
            </div>
            <select aria-label="配置项目" value={key} onChange={(e) => pick(e.target.value)}>
              {data.projects.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.name || p.key}
                </option>
              ))}
            </select>
          </div>
          <div className="center-body" key={tab}>
            {tab === 'routes' && (
              <Routes
                initialTask={initialTask}
                info={info}
                data={data}
                set={set}
                project={project}
                edit={edit}
              />
            )}
            {tab === 'models' && cfg.local_config && (
              <div className="config-heading">
                <button className="btn" disabled={dirty} onClick={local}>
                  配置 API Key 与模型
                </button>
                <small>
                  {dirty ? '先保存当前草稿，再编辑连接。' : '凭据由同一供应商的模型共用。'}
                </small>
              </div>
            )}
            {tab === 'models' && <Models info={info} data={data} set={set} />}
            {tab === 'projects' && (
              <Projects
                project={project}
                data={data}
                set={set}
                pick={pick}
                info={info}
                operator={cfg.operator}
              />
            )}
            {tab === 'people' && (
              <People
                key={project.key}
                load={load}
                info={info}
                data={data}
                set={set}
                project={project}
              />
            )}
          </div>
        </>
      ) : (
        !error && (
          <div className="empty">
            <Spin />
          </div>
        )
      )}
      <div className="center-bottom">
        {error ? (
          <span role="alert" className="error">
            {error}
          </span>
        ) : (
          <small>
            {dirty ? '有未保存的更改' : '当前配置 · v' + (data?.revision ?? 0)}
            {data ? '　' + data.rules.length + ' 条自定义规则' : ''}
          </small>
        )}
        <button className="btn" onClick={cancel}>
          关闭
        </button>
        <button
          className="btn primary"
          disabled={
            !dirty ||
            saving ||
            data?.projects.some(
              (p) => (!info?.jira_home && !p.members.length) || p.members.length > 10000,
            )
          }
          onClick={save}
        >
          {saving ? '保存中…' : '保存配置'}
        </button>
      </div>
    </Modal>
  )
}

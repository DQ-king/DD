import { useState, useRef } from 'react'
import { Search, RefreshCw } from 'lucide-react'
import { client, reason, type Directory, type Member } from './client'

export default function FmsPicker({
  project,
  info,
  members,
  update,
  load,
}: {
  project: string
  info: Directory
  members: Member[]
  update: (members: Member[]) => void
  load: (d: Directory) => void
}) {
  const { roster, team } = info
  const [text, search] = useState('')
  const [mode, filter] = useState('all')
  const [pending, busy] = useState(false)
  const [limit, showMore] = useState(100)
  const [error, warn] = useState('')
  const original = info.catalog.projects.find((p) => p.key === project)?.members || []
  const previous = useRef(new Map(original.map((m) => [m.account, m])))
  const baseline = new Set(original.map((m) => m.account))
  const selected = new Set(members.map((m) => m.account))
  const added = members.filter((m) => !baseline.has(m.account)).length
  const removed = original.filter((m) => !selected.has(m.account)).length
  const query = text.trim().toLowerCase()
  const candidates = roster?.people || []
  const allowed = new Set([...candidates.map((p) => p.account), ...Object.keys(info.jira_members)])
  const missing = team ? members.filter((m) => !allowed.has(m.account)) : []
  const paused = info.catalog.paused_connections?.includes('jira')
  const visible = candidates.filter(
    (p) =>
      (mode === 'all' || (mode === 'selected' ? selected.has(p.account) : p.assigned)) &&
      (p.name + ' ' + p.account).toLowerCase().includes(query),
  )
  const assigned = project === 'FEL2WD' && (roster?.source === 'demo' || roster?.issues != null)

  async function refresh() {
    busy(true)
    warn('')
    try {
      const fresh = await client.fms(info.catalog.revision)
      const updated = await client.settings()
      load({ ...info, default_members: updated.default_members, roster: fresh, roster_notice: '' })
      if (!members.length && fresh.source === 'group' && !original.length)
        update(updated.default_members)
      if (fresh.issues == null) filter('all')
    } catch (e) {
      warn(reason(e))
    } finally {
      busy(false)
    }
  }

  function toggle(group: typeof visible, checked: boolean) {
    const accounts = new Set(group.map((p) => p.account))
    for (const m of members) previous.current.set(m.account, m)
    if (!checked) {
      update(members.filter((m) => !accounts.has(m.account)))
      return
    }
    const next = [...members]
    const taken = new Set(next.map((m) => m.name))
    for (const { account, name } of group) {
      if (selected.has(account)) continue
      let display = name
      let index = 1
      while (taken.has(display)) {
        index += 1
        display = name.slice(0, 28) + ' · ' + account.slice(0, 22) + ' (' + index + ')'
      }
      const member = previous.current.get(account) || {
        account,
        name: display,
        role: '其他' as const,
        gitlab_username: '',
        feishu_open_id: '',
      }
      taken.add(member.name)
      next.push(member)
    }
    update(next)
  }

  return (
    <section className="fms-picker" aria-label="FMS 候选人员">
      <div className="config-heading">
        <h2>FMS 候选人员 {roster && <small>· {candidates.length}</small>}</h2>
        {team && (
          <button className="btn" onClick={refresh} disabled={paused || pending}>
            <RefreshCw size={14} />
            {pending ? '读取中…' : '刷新 Jira 名单'}
          </button>
        )}
        {roster?.source === 'demo' && <span className="route-tag">演示名单</span>}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {info.roster_notice && <p>{info.roster_notice}</p>}
      {!roster && !team && !info.roster_notice && (
        <p>当前仅使用已登记的账号。在本机配置中启用英国 POF 团队接入，可读取 Jira 的 FMS 名单。</p>
      )}
      {roster && (
        <>
          <p>
            {roster.source === 'demo' ? (
              '模拟 Jira 数据，未读取公司人员。'
            ) : (
              <>
                Jira · {roster.source === 'group' ? 'FMS 活跃成员' : 'FEL2WD 经办人'} ·{' '}
                {new Date(roster.checked).toLocaleString('zh-CN')} {roster.note}
              </>
            )}{' '}
            勾选后保存配置，才会改变项目成员。
          </p>
          <div className="fms-tools">
            <div>
              <Search size={15} />
              <input
                type="search"
                value={text}
                aria-label="搜索 FMS 人员"
                placeholder="搜索姓名或 Jira 账号"
                onChange={(e) => search(e.target.value)}
              />
            </div>
            <select
              aria-label="筛选 FMS 人员"
              value={mode}
              onChange={(e) => filter(e.target.value)}
            >
              <option value="all">全部候选</option>
              {assigned && <option value="assigned">POF 有指派</option>}
              <option value="selected">已勾选</option>
            </select>
            <button
              disabled={!visible.some((p) => !selected.has(p.account))}
              onClick={() => toggle(visible, true)}
            >
              全选结果
            </button>
            <button
              disabled={!visible.some((p) => selected.has(p.account))}
              onClick={() => toggle(visible, false)}
            >
              取消勾选
            </button>
          </div>
          <div className="fms-grid">
            {visible.slice(0, limit).map((p) => (
              <label key={p.account}>
                <input
                  type="checkbox"
                  checked={selected.has(p.account)}
                  onChange={(e) => toggle([p], e.target.checked)}
                />
                <span>
                  <b>{p.name}</b>
                  <small>{p.account}</small>
                </span>
                {assigned && p.assigned && <em>有指派</em>}
              </label>
            ))}
            {!visible.length && <p>没有匹配的候选人</p>}
          </div>
          {visible.length > limit && (
            <button className="btn" onClick={() => showMore(limit + 100)}>
              显示更多候选人 · 还剩 {visible.length - limit} 人
            </button>
          )}
          <div className="fms-stats" aria-live="polite">
            <span>匹配 {visible.length} 人</span>
            <span>
              项目已选 {members.length} 人　新增 {added}　移除 {removed}
            </span>
          </div>
        </>
      )}
      {!!missing.length && (
        <p className="error">
          以下已保存账号尚未核验，暂不参与查询。请刷新或移除。
          {missing.map((m) => m.account).join('、')}
        </p>
      )}
      {((!info.jira_home && !members.length) || members.length > 10000) && (
        <p className="error">请核对项目成员数量，最多可选 10000 人。</p>
      )}
    </section>
  )
}

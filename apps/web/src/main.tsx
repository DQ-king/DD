import { StrictMode, useEffect, useState, lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { ConfigProvider, Modal, Popover, Spin } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import {
  LayoutDashboard,
  ListChecks,
  Star,
  History,
  PanelLeft,
  ChevronDown,
  ChevronsUpDown,
  Settings2,
  SlidersHorizontal,
  Cable,
  Workflow,
  Waypoints,
  FlaskConical,
  CircleHelp,
  Bell,
  RefreshCw,
  CalendarDays,
  ShieldCheck,
  Sparkles,
  Menu,
  X,
  Check,
} from 'lucide-react'
import { type Item, dateOf, active } from './client'
import { Detail, Issues, type Category } from './Issues'
import { HistoryView, QueryModal, RunBar } from './RunViews'
import { Overview } from './Overview'
import { useWorkspace } from './workspace'
import { WorkInbox } from './WorkInbox'
import './style.css'
import './responsive.css'
import './center.css'
import { dateLabel, withBoardDates } from './Dates'

const Recent = lazy(() => import('./Recent'))
const Assistant = lazy(() => import('./Assistant').then((m) => ({ default: m.Assistant })))
const LocalSetup = lazy(() => import('./LocalSetup'))
const Center = lazy(() => import('./Center'))
const Evaluation = lazy(() => import('./Evaluation'))
const Connections = lazy(() => import('./Connections'))
const Studio = lazy(() => import('./studio/Studio'))
const WorkflowPage = lazy(() => import('./WorkflowPage'))
const tabs = [
  ['home', '工作台', LayoutDashboard],
  ['items', '事项列表', ListChecks],
  ['flow', '事项处理', Workflow],
  ['studio', '工作流', Waypoints],
  ['stars', '我的收藏', Star],
  ['history', '运行记录', History],
] as const
type Tab = (typeof tabs)[number][0] | 'evaluation' | 'connections'
type Dialog = 'help' | 'settings' | 'query' | 'ask' | 'config' | 'models' | 'projects' | 'people'
function initialStars(): string[] {
  try {
    const stored = JSON.parse(localStorage.getItem('seal.stars.v1') || '[]')
    return Array.isArray(stored) ? stored : []
  } catch {
    return []
  }
}
function App() {
  const store = useWorkspace()
  const { cfg, run, items, loading, error } = store
  const [tab, setTab] = useState<Tab>(() => {
    const view = new URLSearchParams(location.search).get('view')
    return view === 'items' ||
      view === 'stars' ||
      view === 'history' ||
      view === 'evaluation' ||
      view === 'connections' ||
      view === 'flow' ||
      view === 'studio'
      ? view
      : 'home'
  })
  const [filter, setFilter] = useState(
    () => new URLSearchParams(location.search).get('project') || '*',
  )
  function selectProject(key: string) {
    setFilter(key)
    const url = new URL(location.href)
    if (key === '*') url.searchParams.delete('project')
    else url.searchParams.set('project', key)
    history.replaceState(null, '', url)
  }
  const [collapsed, collapse] = useState(false)
  const [nav, menu] = useState(false)
  const [detail, setDetail] = useState<Item>()
  const [flowSeed, setFlowSeed] = useState(0)
  const [category, setCategory] = useState<Category>('all')
  const [localTab, local] = useState<string | undefined>(() => {
    const setup = new URLSearchParams(location.search).get('setup')
    if (setup === 'local') return 'workspace'
    if (tab === 'connections' && setup === 'gemini') return 'gemini'
  })
  const [modal, setModal] = useState<Dialog | undefined>(() => {
    const setup = new URLSearchParams(location.search).get('setup')
    if (tab === 'home' && setup === 'ask') return 'ask'
    if (tab === 'connections' && (setup === 'people' || setup === 'projects')) return setup
  })
  const [prompt, setPrompt] = useState('')
  const [saved, save] = useState(initialStars)
  const [dense, setDense] = useState(localStorage.getItem('seal.dense') === '1')
  const [alerts, bell] = useState(false)
  const [project, projectOpen] = useState(false)
  const toggle = (item: Item) => {
    const list = saved.includes(item.case_id)
      ? saved.filter((id) => id !== item.case_id)
      : [...saved, item.case_id]
    localStorage.setItem('seal.stars.v1', JSON.stringify(list))
    save(list)
  }
  const close = () => {
    const url = new URL(location.href)
    if (url.searchParams.has('setup')) {
      url.searchParams.delete('setup')
      history.replaceState(history.state, '', url)
    }
    local(undefined)
    setModal(undefined)
  }
  const query = () => setModal('query')
  const ask = (text: string) => {
    if (tab === 'home' && cfg?.jira_home && filter !== '*' && filter !== cfg.project) {
      location.assign(withBoardDates('/?project=' + encodeURIComponent(filter) + '&setup=ask'))
      return
    }
    setPrompt(text)
    setModal('ask')
    menu(false)
  }
  const go = (view: Tab, item?: Item) => {
    const url = new URL(location.href)
    if (
      tab === 'home' &&
      cfg?.jira_home &&
      filter !== '*' &&
      filter !== cfg.project &&
      view !== 'home'
    ) {
      location.assign(withBoardDates('/?project=' + encodeURIComponent(filter) + '&view=' + view))
      return
    }
    if (view === tab && view === 'flow' && !item) {
      menu(false)
      return
    }
    if (view === 'home' && cfg?.jira_home && tab !== 'home') {
      setFilter(url.searchParams.get('project') || '*')
    }
    url.searchParams.delete('evidence')
    url.searchParams.delete('flowId')
    url.searchParams.delete('template')
    url.searchParams.delete('instance')
    if (view === 'studio' && item) url.searchParams.set('evidence', item.evidence_ref)
    if (view === 'flow') {
      if (item) url.searchParams.set('evidence', item.evidence_ref)
      setFlowSeed((x) => x + 1)
      setDetail(undefined)
    }
    if (view !== 'home') url.searchParams.set('view', view)
    else url.searchParams.delete('view')
    window.history.replaceState(null, '', url)
    setTab(view)
    setCategory('all')
    menu(false)
    close()
    window.scrollTo(0, 0)
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') menu(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  if (!cfg)
    return (
      <div className="initial">
        <img src="/seal.svg" width={68} alt="Seal" />
        {error ? (
          <>
            <p>{error}</p>
            {location.search && (
              <a className="link" href="/">
                返回工作台
              </a>
            )}
            <button className="btn" onClick={store.refresh}>
              重新连接
            </button>
          </>
        ) : (
          <Spin />
        )}
      </div>
    )
  const name =
    tab === 'connections'
      ? '连接管理'
      : tab === 'evaluation'
        ? '模型评测'
        : tabs.find((t) => t[0] === tab)![1]
  const starred = items.filter((i) => saved.includes(i.case_id))
  const urgent = items.filter((i) => i.rank === 'high' && i.category !== 'done')
  const home = tab === 'home'
  const board = home && cfg.jira_home
  const selected = board ? filter : cfg.project
  const projectName = cfg.projects[selected] || '全部项目'
  const source = cfg.source_name
  const date = new Intl.DateTimeFormat('zh-CN', {
    timeZone: cfg.timezone,
    month: 'long',
    day: 'numeric',
    weekday: 'long',
  })
    .format(new Date())
    .replace('星期', '  星期')
  const current = store.runs[0]?.run_id === run?.run_id
  const status = run ? dateOf(run.cutoff, cfg.timezone, 'MM-DD HH:mm') : '尚未查询'
  return (
    <div
      className={
        'shell ' + (collapsed ? 'fold ' : '') + (nav ? 'reveal ' : '') + (dense ? 'dense' : '')
      }
    >
      {nav && <button className="mask" aria-label="关闭导航" onClick={() => menu(false)} />}
      <aside>
        <div className="brand">
          <button onClick={() => go('home')} aria-label="Seal 首页">
            <img width="42" src="/seal.svg" alt="" />
            <span>Seal</span>
          </button>
          <button className="icon mobile" onClick={() => menu(false)} aria-label="隐藏菜单">
            <X />
          </button>
        </div>
        <Popover
          trigger="click"
          placement="bottomLeft"
          open={project}
          onOpenChange={projectOpen}
          content={
            <div className="project-info">
              {board && (
                <a
                  href="/"
                  className="switch-project"
                  onClick={(e) => {
                    e.preventDefault()
                    selectProject('*')
                    projectOpen(false)
                    menu(false)
                  }}
                >
                  全部项目 {selected === '*' && <Check size={15} />}
                </a>
              )}
              {Object.entries(cfg.projects).map(([key, name]) => (
                <a
                  className="switch-project"
                  key={key}
                  onClick={
                    board
                      ? (e) => {
                          e.preventDefault()
                          selectProject(key)
                          projectOpen(false)
                          menu(false)
                        }
                      : undefined
                  }
                  href={withBoardDates('/?project=' + key + (tab !== 'home' ? '&view=' + tab : ''))}
                >
                  {name} · {key} {key === selected && <Check size={15} />}
                </a>
              ))}
              <button
                className="link"
                onClick={() => {
                  projectOpen(false)
                  setModal('projects')
                  menu(false)
                }}
              >
                管理项目与人员
              </button>
            </div>
          }
        >
          <button className="project" aria-label={'当前项目，' + projectName}>
            <span className="flag" aria-hidden>
              {selected === '*' ? (
                <LayoutDashboard size={16} />
              ) : selected === 'FEL2WD' ? (
                '🇬🇧'
              ) : (
                '🗂️'
              )}
            </span>
            <b>{projectName}</b>
            <ChevronsUpDown size={15} />
          </button>
        </Popover>
        <nav>
          <small>工作空间</small>
          {tabs.map(([id, label, Icon]) => (
            <button
              key={id}
              title={label}
              aria-label={label}
              className={tab === id ? 'current' : ''}
              onClick={() => go(id)}
            >
              <Icon />
              {<span>{label}</span>}
              {id === 'items' && !board && items.length > 0 && (
                <span className="count">{items.length}</span>
              )}
            </button>
          ))}
          <small>智能助手</small>
          <button title="问 Seal" aria-label="问 Seal" onClick={() => ask('')}>
            <Sparkles />
            <span>问 Seal</span>
          </button>
          <button
            title="评测中心"
            aria-label="评测中心"
            className={tab === 'evaluation' ? 'current' : ''}
            onClick={() => go('evaluation')}
          >
            <FlaskConical />
            <span>评测中心</span>
          </button>
          <button
            title="连接管理中心"
            aria-label="连接管理中心"
            className={tab === 'connections' ? 'current' : ''}
            onClick={() => go('connections')}
          >
            <Cable />
            <span>连接管理</span>
          </button>
          <button
            title="配置中心"
            aria-label="配置中心"
            onClick={() => {
              menu(false)
              setModal('config')
            }}
          >
            <SlidersHorizontal />
            <span>配置中心</span>
          </button>
        </nav>
        <nav className="lower">
          <button
            onClick={() => {
              setModal('help')
              menu(false)
            }}
            aria-label="帮助中心"
            title="帮助中心"
          >
            <CircleHelp />
            <span>帮助中心</span>
          </button>
          <button
            onClick={() => {
              setModal('settings')
              menu(false)
            }}
            aria-label="设置"
            title="设置"
          >
            <Settings2 />
            <span>设置</span>
          </button>
        </nav>
        <button
          className="profile"
          onClick={() => {
            setModal('settings')
            menu(false)
          }}
          aria-label="个人设置"
        >
          <i>{cfg.operator.slice(0, 1)}</i>
          <span>
            {cfg.operator}
            <small>项目协调人</small>
          </span>
          <ChevronDown size={15} />
        </button>
      </aside>
      <main>
        <header>
          <div className="head-wrap">
            <div className="head-left">
              <button
                className="icon desktop"
                aria-label="切换侧栏"
                onClick={() => collapse(!collapsed)}
              >
                <PanelLeft size={19} />
              </button>
              <button className="icon mobile" aria-label="打开菜单" onClick={() => menu(true)}>
                <Menu size={20} />
              </button>
              <i />
              <b>{name}</b>
            </div>
            <div className="head-right">
              <span className="calendar">
                <CalendarDays size={15} />
                {date}
              </span>
              {home && <WorkInbox cfg={cfg} project={selected} key={selected} />}
              {!board && (
                <Popover
                  trigger="click"
                  onOpenChange={bell}
                  open={alerts}
                  placement="bottomRight"
                  content={
                    <div className="alerts">
                      <b>高优先级待跟进 · {urgent.length}</b>
                      {!urgent.length && <p>暂无待跟进的高优事项</p>}
                      {urgent.map((i) => (
                        <button
                          key={i.case_id}
                          onClick={() => {
                            bell(false)
                            setDetail(i)
                          }}
                        >
                          <small>
                            {i.key} · {i.assignee}
                          </small>
                          {i.title}
                        </button>
                      ))}
                    </div>
                  }
                >
                  <button aria-label="待跟进提醒" className="icon bell">
                    <Bell size={19} />
                    {urgent.length > 0 && <i />}
                  </button>
                </Popover>
              )}
              {board ? (
                <button className="btn" onClick={() => setModal('projects')}>
                  <SlidersHorizontal size={15} />
                  管理项目
                </button>
              ) : tab === 'flow' || tab === 'studio' ? (
                <button className="btn" onClick={() => setModal('config')}>
                  <SlidersHorizontal size={15} />
                  模型路由
                </button>
              ) : tab === 'connections' ? (
                <button className="btn" onClick={() => setModal('projects')}>
                  <SlidersHorizontal size={15} />
                  项目配置
                </button>
              ) : tab === 'evaluation' ? (
                <button className="btn" onClick={() => setModal('config')}>
                  <SlidersHorizontal size={15} />
                  配置中心
                </button>
              ) : (
                <button className="btn primary" onClick={query}>
                  <RefreshCw size={15} />
                  查询 Jira
                </button>
              )}
            </div>
          </div>
        </header>
        {cfg.local_notice && (
          <div className="notice error" role="alert">
            {cfg.local_notice}
            <button className="link" onClick={() => local('jira')}>
              检查本机配置
            </button>
          </div>
        )}
        {board ? (
          <Suspense
            fallback={
              <div className="empty">
                <Spin />
              </div>
            }
          >
            <Recent
              cfg={cfg}
              filter={filter}
              select={selectProject}
              configure={() => setModal('people')}
              connections={() => go('connections')}
            />
          </Suspense>
        ) : tab === 'evaluation' || tab === 'connections' || tab === 'flow' || tab === 'studio' ? (
          <Suspense
            fallback={
              <div className="empty">
                <Spin />
              </div>
            }
          >
            {tab === 'studio' ? (
              <Studio cfg={cfg} items={items} />
            ) : tab === 'flow' ? (
              <WorkflowPage
                useTemplate={(item) => go('studio', item)}
                key={flowSeed}
                cfg={cfg}
                items={items}
                loading={loading}
                back={() => go('items')}
                query={query}
              />
            ) : tab === 'connections' ? (
              <Connections cfg={cfg} configure={setModal} local={local} />
            ) : (
              <Evaluation cfg={cfg} configure={() => setModal('models')} />
            )}
          </Suspense>
        ) : (
          <div className="body">
            {error && (
              <div className="notice error" role="alert">
                {error}
                <button className="link" onClick={store.refresh}>
                  重新加载
                </button>
              </div>
            )}
            <RunBar store={store} history={() => go('history')} />
            {home && cfg.pilot && cfg.pilot.run === run?.run_id && !loading && !error && (
              <section className="pilot-check" aria-label="英国 POF 启动核验">
                <ShieldCheck size={22} />
                <div>
                  <b>英国 POF · Jira 采集核验</b>
                  <p>
                    本次查询范围 · {cfg.pilot.start} 至 {cfg.pilot.through} ·{' '}
                    {cfg.pilot.count
                      ? '两次查询一致，' + cfg.pilot.count + ' 项，重复入账 0 项'
                      : '两次查询均为空，尚未验证去重或单条回读'}
                  </p>
                  {cfg.pilot.sample && (
                    <p>
                      已回读 {cfg.pilot.sample}，与快照一致。
                      {cfg.pilot.flow ? '跟进内容只保存在本机。' : '当前没有待跟进的事项。'}
                    </p>
                  )}
                </div>
                {cfg.pilot.flow && (
                  <a
                    href={'/?view=flow&flowId=' + encodeURIComponent(cfg.pilot.flow)}
                    className="btn"
                  >
                    查看跟进记录
                  </a>
                )}
              </section>
            )}
            {home && !error && (!loading || !run?.complete) && (
              <Overview
                items={items}
                cfg={cfg}
                run={run}
                category={category}
                change={setCategory}
                ask={ask}
              />
            )}
            {tab === 'history' ? (
              <HistoryView store={store} cfg={cfg} show={() => go('items')} />
            ) : (
              <>
                <section className="results">
                  <div className="context ledger-range">
                    <button
                      className="btn"
                      onClick={query}
                      aria-label="修改查询日期"
                      title="按创建日期重新查询 Jira"
                    >
                      <CalendarDays size={15} />
                      {run ? dateLabel(run.input) : '选择日期'}
                      <ChevronDown size={14} />
                    </button>
                    <span className="source">
                      <i />
                      {source} · 只读
                    </span>
                    <span className="ledger-zone">{cfg.timezone}</span>
                    <button
                      className="link ledger-history"
                      onClick={() => go('history')}
                      title={'查询截止 ' + status + ' · ' + cfg.timezone}
                    >
                      <History size={15} />
                      {!current ? '历史查询' : '查询历史'}
                    </button>
                  </div>
                  {error ? (
                    <div className="paper empty">无法核实本次结果，请刷新后重试</div>
                  ) : loading ? (
                    <div className="paper empty">
                      <Spin />
                    </div>
                  ) : !items.length && !run?.complete ? (
                    <div className="paper empty">
                      {run ? '尚无已核实的事项' : '还没有查询记录'}
                      <button className="btn" onClick={query}>
                        选择查询范围
                      </button>
                    </div>
                  ) : (
                    <Issues
                      key={tab + run?.run_id}
                      title={home ? '近期事项' : name}
                      home={home}
                      category={category}
                      change={setCategory}
                      items={tab === 'stars' ? starred : items}
                      favorites={{ saved, toggle }}
                      open={setDetail}
                      processItem={(item) => go('flow', item)}
                      cfg={cfg}
                      query={query}
                    />
                  )}
                </section>
              </>
            )}
          </div>
        )}
      </main>
      {modal === 'query' && (
        <QueryModal
          store={store}
          cfg={cfg}
          close={close}
          success={() => go(cfg.jira_home ? 'items' : 'home')}
        />
      )}
      {modal === 'ask' && (
        <Suspense fallback={<Spin fullscreen />}>
          <Assistant
            cfg={cfg}
            run={run}
            runs={store.runs}
            chooseProject={board && filter === '*' && Object.keys(cfg.projects).length > 1}
            onProject={(key) => {
              if (key === cfg.project) selectProject(key)
              else
                location.assign(
                  withBoardDates('/?project=' + encodeURIComponent(key) + '&setup=ask'),
                )
            }}
            start={prompt}
            close={close}
            query={query}
            detail={setDetail}
          />
        </Suspense>
      )}
      {detail && (
        <Detail
          item={detail}
          processItem={(item) => go('flow', item)}
          cfg={cfg}
          close={() => setDetail(undefined)}
          saved={saved}
          toggle={toggle}
        />
      )}
      {(modal === 'config' || modal === 'models' || modal === 'people' || modal === 'projects') && (
        <Suspense fallback={<Spin fullscreen />}>
          <Center
            initialProject={board && filter !== '*' ? filter : cfg.project}
            cfg={cfg}
            local={() => {
              close()
              local('openai_gpt')
            }}
            close={close}
            initialTab={modal === 'config' ? 'routes' : modal}
            initialTask={tab === 'flow' || tab === 'studio' ? 'issue.plan' : undefined}
          />
        </Suspense>
      )}
      {cfg.local_config && localTab && (
        <Suspense fallback={<Spin fullscreen />}>
          <LocalSetup cfg={cfg} initial={localTab} close={close} />
        </Suspense>
      )}
      {modal === 'settings' && (
        <Modal open title="工作区设置" onCancel={close} footer={null}>
          {cfg.local_config && (
            <button
              className="btn"
              onClick={() => {
                close()
                local('workspace')
              }}
            >
              本机配置
            </button>
          )}
          <dl className="facts">
            <dt>当前用户</dt>
            <dd>{cfg.operator}</dd>
            <dt>项目</dt>
            <dd>
              {cfg.project_name} · {cfg.project}
            </dd>
            <dt>数据来源</dt>
            <dd>
              <ShieldCheck size={16} />
              {source} · 仅读取
            </dd>
            <dt>查询时区</dt>
            <dd>{cfg.timezone}</dd>
            <dt>最近选中</dt>
            <dd>
              {status} {active(run) ? ' · 查询中' : ''}
            </dd>
            <dt>分析方式</dt>
            <dd>{cfg.models.map((m) => cfg.model_names[m]).join('、')}</dd>
            <dt>授权人员</dt>
            <dd>{Object.values(cfg.people).join('、')}</dd>
          </dl>
          <label className="density">
            <input
              type="checkbox"
              checked={dense}
              onChange={(e) => {
                setDense(e.target.checked)
                localStorage.setItem('seal.dense', e.target.checked ? '1' : '0')
              }}
            />
            使用紧凑列表
          </label>
          <p className="muted">收藏和显示偏好保存在当前浏览器，项目与路由配置保存在服务端。</p>
          <button className="link" onClick={() => setModal('config')}>
            前往配置中心
          </button>
        </Modal>
      )}
      {modal === 'help' && (
        <Modal open title="使用 Seal" onCancel={close} footer={null}>
          <div className="guide">
            <h3>1　查询 Jira</h3>
            <p>
              接入 Jira 后，首页默认展示所有已配置项目近 3
              天新建、由各项目已选成员负责的事项。点击日期可重选起止日。FMS Fix
              按更新时间统计。事项列表显示单项目快照，点击日期可沿用工作台范围或重新查询。
              {cfg.source === 'fixture'
                ? '当前使用按查询日生成的近 7 天示例，未连接真实 Jira。'
                : ''}
            </p>
            <h3>2　筛选和追溯</h3>
            <p>
              统计卡片按本次结果的状态分组，曲线展示所选范围最后至多 7
              天内每天创建的数量。点击卡片筛选，点击行查看证据。星标仅在本次结果中筛出已收藏事项。
            </p>
            <h3>3　问 Seal</h3>
            <p>
              选择一个项目和一份台账快照，再按优先级、负责人或单个 Jira 编号提问。
              首页的多项目统计与列表筛选不会改变问答范围。可在问答中切换快照或重新查询。
            </p>
            <h3>4　查看运行记录</h3>
            <p>
              选择最近 50
              次中的任意查询可回看当时快照、去重结果和执行记录。部分结果请先查看原因，临时故障支持从检查点继续。
            </p>
            <h3>5　处理单个事项</h3>
            <p>
              在列表点击「处理」，选择手动逐步核对或让 Seal 起草。点流程图的节点查看依据和结果。
              通过「事项处理 → 处理记录」继续已提交的步骤。保存只更新本地台账，原事项保持不变。
            </p>
            <h3>6　待我处理</h3>
            <p>
              工作台右上角的「待我处理」汇总可访问的未完成记录，不限 Jira 创建日期。
              每次运行只列一条。点击可回到原步骤，审批、发送和对账仍需单独确认。
            </p>
          </div>
        </Modal>
      )}
    </div>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: '#585bea',
          borderRadius: 9,
          colorText: '#212a42',
          fontFamily: 'inherit',
          controlHeight: 36,
        },
      }}
    >
      <App />
    </ConfigProvider>
  </StrictMode>,
)

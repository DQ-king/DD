import { test, expect } from '@playwright/test'
import type { Run } from '../src/client'

test('项目成员工作台跨项目加载，筛选、搜索与失败隔离', async ({ page }) => {
  const calls: string[] = []
  const projects: Record<string, string> = { FEL2WD: '英国 POF', MEX: '墨西哥', AUH: '阿布扎比' }
  await page.route('**/api/v1/capabilities*', async (route) => {
    const original = await route.fetch({
      url: new URL('/api/v1/capabilities', route.request().url()).href,
    })
    await route.fulfill({
      json: { ...(await original.json()), projects, jira_home: true, source: 'jira' },
    })
  })
  await page.route('**/api/v1/runs?project=MEX', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/v1/recent/*', async (route) => {
    const key = route.request().url().split('/').at(-1)!
    calls.push(key)
    const created_at = '2026-12-26T10:00:00Z'
    if (key === 'AUH')
      return route.fulfill({ status: 403, json: { message: 'Jira 身份或项目权限无效' } })
    const first = key === 'FEL2WD'
    await route.fulfill({
      json: {
        project: key,
        people: first ? { a: '王悦', c: '李三' } : { b: '项目协作人' },
        start: '2026-12-25',
        through: '2026-12-27',
        cutoff: '2026-12-27T12:00:00Z',
        items: [
          {
            key: key + '-123',
            title: first ? '航班列表切换日期后筛选条件丢失' : '新增机位冲突检查提示',
            account: first ? 'a' : 'b',
            assignee: first ? '王悦' : '项目协作人',
            created_at,
            type: '缺陷',
            category: first ? 'todo' : 'doing',
            status: first ? '待处理' : '进行中',
            priority: '高',
            rank: 'high',
            url: 'https://jira.example.org/browse/' + key + '-123',
          },
        ],
      },
    })
  })
  await page.goto('/')
  await expect(page.locator('a.recent-row')).toHaveCount(2)
  const filter = page.getByLabel('筛选 Jira 项目')
  await expect(filter).toHaveValue('*')
  await expect(page.getByRole('alert')).toContainText('阿布扎比')
  await expect(page.locator('a.recent-row').filter({ hasText: 'FEL2WD-123' })).toContainText('王悦')
  for (const width of [1360, 920, 736, 390, 320]) {
    await page.setViewportSize({ width, height: 860 })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(0)
    if (process.env.SEAL_SCREENSHOTS)
      await page.screenshot({
        path: process.env.SEAL_SCREENSHOTS + '/recent-' + width + '.png',
        fullPage: true,
      })
  }
  const members = page.getByLabel('筛选负责人')
  await expect(members.locator('option')).toHaveCount(4)
  await members.selectOption('a')
  await expect(page.locator('a.recent-row')).toHaveCount(1)
  await expect(page.getByRole('button', { name: '处理 FEL2WD-123' })).toBeVisible()
  await filter.selectOption('MEX')
  await expect(members).toHaveValue('')
  await expect(members.locator('option')).toHaveCount(2)
  await expect(page).toHaveURL(/project=MEX/)
  await expect(page.locator('a.recent-row')).toHaveCount(1)
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(page.locator('a.recent-row')).toContainText('项目协作人')
  await filter.selectOption('*')
  await page.getByLabel('搜索近期 Jira').fill('王悦')
  await expect(page.locator('a.recent-row')).toHaveCount(1)
  await expect(page.locator('a.recent-row')).toHaveAttribute('href', /FEL2WD-123/)
  expect(calls.sort()).toEqual(Object.keys(projects).sort())
  await page.getByRole('button', { name: '重试失败项目' }).click()
  await expect.poll(() => calls.length).toBe(4)
  expect(calls[3]).toBe('AUH')
  await expect(page.getByRole('alert')).toContainText('阿布扎比')
  await page.getByLabel('搜索近期 Jira').fill('不存在的关键词')
  await expect(page.locator('.empty')).toContainText('没有匹配')
  await page.getByRole('button', { name: '清除筛选' }).click()
  await expect(page.locator('a.recent-row')).toHaveCount(2)
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect.poll(() => calls.length).toBe(7)
  await page.goto('/?project=MEX')
  await expect(filter).toHaveValue('MEX')
  await expect(page.locator('a.recent-row')).toHaveCount(1)
  expect(calls.slice(7)).toEqual(['MEX'])
})

test('从全部项目处理其他项目的单条事项，已转派时不进入流程', async ({ page }) => {
  await page.route('**/api/v1/flows?project=MEX', (route) => route.fulfill({ json: [] }))
  const item = {
    observed_at: '2026-12-27T12:00:00Z',
    run_id: 'test-run',
    page: 1,
    first_seen: true,
    case_id: 'test-case',
    key: 'MEX-22',
    title: '核对现场反馈',
    type: '缺陷',
    priority: '高',
    rank: 'high',
    status: '新建',
    category: 'todo',
    assignee: '同事',
    account: 'mex_user',
    created_at: '2026-12-26T10:00:00Z',
    url: 'https://jira.example.org/browse/MEX-22',
  }
  const projects = { FEL2WD: '英国 POF', MEX: '墨西哥' }
  await page.route('**/api/v1/capabilities*', async (route) => {
    const response = await route.fetch({
      url: new URL('/api/v1/capabilities', route.request().url()).href,
    })
    const query = new URL(route.request().url()).searchParams
    const project = query.get('project') as keyof typeof projects
    await route.fulfill({
      json: {
        ...(await response.json()),
        jira_home: true,
        source: 'jira',
        projects,
        project,
        project_name: projects[project],
      },
    })
  })
  await page.route('**/api/v1/recent/*', async (route) => {
    const key = route.request().url().split('/').at(-1)!
    await route.fulfill({
      json: {
        project: key,
        people: { mex_user: '同事' },
        items: key === 'MEX' ? [item] : [],
        start: '2026-12-25',
        through: '2026-12-27',
        cutoff: '2026-12-27T12:00:00Z',
      },
    })
  })
  let started = 0
  await page.route('**/api/v1/runs?project=MEX', async (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [] })
    started++
    expect(route.request().postDataJSON()).toEqual({
      task: 'jira.collect',
      mode: 'read_only',
      scope: 'MEX',
      input: {
        from: '2026-12-25',
        through: '2026-12-27',
        issue_key: 'MEX-22',
        assignees: ['mex_user'],
      },
    })
    await route.fulfill({ json: { run_id: 'test-run', status: 'QUEUED' } })
  })
  await page.route('**/runs/test-run?project=MEX', (route) =>
    route.fulfill({
      json: { status: 'SUCCEEDED', complete: true, counts: { distinct: started === 1 ? 0 : 1 } },
    }),
  )
  await page.route('**/runs/test-run/items?limit=2&project=MEX', (route) =>
    route.fulfill({ json: { items: [{ ...item, evidence_ref: 'test-evidence' }] } }),
  )
  await page.route('**/flows/options?evidence=test-evidence&project=MEX', async (route) => {
    await route.fulfill({
      json: {
        item: { ...item, evidence_ref: 'test-evidence' },
        goals: { follow: '跟进' },
        context: {},
        choices: [
          { label: '自动路由', id: 'auto', model: '', reason: '' },
          { label: '本地分析', id: 'local', model: '', reason: '' },
        ],
        revision: 1,
        complete: true,
      },
    })
  })
  await page.goto('/')
  const processItem = page.getByRole('button', { name: '处理 MEX-22' })
  await processItem.click()
  await expect(page.getByRole('alert')).toContainText('转派')
  await expect(page).not.toHaveURL(/view=flow/)
  await processItem.click()
  await expect(page).toHaveURL(/project=MEX&view=flow&evidence=test-evidence/)
  await expect(page.locator('.wf-title')).toContainText('MEX-22')
  expect(started).toBe(2)
})

test('多项目问答明确选项目，单条核验不覆盖项目查询，切换快照保留回答来源', async ({ page }) => {
  // Freeze both mocked responses before rendering. The page can request
  // history again as the test closes after a reload.
  const cfg = await (await page.request.get('/api/v1/capabilities')).json()
  const snapshot = async () => {
    const rows: Run[] = await (await page.request.get('/api/v1/runs?project=FEL2WD')).json()
    return rows.find((r) => r.complete)
  }
  await expect.poll(snapshot).toBeTruthy()
  const full = (await snapshot())!
  const latest = full.run_id
  await page.route('**/api/v1/capabilities*', async (route) => {
    await route.fulfill({
      json: {
        ...cfg,
        jira_home: true,
        projects: { FEL2WD: '英国 POF', MEX: '墨西哥' },
      },
    })
  })
  await page.route('**/api/v1/recent/*', (route) =>
    route.fulfill({ status: 403, json: { message: '测试环境' } }),
  )
  await page.route('**/api/v1/runs?project=FEL2WD', async (route) => {
    await route.fulfill({
      json: [
        {
          ...full,
          run_id: 'new-evidence',
          counts: { distinct: 1 },
          input: { ...full.input, issue_key: 'FEL2WD-444' },
        },
        full,
      ],
    })
  })
  await page.goto('/')
  await page.getByRole('button', { name: '问 Seal', exact: true }).click()
  await expect(page.getByLabel('继续提问')).toHaveCount(0)
  await page.getByRole('button', { name: '英国 POF · FEL2WD' }).click()
  const snapshots = page.getByLabel('选择问答快照')
  await expect(snapshots).toBeVisible()
  await expect(snapshots).toHaveValue(latest)
  await page.getByRole('button', { name: '汇总项目进展' }).click()
  await expect(page.locator('.reply')).toContainText('本次查询共')
  await snapshots.selectOption('new-evidence')
  await expect(page.locator('.ask-scope')).toContainText('仅此一项 · FEL2WD-444')
  await expect(page.locator('.ask-citation')).not.toContainText('FEL2WD-444')
  await page.getByLabel('继续提问').fill('看一下 MEX-1 的进展')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect(page.locator('.messages .error')).toContainText('切换到对应项目')
  await page.setViewportSize({ width: 320, height: 736 })
  const panel = page.locator('.chat .ant-drawer-body')
  expect(await panel.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: '打开菜单' }).click()
  await page.getByRole('button', { name: '运行记录' }).click()
  await expect(page).toHaveURL(/view=history/)
  await page.reload()
  await expect(page.locator('.runlist')).toContainText('单项核验 · FEL2WD-444')
})

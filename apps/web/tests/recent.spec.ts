import { test, expect } from '@playwright/test'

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
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect.poll(() => calls.length).toBe(6)
  await page.goto('/?project=MEX')
  await expect(filter).toHaveValue('MEX')
  await expect(page.locator('a.recent-row')).toHaveCount(1)
  expect(calls.slice(6)).toEqual(['MEX'])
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

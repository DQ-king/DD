import { test, expect } from '@playwright/test'

test('工作台可以更改、恢复日期，并保持创建与更新时间独立', async ({ page }) => {
  const cfg = await (await page.request.get('/api/v1/capabilities')).json()
  const projects = { FEL2WD: '英国 POF', MEX: '墨西哥' }
  const calls: string[] = []
  const key = 'FEL2WD-101'
  await page.route('**/api/v1/capabilities*', (r) =>
    r.fulfill({
      json: {
        ...cfg,
        projects,
        jira_home: true,
        fix_board: true,
        fix_reporter: 'qiang.deng',
        today: '2026-12-28',
        source: 'jira',
      },
    }),
  )
  await page.route('**/api/v1/runs?project=FEL2WD', (r) => r.fulfill({ json: [] }))
  await page.route(/\/api\/v1\/(recent\/|jira\/fixes)/, (r) => {
    const u = new URL(r.request().url())
    calls.push(u.pathname.split('/').at(-1) + u.search)
    const project = u.pathname.split('/').at(-1) === 'MEX' ? 'MEX' : 'FEL2WD'
    const start = u.searchParams.get('from') || '2026-12-26'
    return r.fulfill({
      json: {
        project,
        people: { lin: '林夏' },
        start,
        through: u.searchParams.get('through') || '2026-12-28',
        cutoff: '2026-12-28T10:00:00Z',
        items:
          !u.pathname.includes('fixes') && project === 'FEL2WD'
            ? [
                {
                  key,
                  title: '核验日期',
                  assignee: '林夏',
                  account: 'lin',
                  created_at: start + 'T08:00:00Z',
                  category: 'doing',
                  status: '处理中',
                  type: '缺陷',
                  priority: '高',
                  rank: 'high',
                  url: 'https://jira.example.org/browse/' + key,
                },
              ]
            : [],
      },
    })
  })
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  const from = page.getByLabel('开始日期')
  const through = page.getByLabel('结束日期')
  await page.goto('/')
  await expect.poll(() => calls.length).toBe(2)
  expect(calls.sort()).toEqual(['FEL2WD', 'MEX'])
  const dates = button('选择 Jira 创建日期')
  await dates.click()
  await expect(from).toHaveValue('2026-12-26')
  await from.fill('2026-02-01')
  await through.fill('2026-01-31')
  await expect(button('应用日期')).toBeDisabled()
  await through.fill('2026-02-08')
  await button('应用日期').click()
  await expect.poll(() => calls.length).toBe(4)
  expect(calls.slice(2).sort()).toEqual([
    'FEL2WD?from=2026-02-01&through=2026-02-08',
    'MEX?from=2026-02-01&through=2026-02-08',
  ])
  await page.getByLabel('筛选 Jira 项目').selectOption('FEL2WD')
  await expect(dates).toContainText('2026-02-01')
  await page.reload()
  await expect.poll(() => calls.length).toBe(5)
  expect(calls[4]).toBe('FEL2WD?from=2026-02-01&through=2026-02-08')
  await button('FMS Fix').click()
  const updated = button('选择 Fix 更新时间')
  await expect(updated).toContainText('近 90 天')
  await updated.click()
  await button('近 30 天').click()
  await button('应用日期').click()
  await expect
    .poll(() => calls.at(-1))
    .toBe('fixes?from=2026-11-29&through=2026-12-28&match=combined&project=FEL2WD')
  await page.reload()
  await expect(updated).toContainText('2026-11-29')
  await page.getByLabel('Fix 来源').selectOption('reported')
  await expect
    .poll(() => calls.at(-1))
    .toBe('fixes?from=2026-11-29&through=2026-12-28&match=reported&project=FEL2WD')
  await updated.click()
  await button('全部时间').click()
  await expect.poll(() => calls.at(-1)).toBe('fixes?days=0&match=reported&project=FEL2WD')
  const beforeReload = calls.length
  await page.reload()
  await expect(updated).toContainText('全部时间')
  await expect(page.getByLabel('Fix 来源')).toHaveValue('reported')
  await expect
    .poll(() => calls.slice(beforeReload))
    .toEqual(['fixes?days=0&match=reported&project=FEL2WD'])
  await updated.click()
  await button('近 90 天').click()
  await button('应用日期').click()
  await expect.poll(() => calls.at(-1)).toBe('fixes?days=90&match=reported&project=FEL2WD')
  await expect(page).not.toHaveURL(/fixDays|fixFrom/)
  await button('近期 Jira').click()
  await expect(dates).toContainText('02-08')
  await expect(page.locator('a.recent-row')).toHaveCount(1)
  let sent: unknown
  await page.route('**/api/v1/runs?project=FEL2WD', (r) => {
    if (r.request().method() === 'GET') return r.fulfill({ json: [] })
    sent = r.request().postDataJSON().input
    return r.fulfill({ status: 409, json: { message: '模拟中止' } })
  })
  await button('处理 ' + key).click()
  await expect
    .poll(() => sent)
    .toEqual({ issue_key: key, from: '2026-02-01', through: '2026-02-08', assignees: ['lin'] })
  await button('事项列表').click()
  await button('修改查询日期').click()
  await expect(from).toHaveValue('2026-02-01')
  await expect(through).toHaveValue('2026-02-08')
  await button('取消').click()
  await button('工作台').click()
  await page.setViewportSize({ width: 320, height: 820 })
  await dates.click()
  await expect(button('恢复近 3 天')).toBeVisible()
  await expect(page.locator('.date-presets .btn')).toHaveCount(4)
  expect(
    await page.locator('.ant-modal-body').evaluate((e) => e.scrollWidth - e.clientWidth),
  ).toBeLessThanOrEqual(2)
  await button('恢复近 3 天').click()
  await expect.poll(() => calls.at(-1)).toBe('FEL2WD')
  await expect(dates).toContainText('近 3 天')
  await expect(page).not.toHaveURL(/boardFrom/)
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(0)
})

test('列表及收藏在窄屏也能调整查询日期，历史快照保持原范围', async ({ page }) => {
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await page.goto('/?view=items')
  await expect(page.locator('.row').first()).toBeVisible()
  const label = button('修改查询日期')
  const original = await label.innerText()
  for (const width of [1010, 715, 375, 320]) {
    await page.setViewportSize({ width, height: 780 })
    await expect(label).toBeVisible()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(0)
  }
  await label.click()
  await button('近 3 天').click()
  const start = await page.getByLabel('开始日期').inputValue()
  // Keep this browser's new snapshot local to the test. The shared fixture
  // server must keep its original seven-day run for other workbench tests.
  const history = await (await page.request.get('/api/v1/runs?project=FEL2WD')).json()
  const latest = {
    ...history[0],
    run_id: 'dates-only',
    input: { ...history[0].input, from: start },
    counts: { distinct: 0, fresh: 0, known: 0 },
  }
  await page.route('**/api/v1/runs?project=FEL2WD', (r) => {
    if (r.request().method() === 'POST') {
      expect(r.request().postDataJSON().input.from).toBe(start)
      return r.fulfill({ json: latest })
    }
    return r.fulfill({ json: [latest, ...history] })
  })
  await page.route('**/api/v1/runs/dates-only?*', (r) => r.fulfill({ json: latest }))
  await page.route('**/api/v1/runs/dates-only/timeline?*', (r) => r.fulfill({ json: [] }))
  await button('开始查询').click()
  await expect(label).toContainText(start)
  await expect(page.locator('.notice')).toHaveCount(0)
  await label.click()
  await expect(page.getByLabel('开始日期')).toHaveValue(start)
  await button('取消').click()
  await button('打开菜单').click()
  await button('我的收藏').click()
  await expect(label).toContainText(start)
  await page.getByRole('button', { name: /查询历史|历史查询/ }).click()
  await page.locator('.runlist button').last().click()
  await button('查看事项').click()
  await expect(label).toContainText(original)
})

import { test, expect } from '@playwright/test'

test('全员首页跨项目加载，筛选、搜索与失败隔离', async ({ page }) => {
  const calls: string[] = []
  const projects: Record<string, string> = { FEL2WD: '英国 POF', MEX: '墨西哥', AUH: '阿布扎比' }
  await page.route('**/api/v1/capabilities*', async (route) => {
    const original = await route.fetch()
    await route.fulfill({
      json: { ...(await original.json()), projects, jira_home: true, source: 'jira' },
    })
  })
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
        start: '2026-12-25',
        through: '2026-12-27',
        cutoff: '2026-12-27T12:00:00Z',
        items: [
          {
            key: key + '-123',
            title: first ? '航班列表切换日期后筛选条件丢失' : '新增机位冲突检查提示',
            assignee: first ? '未分配' : '项目协作人',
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
  await expect(page.locator('a.recent-row').filter({ hasText: 'FEL2WD-123' })).toContainText(
    '未分配',
  )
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
  await filter.selectOption('MEX')
  await expect(page.locator('a.recent-row')).toHaveCount(1)
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expect(page.locator('a.recent-row')).toContainText('项目协作人')
  await filter.selectOption('*')
  await page.getByLabel('搜索近期 Jira').fill('未分配')
  await expect(page.locator('a.recent-row')).toHaveCount(1)
  await expect(page.locator('a.recent-row')).toHaveAttribute('href', /FEL2WD-123/)
  expect(calls.sort()).toEqual(Object.keys(projects).sort())
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect.poll(() => calls.length).toBe(6)
})

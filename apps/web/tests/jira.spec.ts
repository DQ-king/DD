import { test, expect } from '@playwright/test'

test('工作台从原单查看描述，创建 Fix 前预览，按版本独立统计并支持窄屏', async ({ page }) => {
  const cfg = await (await page.request.get('/api/v1/capabilities')).json()
  const key = 'FEL2WD-1001',
    fix = 'FMS-7001'
  const people = { lin: '林夏', dev: '陈远' }
  const range = {
    project: 'FEL2WD',
    people,
    start: '2026-12-25',
    through: '2026-12-27',
    cutoff: '2026-12-27T12:00:00Z',
  }
  const item = {
    key,
    title: '切换日期后列表条件丢失',
    type: '缺陷',
    status: '新建',
    category: 'todo',
    assignee: '林夏',
    account: 'lin',
    priority: '高',
    rank: 'high',
    created_at: range.cutoff,
    url: 'https://jira.example.org/browse/' + key,
  }
  const details = {
    ...item,
    kind: '缺陷',
    members: people,
    owner: 'lin',
    description: '返回列表后，日期被重置。',
    fix: false,
    writable: true,
    create_block: '',
    pending: '',
    snapshot: 's',
    versions: [],
    related: {},
  }
  const fixItem = {
    ...item,
    key: fix,
    updated_at: range.cutoff,
    versions: ['POF 3.2'],
    origins: [key],
    type: 'Bugfix',
  }
  let confirmed = 0
  await page.route('**/api/v1/capabilities*', (r) =>
    r.fulfill({ json: { ...cfg, fix_board: true, jira_home: true, source: 'jira' } }),
  )
  await page.route('**/api/v1/recent/*', (r) => r.fulfill({ json: { ...range, items: [item] } }))
  await page.route('**/api/v1/jira/**', (r) => {
    const url = new URL(r.request().url())
    expect(url.searchParams.get('project')).toBe('FEL2WD')
    if (url.pathname.endsWith('/fixes'))
      return r.fulfill({
        json: { ...range, items: [fixItem, { ...fixItem, key: 'FMS-3', versions: [] }] },
      })
    if (url.pathname.endsWith(key)) return r.fulfill({ json: details })
    if (url.pathname.endsWith(fix))
      return r.fulfill({
        json: { ...details, ...fixItem, fix: true, kind: 'Bugfix', related: { [key]: 'fixes' } },
      })
    if (url.pathname.endsWith('/options'))
      return r.fulfill({ json: { members: people, links: { '5-outward': 'fixes' } } })
    if (url.pathname.endsWith('/preview')) {
      expect(r.request().postDataJSON()).toMatchObject({
        snapshot: 's',
        action: 'create',
        link: '5-outward',
        owner: 'dev',
      })
      return r.fulfill({
        json: { actor: 'lin', expires: 12345, signature: 'token', lines: ['创建 FMS Bugfix'] },
      })
    }
    expect(url.pathname.endsWith('/confirm')).toBeTruthy()
    expect(r.request().postDataJSON()).toMatchObject({
      confirmed: true,
      preview: { signature: 'token' },
    })
    confirmed++
    return r.fulfill({ json: { state: 'VERIFIED', message: '核验通过', target: fix } })
  })
  await page.goto('/')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  const rows = page.locator('a.recent-row')
  await rows.first().click()
  await expect(page.locator('.jd-description')).toHaveText(details.description)
  await button('创建 Fix').click()
  await page.getByLabel('Fix 负责人').selectOption('dev')
  await page.getByLabel('Issue Links · 从新 Fix 指向原单').selectOption('5-outward')
  await button('预览变更').click()
  await expect(page.locator('.jd-preview')).toContainText('创建 FMS Bugfix')
  expect(confirmed).toBe(0)
  await button('确认写入 Jira').click()
  await expect(page.locator('.jd-title')).toContainText(fix)
  await expect(page.locator('.jd-summary')).toContainText('POF 3.2')
  expect(confirmed).toBe(1)
  await page.keyboard.press('Escape')
  await button('FMS Fix').click()
  await expect(rows).toHaveCount(2)
  await page.getByLabel('筛选 Fix Version').selectOption('=POF 3.2')
  await expect(page.locator('.stat.all b')).toHaveText('1')
  await expect(rows).toContainText(fix)
  await page.getByLabel('筛选 Fix Version').selectOption('-')
  await expect(rows).toContainText('FMS-3')
  await page.setViewportSize({ width: 320, height: 780 })
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(0)
  await page.getByLabel('搜索近期 Jira').fill('https://jira.example.org/browse/' + key)
  await button('直接打开 ' + key).click()
  await expect(page.locator('.jd-description')).toHaveText(details.description)
  await expect(page.locator('.jd-title')).toHaveText(key)
})

import { expect, test } from '@playwright/test'

test('FMS 名单筛选、批量选择、身份保留与代码仓切换', async ({ page }) => {
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  const writes: string[] = []
  page.on('request', (r) => {
    if (r.method() === 'POST') writes.push(r.url())
  })
  await page.goto('/?view=connections&setup=people')
  await expect(page.getByText('演示名单', { exact: true })).toBeVisible()
  const people = page.locator('.fms-grid input')
  const search = page.getByLabel('搜索 FMS 人员')
  const filter = page.getByLabel('筛选 FMS 人员')
  await expect(people).toHaveCount(9)
  await filter.selectOption('assigned')
  await expect(people).toHaveCount(7)
  await search.fill('林夏')
  await expect(people).toHaveCount(1)
  await page
    .getByText(/跨平台身份/)
    .first()
    .click()
  await page.getByLabel('GitLab 用户名').first().fill('lindev')
  await button('取消勾选').click()
  await expect(page.locator('.fms-stats')).toContainText('移除 1')
  await button('全选结果').click()
  const lin = page.locator('.member-line').filter({ has: page.locator('input[value="lin"]') })
  await expect(lin.getByLabel('GitLab 用户名')).toHaveValue('lindev')
  await expect(lin.getByLabel('角色')).toHaveValue('协调人')
  await search.fill('TAN')
  await expect(people).toHaveCount(0)
  await filter.selectOption('all')
  await button('全选结果').click()
  await expect(page.locator('.fms-stats')).toContainText('新增 1')
  await expect(page.locator('.member-line')).toHaveCount(6)
  await filter.selectOption('selected')
  await people.click()
  await expect(people).toHaveCount(0)
  await expect(page.locator('.member-line')).toHaveCount(5)
  for (const width of [950, 390, 320]) {
    await page.setViewportSize({ width, height: 800 })
    expect(
      await page.locator('.center-body').evaluate((el) => el.scrollWidth - el.clientWidth),
    ).toBeLessThanOrEqual(1)
  }
  await button('项目管理').click()
  const repo = page.getByLabel('默认代码仓库')
  await repo.selectOption('project-code/pof/fms/task_executor')
  await expect(page.getByLabel(/代码仓库（每行/)).toHaveValue(
    'project-code/pof/fms/task_executor\nproject-code/pof/fms',
  )
  page.once('dialog', (dialog) => dialog.accept())
  await page.locator('.center-bottom').getByText('关闭').click()
  await expect(page.locator('.control-center')).toHaveCount(0)
  await expect(page).not.toHaveURL(/setup=/)
  expect(writes).toEqual([])
})

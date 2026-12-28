import { expect, test, type Page } from '@playwright/test'

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })

test('工作台待办能重开原草稿，完成后退出待办，兼容窄屏', async ({ page }) => {
  await page.goto('/')
  const row = page.locator('.row').nth(3)
  const key = await row.locator('.key').innerText()
  await row.locator('.issue-process').click()
  await page.getByLabel('补充说明').fill('核对昨天的沟通结论')
  await button(page, '开始处理').click()
  await expect(page.getByLabel('人工确认内容')).toHaveValue(/核对昨天的沟通结论/)
  const fid = new URL(page.url()).searchParams.get('flowId')
  await button(page, '工作台').click()
  await button(page, '待我处理').click()
  const link = page.locator('.ib-row').filter({ hasText: key })
  await expect(link).toContainText('草稿待确认')
  await expect(link).not.toContainText('昨天的沟通结论')
  await expect(link).toHaveAttribute('href', new RegExp('project=FEL2WD&view=flow&flowId=' + fid))
  await expect(page).toHaveURL(/setup=inbox/)
  await page.reload()
  await expect(link).toBeVisible()
  for (const width of [1260, 390, 320]) {
    await page.setViewportSize({ width, height: 780 })
    await expect
      .poll(() =>
        page.locator('.ib-drawer .ant-drawer-body').evaluate((el) => {
          const rect = el.getBoundingClientRect()
          return rect.left >= -1 && rect.right <= innerWidth + 1
        }),
      )
      .toBe(true)
    expect(
      await page
        .locator('.ib-drawer .ant-drawer-body')
        .evaluate((el) => el.scrollWidth - el.clientWidth),
    ).toBeLessThanOrEqual(1)
    if (process.env.SEAL_SCREENSHOTS)
      await page.screenshot({
        animations: 'disabled',
        path: process.env.SEAL_SCREENSHOTS + '/inbox-' + width + '.png',
      })
  }
  await link.click()
  await expect(page.getByLabel('人工确认内容')).toHaveValue(/核对昨天的沟通结论/)
  await button(page, '确认并保存到本地').click()
  await expect(page.locator('.wf-tag.SAVED')).toBeVisible()
  await page.goto('/?setup=inbox')
  await expect(page.locator('.ib-empty, .ib-summary')).toBeVisible()
  await expect(link).toHaveCount(0)
})

test('工作流待办只导航至原实例，不会自动推进', async ({ page }) => {
  await page.goto('/')
  await page.locator('.issue-process').nth(4).click()
  await button(page, '使用已发布工作流').click()
  await button(page, '从模板创建 事项跟进').click()
  await page.getByLabel('模板名称').fill('待办入口核验')
  await button(page, '发布').click()
  await button(page, '确认发布').click()
  await button(page, '运行').click()
  await button(page, '开始运行').click()
  await expect(page.locator('[data-kind=review].WAITING')).toBeVisible()
  const id = new URL(page.url()).searchParams.get('instance')
  const writes: string[] = []
  page.on('request', (r) => {
    if (r.method() === 'POST') writes.push(r.url())
  })
  await page.goto('/?setup=inbox')
  const link = page.locator('.ib-row').filter({ hasText: '待办入口核验' })
  await expect(link).toContainText('定稿待确认')
  await link.click()
  await expect(page.locator('[data-kind=review].WAITING')).toBeVisible()
  expect(new URL(page.url()).searchParams.get('instance')).toBe(id)
  expect(writes).toEqual([])
})

test('项目切换不混用旧结果，读取出错可以重试，未知通知仅提供核对入口', async ({ page }) => {
  await page.route('**/api/v1/capabilities*', async (route) => {
    const res = await route.fetch()
    await route.fulfill({
      json: { ...(await res.json()), projects: { FEL2WD: '英国 POF', MX: '项目乙' } },
    })
  })
  let failed = false
  const entry = {
    project: 'MX',
    source: 'studio',
    id: 'test-record',
    key: 'MX-7',
    title: '核对交付计划',
    name: '交付跟进 · v3',
    kind: 'unknown',
    reason: '投递待对账',
    action: '查看对账',
    observed: '2026-11-03T00:00:00Z',
    updated: '2026-12-22T10:00:00Z',
  }
  await page.route('**/api/v1/inbox?*', async (route) => {
    const project = new URL(route.request().url()).searchParams.get('project')
    if (project === 'MX' && !failed) {
      failed = true
      return route.fulfill({ status: 409, json: { message: '项目范围已变化' } })
    }
    const entries = project === 'FEL2WD' ? [] : [entry]
    return route.fulfill({
      json: { total: entries.length, issues: entries.length, attention: entries.length, entries },
    })
  })
  await page.goto('/?setup=inbox')
  await expect(page.locator('.ib-empty')).toBeVisible()
  const selector = page.getByLabel('筛选待办项目')
  await selector.selectOption('*')
  await expect(page.locator('.ib-row')).toContainText('查看对账')
  await expect(page.locator('.ib-row')).toHaveAttribute(
    'href',
    '/?project=MX&view=studio&instance=test-record',
  )
  await selector.selectOption('MX')
  await expect(page.getByRole('alert')).toContainText('项目范围已变化')
  await expect(page.locator('.ib-row')).toHaveCount(0)
  await button(page, '重试').click()
  await expect(page.locator('.ib-summary')).toContainText('1 条审批或通知')
  await expect(page.locator('.ib-row')).not.toContainText('重发')
  await selector.selectOption('FEL2WD')
  await expect(page.locator('.ib-empty')).toBeVisible()
})

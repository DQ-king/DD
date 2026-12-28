import { expect, test, type Page } from '@playwright/test'

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })

test('从详情发起辅助处理，核对草稿和终稿，保存后回看及导出', async ({ page }) => {
  await page.goto('/')
  const row = page.locator('.row').first()
  const key = await row.locator('.key').innerText()
  await row.locator('.item-title').click()
  await button(page, '处理此事项').click()
  await expect(page.locator('.wf-title')).toContainText(key)
  await expect(page.locator('.wf-node')).toHaveCount(5)
  await page.getByLabel('处理目标').selectOption('diagnose')
  await page.getByLabel('补充说明').fill('询问复现路径')
  await button(page, '开始处理').click()
  const final = page.getByLabel('人工确认内容')
  await expect(final).toHaveValue(/询问复现路径/)
  await expect(page).toHaveURL(/flowId=/)
  await page.reload()
  await expect(final).toHaveValue(/询问复现路径/)
  await final.fill('终稿：请提供复现条件和影响范围。')
  await button(page, '处理草稿').click()
  await expect(page.locator('.wf-inspect .wf-output')).toContainText('询问复现路径')
  await button(page, '人工确认').click()
  await expect(final).toHaveValue(/终稿/)
  await button(page, '确认并保存到本地').click()
  await expect(page.locator('.wf-tag.SAVED')).toBeVisible()
  await expect(page.locator('.wf-node.done')).toHaveCount(5)
  const download = page.waitForEvent('download')
  await button(page, '导出记录').click()
  const file = await download
  expect(file.suggestedFilename()).toContain(key)
  const stream = await file.createReadStream()
  let text = ''
  for await (const buf of stream) text += buf.toString()
  expect(text).toContain('终稿')
  expect(text).toContain('询问复现路径')
  await button(page, '重新发起').click()
  await expect(page.locator('.wf-launch')).toBeVisible()
  await button(page, '处理记录').click()
  await page.locator('.wf-choice').filter({ hasText: key }).first().click()
  await expect(page.locator('.wf-inspect')).toContainText('终稿')
})

test('手动流程可以先补缺口，刷新后继续，取消后不再允许确认', async ({ page }) => {
  await page.goto('/')
  await page.locator('.issue-process').first().click()
  await button(page, '手动逐步').click()
  await button(page, '开始处理').click()
  await expect(page.locator('.wf-node.ready')).toHaveCount(2)
  await button(page, '待确认信息').click()
  await page.getByLabel('待确认信息内容').fill('还缺一项证据')
  await button(page, '确认这一步').click()
  await expect(page.locator('.wf-node.done')).toHaveCount(2)
  await page.reload()
  await button(page, '处理草稿').click()
  await expect(page.getByLabel('处理草稿内容')).toHaveCount(0)
  await button(page, '待确认信息').click()
  await expect(page.locator('.wf-inspect')).toContainText('还缺一项证据')
  await button(page, '梳理现状').click()
  await button(page, '确认这一步').click()
  await page.getByLabel('处理草稿内容').fill('跟进现场证据')
  await button(page, '提交草稿').click()
  await expect(page.getByLabel('人工确认内容')).toHaveValue('跟进现场证据')
  await button(page, '取消处理').click()
  await button(page, '确认取消').click()
  await expect(page.locator('.wf-tag.CANCELLED')).toBeVisible()
  await expect(button(page, '确认并保存到本地')).toHaveCount(0)
})

test('多种屏宽保持五个节点可见，切换事项和路由定位', async ({ page }) => {
  await page.goto('/')
  const key = await page.locator('.row .key').nth(1).innerText()
  await button(page, '事项处理').click()
  await expect(page.locator('.wf-node')).toHaveCount(5)
  for (const width of [1440, 1160, 930, 800, 600, 480, 390, 320]) {
    await page.setViewportSize({ width, height: 900 })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
      String(width),
    ).toBeLessThanOrEqual(0)
    expect(
      await page.locator('.wf-node').evaluateAll((nodes) =>
        nodes.every((n) => {
          const r = n.getBoundingClientRect()
          return r.x >= 0 && r.right <= window.innerWidth && n.scrollWidth <= n.clientWidth + 1
        }),
      ),
      String(width),
    ).toBe(true)
  }
  await button(page, '切换事项').click()
  await page.getByLabel('搜索待处理事项').fill(key)
  await page.locator('.wf-choice').first().click()
  await expect(page.locator('.wf-title')).toContainText(key)
  await button(page, '模型路由').click()
  await expect(page.getByLabel('任务类型')).toHaveValue('issue.plan')
})

test('模型接收范围须逐次确认，页面的可用性提示无法绕开服务端授权', async ({ page }) => {
  // Simulate a stale page that still lists an external model. The real API remains local only.
  await page.route('**/api/v1/flows/options?*', async (route) => {
    const response = await route.fetch()
    const opts = await response.json()
    const choice = opts.choices.find((c: { id: string }) => c.id === 'DSH')
    choice.reason = ''
    await route.fulfill({ response, json: opts })
  })
  let starts = 0
  page.on('request', (req) => {
    if (new URL(req.url()).pathname === '/api/v1/flows' && req.method() === 'POST') starts++
  })
  await page.goto('/')
  const row = page.locator('.row').first()
  const key = await row.locator('.key').innerText()
  await row.locator('.issue-process').click()
  await page.getByLabel('选择模型').selectOption('DSH')
  await page.getByLabel('补充说明').fill('核实新的影响范围')
  await button(page, '开始处理').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('DSH/')
  await expect(dialog).toContainText('核实新的影响范围')
  await expect(dialog).not.toContainText(key)
  await dialog.getByRole('button', { name: /取\s*消/ }).click()
  await expect(dialog).toBeHidden()
  expect(starts).toBe(0)
  await button(page, '开始处理').click()
  await button(page, '确认并生成').click()
  await expect(page.locator('.wf-alert')).toContainText('模型未授权或已暂停')
  expect(starts).toBe(1)
})

test('同一 Jira 再查询后仍能继续上次处理，沿用当时快照', async ({ page }) => {
  await page.goto('/')
  // Today's simulated creation times shift on the hour. Yesterday's issue has stable facts.
  const row = page.locator('.row').filter({ hasText: '航班动态看板数据刷新异常' })
  const key = await row.locator('.key').innerText()
  await row.locator('.item-title').click()
  await button(page, '处理此事项').click()
  await page.getByLabel('补充说明').fill('我还要跟进交付日期')
  await button(page, '开始处理').click()
  await expect(page.getByLabel('人工确认内容')).toHaveValue(/我还要跟进交付日期/)
  const id = new URL(page.url()).searchParams.get('flowId')
  await button(page, '工作台').click()
  await button(page, '查询 Jira').click()
  await page.getByText('开始查询', { exact: true }).click()
  await expect(page.locator('.notice')).toHaveCount(0)
  await page.locator('.row').filter({ hasText: key }).first().locator('.item-title').click()
  await button(page, '处理此事项').click()
  await expect(page.locator('.wf-resume')).toContainText('上次')
  await button(page, '继续处理').click()
  await expect(page.getByLabel('人工确认内容')).toHaveValue(/我还要跟进交付日期/)
  expect(new URL(page.url()).searchParams.get('flowId')).toBe(id)
})

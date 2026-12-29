import { expect, test, type Page } from '@playwright/test'
import { resolve } from 'node:path'
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
async function publish(page: Page) {
  await button(page, '发布').click()
  await button(page, '确认发布').click()
  await expect(button(page, '运行')).toBeVisible()
}
async function library(page: Page) {
  await page.goto('/?view=studio')
  await expect(page.locator('.st-cards')).toBeVisible()
}
test('拖拽风险检查，切换条件，保存草稿，发布与回看版本', async ({ page }) => {
  await library(page)
  await button(page, '从模板创建 事项跟进').click()
  await page.getByLabel('模板名称').fill('高优排查流程')
  const target = page.locator('[data-link="2"]')
  // Wait for the canvas to fit, then move inside the drop target before
  // releasing. Chromium needs a dragover event after entering the link.
  await target.hover()
  await page.locator('[data-tool=risk]').hover()
  const box = await target.boundingBox()
  if (!box) throw Error('未找到连线插入点')
  const x = box.x + box.width / 2
  const y = box.y + box.height / 2
  await page.mouse.down()
  await page.mouse.move(x - 2, y, { steps: 20 })
  await page.mouse.move(x, y, { steps: 3 })
  await expect(target).toHaveAttribute('data-drop', 'true')
  await page.mouse.up()
  await expect(page.locator('.st-node')).toHaveCount(6)
  await button(page, '撤销').click()
  await expect(page.locator('.st-node')).toHaveCount(5)
  await button(page, '重做').click()
  await button(page, '试运行').click()
  await expect(page.locator('[data-kind=risk].DONE')).toBeVisible()
  await expect(page.getByLabel('步骤内容')).toHaveValue(/优先核实交付阻塞/)
  await page.getByLabel('推演样本').selectOption('normal')
  await expect(page.locator('[data-kind=risk].SKIPPED')).toBeVisible()
  await page.getByLabel('推演样本').selectOption('unknown')
  await expect(page.locator('[data-kind=risk].FAILED')).toBeVisible()
  await button(page, '退出试运行').click()
  await button(page, '保存草稿').click()
  await expect(page).toHaveURL(/template=/)
  await page.reload()
  await expect(page.getByLabel('模板名称')).toHaveValue('高优排查流程')
  await publish(page)
  await expect(page.locator('.st-bar .st-tag')).toHaveText(/v1/)
  await page.locator('[data-kind=risk]').click()
  await page.getByLabel('执行条件').selectOption('all')
  await publish(page)
  await expect(page.locator('.st-bar .st-tag')).toHaveText(/v2/)
  await button(page, '历史版本').click()
  await page.locator('.st-rev').filter({ hasText: 'v1' }).getByRole('button').click()
  await page.locator('[data-kind=risk]').click()
  await expect(page.getByLabel('执行条件')).toHaveValue('high')
  await publish(page)
  await expect(page.locator('.st-bar .st-tag')).toHaveText(/v3/)
})
test('从事项带入快照，手动提交，刷新续办，历史查看终稿', async ({ page }) => {
  await page.goto('/')
  const row = page.locator('.row').first()
  const key = await row.locator('.key').innerText()
  await row.locator('.issue-process').click()
  await button(page, '使用已发布工作流').click()
  await expect(page.locator('.st-context')).toContainText(key)
  await button(page, '从模板创建 验收准备').click()
  await publish(page)
  await button(page, '运行').click()
  await expect(page.getByRole('dialog', { name: '运行已发布工作流' })).toContainText(key)
  await page.getByLabel('处理方式').selectOption('manual')
  await button(page, '开始运行').click()
  await expect(page).toHaveURL(/instance=/)
  await expect(page.locator('.st-node.WAITING')).toHaveCount(2)
  await button(page, '提交并继续').click()
  await expect(page.locator('.st-node.WAITING')).toHaveCount(1)
  await page.reload()
  await button(page, '提交并继续').click()
  await expect(page.locator('.st-node[data-kind=ask].WAITING')).toBeVisible()
  await page.getByLabel('步骤内容').fill('测试环境已提供')
  await button(page, '提交并继续').click()
  await expect(page.getByLabel('步骤内容')).toHaveValue(/测试环境已提供/)
  // Hold the draft request open. Input on the previous step must be locked
  // until the server has supplied the editable final review.
  let release!: () => void
  const hold = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route(
    '**/studio/runs/*/advance*',
    async (route) => {
      await hold
      await route.continue()
    },
    { times: 1 },
  )
  await button(page, '提交并继续').click()
  try {
    await expect(page.getByLabel('步骤内容')).toBeDisabled()
  } finally {
    release()
  }
  await expect(page.locator('.st-node[data-kind=review].WAITING')).toBeVisible()
  await page.getByLabel('步骤内容').fill('核对验收依据')
  await button(page, '确认并保存到本地').click()
  await expect(page.locator('.st-node[data-kind=review].DONE')).toBeVisible()
  await button(page, '返回工作流记录').click()
  await page.locator('button.st-listrow').filter({ hasText: key }).first().click()
  await expect(page.locator('.st-output')).toContainText('核对验收依据')
})
test('导入原型草稿、断线阻止发布、拖动端口重连', async ({ page }) => {
  await library(page)
  await page
    .locator('.st-top input[type=file]')
    .setInputFiles(
      resolve(import.meta.dirname, '../../../docs/workflow-studio/Seal-risk-example.json'),
    )
  await expect(page.locator('.st-node')).toHaveCount(6)
  await page.locator('[data-link="1"]').click()
  await button(page, '断开连线').click()
  await expect(button(page, '发布')).toBeDisabled()
  const a = await page.locator('[data-step=source] .source').boundingBox()
  const b = await page.locator('[data-step=gaps] .target').boundingBox()
  if (!a || !b) throw Error('未找到端口')
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2)
  await page.mouse.down()
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 16 })
  await page.mouse.up()
  await expect(button(page, '发布')).toBeEnabled()
  await expect(page.locator('.react-flow__edge')).toHaveCount(6)
  const download = page.waitForEvent('download')
  await button(page, '导出草稿').click()
  expect((await download).suggestedFilename()).toMatch(/json$/)
})
test('窄屏点选插入与试运行', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await library(page)
  await button(page, '新建工作流').click()
  await button(page, '节点库').click()
  await page.locator('[data-tool=ask]').click()
  await page.locator('[data-link="2"]').click()
  await expect(page.locator('.st-node')).toHaveCount(6)
  for (const width of [320, 390, 720, 1100, 1440]) {
    await page.setViewportSize({ width, height: 870 })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(0)
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await button(page, '试运行').click()
  await page.getByLabel('步骤内容').fill('模拟信息')
  await button(page, '提交并继续').click()
  await expect(page.getByLabel('步骤内容')).toHaveValue(/模拟信息/)
  await button(page, '模拟确认').click()
  await expect(page.locator('.st-track')).toContainText('推演完成')
})

test('条件分支、审批驳回、模拟发送及刷新续办', async ({ page }) => {
  await page.goto('/')
  await page.locator('.row').first().locator('.issue-process').click()
  await button(page, '使用已发布工作流').click()
  await button(page, '从模板创建 交付跟进').click()
  await expect(page.locator('.st-node')).toHaveCount(11)
  await page.locator('[data-kind=condition]').click()
  await expect(page.getByLabel('分支条件')).toHaveValue('high')
  await button(page, '试运行').click()
  await expect(page.locator('[data-kind=plan].DONE')).toBeVisible()
  await page.getByLabel('推演样本').selectOption('normal')
  await expect(page.locator('[data-kind=plan].SKIPPED')).toBeVisible()
  await button(page, '确认定稿并送审').click()
  await button(page, '驳回').click()
  await expect(page.locator('.st-track')).toContainText('已取消')
  await button(page, '重新推演').click()
  await button(page, '确认定稿并送审').click()
  await button(page, '模拟通过').click()
  await button(page, '模拟发送').click()
  await expect(page.locator('.st-track')).toContainText('推演完成')
  await button(page, '退出试运行').click()
  await publish(page)
  await button(page, '运行').click()
  await expect(page.getByLabel('MR 编号')).toHaveValue('42')
  await page.getByLabel('MR 编号').fill('0')
  await expect(button(page, '开始运行')).toBeDisabled()
  await page.getByLabel('MR 编号').fill('123')
  await button(page, '开始运行').click()
  await expect(page.getByLabel('步骤内容')).toHaveValue(/!123/)
  await page.getByLabel('步骤内容').fill('请核查交付计划。')
  await button(page, '确认定稿并送审').click()
  await expect(button(page, '审批通过')).toBeVisible()
  await page.reload()
  await expect(page.locator('.st-envelope')).toContainText('请核查交付计划。')
  await button(page, '审批通过').click()
  await expect(page.locator('[data-kind=feishu].CONSENT')).toBeVisible()
  await button(page, '模拟发送').click()
  await expect(page.locator('.st-track')).toContainText('已保存')
  await expect(page.locator('.st-output')).toContainText('未发送真实消息')
})

test('插入查询及条件，自动补齐通知依赖，防止绕过审批', async ({ page }) => {
  await library(page)
  await button(page, '新建工作流').click()
  await page.locator('[data-tool=jira]').click()
  await page.locator('[data-link="0"]').click()
  await expect(page.locator('[data-kind=jira]')).toHaveCount(1)
  await page.locator('[data-tool=condition]').click()
  await page.locator('[data-link="3"]').click()
  await expect(page.locator('[data-kind=risk]')).toHaveCount(1)
  await page.getByLabel('分支条件').selectOption('done')
  await page.locator('[data-tool=feishu]').click()
  await expect(page.locator('[data-kind=approval]')).toHaveCount(1)
  await page.locator('[data-kind=approval]').click()
  await button(page, '删除节点').click()
  await expect(page.getByRole('alert')).toContainText('先移除飞书通知')
  await button(page, '试运行').click()
  await expect(page.locator('[data-kind=risk].SKIPPED')).toBeVisible()
})

test('精简默认节点、替换、批量发起和删除模板后继续处理', async ({ page }) => {
  await library(page)
  await button(page, '新建工作流').click()
  await page.getByLabel('模板名称').fill('批量演练')
  const select = async (kind: string) => page.locator('.st-node[data-kind=' + kind + ']').click()
  await select('facts')
  await page.getByLabel('节点类型').selectOption('check')
  await page.getByLabel('节点名称').fill('我的验收清单')
  await expect(page.locator('[data-kind=check]')).toContainText('我的验收清单')
  await select('check')
  await button(page, '删除节点').click()
  await select('gaps')
  await page.keyboard.press('Delete')
  await expect(page.locator('.st-node')).toHaveCount(3)
  await select('draft')
  await button(page, '删除节点').click()
  await expect(page.locator('.st-node')).toHaveCount(2)
  await button(page, '添加生成跟进草稿').click()
  await publish(page)
  await button(page, '返回模板库').click()
  const row = page.locator('.st-listrow').filter({ hasText: '批量演练' })
  await row.getByRole('button', { name: '批量运行' }).click()
  await button(page, '全选当前结果').click()
  await expect(button(page, '开始批量运行')).toBeEnabled()
  await button(page, '开始批量运行').click()
  await expect(page.locator('.st-batch')).toContainText(/本批次 · \d+ 项/)
  expect(await page.locator('button.st-listrow').count()).toBeGreaterThan(1)
  await page.getByRole('button', { name: /我的工作流/ }).click()
  await button(page, '删除工作流 批量演练').click()
  await button(page, '确认删除').click()
  await expect(row).toHaveCount(0)
  await page.reload()
  await expect(page.locator('.st-cards')).toBeVisible()
  await expect(row).toHaveCount(0)
  await button(page, '运行历史').click()
  await row.first().click()
  await expect(page.locator('.st-node.WAITING')).toHaveCount(1)
  await expect(page.getByLabel('步骤内容')).not.toHaveValue('')
})
test('配置指南可直接生成无 MR 的飞书提醒', async ({ page }) => {
  await library(page)
  await button(page, '配置指南').click()
  await button(page, '从飞书提醒创建').click()
  await expect(page.locator('.st-node[data-kind=feishu]')).toHaveCount(1)
  await expect(page.locator('.st-node[data-kind=gitlab]')).toHaveCount(0)
  await expect(page.locator('.st-node[data-kind=approval]')).toHaveCount(1)
  await button(page, '试运行').click()
  await expect(page.locator('.st-node[data-kind=review].WAITING')).toBeVisible()
})

test('Jira 变化后单条刷新，核对新快照后才能重新发起', async ({ page }) => {
  await page.goto('/')
  await page.locator('.row').first().locator('.issue-process').click()
  await button(page, '使用已发布工作流').click()
  await expect(page.locator('.st-context')).toBeVisible()
  await button(page, '新建工作流').click()
  await page.getByLabel('模板名称').fill('刷新 Jira 演练')
  await publish(page)
  let oldRef = ''
  let submitted: string[] = []
  await page.route('**/api/v1/studio/runs?*', async (route) => {
    const body = route.request().postDataJSON()
    submitted.push(body.evidence)
    if (submitted.length === 1) {
      const response = await route.fetch()
      const run = await response.json()
      oldRef = run.item.evidence_ref
      run.state = 'FAILED'
      run.steps.review = {
        ...run.steps.review,
        status: 'FAILED',
        refreshable: true,
        output: '状态已变化',
      }
      await page.route('**/studio/evidence/*/refresh*', async (r) => {
        expect(r.request().url()).toContain(oldRef)
        await r.fulfill({
          json: { ...run.item, evidence_ref: 'new-snapshot', title: '更新后的标题' },
        })
      })
      return route.fulfill({ response, json: run })
    }
    return route.fulfill({ status: 409, json: { message: '模拟中止' } })
  })
  await button(page, '运行').click()
  await button(page, '开始运行').click()
  await button(page, '刷新 Jira 并重新准备').click()
  await expect(page.locator('.st-target')).toContainText('更新后的标题')
  expect(submitted).toEqual([oldRef])
  await button(page, '开始运行').click()
  await expect.poll(() => submitted).toEqual([oldRef, 'new-snapshot'])
})

test('工作台模板可预填、试运行并在批量启动后逐项等待', async ({ page }) => {
  await library(page)
  await button(page, '从模板创建 FMS 修复交付').click()
  for (const kind of [
    'detail',
    'comment',
    'assign',
    'fix',
    'version',
    'transition',
    'workitem',
    'summary',
  ]) {
    await expect(page.locator('[data-tool=' + kind + ']')).toHaveCount(1)
  }
  await page.locator('.st-node[data-kind=workitem]').click()
  await expect(page.getByLabel('处理对象')).toHaveValue('fix')
  await page.getByLabel('预填代码仓路径（可选）').fill('project-code/pof/fms/task_executor')
  await page.locator('.st-node[data-kind=version]').click()
  await page.getByLabel('预填版本名称（可选）').fill('POF 3.2')
  await button(page, '试运行').click()
  await expect(page.getByLabel('步骤内容')).toHaveValue(/FMS-7001.*POF 3.2/)
  await button(page, '退出试运行').click()
  await publish(page)
  await button(page, '返回模板库').click()
  const row = page.locator('.st-listrow').filter({ hasText: 'FMS 修复交付' })
  await row.getByRole('button', { name: '批量运行' }).click()
  await button(page, '全选当前结果').click()
  await button(page, '开始批量运行').click()
  await expect(page.locator('.st-batch')).toBeVisible()
  await row.first().click()
  for (const kind of ['fix', 'version', 'workitem', 'transition']) {
    await expect(page.locator('.st-node[data-kind=' + kind + '].WAITING')).toBeVisible()
    await button(page, '模拟执行此步').click()
  }
  await expect(page.getByLabel('步骤内容')).toHaveValue(/POF 3.2/)
  await page.setViewportSize({ width: 375, height: 780 })
  await expect(page.locator('.st-node[data-kind=summary].DONE')).toBeVisible()
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(0)
})

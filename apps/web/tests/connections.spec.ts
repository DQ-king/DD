import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import type { CheckResult, ConnectionOverview } from '../src/client'

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })

test('工作台海豹、服务面板、移动端与脱敏模板', async ({ page }) => {
  const outbound: string[] = []
  page.on('request', (r) => {
    if (r.url().endsWith('/check')) outbound.push(r.url())
  })
  await page.goto('/')
  const head = page.locator('.art [data-part=head]')
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await expect(head).toBeVisible()
  await expect(head).toHaveAttribute('transform', /translate/)
  const first = await head.getAttribute('transform')
  await expect.poll(() => head.getAttribute('transform')).not.toBe(first)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(head).toBeHidden()
  await expect(page.locator('.art')).toHaveCSS('background-image', /seal-desk.png/)
  await button(page, '连接管理中心').click()
  await expect(page).toHaveURL(/view=connections/)
  await expect(page.locator('.co-row')).toHaveCount(7)
  await button(page, '刷新配置').click()
  await expect(page.locator('.co-pill', { hasText: '待配置' })).toHaveCount(7)
  await button(page, '管理 Jira').click()
  await expect(button(page, '测试连接')).toBeDisabled()
  await page.getByLabel('Jira 模板类型').selectOption('bearer')
  const file = page.waitForEvent('download')
  await button(page, '下载模板').click()
  const template = await readFile(await (await file).path(), 'utf-8')
  expect(template).toContain('SEAL_JIRA_TOKEN=\n')
  expect(template).toContain('SEAL_JIRA_AUTH_MODE=bearer')
  expect(template).toContain('SEAL_JIRA_URL=https://jira.westwell-lab.com')
  expect(template).toContain('SEAL_ALLOWED_JIRA_PROJECTS=["FEL2WD"]')
  expect(template).not.toContain('SEAL_JIRA_ACCOUNT')
  await page.keyboard.press('Escape')
  for (const width of [1440, 990, 720, 580, 390, 320]) {
    await page.setViewportSize({ width, height: 800 })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
    ).toBeLessThanOrEqual(0)
  }
  await button(page, '管理 GitLab').click()
  await expect(page.getByText('fde.westwell.cc · 预设')).toBeVisible()
  await page.getByLabel('检测目标').selectOption('project-hub/pof')
  await expect(button(page, '测试连接')).toBeDisabled()
  await expect(page.locator('.co-fields')).toContainText('SEAL_GITLAB_TOKEN')
  await page.keyboard.press('Escape')
  await button(page, '检测记录').click()
  await expect(page.getByText('暂无检测记录')).toBeVisible()
  await page.keyboard.press('Escape')
  await button(page, '管理 Gemini').click()
  await expect(page.locator('.co-fields')).toContainText('SEAL_GEMINI_KEY')
  await expect(page.locator('.co-scope')).toContainText('generativelanguage.googleapis.com')
  await expect(button(page, '测试连接')).toBeDisabled()
  await page.keyboard.press('Escape')
  await button(page, '管理 Kimi').click()
  await button(page, '管理模型').click()
  await expect(page.locator('.center-tabs .chosen')).toHaveText('模型管理')
  expect(outbound).toEqual([])
})

test('暂停与恢复全局持久化，恢复不会外发', async ({ page }) => {
  await page.goto('/?view=connections')
  for (const state of ['暂停', '恢复']) {
    await button(page, '管理 DSH').click()
    await button(page, state + '连接').click()
    await button(page, '确认' + state).click()
    await expect(button(page, '管理 DSH')).toContainText(state === '暂停' ? '已暂停' : '待配置')
    await expect(button(page, '管理 DSH')).toContainText('未检测')
  }
})

test('测试连接需要确认，单次提交后展示对应的检测记录', async ({ page }) => {
  // Simulate only the API response. The real transport is exercised with MockTransport in pytest.
  const history: CheckResult[] = []
  await page.route('**/api/v1/connections', async (route) => {
    const response = await route.fetch()
    const data: ConnectionOverview = await response.json()
    const jira = data.services.find((c) => c.id === 'jira')!
    jira.targets[0].blocked = ''
    jira.host = 'jira.example.org'
    jira.fields.forEach((f) => (f.ok = true))
    data.history = history
    await route.fulfill({ json: data })
  })
  await page.route('**/api/v1/connections/jira/check', async (route) => {
    const req = route.request()
    const body = req.postDataJSON()
    expect(Object.keys(body).sort()).toEqual(['confirmed', 'snapshot', 'target'])
    expect(req.headers()['idempotency-key']).toBeTruthy()
    expect(body.confirmed).toBe(true)
    expect(body.target).toBe('FEL2WD')
    const row: CheckResult = {
      id: 'demo',
      service: 'jira',
      snapshot: body.snapshot,
      target: body.target,
      created: new Date().toISOString(),
      status: 'VERIFIED',
      duration_ms: 42,
      message: '可浏览所选 Jira 项目',
    }
    history.push(row)
    await route.fulfill({ json: row })
  })
  await page.goto('/?view=connections')
  await button(page, '管理 Jira').click()
  await button(page, '测试连接').click()
  await expect(page.locator('.co-confirm')).toContainText('jira.example.org')
  await page.locator('.ant-modal-content .ant-btn-default').click()
  expect(history).toHaveLength(0)
  await button(page, '测试连接').click()
  await button(page, '确认检测').click()
  await expect(page.locator('.co-report')).toContainText('可浏览所选 Jira 项目')
  await expect(page.locator('.co-confirm')).toBeHidden()
  await page.locator('.connection-drawer .ant-drawer-close').click()
  await button(page, '检测记录').click()
  await page.getByLabel('筛选检测服务').selectOption('jira')
  await expect(page.locator('.co-entry')).toContainText('42 ms')
  expect(history).toHaveLength(1)
})

test('本机 Gemini 配置隐藏密钥，手动获取后才能选择目录中的模型', async ({ page }) => {
  await page.route('**/api/v1/capabilities*', async (route) => {
    const response = await route.fetch()
    await route.fulfill({ json: { ...(await response.json()), local_config: true } })
  })
  await page.route('**/api/v1/local', async (route) => {
    await route.fulfill({
      json: {
        revision: 'demo',
        values: { model_enabled: true, gemini_model: '', gemini_models: [] },
        saved: ['access_key', 'gemini_key'],
        locked: [],
        jira_site: '',
        jira_limited: false,
        managed_jira: false,
        notice: '',
      },
    })
  })
  let requests = 0
  await page.route('**/api/v1/local/models/gemini', async (route) => {
    requests++
    expect(route.request().method()).toBe('POST')
    await route.fulfill({ json: ['gemini-demo', 'gemini-demo-pro'] })
  })
  await page.goto('/?view=connections&setup=gemini')
  const key = page.locator('#ls-gemini_key')
  await expect(key).toHaveAttribute('type', 'password')
  await expect(key).toHaveValue('')
  await expect(page.locator('#ls-gemini_url')).toHaveCount(0)
  await expect(page.getByRole('link', { name: /Google AI Studio/ })).toHaveAttribute(
    'href',
    'https://aistudio.google.com/apikey',
  )
  const load = button(page, '从已保存的服务获取模型')
  await key.fill('new-test-key')
  await expect(load).toBeDisabled()
  await key.clear()
  expect(requests).toBe(0)
  await load.click()
  await page.getByLabel('选择默认模型').selectOption('gemini-demo-pro')
  await expect(page.locator('#ls-gemini_model')).toHaveValue('gemini-demo-pro')
  expect(requests).toBe(1)
})

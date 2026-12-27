import { defineConfig } from '@playwright/test'
import { resolve } from 'node:path'

const baseURL = 'http://127.0.0.1:39127'
const root = resolve(import.meta.dirname, '../..')
const python = process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'
export default defineConfig({
  testDir: './tests',
  workers: 1,
  use: { baseURL, locale: 'zh-CN', launchOptions: { executablePath: process.env.CHROMIUM_PATH } },
  webServer: {
    command: python + ' -m tests.browser_server',
    cwd: root,
    url: baseURL,
    reuseExistingServer: false,
    timeout: 30000,
  },
})

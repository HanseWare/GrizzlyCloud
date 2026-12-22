import { defineConfig } from '@playwright/test'
import { randomUUID } from 'node:crypto'

const baseURL = 'http://127.0.0.1:18787'
const secureURL = 'http://127.0.0.1:18788'
process.env.GRIZZLYCLOUD_E2E_PASS ??= randomUUID()
export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  expect: { timeout: 8000 },
  use: {
    baseURL,
    channel: process.env.GRIZZLYCLOUD_BROWSER,
    viewport: { width: 1440, height: 940 },
    screenshot: 'only-on-failure',
  },
  webServer: [
    {
      command: 'uv run --directory .. --frozen python frontend/e2e/server.py',
      url: baseURL,
      reuseExistingServer: false,
    },
    {
      command: 'uv run --directory .. --frozen python frontend/e2e/server.py --secure',
      url: secureURL + '/login',
      reuseExistingServer: false,
    },
  ],
})

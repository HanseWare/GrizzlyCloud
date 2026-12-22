import { test, expect } from '@playwright/test'

// The server side is covered by tests/test_adopt.py. The shared test server creates its own CA.
test('existing certificates can be chosen instead of new ones', async ({ page }) => {
  const state = {
    managed: true,
    password: false,
    allowed: true,
    authority: false,
    imported: false,
    enabled: false,
    listening: false,
    host: '127.0.0.1',
    port: 443,
    addresses: ['127.0.0.1'],
    boxes: [],
    error: null,
  }
  let attempts = 0
  let sent: Record<string, string> = {}
  await page.route('**/api/setup/device', (route) => route.fulfill({ json: state }))
  await page.route('**/api/setup/device/authority', (route) => {
    sent = route.request().postDataJSON()
    return attempts++
      ? route.fulfill({ status: 201, json: { ...state, authority: true, imported: true } })
      : route.fulfill({ status: 422, json: { detail: 'import_key_mismatch' } })
  })
  await page.setViewportSize({ width: 360, height: 800 })
  await page.goto('/#/setup')
  const step = (n: number) => page.locator('section.step').nth(n - 1)
  await expect(step(1).getByRole('button', { name: 'Zertifikate erzeugen' })).toBeDisabled()
  await step(1).getByLabel('Ja, Zertifikate von TeddyCloud übernehmen').check()
  const button = step(1).getByRole('button', { name: 'Zertifikate übernehmen' })
  await expect(button).toBeDisabled()
  for (const name of ['ca-root.pem', 'teddy-cert.pem', 'teddy-key.pem'])
    await step(1)
      .getByLabel(name, { exact: true })
      .setInputFiles({ name, mimeType: 'application/x-pem-file', buffer: Buffer.from(name) })
  if (process.env.SETUP_SHOTS)
    await page.screenshot({ path: process.env.SETUP_SHOTS + '/adopt.png', fullPage: true })
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    ),
  ).toBe(false)
  await button.click()
  await expect(page.getByRole('alert')).toContainText('gehören nicht zusammen')
  await button.click()
  await expect(step(1)).toContainText('Erledigt')
  await expect(step(2)).toContainText('schon auf der Box')
  expect(Buffer.from(sent.key, 'base64').toString()).toBe('teddy-key.pem')
})

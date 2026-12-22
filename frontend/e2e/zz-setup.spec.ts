import { execFileSync } from 'node:child_process'
import { test, expect } from '@playwright/test'

test('a speaker is set up without the command line', async ({ page }) => {
  await page.goto('/#/setup')
  const step = (n: number) => page.locator('section.step').nth(n - 1)
  await expect(step(1)).toBeVisible()
  const create = step(1).getByRole('button', { name: 'Zertifikate erzeugen' })
  if (await create.count()) {
    await expect(create).toBeDisabled()
    await step(1).getByRole('checkbox').check()
    await create.click()
  }
  await expect(step(1)).toContainText('Erledigt', { timeout: 20000 })
  const download = page.waitForEvent('download')
  await step(2).getByRole('link', { name: 'ca.der speichern' }).click()
  expect((await download).suggestedFilename()).toBe('ca.der')

  const file = step(3).locator('input[type=file]')
  const on = step(4).getByRole('button', { name: 'Zugang einschalten' })
  await expect(on).toBeDisabled()
  await file.setInputFiles({
    name: 'client.key',
    mimeType: 'application/octet-stream',
    buffer: Buffer.from('-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----'),
  })
  await expect(page.getByRole('alert')).toContainText('keinen privaten Schlüssel')
  await file.setInputFiles({
    name: 'client.pem',
    mimeType: 'application/x-pem-file',
    buffer: execFileSync('uv', [
      'run',
      '--directory',
      '..',
      '--frozen',
      'python',
      'frontend/e2e/speaker_fixture.py',
    ]),
  })
  await expect(step(3)).toContainText('client.pem')
  await step(3).getByLabel('Name der Box').fill('Testbox')
  await step(3).getByRole('button', { name: 'Box freigeben' }).click()
  await expect(step(3).locator('.bc-line')).toContainText('Testbox')

  await step(4).getByLabel('Adresse dieses Servers').fill('8.8.8.8')
  await on.click()
  await expect(page.getByRole('alert')).toContainText('Heimnetz')
  await step(4).getByLabel('Adresse dieses Servers').fill('127.0.0.1')
  await step(4).getByLabel('Port').fill('18743')
  await on.click()
  await expect(step(4)).toContainText('127.0.0.1:18743')
  await expect(step(5)).toContainText('Warte auf die Box')
  await page.reload()
  await expect(step(4)).toContainText('127.0.0.1:18743')
  if (process.env.SETUP_SHOTS)
    await page.screenshot({ path: process.env.SETUP_SHOTS + '/on.png', fullPage: true })
  await step(4).getByRole('button', { name: 'Zugang ausschalten' }).click()
  await expect(on).toBeEnabled()

  await page.setViewportSize({ width: 360, height: 800 })
  const overflow = () =>
    page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
  expect(await overflow()).toBe(false)
  if (process.env.SETUP_SHOTS)
    await page.screenshot({ path: process.env.SETUP_SHOTS + '/mobile.png', fullPage: true })
  await step(3).getByRole('button', { name: 'Freigabe entfernen: Testbox' }).click()
  await step(3).getByRole('button', { name: 'Entfernen', exact: true }).click()
  await expect(step(3).locator('.bc-line')).toHaveCount(0)
})

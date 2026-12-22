import { test, expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { tone } from './tone'

test('custom V1 pack preview, local slots, ZIP and explicit clear', async ({ page }) => {
  const upload = await page.request.post('/api/media', {
    multipart: {
      file: { name: 'PackExample.wav', mimeType: 'audio/wav', buffer: tone(623) },
    },
  })
  expect(upload.status()).toBe(201)
  const id = (await upload.json()).id
  const buffer = await (await page.request.get('/api/media/' + id + '/download')).body()
  await page.goto('/#/sounds')
  await page.locator('main select').first().selectOption('2')
  const files = page.locator('main input[type=file]')
  await files.setInputFiles(
    ['0000000a.taf', '00000018.taf'].map((name) => ({
      name,
      mimeType: 'application/octet-stream',
      buffer,
    })),
  )
  const apply = page.getByRole('button', { name: /Soundpack übernehmen/ })
  await expect(apply).toContainText('2')
  await page.getByRole('button', { name: 'Vorschau 000000020000000a' }).click()
  await expect(page.locator('main audio')).toHaveAttribute('src', /^blob:/)
  await apply.click()
  await expect(page.getByRole('button', { name: '0A · Belegt' })).toBeVisible()
  await page.getByRole('button', { name: '18 · Belegt' }).click()
  await expect(page.getByText('/v1/content/0000000200000018')).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Ordner als ZIP' }).click()
  const archive = await readFile(await (await download).path())
  expect(archive.includes(Buffer.from('00000002/0000000A'))).toBe(true)
  await files.setInputFiles({ name: 'Sounds.zip', mimeType: 'application/zip', buffer: archive })
  await expect(apply).toBeDisabled()
  await page.getByRole('button', { name: 'Ordner leeren' }).click()
  await page.getByRole('button', { name: /Zuordnungen lösen/ }).click()
  await expect(page.getByRole('button', { name: '18 · Frei' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Ordner als ZIP' })).toBeDisabled()
  await page.setViewportSize({ width: 360, height: 800 })
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
    .toBeLessThanOrEqual(1)
  await page.request.delete('/api/tags/000000020000000a')
  await page.request.delete('/api/tags/0000000200000018')
  await page.request.delete('/api/media/' + id)
})

import { test, expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { tone } from './tone'

test('TAP preview, local source repair, chapter order and export', async ({ page }) => {
  test.setTimeout(50000)
  const errors: string[] = []
  page.on('pageerror', (err) => errors.push(err.message))
  const upload = await page.request.post('/api/media', {
    multipart: {
      title: 'TapSource',
      file: { name: 'TapSource.wav', mimeType: 'audio/wav', buffer: tone(641) },
    },
  })
  expect(upload.status()).toBe(201)
  await page.goto('/#/playlists')
  const file = page.locator('header input[type=file]')
  const dialog = page.getByRole('dialog')
  const data = {
    type: 'tap',
    name: 'TapSuite',
    files: [
      { name: 'Opening', filepath: 'lib://Audio/TapSource.mp3' },
      { name: 'Remote', filepath: 'https://example.invalid/blocked.mp3' },
    ],
  }
  await file.setInputFiles({
    name: 'Music.tap',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(data)),
  })
  await expect(dialog).toContainText('TAP-Vorschau')
  await expect(dialog).toContainText('Externe oder unsichere Quelle')
  const compile = dialog.getByRole('button', { name: 'Zusammenstellen' })
  await expect(compile).toBeDisabled()
  await page.setViewportSize({ width: 360, height: 800 })
  await expect
    .poll(() => dialog.evaluate((el) => el.scrollWidth - el.clientWidth))
    .toBeLessThanOrEqual(1)
  await dialog.getByRole('button', { name: 'Quelle wählen 2' }).click()
  await dialog.locator('.pick').filter({ hasText: 'TapSource' }).click()
  await dialog.getByLabel('Kapitelname 2').fill('Reprise')
  await dialog.getByRole('button', { name: 'Nach oben' }).last().click()
  await expect(dialog.getByLabel('Kapitelname 1')).toHaveValue('Reprise')
  await compile.click()
  await expect(dialog.locator('.row').filter({ hasText: 'TapSuite' }).first()).toContainText(
    'Fertig',
  )
  await dialog.getByLabel('Schließen').click()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'TAP exportieren · TapSuite' }).click()
  const buffer = await readFile(await (await download).path())
  const exported = JSON.parse(buffer.toString())
  expect(exported.files.map((entry: { name: string }) => entry.name)).toEqual([
    'Reprise',
    'Opening',
  ])
  expect(exported.files[0].filepath).toMatch(/^lib:\/\/by\//)
  await file.setInputFiles({ name: 'Roundtrip.tap', mimeType: 'application/json', buffer })
  await expect(compile).toBeEnabled()
  await expect(dialog.getByLabel('Kapitelname 2')).toHaveValue('Opening')
  await dialog.getByLabel('Schließen').click()
  expect(errors).toEqual([])
})

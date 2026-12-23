import { test, expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { tone } from './tone'
const sound = { name: 'HarborTest.wav', mimeType: 'audio/wav', buffer: tone(839) }
test('encoder, full player, clip editing and standalone playlists use real media', async ({
  page,
}, info) => {
  test.setTimeout(80000)
  const errors: string[] = []
  page.on('pageerror', (err) => errors.push(err.message))
  await page.goto('/#/encoder')
  await page.locator('.tools-layout:not(.workbench) input[type=file]').setInputFiles(sound)
  await page.getByText('In TAF umwandeln', { exact: true }).click()
  const result = page
    .locator('.row')
    .filter({ hasText: 'HarborTest' })
    .filter({ has: page.getByText('TAF herunterladen') })
  await expect(result).toHaveCount(1)
  const download = page.waitForEvent('download')
  await result.getByText('TAF herunterladen').click()
  const taf = await readFile(await (await download).path())
  expect(taf.subarray(4096, 4100).toString()).toBe('OggS')
  await page.screenshot({ path: info.outputPath('encoder.png'), animations: 'disabled' })
  await page.goto('/#/player')
  await page.locator('.tool-queue button').filter({ hasText: 'HarborTest' }).click()
  await expect(page.locator('.audio-deck h2')).toHaveText('HarborTest')
  const audio = page.locator('.player audio')
  await expect.poll(() => audio.evaluate((el: HTMLAudioElement) => !el.paused)).toBe(true)
  await page.getByLabel('Tempo', { exact: true }).selectOption('1.5')
  await expect.poll(() => audio.evaluate((el: HTMLAudioElement) => el.playbackRate)).toBe(1.5)
  await page.locator('.audio-deck').getByLabel('Lautstärke').fill('0.4')
  await expect.poll(() => audio.evaluate((el: HTMLAudioElement) => el.volume)).toBeCloseTo(0.4)
  await page.screenshot({ path: info.outputPath('player.png'), animations: 'disabled' })
  await page
    .locator('input[type=file]')
    .setInputFiles({ name: 'local.taf', mimeType: 'application/octet-stream', buffer: taf })
  await expect
    .poll(() => page.locator('.audio-deck audio').evaluate((el: HTMLAudioElement) => el.duration))
    .toBeGreaterThan(5)
  await page.goto('/#/encoder')
  await page.getByRole('button', { name: 'Audiostudio', exact: true }).click()
  const bench = page.locator('.workbench')
  await bench.locator('input[type=file]').setInputFiles(sound)
  await bench.getByLabel('Start (s)').fill('0.5')
  await bench.getByLabel('Ende (s)').fill('2.5')
  await bench.getByLabel('Titel', { exact: true }).fill('TrimmedHarbor')
  await bench.getByLabel('Duplizieren').click()
  await expect(bench.locator('.clip')).toHaveCount(2)
  await bench.getByLabel('Nach oben').last().click()
  const wave = page.waitForEvent('download')
  await bench.getByText('WAV herunterladen').click()
  const pcm = await readFile(await (await wave).path())
  expect(pcm.byteLength).toBe(44 + 4 * 48000 * 4)
  await bench.getByText('Mix anhören').click()
  await expect
    .poll(() => bench.locator('audio').evaluate((el: HTMLAudioElement) => el.duration))
    .toBe(4)
  await bench.getByText('Als TAF speichern').click()
  await expect(bench).toContainText('Fertig')
  await page.screenshot({ path: info.outputPath('clips.png'), animations: 'disabled' })
  await page.goto('/#/playlists')
  await page.getByRole('button', { name: 'Playlist oder Hörbuch' }).click()
  const modal = page.getByRole('dialog')
  await modal.getByLabel('Titel', { exact: true }).fill('Harbor Compilation')
  await modal.locator('.pick').filter({ hasText: 'HarborTest' }).click()
  await modal.locator('.pick').filter({ hasText: 'TrimmedHarbor' }).click()
  await modal.getByRole('button', { name: 'Zusammenstellen' }).click()
  await expect(
    modal.locator('.row').filter({ hasText: 'Harbor Compilation' }).first(),
  ).toContainText('Fertig')
  await modal.getByLabel('Schließen').click()
  const compilation = page.locator('.collection-row').filter({ hasText: 'Harbor Compilation' })
  await compilation.locator('summary').click()
  await expect(compilation).toContainText('TrimmedHarbor')
  await compilation.getByText('Reihenfolge ändern').click()
  await expect(modal.locator('.draggable')).toHaveCount(2)
  await modal.getByLabel('Schließen').click()
  await page.setViewportSize({ width: 360, height: 800 })
  for (const [route, title] of [
    ['playlists', 'Playlists'],
    ['player', 'Audioplayer'],
    ['encoder', 'Audio-Encoder'],
  ]) {
    await page.goto('/#/' + route)
    await expect(page.locator('h1')).toHaveText(title)
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
      .toBeLessThanOrEqual(360)
    await page.screenshot({ path: info.outputPath(route + '-mobile.png'), animations: 'disabled' })
  }
  expect(errors).toEqual([])
})
test('custom model creation and physical A4 labels with captions and uploaded images', async ({
  page,
}, info) => {
  const errors: string[] = []
  page.on('pageerror', (err) => errors.push(err.message))
  await page.goto('/#/models')
  await page.getByRole('button', { name: 'Modell anlegen' }).click()
  const modal = page.getByRole('dialog')
  await modal.getByLabel('Modellnummer').fill('e2e-custom-31')
  await modal.getByLabel('Titel', { exact: true }).fill('Leise Wellen')
  await modal.getByLabel('Audio-IDs').fill('445566')
  await modal.getByLabel('Titelliste').fill('Am Strand\nAuf See')
  await modal.getByText('Modell anlegen', { exact: true }).last().click()
  await expect(modal).not.toBeVisible()
  await page.getByRole('searchbox').fill('e2e-custom-31')
  await expect(page.locator('.fig-card')).toHaveCount(1)
  await expect(page.locator('.fig-card')).toContainText('Leise Wellen')
  const exportFile = page.waitForEvent('download')
  await page.getByLabel('Als JSON exportieren').click()
  expect(await readFile(await (await exportFile).path(), 'utf8')).toContain('e2e-custom-31')
  const picture = await page.locator('.fig-card .figure-art').screenshot()
  await page.goto('/#/studio')
  await page.locator('.sticker-layout').getByRole('searchbox').fill('e2e-custom-31')
  await page.locator('.sticker-shelf button').filter({ hasText: 'Leise Wellen' }).click()
  await expect(page.getByLabel('Beschriftung', { exact: true })).toHaveValue('Leise Wellen')
  await page
    .locator('input[type=file]')
    .setInputFiles({ name: 'stamp.png', mimeType: 'image/png', buffer: picture })
  await page.getByText('Raster und Maße').click()
  await page.getByLabel('Breite (mm)').fill('40')
  await expect(page.locator('.paper button')).toHaveCount(24)
  await page.getByText('Leere füllen').click()
  await expect(page.locator('.sticker-layout')).toContainText('24 / 24')
  await page.screenshot({ path: info.outputPath('labels.png'), animations: 'disabled' })
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'PDF', exact: true }).click()
  const pdf = await readFile(await (await download).path())
  expect(pdf.subarray(0, 8).toString()).toBe('%PDF-1.4')
  expect(pdf.byteLength).toBeGreaterThan(100000)
  await page.setViewportSize({ width: 360, height: 800 })
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBeLessThanOrEqual(360)
  await page.screenshot({ path: info.outputPath('labels-mobile.png'), animations: 'disabled' })
  expect(errors).toEqual([])
})

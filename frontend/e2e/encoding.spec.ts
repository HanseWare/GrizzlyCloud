import { test, expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { tone } from './tone'

test('encoder settings and a local raw PCM conversion', async ({ page }) => {
  const initial = await (await page.request.get('/api/encoding')).json()
  try {
    await page.goto('/#/encoder')
    await page.getByText('Encoder-Einstellungen', { exact: true }).click()
    await page.getByLabel('Opus-Bitrate').selectOption('96000')
    await page.getByRole('button', { name: 'Speichern', exact: true }).click()
    await expect(page.getByText('Einstellungen gespeichert', { exact: true })).toBeVisible()
    await page.reload()
    await page.getByText('Encoder-Einstellungen', { exact: true }).click()
    await expect(page.getByLabel('Opus-Bitrate')).toHaveValue('96000')
    const audio = tone(477)
    await page.locator('.tools-layout:not(.workbench) input[type=file]').setInputFiles({
      name: 'TapRaw.pcm',
      mimeType: 'application/octet-stream',
      buffer: audio.subarray(44),
    })
    await page.getByLabel('Abtastrate').selectOption('24000')
    await page.getByLabel('Kanäle').selectOption('1')
    const wav = page.waitForEvent('download')
    await page.getByRole('button', { name: 'WAV herunterladen · TapRaw.pcm' }).click()
    expect((await readFile(await (await wav).path())).equals(audio)).toBe(true)
    await page.getByText('In TAF umwandeln', { exact: true }).click()
    const result = page
      .locator('.row')
      .filter({ hasText: 'TapRaw' })
      .filter({ has: page.getByText('TAF herunterladen') })
    const taf = page.waitForEvent('download')
    await result.getByText('TAF herunterladen').click()
    const encoded = await readFile(await (await taf).path())
    expect(encoded[4096 + 512 + 27]).toBe(240)
  } finally {
    await page.request.put('/api/encoding', { data: initial })
  }
})

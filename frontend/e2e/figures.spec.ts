import { test, expect } from '@playwright/test'
import { tone } from './tone'

test('local catalog, metadata, tag links and offline artwork', async ({ page }, info) => {
  test.setTimeout(60000)
  const errors: string[] = []
  page.on('pageerror', (err) => errors.push(err.message))
  page.on('console', (message) => {
    if (['warning', 'error'].includes(message.type())) errors.push(message.text())
  })
  await page.route('**/*', (route) => {
    const url = new URL(route.request().url())
    if (url.hostname === '127.0.0.1' || url.protocol === 'data:') return route.continue()
    errors.push('External request: ' + url.hostname)
    return route.abort()
  })
  const ruid = '01020304050607e0'
  const file = { name: 'catalog.wav', mimeType: 'audio/wav', buffer: tone(720) }
  const upload = await page.request.post('/api/media', { multipart: { file } })
  expect(upload.ok()).toBe(true)
  const media = await upload.json()
  const tag = await page.request.put('/api/tags/' + ruid, {
    data: { name: '', media_id: media.id },
  })
  expect(tag.ok()).toBe(true)
  await page.goto('/#/catalog')
  const modal = page.getByRole('dialog')
  await expect(page.getByLabel('Online-Cover erlauben')).not.toBeChecked()
  await page.screenshot({
    animations: 'disabled',
    path: info.outputPath('setup.png'),
    fullPage: true,
  })
  const records = [
    {
      model: 'audio-01',
      title: 'Kleine Brise',
      series: 'Seefahrt',
      category: 'Musik',
      language: 'de',
      audio_id: ['123456'],
      tracks: ['Morgens am Hafen'],
    },
    { model: 'audio-02', title: 'Little moon', language: 'en', category: 'Music' },
    ...Array.from({ length: 38 }, (_, i) => ({
      model: 'audio-' + (i + 10),
      title: 'Leuchtturm ' + (i + 1),
      series: 'Nordlicht',
      language: 'de',
    })),
  ]
  const json = {
    name: 'tonies.custom.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(records)),
  }
  await page.locator('.source-panel input[type=file]').setInputFiles(json)
  const cards = page.locator('.fig-card')
  await expect(cards).toHaveCount(36)
  await page.getByLabel('Nächste Seite').click()
  await expect(cards).toHaveCount(4)
  await page.getByLabel('Sprache', { exact: true }).selectOption('en')
  await expect(cards).toHaveCount(1)
  await expect(cards).toContainText('Little moon')
  await page.getByText('Filter leeren').click()
  await expect(cards).toHaveCount(36)
  await page.screenshot({ path: info.outputPath('catalog.png') })
  await page.getByRole('searchbox').fill('Brise')
  await expect(cards).toHaveCount(1)
  const png = {
    name: 'cover.png',
    mimeType: 'image/png',
    buffer: await cards.locator('.figure-art').screenshot(),
  }
  await cards.click()
  await expect(modal).toContainText('Morgens am Hafen')
  await modal.getByText('Anpassen').click()
  await modal.getByLabel('Titel', { exact: true }).fill('Morgenbrise')
  await modal.locator('input[type=file]').setInputFiles(png)
  await modal.getByText('Speichern').click()
  await expect(modal).not.toBeVisible()
  await expect(cards).toContainText('Morgenbrise')
  await expect(cards.locator('img')).toBeVisible()
  await cards.click()
  await modal.getByText('Figur verknüpfen').click()
  await modal.locator('select').selectOption(ruid)
  await modal.getByText('Verknüpfung speichern').click()
  await expect(modal).not.toBeVisible()
  let links = await (await page.request.get('/api/catalog/links')).json()
  expect(links.explicit_tags).toContain(ruid)
  expect(links.tags[ruid].title).toBe('Morgenbrise')
  await cards.click()
  await modal.getByText('Figur verknüpfen').click()
  await modal.getByText('Mediathek', { exact: true }).click()
  await modal.locator('select').selectOption(media.id)
  await modal.getByLabel('Titel übernehmen').check()
  await modal.getByLabel('Serie als Album übernehmen').check()
  await modal.getByLabel('Kapitelnamen übernehmen').check()
  await modal.getByText('Verknüpfung speichern').click()
  await expect(modal).not.toBeVisible()
  const details = await (await page.request.get('/api/media/' + media.id + '/details')).json()
  expect(details.album).toBe('Seefahrt')
  expect(details.chapters[0].title).toBe('Morgens am Hafen')
  const state = await (await page.request.get('/api/state')).json()
  expect(state.media.find((item: { id: string }) => item.id === media.id).title).toBe('Morgenbrise')
  expect(state.tags.find((item: { ruid: string }) => item.ruid === ruid).media_id).toBe(media.id)
  await page.goto('/#/tags')
  const row = page.locator('.tag-row').filter({ hasText: ruid })
  await expect(row.locator('strong')).toHaveText('Morgenbrise')
  await expect(row.locator('img').first()).toBeVisible()
  await row.click()
  await modal.locator('.figure-picker summary').click()
  await modal.getByTitle('Zur automatischen Zuordnung').click()
  await modal.getByLabel('Name', { exact: true }).fill('My personal tag')
  await modal.locator('button[type=submit]').click()
  await expect(modal).not.toBeVisible()
  await expect(row.locator('strong')).toHaveText('My personal tag')
  links = await (await page.request.get('/api/catalog/links')).json()
  expect(links.explicit_tags).not.toContain(ruid)
  expect(links.explicit_media).toContain(media.id)
  await page.setViewportSize({ width: 360, height: 800 })
  await page.goto('/#/catalog')
  await page.getByLabel('Audio-ID', { exact: true }).fill('123456')
  await expect(cards).toHaveCount(1)
  await expect(cards).toContainText('Morgenbrise')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await page.screenshot({ path: info.outputPath('mobile-catalog.png') })
  await cards.click()
  await modal.getByText('Anpassen').click()
  await modal.getByText('Textanpassungen verwerfen', { exact: true }).click()
  await modal.locator('.confirm').getByText('Textanpassungen verwerfen').click()
  await expect(modal).not.toBeVisible()
  await expect(cards).toContainText('Kleine Brise')
  expect(errors).toEqual([])
})

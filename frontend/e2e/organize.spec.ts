import { test, expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { tone } from './tone'

test('folder navigation, batch filing and empty-folder removal on mobile', async ({
  page,
  request,
}) => {
  test.setTimeout(60000)
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  for (const [i, title] of ['Rainfall', 'Night train'].entries()) {
    const response = await request.post('/api/media', {
      multipart: {
        title,
        file: { name: title + '.wav', mimeType: 'audio/wav', buffer: tone(610 + i * 55) },
      },
    })
    expect(response.ok()).toBeTruthy()
  }
  await page.goto('/#/media')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  const modal = page.getByRole('dialog')
  async function create(name: string) {
    await button('Neuer Ordner').click()
    await modal.getByLabel('Ordnername').fill(name)
    await modal.getByRole('button', { name: 'Erstellen' }).click()
    await expect(modal).toBeHidden()
    await expect(button(name)).toBeVisible()
  }
  await create('Night')
  await button('Night').click()
  await create('Field recordings')
  await page.locator('.folder-tabs').getByRole('button', { name: 'Alle Titel' }).click()
  await button('Auswählen').click()
  for (const name of ['Rainfall', 'Night train'])
    await page.getByRole('checkbox', { name: 'Auswählen · ' + name }).check()
  await button('Verschieben').click()
  const target = modal.getByLabel('Zielordner')
  const id = await target
    .locator('option')
    .filter({ hasText: 'Field recordings' })
    .getAttribute('value')
  expect(id).toBeTruthy()
  await target.selectOption(id!)
  await modal.getByRole('button', { name: 'Verschieben' }).click()
  await expect(modal).toBeHidden()
  await page.goto('/#/media?folder=' + id)
  await page.reload()
  await expect(page.locator('.media-card')).toHaveCount(2)
  await expect(button('Ordner löschen')).toBeDisabled()
  await page.setViewportSize({ width: 360, height: 800 })
  await button('Ordner bearbeiten').click()
  await modal.getByLabel('Ordnername').fill('Dreams')
  await modal.getByRole('button', { name: 'Speichern' }).click()
  await expect(modal).toBeHidden()
  await expect(page.locator('.folder-section')).toContainText('Dreams')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await create('Empty')
  const zip = await request.get('/api/backup')
  expect(zip.ok()).toBeTruthy()
  await button('Empty').click()
  await button('Ordner löschen').click()
  await modal.getByRole('button', { name: 'Ordner löschen' }).click()
  await expect(modal).toBeHidden()
  await expect(button('Empty')).toHaveCount(0)
  await page.goto('/#/backup')
  await page
    .locator('input[accept=".zip"]')
    .setInputFiles({ name: 'demo.zip', mimeType: 'application/zip', buffer: await zip.body() })
  await expect(page.getByText('demo.zip')).toBeVisible()
  await button('Archiv prüfen').click()
  await expect(page.getByText('Neue Ordner')).toBeVisible()
  await button('Jetzt importieren').click()
  await expect(page.getByText('Import abgeschlossen')).toBeVisible()
  await page.goto('/#/media?folder=' + id)
  await expect(button('Empty')).toBeVisible()
  const first = page.locator('.media-card').filter({ hasText: 'Rainfall' })
  await first.dragTo(button('Empty'))
  await expect(first).toHaveCount(0)
  await button('Empty').click()
  await expect(first).toBeVisible()
  await expect(page.locator('.media-card')).toHaveCount(1)
  expect(errors).toEqual([])
})

test('appearance export and reviewed import persist only allowed preferences', async ({ page }) => {
  await page.goto('/#/interface')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    button('Einstellungen exportieren').click(),
  ])
  const initial = JSON.parse(await readFile(await file.path(), 'utf8'))
  expect(initial).toEqual({
    format: 'grizzlycloud-interface',
    version: 2,
    splitModelContent: true,
    confirmAudioPlayerClose: false,
    theme: 'dark',
    language: 'de',
    mediaView: 'grid',
    reduceMotion: false,
  })
  const load = (value: object) =>
    page.locator('#interface-file').setInputFiles({
      name: 'display.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(value)),
    })
  await load({ ...initial, extra: true })
  await expect(page.getByText(/Ungültige Einstellungsdatei/)).toBeVisible()
  await load({
    format: initial.format,
    version: 1,
    language: 'en',
    theme: 'light',
    mediaView: 'list',
    reduceMotion: true,
  })
  await button('Abbrechen').click()
  await expect(button('Einstellungen exportieren')).toBeVisible()
  await load({
    ...initial,
    language: 'en',
    theme: 'light',
    mediaView: 'list',
    reduceMotion: true,
    splitModelContent: false,
    confirmAudioPlayerClose: true,
  })
  await button('Übernehmen').click()
  await expect(button('Export settings')).toBeVisible()
  await page.reload()
  await expect(button('Reset interface')).toBeVisible()
  await expect(page.getByRole('checkbox', { name: 'Reduce motion' })).toBeChecked()
  await expect(
    page.getByRole('checkbox', { name: 'Show linked title next to tag model' }),
  ).not.toBeChecked()
  await expect(
    page.getByRole('checkbox', { name: 'Ask before closing during playback' }),
  ).toBeChecked()
  await button('Reset interface').click()
  await button('Apply').click()
  await expect(
    page.getByRole('checkbox', { name: 'Verknüpften Titel neben dem Tag-Modell anzeigen' }),
  ).toBeChecked()
  await expect(
    page.getByRole('checkbox', { name: 'Vor dem Schließen bei laufender Wiedergabe fragen' }),
  ).not.toBeChecked()
  await expect(button('Einstellungen exportieren')).toBeVisible()
})

import { test, expect, type Page } from '@playwright/test'
import { tone } from './tone'

async function consoleErrors(page: Page) {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (message) => {
    if (message.type() === 'warning' || message.type() === 'error') errors.push(message.text())
  })
  return errors
}

test('library metadata, art, chapter compilation, player, removal and archive merge', async ({
  page,
}, info) => {
  test.setTimeout(80000)
  const errors = await consoleErrors(page)
  await page.goto('/#/media')
  const modal = page.getByRole('dialog')
  await page.getByText('Audio hochladen').click()
  const media = (name: string) => page.locator('.media-card').filter({ hasText: name })
  await modal.locator('input[type=file]').setInputFiles([
    { name: 'Window.wav', mimeType: 'audio/wav', buffer: tone(550) },
    { name: 'Shore.wav', mimeType: 'audio/wav', buffer: tone(440) },
  ])
  await expect(modal.getByText('Fertig', { exact: false })).toHaveCount(2)
  await modal.getByLabel('Schließen').click()
  const picture = Buffer.from(await page.locator('.cover').first().screenshot({ type: 'png' }))
  const png = { name: 'illustration.png', mimeType: 'image/png', buffer: picture }
  await media('Window').locator('.media-title').click()
  await modal.getByLabel('Titel', { exact: true }).fill('Evening')
  await modal.getByLabel('Interpret').fill('Studio')
  await modal.getByLabel('Album').fill('Sea')
  await modal.locator('input[type=file]').setInputFiles(png)
  await modal.getByRole('button', { name: 'Speichern' }).click()
  await expect(media('Evening')).toContainText('Studio')
  await expect(media('Evening').locator('.cover img')).toBeVisible()
  await page.getByRole('button', { name: 'Playlist oder Hörbuch' }).click()
  await modal.getByLabel('Titel', { exact: true }).fill('Harbor album')
  await modal.getByRole('button', { name: 'Hörbuch', exact: true }).click()
  await modal.locator('.pick').filter({ hasText: 'Evening' }).click()
  await modal.locator('.pick').filter({ hasText: 'Shore' }).click()
  await modal.getByRole('button', { name: 'Nach oben' }).last().click()
  await expect(modal.locator('.draggable').first()).toContainText('Shore')
  await page.screenshot({ path: info.outputPath('playlist.png') })
  await modal.getByRole('button', { name: 'Zusammenstellen' }).click()
  await expect(modal.locator('.row').filter({ hasText: 'Harbor album' }).first()).toContainText(
    'Fertig',
  )
  await modal.getByLabel('Schließen').click()
  await media('Harbor album').locator('.media-title').click()
  await modal.getByText('Kapitel bearbeiten').click()
  await expect(modal.getByLabel('Kapitel 1')).toHaveValue('Shore')
  await modal.getByLabel('Kapitel 2').fill('Chapter B')
  await modal.getByText('Speichern').click()
  await expect(modal).not.toBeVisible()
  await media('Harbor album')
    .getByRole('button', { name: /Vorschau/ })
    .click()
  await page.locator('.player').getByLabel('Nächstes Kapitel').click()
  await expect(page.locator('.player')).toContainText('Chapter B')
  const persisted = page.waitForResponse(
    (response) => response.url().endsWith('/progress') && response.request().method() === 'PUT',
  )
  await page.locator('.player').getByLabel('Schließen').click()
  expect((await persisted).ok()).toBe(true)
  await page.reload()
  await media('Harbor album')
    .getByRole('button', { name: /weiterhören/ })
    .click()
  await expect(page.locator('.player')).toContainText('Chapter B')
  await page.locator('.player').getByRole('button', { name: 'Von vorn starten' }).click()
  await expect(page.locator('.player')).toContainText('Shore')
  await page.locator('.player').getByLabel('Schließen').click()
  await media('Harbor album')
    .getByRole('button', { name: /Tag zuordnen/ })
    .click()
  await modal.getByLabel('UID', { exact: true }).fill('FA000000AB000007')
  await modal.getByLabel('Name', { exact: true }).fill('Boat')
  await modal.locator('input[type=file]').setInputFiles(png)
  await modal.getByText('Speichern').click()
  await expect(modal).not.toBeVisible()
  await page.screenshot({ path: info.outputPath('library.png') })
  await page.goto('/#/tags')
  const boat = page.locator('.tag-row').filter({ hasText: 'Boat' })
  await expect(boat.locator('img')).toBeVisible()
  await expect(boat).toContainText('Harbor album')
  await page.goto('/#/backup')
  const download = page.waitForEvent('download')
  await page.getByText('ZIP herunterladen').click()
  const path = await (await download).path()
  await page.goto('/#/tags')
  await boat.click()
  await modal.getByText('Entfernen', { exact: true }).click()
  await modal.getByText('Endgültig löschen').click()
  await expect(boat).not.toBeVisible()
  await page.goto('/#/backup')
  await page.locator('input[type=file][accept=".zip"]').setInputFiles({
    name: 'library.zip',
    mimeType: 'application/zip',
    buffer: await (await import('node:fs/promises')).readFile(path),
  })
  await page.getByText('Archiv prüfen').click()
  await expect(page.locator('.report')).toContainText('Vorschau')
  await page.getByText('Jetzt importieren').click()
  await expect(page.locator('.report')).toContainText('Import abgeschlossen')
  await page.goto('/#/tags')
  await expect(boat).toContainText('Harbor album')
  await expect(boat.locator('img')).toBeVisible()
  await page.goto('/#/media')
  await media('Harbor album').locator('.media-title').click()
  await modal.getByText('Reihenfolge ändern').click()
  await modal.getByLabel('Titel', { exact: true }).fill('New harbor')
  await modal.getByText('Tags auf die neue Version umstellen').click()
  await modal.getByRole('button', { name: 'Nach oben' }).last().click()
  await modal.getByRole('button', { name: 'Zusammenstellen' }).click()
  await expect(modal.locator('.row').filter({ hasText: 'New harbor' }).first()).toContainText(
    'Fertig',
  )
  await modal.getByLabel('Schließen').click()
  await expect(media('Harbor album')).toBeVisible()
  await expect(media('New harbor')).toBeVisible()
  await media('New harbor')
    .getByRole('button', { name: /Vorschau/ })
    .click()
  await expect
    .poll(() =>
      page
        .locator('audio')
        .evaluate(
          (audio: HTMLAudioElement) => audio.readyState >= 1 && Number.isFinite(audio.duration),
        ),
    )
    .toBe(true)
  await page.locator('audio').evaluate((audio: HTMLAudioElement) => {
    audio.currentTime = audio.duration - 0.4
  })
  await expect(media('New harbor')).toContainText('Gehört')
  await page.reload()
  await expect(media('New harbor')).toContainText('Gehört')
  await page.goto('/#/tags')
  await expect(boat).toContainText('New harbor')
  await page.goto('/#/media')
  await page.getByText('Playlist oder Hörbuch').click()
  await modal.getByText('Treffer A–Z hinzufügen').click()
  await expect(modal.locator('.draggable').first()).toContainText('Evening')
  await modal.getByLabel('Schließen').click()
  await media('Harbor album').locator('.media-title').click()
  await modal.getByText('Entfernen', { exact: true }).click()
  await modal.getByText('Endgültig löschen').click()
  await expect(media('Harbor album')).not.toBeVisible()
  await media('New harbor').locator('.media-title').click()
  await modal.getByText('Entfernen', { exact: true }).click()
  await expect(modal.getByText('Endgültig löschen')).not.toBeVisible()
  await modal.getByLabel('Schließen').click()
  await page.setViewportSize({ width: 320, height: 640 })
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBeLessThanOrEqual(320)
  await page.getByText('Webradio', { exact: true }).click()
  await modal.getByText('Live hören').click()
  await expect(modal.getByLabel('Stream-URL')).toHaveValue('')
  await modal.getByLabel('Schließen').click()
  expect(errors).toEqual([])
})

test('login, profiles, statistics, inactive integrations, logout and responsive views', async ({
  page,
}, info) => {
  const errors = await consoleErrors(page)
  await page.goto('http://127.0.0.1:18788/')
  await page.locator('input[name=username]').fill('listener')
  await page.locator('input[name=password]').fill(process.env.GRIZZLYCLOUD_E2E_PASS!)
  await page.locator('form button').click()
  await expect(page.getByRole('button', { name: 'Abmelden' })).toContainText('listener')
  await page.goto('http://127.0.0.1:18788/#/devices')
  await page.getByRole('button', { name: /Box einstellen · test-box/ }).click()
  const modal = page.getByRole('dialog')
  await modal.getByLabel('Name', { exact: true }).fill('Reading room')
  await modal.getByLabel('Lautsprecher').selectOption({ label: '50 %' })
  await modal.getByText('Vorgaben für den Abgleich').click()
  await modal.getByLabel('Lokale Werte bevorzugen').uncheck()
  await modal.getByLabel('Protokollfelder 2 und 6 überschreiben').check()
  await modal.getByLabel('Feld 2', { exact: true }).fill('4294967295')
  await modal.getByLabel('Feld 6', { exact: true }).fill('17')
  await modal.getByText('Cloud', { exact: true }).click()
  await expect(modal).toContainText('Weiterleitung nicht verfügbar')
  await expect(modal).toContainText('GRIZZLYCLOUD_UPSTREAM_CONFIG')
  await expect(modal.getByRole('link', { name: /Cloud einrichten/ })).toHaveAttribute(
    'href',
    'https://hanseware.github.io/GrizzlyCloud/cloud/',
  )
  await modal.getByText('Speichern').click()
  await expect(page.locator('.device-row').first()).toContainText('Reading room')
  await expect(page.locator('.device-row').first()).toContainText('50 %')
  await expect(page.getByText('Gerätecache', { exact: true })).toBeVisible()
  await page.screenshot({ path: info.outputPath('boxes.png'), fullPage: true })
  await page.getByRole('button', { name: /Box einstellen · test-box/ }).click()
  await modal.getByText('Vorgaben für den Abgleich').click()
  await expect(modal.getByLabel('Lokale Werte bevorzugen')).not.toBeChecked()
  await expect(modal.getByLabel('Feld 2', { exact: true })).toHaveValue('4294967295')
  await expect(modal.getByLabel('Feld 6', { exact: true })).toHaveValue('17')
  await modal.getByText('Zustellung', { exact: true }).click()
  await expect(modal).toContainText('Abgleich ausstehend')
  await page.screenshot({ path: info.outputPath('delivery.png') })
  await modal.getByText('Servervorgaben', { exact: true }).click()
  await modal.getByText('Zurücksetzen', { exact: true }).click()
  await expect(page.locator('.device-row').first()).not.toContainText('Reading room')
  await expect(page.locator('.device-row').first()).toContainText('25 %')
  const pending = page.locator('.device-row').filter({ hasText: 'Pending speaker' })
  await expect(pending).toContainText('Noch nicht mit GrizzlyCloud verbunden')
  await pending.click()
  await expect(page.locator('.hero')).toContainText('Noch nicht mit GrizzlyCloud verbunden')
  const openPolicy = async () => {
    await page.getByRole('button', { name: /Box einstellen · Box-/ }).click()
    await modal.getByText('Cloud', { exact: true }).click()
  }
  await openPolicy()
  const enabled = modal.getByLabel('Weiterleitung für diese Box aktivieren')
  const ota = modal.getByLabel('Firmware ausliefern')
  const reset = modal.getByLabel('Cloud-Reset erlauben')
  await expect(modal).toContainText('Gerätezugang ausgeschaltet')
  await expect(enabled).not.toBeChecked()
  await expect(ota).toBeDisabled()
  await expect(modal.getByLabel('Geräteprotokolle senden')).toHaveCount(0)
  const preset = modal.getByRole('button', { name: 'Nur Audio und Abgleich' })
  const pattern = modal.getByLabel('UID-Muster E00403 zulassen')
  await pattern.uncheck()
  await modal.getByLabel('Audio über API v2').uncheck()
  await preset.click()
  await expect(enabled).not.toBeChecked()
  await expect(pattern).not.toBeChecked()
  await expect(modal.getByLabel('Audio über API v2')).toBeChecked()
  await expect(modal.getByLabel('Aktualisierungen abfragen')).toBeChecked()
  await expect(modal.getByLabel('Uhrzeit')).not.toBeChecked()
  await expect(modal.getByLabel('Firmware-Updates suchen')).not.toBeChecked()
  await enabled.check()
  await expect(modal).toContainText('Keine Tags ausgewählt')
  await pattern.check()
  await expect(modal).toContainText('Lokal zuerst, dann Cloud mit Cache')
  await expect(modal).toContainText('0 manuell freigegeben')
  await expect(modal).toContainText('NoCloud')
  await expect(modal).toContainText('Auch eigene Tags können dazu passen')
  await modal.getByLabel('Firmware-Updates suchen').check()
  await ota.check()
  await reset.check()
  await page.screenshot({ path: info.outputPath('cloud.png'), animations: 'disabled' })
  await modal.getByText('Speichern', { exact: true }).click()
  const permit = modal.getByText('Freigeben und speichern')
  await expect(permit).toBeDisabled()
  await modal.getByLabel('Ich erlaube die Auslieferung von Firmware.').check()
  await expect(permit).toBeDisabled()
  await modal.getByLabel('Ich erlaube Reset-Anweisungen der Cloud.').check()
  await permit.click()
  await expect(modal).not.toBeVisible()
  await openPolicy()
  await expect(enabled).toBeChecked()
  await expect(ota).toBeChecked()
  await expect(reset).toBeChecked()
  await enabled.uncheck()
  await expect(ota).not.toBeChecked()
  await expect(reset).not.toBeChecked()
  await modal.getByText('Speichern', { exact: true }).click()
  await expect(modal).not.toBeVisible()
  await expect(pending).toContainText('Noch nicht mit GrizzlyCloud verbunden')
  await page.getByRole('link', { name: 'Aktivität', exact: true }).click()
  await expect(page.locator('.stat-summary').first()).toContainText('1Wiedergabe')
  await page.locator('select').first().selectOption('7')
  await expect(page.locator('.chart button')).toHaveCount(7)
  await page.screenshot({ path: info.outputPath('history.png'), fullPage: true })
  await page.getByRole('button', { name: 'System', exact: true }).click()
  await page.getByRole('link', { name: 'Integrationen', exact: true }).click()
  await expect(page.getByLabel('MQTT aktivieren')).not.toBeChecked()
  await expect(page.getByLabel('Webhook aktivieren')).not.toBeChecked()
  await page.getByLabel('Topic-Präfix').fill('studio/speaker')
  await page.getByLabel('Broker-Adresse').fill('example.invalid')
  await page.getByLabel('Benutzername').fill('test')
  await page.getByLabel('Passwort', { exact: true }).fill('example-fixture')
  await page.getByRole('button', { name: 'Speichern' }).click()
  await expect(page.getByText('Gespeichertes Passwort entfernen')).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('Topic-Präfix')).toHaveValue('studio/speaker')
  await expect(page.getByLabel('Passwort', { exact: true })).toHaveValue('')
  await page.getByText('Gespeichertes Passwort entfernen').click()
  await page.getByRole('button', { name: 'Speichern' }).click()
  await expect(page.getByText('Gespeichertes Passwort entfernen')).not.toBeVisible()
  await page.setViewportSize({ width: 360, height: 800 })
  for (const path of [
    'integrations',
    'backup',
    'activity',
    'devices',
    'catalog',
    'media',
    'tags',
    '',
  ]) {
    await page.goto('http://127.0.0.1:18788/#/' + path)
    if (path) {
      const labels: Record<string, string> = {
        integrations: 'Integrationen',
        backup: 'Daten & Backup',
        activity: 'Aktivität',
        devices: 'Boxen',
        catalog: 'Figurenkatalog',
        media: 'Mediathek',
        tags: 'NFC-Tags',
      }
      await expect(page.locator('h1')).toHaveText(labels[path])
      if (path === 'catalog') await expect(page.locator('.source-panel')).toBeVisible()
    } else
      await expect(page.getByRole('link', { name: 'Übersicht' }).first()).toHaveAttribute(
        'aria-current',
        'page',
      )
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
      .toBeLessThanOrEqual(360)
    await page.screenshot({
      animations: 'disabled',
      path: info.outputPath('mobile-' + (path || 'home') + '.png'),
      fullPage: true,
    })
  }
  await page.getByRole('button', { name: 'Navigation' }).click()
  await modal.getByText(/Abmelden/).click()
  await expect(page).toHaveURL(/\/login/)
  expect(errors).toEqual([])
})

test('a catalog-only archive can be imported without any media or tags', async ({ page }) => {
  const base = 'http://127.0.0.1:18788'
  await page.goto(base + '/')
  await page.locator('input[name=username]').fill('listener')
  await page.locator('input[name=password]').fill(process.env.GRIZZLYCLOUD_E2E_PASS!)
  await page.locator('form button').click()
  await expect(page.getByRole('button', { name: 'Abmelden' })).toContainText('listener')
  await page.goto(base + '/#/catalog')
  const file = {
    name: 'tonies.custom.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify([{ model: 'local-archive-test', title: 'Cat at sea' }])),
  }
  await page.locator('.source-panel input[type=file]').setInputFiles(file)
  const cards = page.locator('.fig-card')
  await expect(cards).toContainText('Cat at sea')
  const backup = await page.request.get(base + '/api/backup')
  expect(backup.ok()).toBe(true)
  await cards.click()
  const modal = page.getByRole('dialog')
  await modal.getByText('Anpassen').click()
  await modal.getByText('Entfernen', { exact: true }).click()
  await modal.getByText('Endgültig löschen').click()
  await expect(modal).not.toBeVisible()
  await expect(page.locator('.source-panel')).toBeVisible()
  await page.goto(base + '/#/backup')
  await page.locator('input[type=file][accept=".zip"]').setInputFiles({
    name: 'figures.zip',
    mimeType: 'application/zip',
    buffer: await backup.body(),
  })
  await expect(page.getByText('figures.zip', { exact: true })).toBeVisible()
  await page.getByText('Archiv prüfen').click()
  const report = page.locator('.report')
  await expect(report).toContainText('Eigene Katalogangaben')
  await expect(report.locator('dd')).toHaveText(['0', '0', '0', '1'])
  await page.getByText('Jetzt importieren').click()
  await expect(report).toContainText('Import abgeschlossen')
  await page.goto(base + '/#/catalog')
  await expect(cards).toContainText('Cat at sea')
})

test('API explorer renders offline and lists library operations', async ({ page }) => {
  const external: string[] = []
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (url.protocol === 'data:' || url.hostname === '127.0.0.1') return route.continue()
    external.push(url.hostname)
    return route.abort()
  })
  const schema = page.waitForResponse('**/openapi.json')
  await page.goto('/docs')
  const description = await (await schema).json()
  expect(description.paths['/api/library/check'].post).toBeDefined()
  // Swagger virtualizes the list. Count paths in OpenAPI and inspect a rendered operation.
  expect(Object.keys(description.paths).length).toBeGreaterThan(80)
  await page.getByPlaceholder('Filter by tag').fill('Library')
  const operation = page.getByRole('button', { name: /^POST \/api\/library\/check / })
  await operation.click()
  await expect(page.getByRole('button', { name: 'Try it out' }).first()).toBeVisible()
  expect(external).toEqual([])
})

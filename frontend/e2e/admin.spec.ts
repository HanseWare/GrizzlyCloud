import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { X509Certificate } from 'node:crypto'
import { readFile } from 'node:fs/promises'

test('search all settings tiers, persist, reset and detect a stale edit', async ({
  page,
  request,
}, info) => {
  const original = await (await request.get('/api/settings')).json()
  const speaker = page.getByLabel('Lautsprecher', { exact: true })
  const save = page.getByRole('button', { name: 'Speichern', exact: true })
  const query = page.getByRole('searchbox', { name: 'Einstellungen durchsuchen' })
  try {
    await page.goto('/#/settings')
    await expect(speaker).toHaveValue(String(original.values.speaker))
    await expect(page.locator('#pref-field2')).toHaveCount(0)
    await query.fill('field2')
    await expect(page.locator('#pref-field2')).toBeDisabled()
    await query.clear()
    await page.getByRole('button', { name: 'Experte', exact: true }).click()
    await expect(page.locator('#pref-history_length')).toBeVisible()
    await page.locator('#pref-online_seconds').fill('59')
    await expect(save).toBeDisabled()
    await page.getByRole('button', { name: 'Verwerfen', exact: true }).click()
    const changed = String((original.values.speaker + 1) % 4)
    await speaker.selectOption(changed)
    await page.screenshot({ path: info.outputPath('global-preferences.png') })
    await save.click()
    await expect(save).toHaveCount(0)
    await page.reload()
    await expect(speaker).toHaveValue(changed)
    await page.getByRole('button', { name: 'Lautsprecher zurücksetzen' }).click()
    await expect(speaker).toHaveValue(String(original.defaults.speaker))
    await save.click()
    await expect(save).toHaveCount(0)
    await page.setViewportSize({ width: 375, height: 812 })
    await speaker.selectOption(changed)
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
      .toBeLessThanOrEqual(375)
    await page.screenshot({ path: info.outputPath('preferences-mobile.png') })
    const write = await request.put('/api/settings', {
      data: { values: { skip: !original.values.skip } },
    })
    expect(write.ok()).toBeTruthy()
    await save.click()
    await expect(page.getByRole('alert')).toContainText('zwischenzeitlich')
    await page.getByRole('button', { name: 'Neu laden' }).click()
    await expect(save).toHaveCount(0)
  } finally {
    await request.put('/api/settings', {
      data: { values: { speaker: original.values.speaker, skip: original.values.skip } },
    })
  }
})

test('inspect, import, download and remove a generated public leaf', async ({
  page,
  request,
}, info) => {
  const bytes = execFileSync('uv', [
    'run',
    '--directory',
    '..',
    '--frozen',
    'python',
    '-c',
    `
import tempfile
import sys
from pathlib import Path
from frontend.e2e.server import preview_profile
with tempfile.TemporaryDirectory() as folder:
    sys.stdout.buffer.write(preview_profile(Path(folder)).read_bytes())
`,
  ])
  const cert = new X509Certificate(bytes)
  const key = cert.fingerprint256.replaceAll(':', '').toLowerCase()
  const picker = page.locator('.cert-actions input[type=file]')
  await page.goto('/#/certificates')
  await expect(page.getByText('Lokaler Bestand', { exact: true })).toBeVisible()
  await picker.setInputFiles({
    name: 'invalid.der',
    mimeType: 'application/octet-stream',
    buffer: Buffer.from('invalid'),
  })
  await expect(page.getByRole('alert')).toContainText('öffentliches PEM')
  await picker.setInputFiles({
    name: 'preview.der',
    mimeType: 'application/octet-stream',
    buffer: bytes,
  })
  await expect(page.locator('.cert-panel.preview')).toContainText(key)
  await page.screenshot({ path: info.outputPath('certificate-preview.png') })
  try {
    await page.getByRole('button', { name: 'In Bestand übernehmen' }).click()
    await expect(page.getByText('Öffentliche Kopie gespeichert.')).toBeVisible()
    const item = page.locator('.cert-panel article').filter({ hasText: key })
    await expect(item).toHaveCount(1)
    const download = page.waitForEvent('download')
    await item.getByRole('link', { name: 'PEM speichern' }).click()
    const file = await download
    const saved = await readFile(await file.path())
    expect(new X509Certificate(saved).fingerprint256).toBe(cert.fingerprint256)
    await item.getByRole('button', { name: 'Kopie löschen' }).click()
    await item.getByRole('button', { name: 'Kopie löschen' }).last().click()
    await expect(page.getByText('Lokale Kopie gelöscht.')).toBeVisible()
    await expect(item).toHaveCount(0)
  } finally {
    const inventory = await (await request.get('/api/certificates')).json()
    if (inventory.imported.some((entry: { fingerprint: string }) => entry.fingerprint === key))
      await request.delete('/api/certificates/' + key)
  }
})

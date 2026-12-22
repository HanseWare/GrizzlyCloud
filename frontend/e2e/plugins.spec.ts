import { test, expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'
test('install, activate, launch and remove an offline plugin', async ({ page }) => {
  const zip = execFileSync('uv', [
    'run',
    '--directory',
    '..',
    '--frozen',
    'python',
    '-c',
    `
import io,sys,zipfile
out=io.BytesIO()
with zipfile.ZipFile(out,'w') as archive:
 archive.writestr('plugin.json','{"pluginName":"Chime","version":"1.0","teddyCloudSection":"home"}')
 archive.writestr('index.html','<h1>Waiting</h1><script src="./media/app.js"></script>')
 archive.writestr('media/app.js','document.querySelector("h1").textContent="Chime ready"')
sys.stdout.buffer.write(out.getvalue())`,
  ])
  await page.goto('/#/plugins')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await page
    .locator('input[accept=".zip"]')
    .setInputFiles({ buffer: zip, name: 'test.zip', mimeType: 'application/zip' })
  await expect(page.getByRole('dialog')).toContainText('Chime')
  await button('Installieren').click()
  await expect(page.locator('iframe')).toHaveCount(0)
  await button('Aktivieren').click()
  await page.getByRole('link', { name: 'Chime', exact: true }).click()
  await button('Starten').click()
  const frame = page.locator('iframe[title="Chime"]')
  await expect(frame).toHaveAttribute('sandbox', 'allow-scripts')
  await expect(frame.contentFrame().getByRole('heading')).toHaveText('Chime ready')
  await button('Beenden').click()
  await expect(frame).toHaveCount(0)
  await button('Alle Plugins').click()
  await button('Deaktivieren').click()
  await button('Entfernen · Chime').click()
  await button('Entfernen').click()
  await expect(page.getByText('Chime', { exact: true })).toHaveCount(0)
})

test('a plugin cannot navigate its frame to another address', async ({ page }) => {
  let reached = 0
  await page.route('**/leak**', (route) => {
    reached++
    return route.fulfill({ body: 'reached', contentType: 'text/html' })
  })
  const id = 'a'.repeat(64)
  const plugin = {
    id,
    enabled: true,
    pluginName: 'Hostile',
    version: '1',
    description: '',
    standalone: false,
    teddyCloudSection: 'home',
  }
  await page.route('**/api/plugins', (route) => route.fulfill({ json: [plugin] }))
  await page.route('**/api/plugins/*/bundle', (route) =>
    route.fulfill({
      json: {
        document:
          '<h1>Loaded</h1><script>const n=(u)=>{location.href=u};setTimeout(()=>n("http://127.0.0.1:18787/leak?a"),200);setTimeout(()=>n("http://other.invalid/leak?b"),400)</script>',
        assets: {},
      },
    }),
  )
  await page.goto('/#/plugins/' + id)
  await page.getByRole('button', { name: 'Starten', exact: true }).click()
  const frame = page.locator('iframe[title="Hostile"]')
  await expect(frame).toBeVisible()
  await page.waitForTimeout(1500)
  expect(reached).toBe(0)
  await expect(page.getByRole('button', { name: 'Beenden', exact: true })).toBeVisible()
})

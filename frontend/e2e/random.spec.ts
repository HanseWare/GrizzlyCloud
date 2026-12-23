import { test, expect } from '@playwright/test'
import { tone } from './tone'

test('a playlist can play one random title per download', async ({ page }) => {
  test.setTimeout(50000)
  for (const [title, pitch] of [
    ['RandomOne', 512],
    ['RandomTwo', 768],
  ] as const) {
    const upload = await page.request.post('/api/media', {
      multipart: {
        title,
        file: { name: `${title}.wav`, mimeType: 'audio/wav', buffer: tone(pitch) },
      },
    })
    expect(upload.status()).toBe(201)
  }
  await page.goto('/#/playlists')
  const modal = page.getByRole('dialog')
  await page.getByRole('button', { name: 'Playlist oder Hörbuch' }).click()
  await modal.getByLabel('Titel', { exact: true }).fill('RandomMix')
  await modal.locator('.pick').filter({ hasText: 'RandomOne' }).click()
  await modal.locator('.pick').filter({ hasText: 'RandomTwo' }).click()
  await modal.getByRole('button', { name: 'Zusammenstellen' }).click()
  await expect(modal.locator('.row').filter({ hasText: 'RandomMix' }).first()).toContainText(
    'Fertig',
  )
  await modal.getByLabel('Schließen').click()

  const state = await (await page.request.get('/api/state')).json()
  const id = (title: string) =>
    state.media.find((media: { title: string }) => media.title === title).id
  const path = '/api/tags/7ac31845500104e0'
  const assign = (title: string) =>
    page.request.put(path, { data: { name: 'RandomTag', media_id: id(title) } })
  expect((await assign('RandomOne')).ok()).toBe(true)

  const open = async () => {
    await page.goto('/#/tags')
    await page.reload()
    await page.locator('main').getByText('RandomTag').filter({ visible: true }).first().click()
    await expect(modal).toBeVisible()
  }
  const random = modal.getByLabel('Zufall', { exact: false })
  await open()
  await expect(random).toHaveCount(0)
  expect((await assign('RandomMix')).ok()).toBe(true)
  await open()
  await random.check()
  await expect(modal).toContainText('der 2 Titel')
  await modal.getByRole('button', { name: 'Speichern' }).click()
  await expect
    .poll(async () => {
      const { tags } = await (await page.request.get('/api/state')).json()
      return tags.find((tag: { name: string }) => tag.name === 'RandomTag').shuffle
    })
    .toBe(true)
  await open()
  await expect(random).toBeChecked()
})

import { expect, test, type Page } from '@playwright/test'
import type { Profile } from '../src/api'
import type { State } from '../src/model'
import { tone } from './tone'

const host = 'http://127.0.0.1:18788'
const api = host + '/api'
const original = 'f1020304050304e0'
const local = 'f1020304051234fa'

async function login(page: Page) {
  await page.goto(host)
  await page.locator('input[name=username]').fill('listener')
  await page.locator('input[name=password]').fill(process.env.GRIZZLYCLOUD_E2E_PASS!)
  await page.locator('form button').click()
  await expect(page).toHaveURL(host + '/#/')
  const profiles: Profile[] = await (await page.request.get(api + '/boxes')).json()
  return profiles.find((row) => row.cloud.configured)!
}

test('force one local download on a chosen speaker without saving edits or changing NoCloud', async ({
  page,
}, info) => {
  const box = await login(page)
  const path = api + '/tags/' + local
  const created = await page.request.post(api + '/media', {
    multipart: {
      title: 'Local redownload test',
      file: { name: 'studio.wav', mimeType: 'audio/wav', buffer: tone(589) },
    },
  })
  expect(created.status()).toBe(201)
  const saved = {
    name: 'Protected recording',
    media_id: (await created.json()).id,
    nocloud: true,
    live: false,
  }
  expect((await page.request.put(path, { data: saved })).ok()).toBeTruthy()
  await page.goto(host + '/#/tags')
  const dialog = page.getByRole('dialog')
  const panel = dialog.locator('details').filter({ hasText: 'Einmaliger Download' })
  const select = panel.getByRole('combobox')
  const queue = panel.getByRole('button', { name: 'Erneuten Download erzwingen' })
  const open = async () => {
    await page.locator('.tag-row').filter({ hasText: local }).click()
    await panel.locator('summary').click()
    await expect(select).toHaveValue('')
    await select.selectOption(box.id)
  }
  await open()
  await expect(panel).toContainText('Lokale Mediathek')
  await expect(panel).toContainText('SD-Kopie')
  await dialog.getByRole('combobox', { name: 'Audio', exact: true }).selectOption('')
  await expect(queue).toBeDisabled()
  await expect(panel).toContainText('Speichere oder verwirf')
  await dialog.getByRole('combobox', { name: 'Audio', exact: true }).selectOption(saved.media_id)
  await queue.click()
  await expect(panel).toContainText('Ein Ohr bis zum Signal')
  await expect(panel.locator('summary')).toContainText('Vorgemerkt (1)')
  const pending = async () =>
    (
      (await (await page.request.get(path + '/redownloads')).json()) as {
        box_id: string
        pending: boolean
      }[]
    )
      .filter((row) => row.pending)
      .map((row) => row.box_id)
  expect(await pending()).toEqual([box.id])
  await select.selectOption('test-box')
  await expect(queue).toBeEnabled()
  await page.reload()
  await open()
  await expect(panel.locator('summary')).toContainText('Vorgemerkt (1)')
  const name = dialog.getByLabel('Name', { exact: true })
  await name.fill('Unsaved draft')
  await panel.getByRole('button', { name: 'Vormerkung aufheben' }).click()
  await expect(panel).toContainText('Vormerkung für künftige Abgleiche aufgehoben.')
  await expect(name).toHaveValue('Unsaved draft')
  await expect(queue).toBeDisabled()
  expect(await pending()).toEqual([])
  const state: State = await (await page.request.get(api + '/state')).json()
  expect(state.tags.find((row) => row.ruid === local)).toMatchObject(saved)
  await page.screenshot({ path: info.outputPath('download-editor.png') })
  await dialog.getByLabel('Schließen').click()
  await page.goto(host + '/#/activity')
  const history = page.locator('.panel.activity')
  const filter = history.getByRole('combobox', { name: 'Filter' })
  await filter.selectOption('redownload.queued')
  await expect(history.locator('ol')).toContainText('Erneuter Download vorgemerkt')
  await filter.selectOption('redownload.cancelled')
  await expect(history.locator('ol')).toContainText('Download-Vormerkung aufgehoben')
  await expect(filter.locator('[value="redownload.sent"]')).toHaveText(
    'Audio erneut an die Box gesendet',
  )
})

test('cloud original can be queued and canceled even after its profile permission is revoked', async ({
  page,
}, info) => {
  await page.addInitScript(() => {
    localStorage.setItem('language', 'en')
    localStorage.setItem('theme', 'light')
  })
  await page.setViewportSize({ width: 360, height: 800 })
  const box = await login(page)
  const path = api + '/tags/' + original
  const policy = async (enabled: boolean) => {
    expect(
      (
        await page.request.patch(api + '/boxes/' + box.id, {
          data: { cloud: { enabled, content_v2: true, all_tags: true } },
        })
      ).ok(),
    ).toBeTruthy()
  }
  await policy(true)
  try {
    expect((await page.request.put(path, { data: { name: 'Original fixture' } })).ok()).toBeTruthy()
    await page.goto(host + '/#/tags')
    await page.locator('.tag-row').filter({ hasText: original }).click()
    const dialog = page.getByRole('dialog')
    const panel = dialog.locator('details').filter({ hasText: 'One-time download' })
    await panel.locator('summary').click()
    const select = panel.getByRole('combobox')
    await select.selectOption('test-box')
    await expect(panel).toContainText('Cloud audio via API v2 is off')
    const queue = panel.getByRole('button', { name: 'Force redownload' })
    await expect(queue).toHaveCount(0)
    await select.selectOption(box.id)
    await expect(panel).toContainText('Authorized cloud')
    await page.route(
      path + '/redownloads/' + box.id,
      (route) => route.fulfill({ status: 409, json: { detail: 'denied' } }),
      { times: 1 },
    )
    await queue.click()
    await expect(panel).toContainText('Request denied')
    await queue.click()
    await expect(panel).toContainText('Hold one ear')
    await expect(dialog.evaluate((el) => el.scrollWidth <= el.clientWidth)).resolves.toBeTruthy()
    await page.screenshot({ path: info.outputPath('cloud-download.png') })
    await policy(false)
    await panel.getByRole('button', { name: 'Refresh download status' }).click()
    await expect(panel).toContainText('Cloud audio via API v2 is off')
    await panel.getByRole('button', { name: 'Cancel request' }).click()
    await expect(panel).toContainText('Request canceled for future syncs.')
    await expect(queue).toHaveCount(0)
  } finally {
    await policy(box.cloud.policy.enabled)
  }
})

test('original playback and local override stay distinct across the list, editor and Flex', async ({
  page,
}) => {
  const box = await login(page)
  const key = 'f1020304070304e0'
  const path = api + '/tags/' + key
  const created = await page.request.post(api + '/media', {
    multipart: {
      title: 'Replacement audio',
      file: { name: 'local.wav', mimeType: 'audio/wav', buffer: tone(725) },
    },
  })
  expect(created.status()).toBe(201)
  const mediaId: string = (await created.json()).id
  const profile = api + '/boxes/' + box.id
  const restorePolicy = box.cloud.policy
  const scope = { enabled: true, content_v2: true, all_tags: true }
  expect((await page.request.patch(profile, { data: { cloud: scope } })).ok()).toBeTruthy()
  const read = async () => {
    const state: State = await (await page.request.get(api + '/state')).json()
    return state.tags.find((item) => item.ruid === key)
  }
  try {
    expect((await page.request.put(path, { data: { name: 'Original audio' } })).ok()).toBeTruthy()
    await page.goto(host + '/#/tags')
    const row = page.locator('.tag-row').filter({ hasText: key })
    const filter = page.getByRole('combobox', { name: 'Filter', exact: true })
    await filter.selectOption('originalAudio')
    await expect(row.locator('.linked')).toHaveText('Original')
    await filter.selectOption('unlinked')
    await expect(row).toHaveCount(0)
    await filter.selectOption('allTags')
    await page.locator('.sticky-media .pick').filter({ hasText: 'Replacement audio' }).dragTo(row)
    const dialog = page.getByRole('dialog')
    const audio = dialog.getByRole('combobox', { name: 'Audio', exact: true })
    const confirm = dialog.getByRole('checkbox', { name: /Original-Tonie/ })
    const save = dialog.getByRole('button', { name: 'Speichern', exact: true })
    await expect(audio).toHaveValue(mediaId)
    await expect(save).toBeDisabled()
    await confirm.check()
    await audio.selectOption('')
    await expect(audio.locator('option:checked')).toHaveText('Original')
    await audio.selectOption(mediaId)
    await expect(confirm).not.toBeChecked()
    await expect(save).toBeDisabled()
    await confirm.check()
    await save.click()
    await expect(dialog).toHaveCount(0)
    await expect(row.locator('.linked')).toHaveText('Replacement audio')
    expect(await read()).toMatchObject({ source: 'local', media_id: mediaId, nocloud: true })

    await row.click()
    await audio.selectOption('')
    await expect(audio.locator('option:checked')).toHaveText('Ohne Zuordnung')
    await save.click()
    await expect(row.locator('.linked')).toHaveText('Ohne Zuordnung')
    expect(await read()).toMatchObject({ media_id: null, nocloud: true })
    await row.click()
    await dialog.locator('.tag-policy summary').click()
    await dialog.getByLabel('Cloud für diesen Tag sperren').uncheck()
    await save.click()
    await expect(row.locator('.linked')).toHaveText('Original')

    const quick = page.locator('.quick')
    await quick.locator('summary').click()
    await quick.getByLabel('Titel für die Zuordnung').selectOption(mediaId)
    await quick.getByLabel('Flex-Tag auswählen').selectOption(key)
    const set = quick.getByRole('button', { name: 'Flex-Tag setzen' })
    await expect(set).toBeDisabled()
    await quick.getByRole('checkbox', { name: /Original-Tonie/ }).check()
    await set.click()
    await expect(row.locator('.linked')).toHaveText('Replacement audio')
    expect(await read()).toMatchObject({ source: 'local', media_id: mediaId, nocloud: true })
  } finally {
    await page.request.delete(path)
    await page.request.patch(profile, {
      data: {
        cloud: {
          enabled: restorePolicy.enabled,
          content_v2: restorePolicy.content_v2,
          all_tags: restorePolicy.all_tags,
        },
      },
    })
  }
})

test('no speakers or a removed tag never offers a download action', async ({ page, request }) => {
  const id = '00009900112233aa'
  const path = '/api/tags/' + id
  expect((await request.put(path, { data: { name: 'Empty download list' } })).ok()).toBeTruthy()
  await page.goto('/#/tags')
  await page.locator('.tag-row').filter({ hasText: id }).click()
  const panel = page
    .getByRole('dialog')
    .locator('details')
    .filter({ hasText: 'Einmaliger Download' })
  await panel.locator('summary').click()
  await expect(panel).toContainText('Es ist noch keine Box eingerichtet.')
  expect((await request.delete(path)).ok()).toBeTruthy()
  await panel.getByRole('button', { name: 'Downloadstatus aktualisieren' }).click()
  await expect(panel).toContainText('Dieser Tag ist nicht mehr vorhanden.')
  await expect(panel.getByRole('button', { name: 'Erneuten Download erzwingen' })).toHaveCount(0)
})

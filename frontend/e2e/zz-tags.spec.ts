import { expect, test, type APIRequestContext } from '@playwright/test'
import type { State } from '../src/model'
import { tone } from './tone'

async function upload(
  request: APIRequestContext,
  title: string,
  frequency: number,
): Promise<string> {
  const response = await request.post('/api/media', {
    multipart: {
      title,
      file: { name: title + '.wav', mimeType: 'audio/wav', buffer: tone(frequency) },
    },
  })
  expect(response.status()).toBe(201)
  return (await response.json()).id
}

test('Flex assignment, one-shot wait and local tag policies persist across reloads', async ({
  page,
  request,
}) => {
  test.setTimeout(60000)
  const ruid = '00117a2200ef04e0'
  const name = 'Studio Flex'
  const title = 'Studio bell'
  const media = await upload(request, title, 849)
  const tagPath = '/api/tags/' + ruid
  const created = await request.put(tagPath, { data: { name } })
  expect(created.ok()).toBeTruthy()
  const rules = async () => (await request.get('/api/quick-assignment')).json()
  const tag = async () => {
    const state: State = await (await request.get('/api/state')).json()
    return state.tags.find((item) => item.ruid === ruid)
  }

  await page.goto('/#/tags')
  const quick = page
    .locator('details')
    .filter({ has: page.getByText('Schnellzuweisung', { exact: true }) })
  const expand = () => quick.locator('summary').click()
  const button = (label: string) => quick.getByRole('button', { name: label, exact: true })
  const selection = quick.getByLabel('Titel für die Zuordnung')
  const flex = quick.getByLabel('Flex-Tag auswählen')
  const row = page.locator('.tag-row').filter({ hasText: ruid })
  await expand()
  await expect(button('Auf neuen Tag warten')).toBeDisabled()
  await selection.selectOption(media)
  await flex.selectOption(ruid)
  await button('Flex-Tag setzen').click()
  await expect(quick.getByText(name + ' · ' + title, { exact: true })).toBeVisible()
  expect(await rules()).toMatchObject({ flex: ruid, next_media: null })
  await page.reload()
  await expand()
  await expect(flex).toHaveValue(ruid)
  await button('Ausschalten').click()
  await expect(flex).toHaveValue('')
  await expect(button('Ausschalten')).toHaveCount(0)
  expect((await rules()).flex).toBeNull()
  await expect(row).toContainText(title)
  expect((await tag())?.media_id).toBe(media)

  await selection.selectOption(media)
  await button('Auf neuen Tag warten').click()
  await expect(quick.locator('summary')).toContainText('Wartet auf neuen Tag')
  const armed = await rules()
  expect(armed.next_media).toBe(media)
  expect(Date.parse(armed.until)).toBeGreaterThan(Date.now())
  await page.reload()
  await expand()
  await expect(quick.getByText(title + ' · bis')).toBeVisible()
  await button('Auftrag abbrechen').click()
  await expect(button('Auf neuen Tag warten')).toBeDisabled()
  expect(await rules()).toMatchObject({ flex: null, next_media: null, until: null })

  const dialog = page.getByRole('dialog')
  const labels = [
    'Cloud für diesen Tag sperren',
    'Live · Lokalen Titel immer aktualisieren',
    'Lokal als beansprucht markieren',
  ]
  const edit = async () => {
    await row.click()
    await dialog.getByText('Cloud & Wiedergabe', { exact: true }).click()
  }
  const save = async () => {
    await dialog.getByRole('button', { name: 'Speichern', exact: true }).click()
    await expect(dialog).toBeHidden()
  }
  await edit()
  for (const label of labels) await dialog.getByLabel(label).check()
  await save()
  expect(await tag()).toMatchObject({ live: true, nocloud: true, claimed: true, media_id: media })
  await page.reload()
  const filter = page.getByRole('combobox', { name: 'Filter', exact: true })
  for (const group of ['live', 'nocloud', 'claimed']) {
    await filter.selectOption(group)
    await expect(row).toBeVisible()
  }
  await filter.selectOption('unclaimed')
  await expect(row).toHaveCount(0)
  await filter.selectOption('allTags')
  await edit()
  for (const label of labels) {
    await expect(dialog.getByLabel(label)).toBeChecked()
    await dialog.getByLabel(label).uncheck()
  }
  await save()
  expect(await tag()).toMatchObject({
    live: false,
    nocloud: false,
    claimed: false,
    media_id: media,
  })
})

test('shared speaker mark updates another browser without changing private progress', async ({
  page,
  browser,
  request,
  baseURL,
}) => {
  test.setTimeout(60000)
  const title = 'Studio chime'
  const media = await upload(request, title, 853)
  const bookmark = await request.put('/api/media/' + media + '/progress', {
    data: { position_ms: 1400, finished: false },
  })
  expect(bookmark.ok()).toBeTruthy()
  const original = await bookmark.json()
  const progress = async (path: string) => (await (await request.get(path)).json())[media]
  const other = await browser.newPage({ baseURL, viewport: { width: 375, height: 815 } })
  try {
    await other.addInitScript(() => localStorage.setItem('language', 'en'))
    await Promise.all([page.goto('/#/content'), other.goto('/#/content')])
    const german = page
      .locator('.bc-line')
      .filter({ hasText: title })
      .getByRole('button', { name: /^Box · / })
    const english = other
      .locator('.bc-line')
      .filter({ hasText: title })
      .getByRole('button', { name: /^Speaker · / })
    await expect(german).toHaveAttribute('aria-pressed', 'false')
    await expect(english).toHaveText('Speaker · unplayed')
    await german.click()
    await expect(german).toHaveText('Box · gehört')
    await expect(english).toHaveAttribute('aria-pressed', 'true')
    expect(await progress('/api/progress/device')).toBeTruthy()
    expect(await progress('/api/progress')).toEqual(original)
    await other.reload()
    await expect(english).toHaveText('Speaker · listened')
    await english.click()
    await expect(english).toHaveAttribute('aria-pressed', 'false')
    await expect(german).toHaveText('Box · ungehört')
    expect(await progress('/api/progress/device')).toBeUndefined()
    expect(await progress('/api/progress')).toEqual(original)
  } finally {
    await other.close()
  }
})

import { test, expect } from '@playwright/test'

test('reauthenticate, rotate the session and restart the isolated admin service', async ({
  page,
}) => {
  test.setTimeout(50000)
  const base = 'http://127.0.0.1:18788'
  const password = process.env.GRIZZLYCLOUD_E2E_PASS!
  await page.goto(base + '/')
  await page.locator('input[name=username]').fill('listener')
  await page.locator('input[name=password]').fill(password)
  await page.locator('form button').click()
  await expect(page.getByRole('button', { name: 'Abmelden' })).toBeVisible()
  await page.goto(base + '/#/accounts')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  const modal = page.getByRole('dialog')
  const cookie = async () =>
    (await page.context().cookies()).find((c) => c.name === 'grizzlycloud_session')?.value
  const before = await cookie()
  expect(before).toBeTruthy()
  await button('Sitzung erneuern').click()
  await modal.getByLabel('Dein aktuelles Passwort').fill(password)
  await modal.getByRole('button', { name: 'Sitzung erneuern' }).click()
  await expect(page.getByText('Sitzung erneuert.', { exact: true })).toBeVisible()
  expect((await cookie()) !== before).toBe(true)
  await page.goto(base + '/#/settings')
  await button('Experte').click()
  await button('GrizzlyCloud neu starten').click()
  await modal.getByLabel('Dein aktuelles Passwort').fill('incorrect')
  await modal.getByRole('button', { name: 'GrizzlyCloud neu starten' }).click()
  await expect(modal.getByRole('alert')).toBeVisible()
  await modal.getByLabel('Dein aktuelles Passwort').fill(password)
  await modal.getByRole('button', { name: 'GrizzlyCloud neu starten' }).click()
  await expect(page).toHaveURL(base + '/login', { timeout: 25000 })
  await expect(page.locator('input[name=username]')).toBeVisible()
})

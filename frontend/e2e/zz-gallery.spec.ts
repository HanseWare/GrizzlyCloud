import { test, expect } from '@playwright/test'
test('the local figure gallery works in both themes and on a phone', async ({ page, request }) => {
  const ruid = '01010101930803e0'
  const path = '/api/tags/' + ruid
  expect((await request.put(path, { data: { name: 'Night lighthouse' } })).ok()).toBe(true)
  try {
    await page.setViewportSize({ width: 360, height: 800 })
    await page.goto('/#/statistics')
    await page.getByRole('link', { name: 'Figurengalerie' }).click()
    const link = page.getByRole('link', { name: /Night lighthouse/ })
    await expect(link).toBeVisible()
    expect(await page.locator('html').evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
    await page.goto('/#/interface')
    await page.locator('button.bc-fields').filter({ hasText: 'Dunkel' }).click()
    await page.getByRole('combobox', { name: /Sprache/ }).selectOption('en')
    await page.setViewportSize({ width: 1440, height: 940 })
    await page.goto('/#/statistics?gallery=1')
    await expect(page.getByRole('heading', { name: 'Figure gallery' })).toBeVisible()
    await page.getByRole('checkbox', { name: 'Pictures only' }).check()
    await expect(link).toHaveCount(0)
    await page.getByRole('checkbox', { name: 'Pictures only' }).uncheck()
    await link.click()
    await expect(page).toHaveURL(new RegExp('tags.*' + ruid))
  } finally {
    await request.delete(path)
  }
})

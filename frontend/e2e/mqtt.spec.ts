import { expect, test } from '@playwright/test'
import type { Settings } from '../src/views/mqtt'

for (const language of ['de', 'en']) {
  test('MQTT settings and retry in ' + language, async ({ page }) => {
    const de = language === 'de'
    const theme = de ? 'light' : 'dark'
    await page.setViewportSize({ width: de ? 360 : 1280, height: 860 })
    await page.addInitScript(
      ({ language, theme }) => {
        localStorage.setItem('language', language)
        localStorage.setItem('theme', theme)
      },
      { language, theme },
    )
    const state: Settings = {
      mqtt: {
        enabled: false,
        host: 'broker.invalid',
        port: 8883,
        tls: false,
        topic: 'grizzlycloud',
        username: '',
        password_set: false,
        discovery: true,
        controls: false,
        identification: '',
        qos: null,
        retain_will: true,
        disable_on_error: false,
        tls_ca_file: '',
        hass_id: '',
        hass_name: 'GrizzlyCloud',
      },
      webhook: { enabled: false, url: '', secret_set: false },
      status: { mqtt: 'disabled', webhook: 'disabled' },
      mqtt_status: {
        client_id: 'bear-auto',
        discovery_id: 'grizzlycloud_auto',
        failures: 0,
        connected_since: null,
        retry_at: null,
        error: null,
        subscription_denied: false,
      },
    }
    await page.route('**/api/integrations', async (route) => {
      if (route.request().method() === 'PUT') {
        Object.assign(state.mqtt, route.request().postDataJSON().mqtt)
        state.status.mqtt = 'error'
        state.mqtt_status.error = 'rejected'
        state.mqtt_status.failures = 1
      }
      await route.fulfill({ json: state })
    })
    await page.route('**/api/integrations/mqtt/retry', async (route) => {
      state.status.mqtt = 'connected'
      state.mqtt_status.connected_since = new Date().toISOString()
      state.mqtt_status.error = null
      await route.fulfill({ status: 202, json: { queued: true } })
    })
    await page.goto('/#/integrations')
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    await page.getByLabel(de ? 'MQTT aktivieren' : 'Enable MQTT').check()
    await page.getByLabel('TLS', { exact: true }).check()
    await page.getByLabel(de ? 'CA-Datei' : 'CA file').fill('broker.pem')
    await page.getByLabel(de ? 'MQTT-Client-ID' : 'MQTT client ID').fill('lab')
    await page.getByLabel(de ? 'Zustellqualität' : 'Quality of service').selectOption({ index: 3 })
    await page.getByLabel('Last Will').uncheck()
    await page.getByLabel(de ? 'Bei Fehlern' : 'Pause automatic').check()
    await page.getByLabel(de ? 'Gerätename in' : 'Home Assistant device name').fill('Studio')
    await page.getByLabel(de ? 'Installations-ID' : 'Home Assistant installation ID').fill('studio')
    await page.getByRole('button', { name: de ? 'Speichern' : 'Save', exact: true }).click()
    await expect(
      page.getByText(
        de ? 'Automatische Verbindungsversuche angehalten.' : 'Automatic reconnection paused.',
      ),
    ).toBeVisible()
    expect(state.mqtt).toMatchObject({
      enabled: true,
      tls: true,
      tls_ca_file: 'broker.pem',
      identification: 'lab',
      qos: 2,
      retain_will: false,
      disable_on_error: true,
      hass_name: 'Studio',
      hass_id: 'studio',
    })
    await page
      .getByRole('button', { name: de ? 'Jetzt erneut verbinden' : 'Reconnect now' })
      .click()
    await expect(page.getByText(de ? 'Verbunden seit' : 'Connected since')).toBeVisible()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
  })
}

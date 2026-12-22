import { expect, it, vi } from 'vitest'

it('labels setup, access and cloud events in both interface languages', async () => {
  vi.stubGlobal('localStorage', { getItem: () => null })
  try {
    const { i18n } = await import('./i18n')
    for (const kind of [
      'settings.updated',
      'box.settings_published',
      'certificates.created',
      'certificates.imported',
      'certificates.speaker_removed',
      'certificates.speaker_trusted',
      'cloud.ota_available',
      'cloud.ota_requested',
      'cloud.reset_requested',
      'device.port_closed',
      'device.port_opened',
    ]) {
      const key = 'event.' + kind.replaceAll('.', '_')
      for (const lang of ['en', 'de'] as const) {
        expect(i18n.global.te(key, lang), lang + ' ' + kind).toBe(true)
      }
    }
  } finally {
    vi.unstubAllGlobals()
  }
})

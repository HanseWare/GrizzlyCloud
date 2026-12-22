import { describe, expect, it } from 'vitest'
import { identifyBox, supportSummary, type Evidence } from './guide'

describe('Speaker identification', () => {
  it('distinguishes generations before interpreting chip evidence', () => {
    expect(identifyBox('ring', 'ti')).toEqual(['tb2'])
    expect(identifyBox('small', 'esp32')).toEqual(['lite'])
    expect(identifyBox('unknown', 'cc3200')).toEqual([])
    expect(identifyBox('dock', 'tb2')).toEqual([])
  })
  it('does not guess between TI variants or assume a revision from the case', () => {
    expect(identifyBox('dock', 'ti')).toEqual(['cc3200', 'cc3235'])
    expect(identifyBox('dock', 'unknown')).toEqual(['cc3200', 'cc3235', 'esp32'])
    expect(identifyBox('dock', 'espressif')).toEqual(['esp32'])
    for (const chip of ['cc3200', 'cc3235', 'esp32'] as Evidence[]) {
      expect(identifyBox('dock', chip)).toEqual([chip])
    }
  })
})

describe('Local support draft', () => {
  it('omits diagnostic details unless requested', () => {
    const draft = supportSummary('playback', null)
    expect(draft).toContain('Topic: playback')
    expect(draft).not.toContain('Connections')
    expect(draft).toContain('Steps to reproduce')
  })
  it('exports only known labels and validated counters', () => {
    const diagnostic = {
      listening: true,
      connections: 3,
      authenticated: 2,
      http_requests: 5,
      rtl: 'private',
      rtnl_frames: 0,
      tls_rejections: -1,
      malformed_frames: NaN,
      last_tls_error: 'private',
      rejected_signature: 'private',
      id: 'private',
      port: 12345,
    }
    const report = supportSummary('connection', diagnostic)
    expect(report).toContain('Connections: 3')
    expect(report).toContain('TLS rejections: unknown')
    expect(report).not.toMatch(/private|12345|NaN/)
    expect(
      supportSummary('private' as never, { ...diagnostic, connections: 'private' as never }),
    ).not.toContain('private')
  })
})

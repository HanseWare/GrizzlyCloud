import type { Diagnostics } from './api'

export const hardware = {
  cc3200: 'Toniebox 1 · CC3200 · V1 / V2',
  cc3235: 'Toniebox 1 · CC3235 · V3',
  esp32: 'Toniebox 1 · ESP32 · V4',
  tb2: 'Toniebox 2 · NXP i.MX RT1061',
  lite: 'Toniebox Lite',
} as const
export type Exterior = 'unknown' | 'dock' | 'ring' | 'small'
export type Evidence = 'unknown' | 'ti' | 'espressif' | Exclude<keyof typeof hardware, 'lite'>

export function identifyBox(exterior: Exterior, evidence: Evidence): (keyof typeof hardware)[] {
  if (exterior === 'ring') return ['tb2']
  if (exterior === 'small') return ['lite']
  if (exterior !== 'dock') return []
  if (evidence === 'unknown') return ['cc3200', 'cc3235', 'esp32']
  if (evidence === 'ti') return ['cc3200', 'cc3235']
  if (evidence === 'tb2') return []
  return [evidence === 'espressif' ? 'esp32' : evidence]
}

export const topics = ['connection', 'playback', 'catalog', 'other'] as const
export type SupportTopic = (typeof topics)[number]
type Counters = Pick<
  Diagnostics,
  | 'listening'
  | 'connections'
  | 'authenticated'
  | 'http_requests'
  | 'rtnl_frames'
  | 'tls_rejections'
  | 'malformed_frames'
>

// Never interpolate raw API values, text fields, identifiers, URLs or browser data.
export function supportSummary(topic: SupportTopic, d: Counters | null) {
  const count = (n: number) => (Number.isSafeInteger(n) && n >= 0 ? String(n) : 'unknown')
  const result = ['GrizzlyCloud', 'Topic: ' + (topics.includes(topic) ? topic : 'other')]
  if (d)
    result.push(
      'Device listener: ' +
        (d.listening === true ? 'on' : d.listening === false ? 'off' : 'unknown'),
      'Connections: ' + count(d.connections),
      'Authenticated: ' + count(d.authenticated),
      'Device HTTP requests: ' + count(d.http_requests),
      'RTNL frames: ' + count(d.rtnl_frames),
      'TLS rejections: ' + count(d.tls_rejections),
      'Malformed frames: ' + count(d.malformed_frames),
    )
  result.push(
    '',
    'Steps to reproduce',
    '1. …',
    '',
    'Expected result',
    '…',
    '',
    'Observed result',
    '…',
    '',
    'Checks already performed',
    '…',
  )
  return result.join('\n')
}

export const references = {
  generation:
    'https://support.tonies.com/hc/en-150/articles/39157243825042-Which-version-of-the-Toniebox-do-I-have',
  charging:
    'https://support.tonies.com/hc/en-gb/articles/29036547834258-What-s-the-difference-between-Toniebox-1-and-Toniebox-2',
  faq: 'https://tonies-wiki.revvox.de/docs/faq/',
  markings: 'https://github.com/toniebox-reverse-engineering/teddycloud_web/issues/145',
  boards: 'https://github.com/toniebox-reverse-engineering/toniebox-pcb-images',
  opening: 'https://www.ifixit.com/Guide/Toniebox%2BBattery%2BReplacement/124031',
  tb2: 'https://tonies-wiki.revvox.de/docs/wiki/tb2/hardware/',
  repair: 'https://forum.revvox.de/c/toniebox-hardware/repair/31',
  rules: 'https://tonies-wiki.revvox.de/docs/rules/',
  talks: 'https://forum.revvox.de/c/team-revvox/talks/30',
  catalog: 'https://github.com/toniebox-reverse-engineering/tonies-json#contributions',
  translations:
    'https://github.com/toniebox-reverse-engineering/teddycloud_web#usage-of-translations',
  contributors: 'https://github.com/toniebox-reverse-engineering/teddycloud/graphs/contributors',
  changes: 'https://github.com/toniebox-reverse-engineering/teddycloud/releases',
  webChanges:
    'https://github.com/toniebox-reverse-engineering/teddycloud_web/blob/master/CHANGELOG.md',
} as const

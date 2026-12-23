import { describe, it, expect } from 'vitest'
import { cloudKeys, type CloudOptions, type Profile } from './api'
import { validField, changedPolicy, needsConfirmation } from './box-policy'
import { type Tag } from './model'
import {
  assignedCovers,
  tagLabel,
  linksChanged,
  type Figure,
  label,
  localCover,
  parseAudioIds,
} from './catalog'
function fixture() {
  const profile = {
    cloud: {
      configured: true,
      policy: Object.fromEntries(cloudKeys.map((key) => [key, false])) as CloudOptions,
      limits: Object.fromEntries(cloudKeys.map((key) => [key, true])) as CloudOptions,
    },
  } as Profile
  return profile
}
describe('Device policy', () => {
  it('permits unsigned 32-bit values only', () => {
    expect([0, 7, 4294967295].every(validField)).toBe(true)
    expect([-1, 4294967296, 1.3, '', null, NaN].some(validField)).toBe(false)
  })
  it('sends changes only within the configured limits', () => {
    const profile = fixture()
    profile.cloud.limits.content_v2 = false
    const draft = { ...profile.cloud.policy, enabled: true, content_v2: true, claim: true }
    expect(changedPolicy(profile, draft)).toEqual({ enabled: true, claim: true })
    profile.cloud.configured = false
    expect(changedPolicy(profile, draft)).toEqual({})
  })
  it('confirms OTA delivery and cloud reset independently, including reactivation', () => {
    const profile = fixture()
    const draft = { ...profile.cloud.policy, enabled: true, ota_delivery: true, cloud_reset: true }
    expect(needsConfirmation(profile, draft)).toEqual(['ota_delivery', 'cloud_reset'])
    profile.cloud.policy = { ...draft, enabled: false }
    expect(needsConfirmation(profile, draft)).toEqual(['ota_delivery', 'cloud_reset'])
    profile.cloud.limits.ota_delivery = false
    expect(needsConfirmation(profile, draft)).toEqual(['cloud_reset'])
    profile.cloud.policy.enabled = true
    expect(needsConfirmation(profile, draft)).toEqual([])
  })
})
describe('Figure catalog', () => {
  it('displays episodes for imported model placeholders and preserves personal names', () => {
    const figure = { title: 'The voyage', model: '30001', episodes: 'Homecoming' } as Figure
    const tag = { name: '30001' } as Tag
    expect(tagLabel(tag)).toBe('30001')
    expect(tagLabel(tag, figure)).toBe('Homecoming')
    expect(tagLabel(tag, { ...figure, episodes: '' })).toBe('The voyage')
    expect(tagLabel({ ...tag, name: 'My story' }, figure)).toBe('My story')
    expect(tagLabel({ ...tag, name: '42' }, figure)).toBe('42')
    expect(tag.name).toBe('30001')
  })
  it('only borrows a linked cover for media when the available images agree', () => {
    const tags = [
      { ruid: 'a', media_id: 'm' },
      { ruid: 'b', media_id: 'm' },
    ] as Tag[]
    const a = { cover_url: '/api/catalog/a/cover?v=1' } as Figure
    const b = { cover_url: '/api/catalog/b/cover?v=2' } as Figure
    expect(assignedCovers(tags, { a }).get('m')).toBe(a.cover_url)
    expect(assignedCovers(tags, { a, b: a }).get('m')).toBe(a.cover_url)
    expect(assignedCovers(tags, { a, b }).has('m')).toBe(false)
  })
  it('refreshes links after content or RTNL identification, without refreshing on every heartbeat', () => {
    for (const event of [
      'playback.audio_id',
      'content.requested',
      'content.cached',
      'tag.valid',
      'media.added',
    ])
      expect(linksChanged(event)).toBe(true)
    for (const event of ['volume.changed', 'box.heartbeat', 'ear.up'])
      expect(linksChanged(event)).toBe(false)
  })
  it('parses decimal audio IDs without rounding or dropping errors', () => {
    expect(parseAudioIds('0,42 42;4294967295')).toEqual([0, 42, 4294967295])
    expect(parseAudioIds('')).toEqual([])
    for (const s of ['1.2', '4294967296', '-1', '1,a', '0x8']) expect(parseAudioIds(s)).toBeNull()
  })
  it('uses the server image endpoint and has a readable fallback without a title', () => {
    const figure = {
      series: 'Marina',
      episodes: 'II',
      cover_url: '/api/catalog/abc/cover?v=1',
    } as Figure
    expect(label(figure)).toBe('Marina · II')
    expect(localCover(figure)).toBe(figure.cover_url)
    for (const url of [
      '//example.invalid',
      'https://example.invalid',
      'data:image/png;base64,abc',
      '/api/backup',
    ])
      expect(localCover({ ...figure, cover_url: url })).toBeUndefined()
  })
})

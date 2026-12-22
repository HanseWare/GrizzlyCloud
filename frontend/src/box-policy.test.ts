import { expect, it } from 'vitest'
import { cloudKeys, type CloudOptions } from './api'
import { audioOnly } from './box-policy'

function flags(value: boolean) {
  return Object.fromEntries(cloudKeys.map((key) => [key, value])) as CloudOptions
}

it('limits the preset to v2 audio and sync without expanding the tag scope or starting forwarding', () => {
  const draft = { ...flags(true), enabled: false, all_tags: false }
  expect(audioOnly(draft, flags(true))).toEqual({
    ...flags(false),
    content_v2: true,
    freshness: true,
  })
  expect(draft.ota_delivery).toBe(true)
})

it('preserves selected forwarding and pattern controls and respects route limits', () => {
  const draft = { ...flags(false), enabled: true, all_tags: true }
  expect(audioOnly(draft, { ...flags(true), freshness: false })).toEqual({
    ...draft,
    content_v2: true,
  })
  expect(audioOnly(draft, { ...flags(true), content_v2: false })).toEqual({
    ...draft,
    freshness: true,
  })
})

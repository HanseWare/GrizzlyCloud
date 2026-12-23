import { expect, test } from 'vitest'
import type { Figure } from './catalog'
import { figureTags, picture, sampleFigures } from './gallery'
import type { Tag } from './model'

test('collection sampling is bounded, unique and leaves the input in order', () => {
  const keys = Array.from({ length: 900 }, (_, i) => String(i))
  const result = sampleFigures([...keys, ...keys])
  expect(result).toHaveLength(500)
  expect(new Set(result).size).toBe(500)
  expect(sampleFigures(keys, result[0])[0]).not.toBe(result[0])
  expect(sampleFigures(['only'])).toEqual(['only'])
  expect(sampleFigures([])).toEqual([])
})

test('exclude V1 sound slots and allow only locally stored artwork', () => {
  const tag = { ruid: '1234567890abcdef' } as Tag
  expect(figureTags([tag, { ruid: '0000000300000018' } as Tag])).toEqual([tag])
  const figure = { cover_url: '/api/catalog/abc/cover?v=5', cover_custom: true } as Figure
  expect(picture(tag, figure)).toBe('/api/catalog/abc/cover?v=5&local_only=true')
  expect(picture(tag, { ...figure, cover_custom: false })).toBeUndefined()
  const downloaded = { ...figure, id: 'abc', cover_custom: false }
  expect(picture(tag, downloaded, null, new Set(['abc']))).toBe(
    '/api/catalog/abc/cover?v=5&local_only=true',
  )
  expect(picture(tag, downloaded, null, new Set(['other']))).toBeUndefined()
  const image = '/api/tags/1234567890abcdef/image?v=1'
  expect(picture({ ...tag, image }, figure)).toBe(image)
  const media = '/api/media/' + 'a'.repeat(64) + '/cover?v=1'
  expect(picture(tag, undefined, media)).toBe(media)
  for (const path of [
    '//example.invalid/a',
    'https://example.invalid',
    '/api/catalog/../cover',
    '/api/backup',
  ]) {
    expect(picture({ ...tag, image: path }, { ...figure, cover_url: path }, path)).toBeUndefined()
  }
})

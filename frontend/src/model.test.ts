import { describe, it, expect } from 'vitest'
import {
  validHex,
  reverseId,
  suspiciousTags,
  boxContext,
  formatTime,
  type LiveEvent,
} from './model'
describe('NFC tags', () => {
  it.each([
    ['F0A10203AB000011', '110000ab0302a1f0'],
    ['0123456789ABCDEF', 'efcdab8967452301'],
    ['8000000080000000', '0000008000000080'],
  ])('converts %s without number coercion', (uid, ruid) => {
    expect(reverseId(uid)).toBe(ruid)
    expect(reverseId(ruid)).toBe(uid.toLowerCase())
  })
  it.each(['abc', 'ABCDEFGH12345678', ' 000000000000000', '0x00000000000000'])(
    'rejects %s',
    (value) => {
      expect(validHex(value)).toBe(false)
      expect(() => reverseId(value)).toThrow()
    },
  )
})
describe('Playback', () => {
  const device = { id: 'a', last_seen: '', online: true }
  const tag = { uid: '0123456789ABCDEF', ruid: 'efcdab8967452301', name: '', media_id: null }
  const event = (id: number, kind: string, box = 'a'): LiveEvent => ({
    id,
    kind,
    box,
    ruid: tag.ruid,
    at: '',
    detail: null,
  })
  it('handles unordered events and ignores other boxes', () => {
    const stream = [
      event(1, 'tag.valid'),
      event(3, 'playback.stopped', 'b'),
      event(2, 'playback.started'),
    ]
    expect(boxContext(device, stream, [tag], [])).toMatchObject({ playing: true, tag })
    stream.push(event(4, 'tag.removed'))
    expect(boxContext(device, stream, [tag], [])).toMatchObject({ playing: false, tag: undefined })
    expect(boxContext({ ...device, online: false }, stream, [tag], [])).toEqual({})
  })
  it('formats position during initial buffering', () => {
    expect(formatTime(NaN)).toBe('--:--')
    expect(formatTime(65.9)).toBe('1:05')
  })
})

it('warns only on a matching high-bit sibling without discarding either key', () => {
  const first = '110000ab0302a1f0'
  const second = '110000abffffffff'
  expect(suspiciousTags([first, second.toUpperCase()])).toEqual(new Set([first, second]))
  expect(suspiciousTags([second, second])).toEqual(new Set())
  expect(suspiciousTags([first, '110000ab0202a1f0'])).toEqual(new Set())
  expect(suspiciousTags(['1100000b0302a1f0', '1100000bffffffff'])).toEqual(new Set())
})

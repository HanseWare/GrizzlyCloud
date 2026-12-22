import { describe, expect, it, vi, afterEach } from 'vitest'
import {
  allowPlayerClose,
  defaults,
  exportInterface,
  filename,
  inspectInterface,
} from './interface-file'

const file = (text: string) => new Blob([text])
const portable = JSON.parse(exportInterface(defaults))

describe('portable visual preferences', () => {
  it('exports only the six browser preferences and schema markers', async () => {
    const fullState = {
      ...defaults,
      alertsRead: 123,
      username: 'operator',
      device: 'private',
      server: 'example.invalid',
    }
    const text = exportInterface(fullState)
    expect(filename).toBe('grizzlycloud-interface.json')
    expect(JSON.parse(text)).toEqual({
      format: 'grizzlycloud-interface',
      version: 2,
      language: 'de',
      theme: 'dark',
      reduceMotion: false,
      mediaView: 'grid',
      splitModelContent: true,
      confirmAudioPlayerClose: false,
    })
    expect(await inspectInterface(file(text))).toEqual(defaults)
  })
  it('previews valid light mode and list settings without altering defaults', async () => {
    const settings = {
      language: 'en',
      theme: 'light',
      reduceMotion: true,
      mediaView: 'list',
      splitModelContent: false,
      confirmAudioPlayerClose: true,
    } as const
    expect(await inspectInterface(file('\uFEFF' + exportInterface(settings)))).toEqual(settings)
    expect(defaults).toEqual({
      language: 'de',
      theme: 'dark',
      reduceMotion: false,
      mediaView: 'grid',
      splitModelContent: true,
      confirmAudioPlayerClose: false,
    })
  })
  it('imports strict v1 files with safe defaults for newer preferences', async () => {
    const { splitModelContent, confirmAudioPlayerClose, ...old } = portable
    const v1 = { ...old, version: 1, language: 'en' }
    expect(await inspectInterface(file(JSON.stringify(v1)))).toEqual({
      ...defaults,
      language: 'en',
    })
    await expect(
      inspectInterface(file(JSON.stringify({ ...v1, splitModelContent }))),
    ).rejects.toThrow()
    await expect(
      inspectInterface(file(JSON.stringify({ ...old, confirmAudioPlayerClose }))),
    ).rejects.toThrow()
  })
  it.each<Record<string, unknown>>([
    { format: 'wrong' },
    { version: '1' },
    { version: 3 },
    { version: 1 },
    { splitModelContent: 0 },
    { confirmAudioPlayerClose: 'true' },
    { theme: null },
    { theme: 'auto' },
    { language: 'fr' },
    { language: ['de'] },
    { mediaView: 'table' },
    { reduceMotion: 1 },
    { reduceMotion: 'false' },
    { server: 'private' },
    { notify: {} },
  ])('rejects unsupported fields and values %j', async (change) => {
    await expect(
      inspectInterface(file(JSON.stringify({ ...portable, ...change }))),
    ).rejects.toThrow()
  })
  it('rejects missing, duplicate, malformed and prototype-related keys', async () => {
    const text = JSON.stringify(portable)
    const inputs = [
      '',
      'null',
      'false',
      '[]',
      '{',
      text.replace(',"theme":"dark"', ''),
      '{"language":"en",' + text.slice(1),
      '{"constructor":{},' + text.slice(1),
      '{"__proto__":{},' + text.slice(1),
      text.replace('"theme"', '"__proto__"'),
    ]
    for (const raw of inputs) await expect(inspectInterface(file(raw))).rejects.toThrow()
  })
  it('checks size in bytes and requires valid UTF-8', async () => {
    const text = JSON.stringify(portable)
    expect(await inspectInterface(file(text.padEnd(4096)))).toEqual(defaults)
    await expect(inspectInterface(file(text.padEnd(4097)))).rejects.toThrow()
    await expect(inspectInterface(new Blob([new Uint8Array([0xff]), text]))).rejects.toThrow()
  })
})

describe('player close confirmation', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })
  it('asks only during active playback with confirmation enabled', () => {
    const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
    const getItem = vi.fn().mockReturnValue(null)
    vi.stubGlobal('localStorage', { getItem })
    vi.stubGlobal('window', { confirm })
    expect(allowPlayerClose(true, 'de')).toBe(true)
    getItem.mockReturnValue('true')
    expect(allowPlayerClose(false, 'de')).toBe(true)
    expect(confirm).not.toHaveBeenCalled()
    expect(allowPlayerClose(true, 'de')).toBe(false)
    expect(allowPlayerClose(true, 'en')).toBe(true)
    expect(confirm.mock.calls[0][0]).toContain('Wiedergabe')
    expect(confirm.mock.calls[1][0]).toContain('playback')
  })
})

import { describe, it, expect } from 'vitest'
import { layout, documentPdf, type Paper } from './labels'
import { validClip, waveform, wave, type Clip, rate } from './studio'
const paper: Paper = {
  width: 35,
  height: 35,
  left: 10,
  top: 10,
  gapX: 3,
  gapY: 3,
  shape: 'circle',
  caption: true,
  lines: true,
  crop: false,
}
describe('Label studio', () => {
  it('keeps printed labels within A4 margins and rejects invalid dimensions', () => {
    const slots = layout(paper)
    expect(slots).toHaveLength(35)
    expect(slots[6]).toEqual({ width: 35, height: 35, x: 48, y: 48 })
    expect(layout({ ...paper, width: 205 })).toEqual([])
    expect(layout({ ...paper, height: 0 })).toEqual([])
    expect(layout({ ...paper, width: NaN })).toEqual([])
  })
  it('writes byte-accurate PDF offsets including binary JPEG data', async () => {
    const data = await documentPdf(new Uint8Array([255, 216, 128, 255, 217]), 8, 8).arrayBuffer()
    const text = new TextDecoder('latin1').decode(data)
    const offset = Number(text.slice(text.lastIndexOf('startxref')).split('\n')[1])
    expect(text.slice(offset, offset + 4)).toBe('xref')
    const rows = text.slice(offset).split('\n').slice(3, 8)
    for (const [i, row] of rows.entries())
      expect(text.slice(Number(row.slice(0, 10)))).toMatch(new RegExp('^' + (i + 1) + ' 0 obj'))
    expect(text).toContain('/MediaBox [0 0 595.2756 841.8898]')
  })
})
describe('Audio workbench', () => {
  const a: Clip = {
    id: 1,
    name: 'a',
    from: 1 / rate,
    to: 4 / rate,
    left: new Float32Array([0, 0.5, -1, 1]),
    right: new Float32Array([1, 0, 0, 0]),
    fade: 0,
    gain: 100,
    bars: [],
  }
  it('writes trimmed stereo PCM in order, saturating high gain and applying fades', () => {
    const bytes = new DataView(wave([a, { ...a, gain: 200, fade: 1 }]))
    expect(bytes.byteLength).toBe(44 + 6 * 4)
    expect(bytes.getUint32(24, true)).toBe(rate)
    expect(bytes.getInt16(44, true)).toBe(16384)
    expect(bytes.getInt16(46, true)).toBe(0)
    expect(bytes.getInt16(56, true)).toBe(0)
    expect(bytes.getInt16(60, true)).toBe(-32768)
    expect(bytes.getInt16(64, true)).toBe(0)
  })
  it('rejects invalid boundaries and measures real sample peaks', () => {
    expect(validClip({ ...a, from: -1 })).toBe(false)
    expect(validClip({ ...a, to: 3 })).toBe(false)
    expect(validClip({ ...a, gain: NaN })).toBe(false)
    expect(Math.max(...waveform(a.left))).toBe(1)
  })
})

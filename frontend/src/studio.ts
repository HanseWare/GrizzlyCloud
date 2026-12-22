export const rate = 48000
export const limit = 300
export interface Clip {
  id: number
  name: string
  left: Float32Array
  right: Float32Array
  from: number
  to: number
  gain: number
  fade: number
  bars: number[]
}
export function waveform(samples: Float32Array) {
  const bins = 128
  const result: number[] = []
  for (let b = 0; b < bins; b++) {
    let peak = 0
    for (
      let i = Math.floor((samples.length * b) / bins);
      i < Math.floor((samples.length * (b + 1)) / bins);
      i++
    )
      peak = Math.max(peak, Math.abs(samples[i]))
    result.push(peak)
  }
  return result
}
export function validClip(c: Clip) {
  return (
    [c.from, c.to, c.gain, c.fade].every(Number.isFinite) &&
    c.from >= 0 &&
    Math.round(c.to * rate) <= c.left.length &&
    Math.round((c.to - c.from) * rate) > 0 &&
    c.gain >= 0 &&
    c.gain <= 200 &&
    c.fade >= 0 &&
    c.fade <= 5
  )
}
export function wave(clips: Clip[]) {
  if (!clips.length || !clips.every(validClip)) throw new Error('Invalid trim range')
  const boundaries = clips.map((c) => [Math.round(c.from * rate), Math.round(c.to * rate)])
  const frames = boundaries.reduce((n, [a, b]) => n + b - a, 0)
  if (frames > rate * limit || frames <= 0) throw new Error('Duration out of bounds')
  const buffer = new ArrayBuffer(44 + frames * 4)
  const dest = new DataView(buffer)
  const put = (offset: number, n: number) => dest.setUint32(offset, n, true)
  const word = (offset: number, n: number) => dest.setUint16(offset, n, true)
  const text = (offset: number, s: string) =>
    new Uint8Array(buffer).set(new TextEncoder().encode(s), offset)
  text(0, 'RIFF')
  put(4, buffer.byteLength - 8)
  text(8, 'WAVEfmt ')
  put(16, 16)
  word(20, 1)
  word(22, 2)
  put(24, rate)
  put(28, rate * 4)
  word(32, 4)
  word(34, 16)
  text(36, 'data')
  put(40, frames * 4)
  let offset = 44
  const write = (value: number) => {
    dest.setInt16(offset, Math.max(-32768, Math.min(32767, Math.round(value * 32767))), true)
    offset += 2
  }
  clips.forEach((c, i) => {
    const [a, b] = boundaries[i]
    const ramp = Math.min((b - a) / 2, Math.round(c.fade * rate))
    for (let j = a; j < b; j++) {
      const scale = (c.gain / 100) * (ramp ? Math.min(1, (j - a) / ramp, (b - j - 1) / ramp) : 1)
      write(c.left[j] * scale)
      write(c.right[j] * scale)
    }
  })
  return buffer
}

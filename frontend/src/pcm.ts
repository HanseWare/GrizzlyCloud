/** Measure the first ten seconds of signed 16-bit little-endian PCM in this browser. */
export async function inspectPcm(raw: Blob, rate: number, channels: number) {
  const width = channels * 2
  if (
    !Number.isInteger(rate) ||
    rate < 8000 ||
    rate > 96000 ||
    ![1, 2].includes(channels) ||
    !raw.size ||
    raw.size % width
  )
    throw new RangeError('Invalid PCM format')
  const view = new DataView(await raw.slice(0, rate * 10 * width).arrayBuffer())
  let peak = 0
  let sum = 0
  let fullScale = 0
  for (let offset = 0; offset < view.byteLength; offset += 2) {
    const sample = view.getInt16(offset, true)
    if (sample === 32767 || sample === -32768) fullScale++
    peak = Math.max(peak, Math.abs(sample))
    sum += sample * sample
  }
  return {
    seconds: raw.size / (rate * width),
    examined: view.byteLength / (rate * width),
    peak: peak / 32768,
    rms: Math.sqrt(sum / (view.byteLength / 2)) / 32768,
    fullScale,
  }
}

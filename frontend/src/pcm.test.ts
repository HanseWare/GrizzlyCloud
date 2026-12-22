import { expect, test } from 'vitest'
import { inspectPcm } from './pcm'
import { rate, wave } from './studio'

test('PCM measurements use little-endian samples and preserve channel timing', async () => {
  const data = new Uint8Array([0, 128, 255, 127, 0, 0, 0, 64])
  const result = await inspectPcm(new Blob([data]), 48000, 2)
  expect(result.seconds).toBe(2 / 48000)
  expect(result.peak).toBe(1)
  expect(result.fullScale).toBe(2)
  expect(result.rms).toBeCloseTo(0.75, 4)
  await expect(inspectPcm(new Blob([data.slice(1)]), 48000, 2)).rejects.toThrow()
})

test('PCM analysis limits reads while reporting the full duration', async () => {
  const data = new Blob([new Uint8Array(11 * 8000 * 2)])
  const result = await inspectPcm(data, 8000, 1)
  expect(result).toEqual({ seconds: 11, examined: 10, peak: 0, fullScale: 0, rms: 0 })
})

test('Studio diagnostic output reflects actual gain and excludes the WAV header', async () => {
  const signal = new Float32Array(rate).fill(0.5)
  const output = wave([
    {
      id: 1,
      name: 'Test',
      left: signal,
      right: signal,
      from: 0,
      to: 1,
      gain: 50,
      fade: 0,
      bars: [],
    },
  ])
  const result = await inspectPcm(new Blob([output]).slice(44), rate, 2)
  expect(result.seconds).toBe(1)
  expect(result.peak).toBeCloseTo(0.25, 4)
  expect(result.rms).toBeCloseTo(0.25, 4)
})

import { describe, it, expect } from 'vitest'
import { compareVersions, entryId, inspectBattery, releaseStatus } from './versionChecks'

describe('offline version comparisons', () => {
  it('identifies client/API differences and a new build at the same release', () => {
    expect(compareVersions('0.1.0', '0.2.0', 'a', 'a')).toBe('api')
    expect(compareVersions('0.1.0', '0.1.0', 'a', 'b')).toBe('bundle')
    expect(compareVersions('0.1.0', '0.1.0', 'a', 'a')).toBe('match')
    expect(compareVersions('0.1.0', null, 'a', 'a')).toBe('unknown')
    expect(compareVersions('0.1.0', 'unknown')).toBe('unknown')
    expect(compareVersions('0.1.0', '0.1.0')).toBe('unknown')
  })
  it('recognises local Vite entries only', () => {
    expect(
      entryId('<script type="module" crossorigin src="/assets/index-x1_2-aBc.js"></script>'),
    ).toBe('x1_2-aBc')
    expect(entryId('<script src="/src/main.ts"></script>')).toBeUndefined()
    expect(
      entryId('<script src="https://invalid.invalid/assets/index-abcdef.js"></script>'),
    ).toBeUndefined()
  })
  it('accepts only documented battery reports', async () => {
    const report = {
      charging: false,
      low: false,
      critical: false,
      adcRaw: 512,
      voltage: 3500,
      testActive: false,
      testActiveMinutes: 0,
    }
    const file = (value: unknown) => new Blob([JSON.stringify(value)])
    expect(await inspectBattery(file(report))).toBe(true)
    for (const bad of [
      { low: 0 },
      { voltage: -1 },
      { adcRaw: 65536 },
      { testActiveMinutes: 1.2 },
      { unrelated: true },
      { charging: undefined },
    ]) {
      expect(await inspectBattery(file({ ...report, ...bad }))).toBe(false)
    }
    expect(await inspectBattery(new Blob([' '.repeat(4097)]))).toBe(false)
    expect(await inspectBattery(new Blob(['{']))).toBe(false)
  })
  it('never classifies an arbitrary date as a release', () => {
    expect(releaseStatus('nightly-20220515')).toBe('baseline')
    expect(releaseStatus('nightly-20220501')).toBe('older')
    expect(releaseStatus('nightly-20000101')).toBe('unknown')
    expect(releaseStatus('nightly-20301212')).toBe('unknown')
    expect(releaseStatus('')).toBe('unknown')
  })
})

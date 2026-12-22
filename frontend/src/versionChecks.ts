import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { version as clientVersion } from '../package.json'

export { clientVersion }
export const knownBuilds = [
  'nightly-20220515',
  'nightly-20220501',
  'nightly-20220427',
  'nightly-20210723',
  'nightly-20210720',
  'nightly-20210718',
  'nightly-20210317',
  'nightly-20210128',
  'nightly-20210127',
  'nightly-20200928',
]
export function releaseStatus(value: string) {
  const index = knownBuilds.indexOf(value.trim())
  return index < 0 ? 'unknown' : index === 0 ? 'baseline' : 'older'
}

// Only accept the exact seven fields published by Hackiebox's BatteryStats.
// No device address, network request, input persistence or firmware parsing.
export async function inspectBattery(file: Blob): Promise<boolean> {
  if (!file.size || file.size > 4096) return false
  try {
    const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
    const obj = JSON.parse(text)
    if (
      !obj ||
      typeof obj !== 'object' ||
      Array.isArray(obj) ||
      Object.keys(obj).length !== 7 ||
      text.split(':').length !== 8
    )
      return false
    return (
      ['charging', 'low', 'critical', 'testActive'].every((k) => typeof obj[k] === 'boolean') &&
      ['voltage', 'adcRaw', 'testActiveMinutes'].every(
        (k) => Number.isInteger(obj[k]) && obj[k] >= 0 && obj[k] <= 65535,
      )
    )
  } catch {
    return false
  }
}

export function entryId(markup: string) {
  return /<script\b[^>]*\bsrc=["']\/assets\/index-([\w-]{6,64})\.js["']/i.exec(markup)?.[1]
}
export function compareVersions(client: string, api: unknown, loaded?: string, current?: string) {
  const valid = (v: unknown) => typeof v === 'string' && /^\d+\.\d+\.\d+(?:[-+][\w.-]+)?$/.test(v)
  if (loaded && current && loaded !== current) return 'bundle'
  if (!valid(client) || !valid(api)) return 'unknown'
  if (client !== api) return 'api'
  return loaded && current ? 'match' : 'unknown'
}

export const useVersionChecks = defineStore('versionChecks', () => {
  const ignore = ref(localStorage.getItem('ignoreWebVersionMismatch') === 'true')
  const cfw = ref(localStorage.getItem('checkCc3200Cfw') === 'true')
  const result = ref<ReturnType<typeof compareVersions>>('unknown')
  const busy = ref(false)
  const serverVersion = ref('')
  const mismatch = computed(
    () => !ignore.value && (result.value === 'api' || result.value === 'bundle'),
  )
  watch(ignore, (v) => {
    localStorage.setItem('ignoreWebVersionMismatch', String(v))
    if (!v) void check()
  })
  watch(cfw, (v) => localStorage.setItem('checkCc3200Cfw', String(v)))
  async function check() {
    if (ignore.value || busy.value) return
    busy.value = true
    const options: RequestInit = {
      mode: 'same-origin',
      redirect: 'error',
      cache: 'no-store',
      signal: AbortSignal.timeout(8000),
    }
    try {
      const [version, markup] = await Promise.all([
        fetch('/openapi.json', options)
          .then(async (r) => (r.ok ? (await r.json()).info?.version : undefined))
          .catch(() => undefined),
        fetch('/index.html', options)
          .then((r) => (r.ok ? r.text() : ''))
          .catch(() => ''),
      ])
      const loaded = document.querySelector<HTMLScriptElement>(
        'script[type="module"][src^="/assets/index-"]',
      )
      const actual = entryId(loaded?.outerHTML || '')
      result.value = compareVersions(clientVersion, version, actual, entryId(markup))
      serverVersion.value = typeof version === 'string' && version.length <= 48 ? version : ''
    } finally {
      busy.value = false
    }
  }
  return { ignore, cfw, result, busy, serverVersion, mismatch, check }
})

import { i18n } from './i18n'
import { formatTime } from './model'
export const duration = (ms?: number) => (ms != null && ms > 0 ? formatTime(ms / 1000) : '–')
export function date(value: string, short = false) {
  return new Date(value).toLocaleString(i18n.global.locale.value === 'de' ? 'de-DE' : 'en-GB', {
    timeStyle: 'short',
    dateStyle: short ? undefined : 'short',
  })
}
export function size(bytes: number) {
  const unit = bytes >= 1073741824 ? 'GiB' : bytes >= 1048576 ? 'MiB' : 'KiB'
  return (
    new Intl.NumberFormat(i18n.global.locale.value, { maximumFractionDigits: 1 }).format(
      bytes / { KiB: 1024, MiB: 1048576, GiB: 1073741824 }[unit],
    ) +
    ' ' +
    unit
  )
}
export function matches(query: string, ...values: (string | undefined | null)[]) {
  return (
    !query.trim() ||
    values.some((v) => v?.toLocaleLowerCase().includes(query.toLocaleLowerCase().trim()))
  )
}

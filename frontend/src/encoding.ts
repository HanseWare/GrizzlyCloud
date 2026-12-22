import { useI18n } from 'vue-i18n'

export type Encoding = {
  bitrate: number
  stream_buffer_ms: number
  stream_restart: boolean
  sweep_startup_buffer: boolean
  sweep_delay_ms: number
  stream_max_mib: number
  capture_max_mib: number
}

export const rates = [8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 96000]

/** Wrap interleaved, signed little-endian 16-bit samples without decoding or copying the payload. */
export function pcmWave(raw: File, rate: number, channels: number) {
  const width = channels * 2
  if (
    !rates.includes(rate) ||
    ![1, 2].includes(channels) ||
    !raw.size ||
    raw.size % width ||
    raw.size + 44 > 512 * 1024 ** 2
  )
    throw new RangeError('Invalid PCM format or frame count')
  const header = new DataView(new ArrayBuffer(44))
  const tag = (offset: number, value: string) =>
    [...value].forEach((letter, i) => header.setUint8(offset + i, letter.charCodeAt(0)))
  tag(0, 'RIFF')
  header.setUint32(4, raw.size + 36, true)
  tag(8, 'WAVEfmt ')
  header.setUint32(16, 16, true)
  header.setUint16(20, 1, true)
  header.setUint16(22, channels, true)
  header.setUint32(24, rate, true)
  header.setUint32(28, rate * width, true)
  header.setUint16(32, width, true)
  header.setUint16(34, 16, true)
  tag(36, 'data')
  header.setUint32(40, raw.size, true)
  return new File([header, raw], raw.name.replace(/\.(pcm|raw)$/i, '.wav'), { type: 'audio/wav' })
}

const labels = {
  heading: ['Encoder-Einstellungen', 'Encoding settings'],
  scope: [
    'Diese Vorgaben gelten für neue Aufträge auf diesem Server. Fertige TAF-Dateien bleiben unverändert.',
    'These defaults apply to new jobs on this server. Existing TAF files remain unchanged.',
  ],
  rate: ['Opus-Bitrate', 'Opus bitrate'],
  recommended: ['Standard', 'Default'],
  compatibility: [
    'Niedrigere Bitraten sparen Platz. Verwende bei Wiedergabeproblemen den Standardwert.',
    'Lower bitrates save space. Use the default if your speaker has playback issues.',
  ],
  burst: ['Startpuffer für Live-Radio (ms)', 'Live radio startup buffer (ms)'],
  burstHint: [
    'Diese Audiodauer wird vor der Live-Wiedergabe gepuffert. 0 startet mit den ersten vollständigen MP3-Frames.',
    'Collect this much audio before live playback. Set to 0 to start with the first complete MP3 frames.',
  ],
  reconnect: ['Radio bei Abbruch erneut verbinden', 'Reconnect interrupted radio'],
  retryHint: [
    'Für Live-Radio und Aufnahmen. Maximal zwei neue Verbindungen mit unveränderten Zeit- und Größenlimits.',
    'For live radio and recordings. Up to two reconnects within the original time and size limits.',
  ],
  sweep: ['Startpuffer des Senders verwerfen', 'Discard the station’s startup buffer'],
  delay: ['Dauer des Verwerfens (ms)', 'Discard interval (ms)'],
  sweepHint: [
    'Verwirft bis zu 256 KiB pro Verbindung. Kurze Quellen können dabei vollständig übersprungen werden.',
    'Discard up to 256 KiB per connection. Short sources may be skipped entirely.',
  ],
  live: ['Live-Radio pro Sitzung (MiB)', 'Live radio per session (MiB)'],
  capture: ['Pro Radioaufnahme (MiB)', 'Per radio recording (MiB)'],
  reset: ['Standardwerte laden', 'Load defaults'],
  saved: ['Einstellungen gespeichert', 'Settings saved'],
  pcm: ['Rohdaten als WAV vorbereiten', 'Prepare raw audio as WAV'],
  hint: [
    'Nur für .pcm und .raw ohne Header, vorzeichenbehaftet, 16 Bit Little Endian. Stelle Abtastrate und Kanäle passend zur Aufnahme ein. Diese Auswahl gilt für alle Rohdateien in der Liste.',
    'For headerless .pcm and .raw files with signed 16-bit little-endian samples. Match the recording’s sample rate and channels. These settings apply to all raw files in the queue.',
  ],
  hz: ['Abtastrate', 'Sample rate'],
  channels: ['Kanäle', 'Channels'],
  wav: ['WAV herunterladen', 'Download WAV'],
  invalid: [
    'Die PCM-Datei enthält unvollständige Abtastwerte oder überschreitet mit WAV-Header 512 MiB.',
    'The PCM file has incomplete frames or exceeds 512 MiB with its WAV header.',
  ],
} as const

export function useEncoding() {
  const { locale } = useI18n()
  return (key: keyof typeof labels) => labels[key][locale.value === 'de' ? 0 : 1]
}

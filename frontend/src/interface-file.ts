/** The portable interface format only describes this browser's interface preferences. */
export type Appearance = {
  language: 'de' | 'en'
  theme: 'dark' | 'light'
  reduceMotion: boolean
  mediaView: 'grid' | 'list'
  splitModelContent: boolean
  confirmAudioPlayerClose: boolean
}

export const defaults: Readonly<Appearance> = Object.freeze({
  language: 'de',
  theme: 'dark',
  reduceMotion: false,
  mediaView: 'grid',
  splitModelContent: true,
  confirmAudioPlayerClose: false,
})

const format = 'grizzlycloud-interface'
const version = 2
export const filename = format + '.json'
const legacy = ['format', 'version', 'language', 'theme', 'reduceMotion', 'mediaView']

export function exportInterface(value: Appearance): string {
  // Select fields explicitly even when called with a larger reactive object.
  const { language, theme, reduceMotion, mediaView, splitModelContent, confirmAudioPlayerClose } =
    value
  return (
    JSON.stringify(
      {
        format,
        version,
        language,
        theme,
        reduceMotion,
        mediaView,
        splitModelContent,
        confirmAudioPlayerClose,
      },
      null,
      2,
    ) + '\n'
  )
}

export async function inspectInterface(file: Blob): Promise<Appearance> {
  if (!file.size || file.size > 4096) throw new Error('Invalid settings size')
  const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
  const data: unknown = JSON.parse(text)
  const isLegacy = (data as { version?: unknown } | null)?.version === 1
  const fields = isLegacy ? legacy : [...legacy, 'splitModelContent', 'confirmAudioPlayerClose']
  // Every valid name and value is a primitive with no colon. Counting separators
  // also rejects duplicate fields which JSON.parse would otherwise collapse.
  if (
    !data ||
    typeof data !== 'object' ||
    Array.isArray(data) ||
    text.split(':').length !== fields.length + 1 ||
    Object.keys(data).length !== fields.length ||
    !fields.every((key) => Object.hasOwn(data, key))
  ) {
    throw new Error('Invalid settings fields')
  }
  const {
    format: source,
    version: schema,
    language,
    theme,
    reduceMotion,
    mediaView,
    splitModelContent = defaults.splitModelContent,
    confirmAudioPlayerClose = defaults.confirmAudioPlayerClose,
  } = data as Record<string, unknown>
  if (
    source !== format ||
    (!isLegacy && schema !== version) ||
    typeof splitModelContent !== 'boolean' ||
    typeof confirmAudioPlayerClose !== 'boolean' ||
    (language !== 'de' && language !== 'en') ||
    (theme !== 'dark' && theme !== 'light') ||
    typeof reduceMotion !== 'boolean' ||
    (mediaView !== 'grid' && mediaView !== 'list')
  ) {
    throw new Error('Invalid settings values')
  }
  return { language, theme, reduceMotion, mediaView, splitModelContent, confirmAudioPlayerClose }
}

/** Ask only on a user-initiated stop. Cleanup, track changes and logout stay unconditional. */
export function allowPlayerClose(playing: boolean, locale: string) {
  return (
    !playing ||
    localStorage.getItem('confirmAudioPlayerClose') !== 'true' ||
    window.confirm(
      locale === 'de'
        ? 'Wiedergabe beenden und Player schließen?'
        : 'Stop playback and close the player?',
    )
  )
}

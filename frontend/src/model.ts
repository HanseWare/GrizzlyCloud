export type Media = {
  id: string
  title: string
  audio_id: number
  size: number
  chapters: number
  created_at: string
}
export type Tag = {
  live?: boolean
  claimed?: boolean
  nocloud?: boolean
  shuffle?: boolean
  ruid: string
  uid: string
  name: string
  media_id: string | null
  image?: string | null
  source?: 'local' | 'original' | 'unassigned'
  original_available?: boolean
}

export function tagSource(tag: Tag) {
  if (tag.media_id) return 'localAudio'
  return tag.source === 'original' && !tag.nocloud ? 'originalAudio' : 'unlinked'
}

// The prefix protects even a new or offline figure from accidental replacement.
// Only the server can determine whether a speaker may request the original.
export function isOriginalTag(ruid: string) {
  return /^[a-f0-9]{10}0304e0$/i.test(ruid)
}

export function needsOverride(ruid: string, media: string, current?: Tag) {
  return isOriginalTag(ruid) && !!media && media !== current?.media_id
}
export type LiveEvent = {
  id: number
  kind: string
  ruid: string | null
  box: string | null
  detail: string | null
  title?: string | null
  media_id?: string | null
  at: string
}
export type Box = { id: string; last_seen: string | null; online: boolean }
export type State = {
  device?: { port: number; speaker: number; headphones: number } | null
  media: Media[]
  tags: Tag[]
  boxes: Box[]
  events: LiveEvent[]
}

export const validHex = (value: string) => /^[a-fA-F0-9]{16}$/.test(value)
export function reverseId(value: string) {
  if (!validHex(value)) throw new TypeError('Expected exactly 16 hexadecimal digits')
  return value.match(/../g)!.reverse().join('').toLowerCase()
}
export function eventOrder(a: LiveEvent, b: LiveEvent) {
  return b.id - a.id
}
export function boxContext(
  box: Box | undefined,
  events: LiveEvent[],
  tags: Tag[],
  library: Media[],
) {
  if (!box?.online) return {}
  const stream = events.filter((event) => event.box === box.id).sort(eventOrder)
  const tagEvent = stream.find((event) =>
    ['tag.valid', 'tag.removed', 'tag.invalid'].includes(event.kind),
  )
  const ruid = tagEvent?.kind === 'tag.valid' ? tagEvent.ruid : null
  const tag = tags.find((item) => item.ruid === ruid)
  const playback = stream.find((event) =>
    ['playback.started', 'playback.stopped', 'playback.starting'].includes(event.kind),
  )
  const playing = playback?.kind === 'playback.started' && (!tagEvent || playback.id > tagEvent.id)
  const media = library.find((item) => item.id === tag?.media_id)
  return { tag, media, playing }
}
export function formatTime(seconds: number) {
  if (!Number.isFinite(seconds)) return '--:--'
  return Math.floor(seconds / 60) + ':' + String(Math.floor(seconds % 60)).padStart(2, '0')
}

// A legacy signed low word can overwrite all four upper UID bytes.
// A matching prefix alone is valid. Only flag pairs consistent with the bug.
export function suspiciousTags(ruids: string[]): Set<string> {
  const keys = new Set(ruids.filter(validHex).map((value) => value.toLowerCase()))
  const flagged = new Set<string>()
  for (const key of keys) {
    if (!/[89a-f]/.test(key[6])) continue
    const candidate = key.slice(0, 8) + 'ffffffff'
    if (candidate !== key && keys.has(candidate)) {
      flagged.add(candidate)
      flagged.add(key)
    }
  }
  return flagged
}

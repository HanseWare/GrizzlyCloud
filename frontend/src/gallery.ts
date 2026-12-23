import type { Tag } from './model'
import type { Figure } from './catalog'

/** Hide V1 system slots, which share the assignment table but are not figures. */
export function figureTags(tags: Tag[]) {
  return tags.filter((tag) => !/^0000000[0-3]000000(?:0[0-9a-f]|1[0-8])$/i.test(tag.ruid))
}

export function picture(
  tag: Tag,
  figure?: Figure,
  mediaCover?: string | null,
  cached?: ReadonlySet<string>,
) {
  if (tag.image && /^\/api\/tags\/[a-f0-9]{16}\/image(?:\?v=[a-f0-9]+)?$/i.test(tag.image))
    return tag.image
  if (
    figure &&
    (figure.cover_custom || cached?.has(figure.id)) &&
    figure.cover_url &&
    /^\/api\/catalog\/[a-z0-9_-]+\/cover(?:\?v=[a-f0-9]+)?$/i.test(figure.cover_url)
  )
    return figure.cover_url + (figure.cover_url.includes('?') ? '&' : '?') + 'local_only=true'
  if (mediaCover && /^\/api\/media\/[a-f0-9]{64}\/cover(?:\?v=[a-f0-9]+)?$/i.test(mediaCover))
    return mediaCover
}

/** Partial Fisher–Yates sampling, bounded to 500 visible figures. */
export function sampleFigures(keys: string[], previous?: string) {
  const shuffled = Array.from(new Set(keys))
  const count = Math.min(shuffled.length, 500)
  for (let i = 0; i < count; i++) {
    const j = i + Math.floor(Math.random() * (shuffled.length - i))
    ;[shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]]
  }
  if (count > 1 && shuffled[0] === previous) {
    ;[shuffled[0], shuffled[1]] = [shuffled[1], shuffled[0]]
  }
  return shuffled.slice(0, count)
}

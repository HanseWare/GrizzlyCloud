import { defineStore } from 'pinia'
import { shallowRef, ref } from 'vue'
import { api } from './api'
import { type Tag } from './model'

export type Figure = {
  id: string
  model: string
  title: string
  series: string
  episodes: string
  language: string
  category: string
  tracks: string[]
  audio_ids: number[]
  cover_url: string | null
  source: 'community' | 'custom'
  custom: boolean
  cover_custom: boolean
  overridden: boolean
}
export type CatalogStatus = {
  total: number
  custom: number
  updated_at: string | null
  languages: string[]
  categories: string[]
  source_url: string
  online_covers: boolean
  auto_update_hours: number
  last_error: string | null
}
export type Results = { items: Figure[]; total: number }
export type Links = {
  tags: Record<string, Figure>
  media: Record<string, Figure>
  explicit_tags: string[]
  explicit_media: string[]
  cached_covers?: string[]
}
export type Target = 'tags' | 'media'

export function parseAudioIds(value: string) {
  if (!value.trim()) return []
  const list = value.trim().split(/[\s,;]+/)
  if (list.some((x) => !/^\d+$/.test(x) || Number(x) > 4294967295)) return null
  return [...new Set(list.map(Number))]
}
export function localCover(figure?: Figure) {
  const path = figure?.cover_url
  return path?.startsWith('/api/catalog/') && !path.includes('\\') ? path : undefined
}
export function label(figure?: Figure) {
  return (
    figure?.title || [figure?.series, figure?.episodes].filter(Boolean).join(' · ') || figure?.model
  )
}

export function assignedCovers(tags: Tag[], figures: Record<string, Figure>) {
  const result = new Map<string, string>()
  const ambiguous = new Set<string>()
  for (const tag of tags) {
    const id = tag.media_id
    const cover = localCover(figures[tag.ruid])
    if (!id || !cover || ambiguous.has(id)) continue
    if (result.has(id) && result.get(id) !== cover) {
      result.delete(id)
      ambiguous.add(id)
    } else result.set(id, cover)
  }
  return result
}

export function tagLabel(tag: Tag, figure?: Figure) {
  // A TeddyCloud sidecar without a name uses its model code as a placeholder.
  // Leave the stored value intact so personal names always win after relinking.
  const name = tag.name.trim()
  if (!figure || (name && name.toLowerCase() !== figure.model.toLowerCase())) return name
  return figure.episodes?.trim() || label(figure) || name
}

export function linksChanged(kind: string) {
  return kind === 'playback.audio_id' || /^(content|tag|media)\./.test(kind)
}

export const useCatalog = defineStore('catalog', () => {
  const status = shallowRef<CatalogStatus>()
  const links = shallowRef<Links>({ tags: {}, media: {}, explicit_tags: [], explicit_media: [] })
  const failed = ref(false)
  const version = ref(0)
  let update = 0
  let linkVersion = 0
  async function refreshLinks() {
    const token = ++linkVersion
    try {
      const latest = await api<Links>('/catalog/links')
      if (token === linkVersion) links.value = latest
    } catch {
      if (token === linkVersion) await refresh()
    }
  }
  async function refresh() {
    const token = ++update
    const linkToken = ++linkVersion
    try {
      const [summary, assignments] = await Promise.all([
        api<CatalogStatus>('/catalog/status'),
        api<Links>('/catalog/links'),
      ])
      if (token !== update) return
      status.value = summary
      if (linkToken === linkVersion) links.value = assignments
      failed.value = false
      version.value++
    } catch {
      if (token === update) failed.value = true
    }
  }
  async function assign(type: Target, key: string, figure: Figure | null) {
    await api('/catalog/' + type + '/' + encodeURIComponent(key), 'PUT', {
      figure_id: figure?.id ?? null,
    })
    await refresh()
  }
  function manual(type: Target, key: string) {
    return (type === 'tags' ? links.value.explicit_tags : links.value.explicit_media).includes(key)
  }
  function tagName(tag: Tag) {
    return tagLabel(tag, links.value.tags[tag.ruid])
  }
  function tagPicture(tag?: Tag) {
    return tag?.image || localCover(tag && links.value.tags[tag.ruid])
  }
  return {
    status,
    links,
    failed,
    refresh,
    refreshLinks,
    assign,
    manual,
    version,
    tagName,
    tagPicture,
  }
})

import { useCatalog, assignedCovers, linksChanged, type Figure } from './catalog'
import { defineStore } from 'pinia'
import { ref, computed, shallowRef } from 'vue'
import { eventOrder, suspiciousTags, type State, type Tag, type Media } from './model'
import { api, type Details, type Profile, type Job, type Stats } from './api'

export function active(job: Job) {
  return job.status === 'queued' || job.status === 'running'
}
export const useLibrary = defineStore('library', () => {
  const catalog = useCatalog()
  const state = shallowRef<State>({ media: [], tags: [], boxes: [], events: [] })
  const jobs = shallowRef<Job[]>([])
  const boxes = shallowRef<Profile[]>([])
  const details = shallowRef<Record<string, Details>>({})
  const weekly = shallowRef<Stats>()
  const online = ref(false)
  const loaded = ref(false)
  const failed = ref(false)
  const selected = ref('')
  const box = computed(
    () =>
      boxes.value.find((b) => b.id === selected.value) ??
      boxes.value.find((b) => b.online) ??
      boxes.value[0],
  )
  const activeCount = computed(() => jobs.value.filter(active).length)
  const indexed = computed(() => new Map(state.value.media.map((item) => [item.id, item])))
  const tags = computed(() => new Map(state.value.tags.map((item) => [item.ruid, item])))
  const assignedArtwork = computed(() => assignedCovers(state.value.tags, catalog.links.tags))
  const conflicts = computed(() => suspiciousTags([...tags.value.keys()]))
  let stream: EventSource | undefined
  let timer: number | undefined
  let poll: number | undefined
  let throttle: number | undefined
  let current: Promise<void> | undefined
  let next = false
  let extended = false
  let loadLinks = false
  let running = false
  let jobVersion = 0

  function jobPoll() {
    clearTimeout(poll)
    if (running) poll = window.setTimeout(refreshJobs, activeCount.value ? 900 : 12000)
  }
  async function refreshJobs() {
    const version = ++jobVersion
    try {
      const rows = await api<Job[]>('/jobs')
      if (version !== jobVersion) return
      if (
        rows.some(
          (row) =>
            row.status === 'completed' &&
            row.media_id &&
            !indexed.value.has(row.media_id) &&
            jobs.value.some((old) => old.id === row.id && active(old)),
        )
      )
        void refresh()
      jobs.value = rows
    } catch {
      failed.value = true
    } finally {
      if (version === jobVersion) jobPoll()
    }
  }
  function received(job: Job) {
    jobVersion++
    jobs.value = [job, ...jobs.value.filter((item) => item.id !== job.id)]
    jobPoll()
  }
  // Coalesce bursts. Metadata and charts change much less often than transport state.
  function refresh(includeDetails = true): Promise<void> {
    extended ||= includeDetails
    if (current) {
      next = true
      return current
    }
    current = (async () => {
      do {
        next = false
        const full = extended || !loaded.value
        extended = false
        try {
          const [snapshot, profiles, metadata, stats] = await Promise.all([
            api<State>('/state'),
            api<Profile[]>('/boxes'),
            full ? api<Record<string, Details>>('/media/details') : details.value,
            full ? api<Stats>('/stats?days=7') : weekly.value,
          ])
          snapshot.events.sort(eventOrder)
          state.value = snapshot
          boxes.value = profiles
          details.value = metadata
          weekly.value = stats
          failed.value = false
        } catch {
          failed.value = true
        } finally {
          loaded.value = true
        }
      } while (next)
    })().finally(() => {
      current = undefined
    })
    return current
  }
  function connect() {
    running = true
    void refresh()
    void refreshJobs()
    void catalog.refresh()
    stream = new EventSource('/api/events')
    stream.onopen = () => {
      online.value = true
    }
    stream.onmessage = ({ data }) => {
      const kind = String(JSON.parse(data).kind)
      if (/^(catalog|library)\./.test(kind) || kind === 'ready') {
        loadLinks = false
        void catalog.refresh()
      } else loadLinks ||= linksChanged(kind)
      if (kind.startsWith('job.') || kind === 'ready') void refreshJobs()
      extended ||=
        /^(media|playback|backup|import|restore|library)\./.test(kind) || kind === 'ready'
      throttle ??= window.setTimeout(() => {
        throttle = undefined
        if (loadLinks) {
          loadLinks = false
          void catalog.refreshLinks()
        }
        void refresh(false)
      }, 180)
    }
    stream.onerror = () => {
      online.value = false
    }
    timer = window.setInterval(refresh, 20000)
  }
  function disconnect() {
    running = false
    stream?.close()
    clearInterval(timer)
    clearTimeout(throttle)
    clearTimeout(poll)
  }
  return {
    state,
    boxes,
    box,
    selected,
    jobs,
    details,
    weekly,
    failed,
    online,
    loaded,
    indexed,
    assignedArtwork,
    tags,
    conflicts,
    activeCount,
    refresh,
    refreshJobs,
    received,
    connect,
    disconnect,
  }
})

type Overlay =
  | { type: 'upload'; files?: File[] }
  | { type: 'tag'; tag?: Tag; media?: Media; figure?: Figure }
  | { type: 'media'; media: Media }
  | { type: 'profile'; profile: Profile }
  | { type: 'mix'; media?: Media }
  | { type: 'radio' | 'guide' | 'jobs' | 'menu' | 'chapters' }

export const useInterface = defineStore('interface', () => {
  const overlay = shallowRef<Overlay>()
  const message = ref('')
  const playing = ref(false)
  const current = ref('')
  const radio = shallowRef<{ id: string; stream_url: string; title: string }>()
  function endRadio() {
    const session = radio.value
    if (!session) return
    radio.value = undefined
    playing.value = false
    void fetch('/api/radio/live/' + encodeURIComponent(session.id), {
      method: 'DELETE',
      keepalive: true,
    }).catch(() => undefined)
  }
  const request = shallowRef<{ id: string; position?: number }>()
  let timer: number
  function show(item: Overlay) {
    overlay.value = item
  }
  function close() {
    overlay.value = undefined
  }
  function play(id: string, position?: number) {
    endRadio()
    request.value = { id, position }
  }
  function notify(key: string) {
    message.value = key
    window.clearTimeout(timer)
    timer = window.setTimeout(() => (message.value = ''), 3000)
  }
  return { radio, endRadio, overlay, message, playing, current, request, play, show, close, notify }
})

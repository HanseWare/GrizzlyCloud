import { defineStore } from 'pinia'
import { computed, ref, reactive, watch } from 'vue'
import { api } from './api'
import type { LiveEvent } from './model'

export type NoticePage = {
  latest: number
  next_before: number | null
  retention: number
  items: (LiveEvent & { read: boolean })[]
}
export const useNotice = defineStore('notices', () => {
  const unread = ref(false)
  const enabled = reactive({
    issues: localStorage.getItem('notify.issues') !== 'false',
    boxes: localStorage.getItem('notify.boxes') === 'true',
    library: localStorage.getItem('notify.library') === 'true',
  })
  watch(enabled, () => {
    for (const [k, v] of Object.entries(enabled)) localStorage.setItem('notify.' + k, String(v))
  })
  const filters = computed(() =>
    new URLSearchParams(Object.entries(enabled).map(([k, v]) => [k, String(v)])).toString(),
  )
  let revision = 0
  async function refresh() {
    const token = ++revision
    try {
      const result = await api<NoticePage>(
        '/notifications?unread_only=true&limit=1&' + filters.value,
      )
      if (token === revision) unread.value = !!result.items.length
    } catch {
      // Keep the last known state while offline. The notifications page offers retry.
    }
  }
  return { enabled, filters, refresh, unread }
})

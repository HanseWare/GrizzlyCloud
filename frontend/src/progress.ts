import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from './api'
import { useInterface } from './store'

export type Bookmark = { position_ms: number; finished: boolean; updated_at: string }
// Only the browser player calls this store. The speaker's playback events must not
// change the signed-in user's private position.
export const useProgress = defineStore('progress', () => {
  const marks = ref<Record<string, Bookmark>>({})
  const writes = new Map<string, Promise<void>>()
  let revision = 0
  async function load() {
    const requested = revision
    try {
      const snapshot = await api<Record<string, Bookmark>>('/progress')
      if (requested === revision) marks.value = snapshot
    } catch {
      useInterface().notify('positionError')
    }
  }
  function resume(id: string) {
    const mark = marks.value[id]
    return mark && !mark.finished && mark.position_ms >= 1000 ? mark.position_ms / 1000 : 0
  }
  function save(id: string, seconds: number, finished = false) {
    if (!id || !Number.isFinite(seconds)) return
    const payload = {
      position_ms: finished ? 0 : Math.max(0, Math.floor(seconds * 1000)),
      finished,
    }
    const previous = marks.value[id]
    if (
      (previous?.position_ms ?? 0) === payload.position_ms &&
      (previous?.finished ?? false) === finished
    )
      return writes.get(id)
    revision++
    const next = { ...payload, updated_at: new Date().toISOString() }
    if (!next.position_ms && !finished) delete marks.value[id]
    else marks.value[id] = next
    const commit = async () => {
      try {
        const response = await fetch('/api/media/' + encodeURIComponent(id) + '/progress', {
          method: 'PUT',
          body: JSON.stringify(payload),
          keepalive: true,
          headers: { 'Content-Type': 'application/json' },
          signal: AbortSignal.timeout(6000),
        })
        if (response.status === 401) window.location.replace('/login')
        if (!response.ok) throw Error()
      } catch {
        useInterface().notify('positionError')
      }
    }
    const pending = writes.get(id)
    const task = pending ? pending.then(commit) : commit()
    writes.set(id, task)
    void task.then(() => {
      if (writes.get(id) === task) writes.delete(id)
    })
    return task
  }
  async function drain() {
    await Promise.all(writes.values())
  }
  return { marks, load, resume, save, drain }
})

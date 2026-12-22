import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from './api'
type Snapshot = {
  uptime: number
  requests: number
  responses: number
  failures: number
  denied: number
  last_http: string | null
  last_error: string | null
  state: 'disabled' | 'waiting' | 'reply' | 'failure'
}
export const useOperations = defineStore('operations', () => {
  const snapshot = ref<Snapshot>()
  const failed = ref(false)
  async function reload() {
    try {
      snapshot.value = await api<Snapshot>('/system/status')
      failed.value = false
    } catch {
      failed.value = true
    }
  }
  return { snapshot, reload, failed }
})
export function cloudLabel(state: string | undefined, de: boolean) {
  switch (state) {
    case 'disabled':
      return de ? 'Aus' : 'Off'
    case 'waiting':
      return de ? 'Wartet' : 'Waiting'
    case 'reply':
      return de ? 'Antwort erhalten' : 'Reply received'
    case 'failure':
      return de ? 'Fehler' : 'Failure'
    default:
      return '–'
  }
}

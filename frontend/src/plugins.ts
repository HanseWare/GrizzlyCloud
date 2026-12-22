import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from './api'
import { useLibrary } from './store'

const sections = {
  home: 'home',
  tonies: 'library',
  tonieboxes: 'bcMonitoring',
  settings: 'system',
  community: 'system',
}
export interface Extension {
  id: string
  pluginName: string
  author: string
  version: string
  description: string
  standalone: boolean
  enabled: boolean
  teddyCloudSection: keyof typeof sections
}

export const usePlugins = defineStore('plugins', () => {
  const list = ref<Extension[]>([])
  const error = ref(false)
  const route = useRoute()
  const library = useLibrary()
  const current = computed(() => list.value.find((e) => e.id === route.params.key))
  const currentSection = computed(() =>
    current.value ? sections[current.value.teddyCloudSection] : undefined,
  )
  const shortcuts = (group: string) =>
    list.value.filter((e) => e.enabled && sections[e.teddyCloudSection] === group)
  let request = 0
  async function load() {
    const n = ++request
    try {
      const result = await api<Extension[]>('/plugins')
      if (n === request) {
        list.value = result
        error.value = false
      }
    } catch {
      if (n === request) {
        error.value = true
        list.value = []
      }
    }
  }
  watch(() => library.state.events.find((e) => e.kind === 'plugins.updated')?.id, load, {
    immediate: true,
  })
  return { list, current, currentSection, shortcuts, load, error }
})

export async function standaloneDocument(id: string) {
  const payload = await api<{ document: string; assets: Record<string, string> }>(
    '/plugins/' + id + '/bundle',
  )
  // An inert template keeps untrusted markup outside the administration DOM.
  const source = document.createElement('template')
  source.innerHTML = payload.document
  const root = source.content
  root
    .querySelectorAll('base,meta[http-equiv],meta[name="referrer" i],iframe,frame,embed,object')
    .forEach((node) => node.remove())
  const local = (path: string) => payload.assets[path.replace(/^\.\//, '').split(/[?#]/)[0]!]
  let remaining = 24 * 1024 * 1024
  for (const node of root.querySelectorAll(
    'script[src],link[href],img[src],audio[src],source[src]',
  )) {
    const key = node.hasAttribute('src') ? 'src' : 'href'
    const addr = node.getAttribute(key) ?? ''
    const url = local(addr)
    if (typeof url === 'string') {
      remaining -= url.length
      if (remaining < 0) throw new RangeError('Embedded assets exceed the expansion limit')
      node.setAttribute(key, url)
    } else if (!addr.startsWith('data:')) node.remove()
  }
  const policy =
    "default-src 'none'; script-src 'unsafe-inline' data:; style-src 'unsafe-inline' data:; img-src data:; media-src data:; font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'"
  return (
    '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="' +
    policy +
    '"><meta name="referrer" content="no-referrer"><meta name="viewport" content="width=device-width,initial-scale=1"><body>' +
    source.innerHTML +
    '</body>'
  )
}

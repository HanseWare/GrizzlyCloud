<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Images, Loader2 } from 'lucide-vue-next'
import { api } from '../api'
import { type CatalogStatus, type Links, useCatalog } from '../catalog'
import { useLibrary } from '../store'
import Button from './ui/button/Button.vue'

const { locale } = useI18n()
const catalog = useCatalog()
const library = useLibrary()
const busy = ref(false)
const failed = ref(false)
const ready = ref(false)
const count = ref(0)
const missing = ref(0)

async function loadArtwork() {
  if (busy.value) return
  busy.value = true
  failed.value = false
  count.value = missing.value = 0
  try {
    const status = await api<CatalogStatus>('/catalog/status')
    if (!status.updated_at) await api('/catalog/refresh', 'POST', { url: status.source_url })
    if (!status.online_covers) await api('/catalog/settings', 'PUT', { online_covers: true })
    const links = await api<Links>('/catalog/links')
    const cached = new Set(links.cached_covers)
    const pictures = new Set<string>()
    for (const group of [links.tags, links.media]) {
      for (const figure of Object.values(group)) {
        const path = figure.cover_url
        if (
          !figure.cover_custom &&
          !cached.has(figure.id) &&
          path &&
          /^\/api\/catalog\/[a-f0-9]{32}\/cover\?v=[a-f0-9]{64}$/.test(path)
        )
          pictures.add(path)
      }
    }
    const queue = [...pictures]
    async function download() {
      while (queue.length) {
        const path = queue.pop()!
        try {
          const image = await fetch(path, {
            mode: 'same-origin',
            signal: AbortSignal.timeout(20000),
          })
          if (!image.ok || !image.headers.get('content-type')?.startsWith('image/'))
            throw new Error()
          await image.blob()
          count.value++
        } catch {
          missing.value++
        }
      }
    }
    await Promise.all([download(), download()])
    await Promise.all([catalog.refresh(), library.refresh()])
    ready.value = true
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="fields">
    <p>
      {{
        locale === 'de'
          ? 'Optional kannst du den öffentlichen Katalog laden und Online-Cover aktivieren. Der Server ruft passende Bilder ab. Eigene Bilder bleiben erhalten.'
          : 'Optionally load the public catalog and enable online covers. The server fetches matching artwork and keeps your own images.'
      }}
    </p>
    <Button variant="outline" :disabled="busy || (ready && !missing)" @click="loadArtwork">
      <Loader2 v-if="busy" class="animate-spin" /><Images v-else />
      {{ locale === 'de' ? 'Titel und Cover ergänzen' : 'Match titles and covers' }}
    </Button>
    <p v-if="failed" role="alert" class="alert">
      {{
        locale === 'de'
          ? 'Katalog nicht erreichbar. Deine importierten Daten sind gespeichert.'
          : 'Catalog unavailable. Your imported data is safe.'
      }}
    </p>
    <p v-else-if="busy || ready" role="status">
      {{
        locale === 'de'
          ? `${count} Cover neu geladen · ${missing} fehlgeschlagen`
          : `${count} covers downloaded · ${missing} failed`
      }}
    </p>
  </div>
</template>

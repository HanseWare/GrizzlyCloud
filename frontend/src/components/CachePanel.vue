<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { RefreshCw, Trash2, LibraryBig } from 'lucide-vue-next'
import { api, ApiError } from '../api'
import { useInterface, useLibrary } from '../store'
import { date, size } from '../format'
import SectionHead from './SectionHead.vue'
import Button from './ui/button/Button.vue'
type Entry = {
  entry_id: string
  box: string | null
  ruid: string | null
  size: number
  cached_at: string
  expires_at: string | null
  expired: boolean | null
}
type Cache = { entries: number; size: number; items: Entry[] }
const { t, locale } = useI18n()
const imported = ref('')
async function saveCopy(entry: Entry) {
  if (busy.value) return
  busy.value = true
  imported.value = ''
  error.value = ''
  try {
    const media = await api<{ title: string }>('/cache/' + entry.entry_id + '/library', 'POST')
    imported.value = media.title
    await library.refresh()
  } catch {
    error.value = 'saveError'
  } finally {
    busy.value = false
  }
}
const library = useLibrary()
const ui = useInterface()
const data = ref<Cache>()
const target = ref<string>()
const error = ref('')
const busy = ref(false)
async function refresh(remove = false) {
  if (busy.value || (remove && target.value === undefined)) return
  busy.value = true
  try {
    const path =
      '/cache' + (remove && target.value ? '?ruid=' + encodeURIComponent(target.value) : '')
    data.value = await api<Cache>(path, remove ? 'DELETE' : 'GET')
    if (remove) {
      ui.notify('deleted')
      target.value = undefined
    }
    error.value = ''
  } catch (e) {
    error.value =
      e instanceof ApiError && e.status === 409 ? 'cacheBusy' : remove ? 'saveError' : 'loadError'
  } finally {
    busy.value = false
  }
}
onMounted(() => refresh())
watch(
  () => library.state.events[0],
  (item) => {
    if (['content.cached', 'cache.cleared'].includes(item?.kind)) void refresh()
  },
)
</script>
<template>
  <section class="panel">
    <SectionHead :title="t('cache')"
      ><button class="icon" :aria-label="t('refresh')" @click="refresh()"><RefreshCw /></button
    ></SectionHead>
    <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
    <template v-if="data">
      <p>{{ t('cacheHint') }}</p>
      <p v-if="imported" role="status">
        {{ locale === 'de' ? 'In der Mediathek' : 'In the library' }} · {{ imported }}
      </p>
      <div class="section-head wrap mt-3">
        <strong>{{ t('cacheCount', { n: data.entries }) }} · {{ size(data.size) }}</strong>
        <button class="text-action danger" v-if="data.entries" @click="target = ''">
          <Trash2 />{{ t('clearCache') }}
        </button>
      </div>
      <div v-if="data.entries" class="scroll-list">
        <div v-for="entry in data.items" class="row py-3">
          <div class="grow min-w-0">
            <strong>{{ entry.ruid ? 'rUID ' + entry.ruid : '–' }} · {{ entry.box || '–' }}</strong>
            <p>
              {{ date(entry.cached_at) }}
              <span v-if="entry.expires_at">
                · {{ t('expiresCache') }} {{ date(entry.expires_at) }}</span
              >
            </p>
          </div>
          <small>{{ size(entry.size) }}</small>
          <button
            class="icon"
            :disabled="busy"
            @click="saveCopy(entry)"
            :aria-label="locale === 'de' ? 'In Mediathek übernehmen' : 'Copy to library'"
            :title="locale === 'de' ? 'In Mediathek übernehmen' : 'Copy to library'"
          >
            <LibraryBig />
          </button>
          <button
            v-if="entry.ruid"
            class="icon"
            :aria-label="t('remove') + ' ' + entry.ruid"
            @click="target = entry.ruid"
          >
            <Trash2 />
          </button>
        </div>
      </div>
      <div class="confirm mt-3" v-if="target !== undefined">
        <p>{{ target ? t('clearByTag', { ruid: target }) : t('clearCacheAll') }}</p>
        <div class="inline-actions">
          <Button variant="ghost" :disabled="busy" @click="target = undefined">{{
            t('cancel')
          }}</Button>
          <Button class="destructive" :disabled="busy" @click="refresh(true)">{{
            t('confirmDelete')
          }}</Button>
        </div>
      </div>
    </template>
  </section>
</template>

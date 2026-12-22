<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { CloudDownload, OctagonX } from 'lucide-vue-next'
import { api } from '../api'
import { useCatalog } from '../catalog'
import { size } from '../format'
import Button from './ui/button/Button.vue'

const { locale, t } = useI18n()
const tr = (de: string, en: string) => (locale.value === 'de' ? de : en)
const labels = {
  idle: ['Bereit', 'Ready'],
  running: ['Läuft', 'Running'],
  completed: ['Abgeschlossen', 'Completed'],
  cancelled: ['Abgebrochen', 'Cancelled'],
  timeout: ['Zeitlimit erreicht', 'Time limit reached'],
  failed: ['Fehlgeschlagen', 'Failed'],
} as const
type Info = {
  automatic: boolean
  cached: number
  size: number
  progress: {
    state: keyof typeof labels
    done: number
    total: number
    remaining: number
    failed: number
  }
}
const catalog = useCatalog()
const info = ref<Info>()
const progress = computed(() => info.value?.progress)
const running = computed(() => progress.value?.state === 'running')
const busy = ref(false)
const failed = ref(false)
const limit = ref(100)
let timer: number | undefined
let generation = 0

async function load(method: 'GET' | 'POST' | 'DELETE' = 'GET') {
  const request = ++generation
  clearTimeout(timer)
  failed.value = false
  try {
    const result = await api<Info>(
      '/catalog/preload',
      method,
      method === 'POST' ? { limit: limit.value } : undefined,
    )
    if (request === generation) info.value = result
  } catch {
    if (request === generation) failed.value = true
  } finally {
    if (request === generation && running.value && !failed.value)
      timer = window.setTimeout(() => load(), 1200)
  }
}

async function act(method: 'POST' | 'DELETE' | 'PUT') {
  const previous = info.value?.automatic
  busy.value = true
  try {
    if (method === 'PUT') {
      if (!info.value) return
      info.value.automatic = !previous
      await api('/catalog/settings', 'PUT', { cache_preload: !previous })
      await load()
    } else await load(method)
  } catch {
    if (method === 'PUT' && info.value && previous !== undefined) info.value.automatic = previous
    failed.value = true
  } finally {
    busy.value = false
  }
}
watch(
  () => catalog.version,
  () => {
    if (!busy.value) void load()
  },
  { immediate: true },
)
onUnmounted(() => {
  ++generation
  clearTimeout(timer)
})
</script>

<template>
  <details class="panel">
    <summary>
      {{ tr('Cover vorab laden', 'Preload covers') }}
      <small v-if="info">
        · {{ info.cached }} {{ tr('gespeichert', 'cached') }} · {{ size(info.size) }} / 256
        MiB</small
      >
      <small v-if="running && progress"> · {{ progress.done }} / {{ progress.total }}</small>
    </summary>
    <div class="fields">
      <p v-if="!catalog.status?.online_covers">
        {{
          tr(
            'Erlaube Online-Cover in den Katalogquellen und speichere die Einstellung.',
            'Allow online covers in the catalog sources and save the setting.',
          )
        }}
      </p>
      <template v-else-if="info">
        <p>
          {{
            tr(
              'Lädt fehlende oder veraltete Bilder von externen Servern. Eigene Bilder bleiben erhalten. Ein Durchlauf dauert höchstens 15 Minuten.',
              'Downloads missing or outdated artwork from external servers. Your own artwork is preserved. Each run takes up to 15 minutes.',
            )
          }}
        </p>
        <label class="toggle">
          <input
            type="checkbox"
            :checked="info.automatic"
            :disabled="busy"
            @change="act('PUT')"
          />
          {{
            tr(
              'Nach Katalogabruf und JSON-Import bis zu 100 Cover laden',
              'Load up to 100 covers after catalog refresh or JSON import',
            )
          }}
        </label>
        <form v-if="!running" class="inline-actions" @submit.prevent="act('POST')">
          <label
            >{{ tr('Maximale Anzahl', 'Batch size') }}
            <input type="number" v-model.number="limit" min="1" max="500" required
          /></label>
          <Button type="submit" :disabled="busy"
            ><CloudDownload />{{ tr('Vorabruf starten', 'Start preload') }}</Button
          >
        </form>
        <Button v-else variant="outline" :disabled="busy" @click="act('DELETE')"
          ><OctagonX />{{ t('cancel') }}</Button
        >
      </template>
      <div v-if="progress && progress.state !== 'idle'" role="status">
        <progress
          v-if="running && progress.total"
          class="w-full"
          :aria-label="tr('Fortschritt', 'Progress')"
          :max="progress.total"
          :value="progress.done"
        />
        <p>
          {{ labels[progress.state][locale === 'de' ? 0 : 1] }} · {{ progress.done }} /
          {{ progress.total }} · {{ progress.failed }} {{ tr('Fehler', 'failed') }}
          <template v-if="progress.remaining">
            · {{ progress.remaining }} {{ tr('weitere verfügbar', 'more available') }}</template
          >
        </p>
      </div>
      <p role="alert" v-if="failed" class="alert">
        {{ t('loadError') }} <button class="underline" @click="load()">{{ t('retry') }}</button>
      </p>
    </div>
  </details>
</template>

<style scoped>
input[type='number'] {
  width: 7rem;
}
.inline-actions {
  align-items: end;
  flex-wrap: wrap;
}
progress {
  accent-color: var(--accent);
}
</style>

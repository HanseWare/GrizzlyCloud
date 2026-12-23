<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useCatalog } from '../catalog'
import { useLibrary, useInterface } from '../store'
import { Download, Play, Pencil } from 'lucide-vue-next'
import { api } from '../api'
import { size, matches } from '../format'
import CachePanel from '../components/CachePanel.vue'
const { locale, t } = useI18n()
const catalog = useCatalog()
const l = useLibrary(),
  ui = useInterface()
const de = computed(() => locale.value === 'de')
const q = ref('')
const deviceFlags = ref<Record<string, string>>({})
const flagError = ref(false)
const saving = ref(false)
async function reload() {
  try {
    deviceFlags.value = await api('/progress/device')
    flagError.value = false
  } catch {
    flagError.value = true
  }
}
watch(
  () => l.state.events.find((e) => e.kind === 'library.listened' || e.kind === 'media.deleted')?.id,
  reload,
  { immediate: true },
)
async function toggle(id: string) {
  if (saving.value) return
  saving.value = true
  try {
    await api('/media/' + id + '/device-listened', 'PUT', { listened: !deviceFlags.value[id] })
    await reload()
  } catch {
    flagError.value = true
  } finally {
    saving.value = false
  }
}
const items = computed(() =>
  l.state.media
    .map((m) => ({ ...m, tags: l.state.tags.filter((tag) => tag.media_id === m.id) }))
    .filter((m) =>
      matches(
        q.value,
        m.title,
        String(m.audio_id),
        ...m.tags.flatMap((tag) => [catalog.tagName(tag), tag.name, tag.ruid, tag.uid]),
      ),
    ),
)
</script>
<template>
  <header>
    <h1>{{ t('bcContent') }}</h1>
    <RouterLink class="accent" to="/encoder">{{ t('encoder') }} →</RouterLink>
  </header>
  <div class="bc-stack">
    <section class="panel bc-stack">
      <h2>{{ de ? 'Lokale TAF-Dateien' : 'Local TAF files' }}</h2>
      <p v-if="flagError" role="alert" class="alert">{{ t('saveError') }}</p>
      <input
        type="search"
        v-model="q"
        :placeholder="de ? 'Titel, Audio-ID, UID oder rUID' : 'Title, audio ID, UID or rUID'"
      />
      <div>
        <div v-for="m in items" :key="m.id" class="bc-line flex-wrap">
          <div>
            <strong>{{ m.title }}</strong>
            <p>
              {{ size(m.size) }} · Audio-ID {{ m.audio_id }} · {{ m.chapters }}
              {{ de ? 'Kapitel' : 'chapters' }}
            </p>
            <button
              v-for="tag in m.tags"
              :key="tag.ruid"
              class="accent mr-3"
              @click="ui.show({ type: 'tag', tag })"
            >
              {{ catalog.tagName(tag) || tag.ruid }}
            </button>
          </div>
          <div class="bc-fields">
            <button
              class="text-action"
              :disabled="saving"
              :aria-pressed="!!deviceFlags[m.id]"
              @click="toggle(m.id)"
            >
              {{
                deviceFlags[m.id]
                  ? de
                    ? 'Box · gehört'
                    : 'Speaker · listened'
                  : de
                    ? 'Box · ungehört'
                    : 'Speaker · unplayed'
              }}
            </button>
            <button class="icon" :aria-label="t('player')" @click="ui.play(m.id)"><Play /></button>
            <button
              class="icon"
              :aria-label="de ? 'Bearbeiten' : 'Edit'"
              @click="ui.show({ type: 'media', media: m })"
            >
              <Pencil />
            </button>
            <a
              class="icon"
              :href="'/api/media/' + m.id + '/download'"
              download
              :aria-label="'TAF ' + m.title"
              ><Download
            /></a>
          </div>
        </div>
      </div>
      <small>{{ items.length }} / {{ l.state.media.length }}</small>
    </section>
    <CachePanel />
  </div>
</template>

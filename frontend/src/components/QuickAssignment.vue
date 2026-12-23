<script setup lang="ts">
import { ref, watch, computed, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { Zap } from 'lucide-vue-next'
import { useLibrary } from '../store'
import { api } from '../api'
import { date } from '../format'
import { isOriginalTag, needsOverride, tagSource } from '../model'
import OriginalOverride from './OriginalOverride.vue'
import AudioIdWarning from './AudioIdWarning.vue'
import Button from './ui/button/Button.vue'
type Rules = { flex: string | null; next_media: string | null; until: string | null }
const library = useLibrary()
const { t, locale } = useI18n()
const l = (de: string, en: string) => (locale.value === 'de' ? de : en)
const state = ref<Rules>()
const tag = ref('')
const media = ref('')
const busy = ref(false)
const failed = ref(false)
const saved = ref(false)
const actual = computed(() => library.tags.get(state.value?.flex || ''))
const title = computed(() => library.indexed.get(actual.value?.media_id || ''))
const confirmed = ref(false)
const target = computed(() => library.tags.get(tag.value))
const replacing = computed(() => needsOverride(tag.value, media.value, target.value))
watch([tag, media, () => target.value?.media_id], () => (confirmed.value = false), {
  flush: 'sync',
})
let timer: number | undefined
let version = 0
function accept(data: Rules) {
  state.value = data
  tag.value = data.flex ?? ''
  window.clearTimeout(timer)
  if (data.until)
    timer = window.setTimeout(
      () => load(),
      Math.max(1000, Date.parse(data.until) - Date.now() + 200),
    )
}
async function load() {
  const n = ++version
  try {
    const original = state.value
    const result = await api<Rules>('/quick-assignment')
    if (n === version && !busy.value) {
      const chosen = tag.value
      accept(result)
      if (
        original &&
        original.flex === result.flex &&
        chosen !== original.flex &&
        (!chosen || library.tags.has(chosen))
      )
        tag.value = chosen
    }
  } catch {
    failed.value = true
  }
}
watch(
  () => library.state.events.find((e) => /^(assignment|tag|media\.deleted)/.test(e.kind))?.id,
  load,
  { immediate: true },
)
onUnmounted(() => window.clearTimeout(timer))
async function send(mode: 'flex' | 'next', clear = false) {
  if (busy.value) return
  if (mode === 'flex' && !clear && replacing.value && !confirmed.value) return
  busy.value = true
  failed.value = false
  saved.value = false
  version++
  try {
    const body =
      mode === 'flex'
        ? {
            ruid: clear ? null : tag.value,
            media_id: clear ? null : media.value || null,
            ...(!clear && media.value && isOriginalTag(tag.value) ? { nocloud: true } : {}),
          }
        : { media_id: clear ? null : media.value }
    accept(await api<Rules>('/quick-assignment/' + mode, 'PUT', body))
    saved.value = true
    media.value = ''
    await library.refresh()
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <details class="panel quick">
    <summary class="cursor-pointer">
      <Zap class="inline accent mr-2" /><strong>{{
        l('Schnellzuweisung', 'Quick assignment')
      }}</strong>
      <small v-if="state?.until"> · {{ l('Wartet auf neuen Tag', 'Waiting for new tag') }}</small>
      <small v-else-if="actual"> · {{ actual.name || actual.uid }}</small>
    </summary>
    <div class="fields mt-4">
      <label
        >{{ l('Titel für die Zuordnung', 'Title to assign') }}
        <select v-model="media" @change="saved = false">
          <option value="">{{ l('Zuordnung beibehalten', 'Keep current assignment') }}</option>
          <option v-for="item in library.state.media" :value="item.id" :key="item.id">
            {{ item.title }} · {{ item.audio_id }}
          </option>
        </select>
      </label>
      <div class="bc-cols">
        <div class="fields">
          <h3>Flex-Tag</h3>
          <p>
            {{
              l(
                'Ein wiederverwendbarer Tag. Die Box prüft den lokalen Titel bei jedem Abgleich neu. Beim Ausschalten bleibt der Titel zugeordnet.',
                'A reusable tag. The speaker refreshes its local title on each sync. Disabling Flex leaves the assignment in place.',
              )
            }}
          </p>
          <small v-if="actual"
            >{{ actual.name || actual.uid }} · {{ title?.title || t(tagSource(actual)) }}</small
          >
          <label
            >{{ l('Flex-Tag auswählen', 'Select Flex tag') }}
            <select v-model="tag" @change="saved = false">
              <option value="">–</option>
              <option v-for="item in library.state.tags" :value="item.ruid" :key="item.ruid">
                {{ item.name || item.uid }}
              </option>
            </select>
          </label>
          <OriginalOverride
            v-if="replacing"
            v-model="confirmed"
            :title="library.indexed.get(media)?.title || ''"
          />
          <AudioIdWarning
            :previous="library.indexed.get(library.tags.get(tag)?.media_id || '')"
            :next="library.indexed.get(media)"
            :de="locale === 'de'"
          />
          <div class="inline-actions">
            <Button
              :disabled="
                busy ||
                !state ||
                !tag ||
                (!media && state.flex === tag) ||
                (replacing && !confirmed)
              "
              @click="send('flex')"
              >{{ l('Flex-Tag setzen', 'Set Flex tag') }}</Button
            >
            <Button v-if="actual" variant="outline" :disabled="busy" @click="send('flex', true)">{{
              l('Ausschalten', 'Disable')
            }}</Button>
          </div>
        </div>
        <div class="fields">
          <h3>{{ l('Nächster neuer Tag', 'Next new tag') }}</h3>
          <p>
            {{
              l(
                'Die erste Box, die innerhalb von zehn Minuten einen neuen Tag meldet, verknüpft ihn mit dem gewählten Titel. Original-Tonies werden übersprungen.',
                'The first speaker to report a new tag within ten minutes links it to your selected title. Original Tonies are skipped.',
              )
            }}
          </p>
          <template v-if="state?.until">
            <strong
              >{{ library.indexed.get(state.next_media || '')?.title }} · {{ l('bis', 'until') }}
              {{ date(state.until, true) }}</strong
            >
            <Button variant="outline" :disabled="busy" @click="send('next', true)">{{
              l('Auftrag abbrechen', 'Cancel assignment')
            }}</Button>
          </template>
          <Button v-else :disabled="!state || busy || !media" @click="send('next')">{{
            l('Auf neuen Tag warten', 'Wait for new tag')
          }}</Button>
        </div>
      </div>
      <p v-if="failed" role="alert" class="alert">
        {{
          l(
            'Zuordnung fehlgeschlagen. Prüfe den aktuellen Stand.',
            'Assignment failed. Check the current selection.',
          )
        }}
      </p>
      <p v-else-if="saved" role="status" class="accent">
        {{ l('Schnellzuweisung gespeichert', 'Quick assignment saved') }}
      </p>
    </div>
  </details>
</template>
<style scoped>
.quick {
  margin-bottom: 1rem;
}
.quick select {
  width: 100%;
  max-width: 100%;
}
.quick .fields,
.quick label {
  min-width: 0;
}
</style>

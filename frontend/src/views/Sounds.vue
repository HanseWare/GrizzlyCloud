<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useLibrary, useInterface } from '../store'
import { api } from '../api'
import { Play, Volume2 } from 'lucide-vue-next'
import Button from '../components/ui/button/Button.vue'
import SoundPacks from '../components/SoundPacks.vue'
const l = useLibrary(),
  ui = useInterface(),
  { locale, t } = useI18n()
const de = computed(() => locale.value === 'de')
const bank = ref(0),
  slot = ref(0),
  choice = ref(''),
  busy = ref(false),
  error = ref(false),
  saved = ref(false)
const code = (a: number, b: number) =>
  a.toString(16).padStart(8, '0') + b.toString(16).padStart(8, '0')
const key = computed(() => code(bank.value, slot.value))
const existing = computed(() => l.tags.get(key.value))
const local = computed(() =>
  l.state.tags.filter((t) => /^0000000[0-3]000000(?:0[0-9a-f]|1[0-8])$/.test(t.ruid) && t.media_id),
)
function select(k: string) {
  bank.value = parseInt(k.slice(0, 8), 16)
  slot.value = parseInt(k.slice(8), 16)
}
watch(
  [key, () => existing.value?.media_id],
  () => {
    choice.value = existing.value?.media_id || ''
    error.value = saved.value = false
  },
  { immediate: true },
)
async function submit() {
  const k = key.value
  busy.value = true
  try {
    await api('/tags/' + k, 'PUT', {
      media_id: choice.value || null,
      ...(!existing.value ? { name: 'V1 · ' + bank.value + ' / ' + slot.value } : {}),
    })
    await l.refresh()
    saved.value = true
  } catch {
    error.value = true
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <header>
    <h1>{{ t('bcSounds') }}</h1>
    <RouterLink class="accent" to="/encoder">{{ t('encoder') }} →</RouterLink>
  </header>
  <div class="bc-stack">
    <section class="panel bc-stack">
      <h2>CC3200 · V1</h2>
      <p>
        {{
          de
            ? 'Ordne einem Systemplatz eine lokale TAF-Datei zu. Die Box erhält sie erst bei einer passenden Anfrage. GrizzlyCloud führt die Zuordnung auch unter NFC-Tags.'
            : 'Assign a local TAF to a system slot. The speaker receives it on a matching request. The assignment is also listed under NFC tags.'
        }}
      </p>
      <div class="bc-cols">
        <label
          >{{ de ? 'Sprachordner' : 'Language folder'
          }}<select v-model="bank" :disabled="busy">
            <option v-for="i in 4" :value="i - 1" :key="i">{{ i - 1 }}</option>
          </select></label
        >
        <label
          >{{ de ? 'Platz' : 'Slot'
          }}<select v-model="slot" :disabled="busy">
            <option v-for="i in 25" :value="i - 1" :key="i">
              {{ i - 1 }} · 0x{{ (i - 1).toString(16).padStart(2, '0') }}
            </option>
          </select></label
        >
      </div>
      <code>/v1/content/{{ key }}</code>
      <label
        >Audio<select v-model="choice" :disabled="busy">
          <option value="">{{ de ? 'Keine lokale Zuordnung' : 'No local override' }}</option>
          <option v-for="m in l.state.media" :key="m.id" :value="m.id">
            {{ m.title }} · {{ m.audio_id }}
          </option>
        </select></label
      >
      <div class="bc-fields">
        <button v-if="choice" class="icon" @click="ui.play(choice)" :aria-label="t('player')">
          <Play />
        </button>
        <Button :disabled="busy || choice === (existing?.media_id || '')" @click="submit">{{
          de ? 'Zuordnung speichern' : 'Save assignment'
        }}</Button>
        <small v-if="saved" role="status">{{ de ? 'Gespeichert' : 'Saved' }}</small>
        <p v-if="error" role="alert">{{ t('saveError') }}</p>
      </div>
    </section>
    <SoundPacks :bank="bank" :slot="slot" @select="select" />
    <section v-if="local.length" class="panel">
      <h2>{{ de ? 'Lokale Systemtöne' : 'Local sounds' }}</h2>
      <button
        v-for="s in local"
        :key="s.ruid"
        :disabled="busy"
        class="bc-line w-full"
        @click="select(s.ruid)"
      >
        <Volume2 />{{ l.indexed.get(s.media_id || '')?.title }}<code>{{ s.ruid }}</code>
      </button>
    </section>
  </div>
</template>

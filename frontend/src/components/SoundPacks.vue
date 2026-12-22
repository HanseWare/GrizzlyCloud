<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Download, FileUp, Play, Unlink } from 'lucide-vue-next'
import { api, ApiError } from '../api'
import { duration } from '../format'
import { useLibrary } from '../store'
import Button from './ui/button/Button.vue'

type Entry = {
  slot: string
  duration_ms: number
  audio_id: number
  previous: string | null
  status: 'new' | 'same' | 'conflict'
}
type Report = { revision: string; entries: Entry[]; changed: number }

const props = defineProps<{ bank: number; slot: number }>()
const emit = defineEmits<{ select: [key: string] }>()
const library = useLibrary()
const { locale } = useI18n()
const labels = {
  pack: ['Eigene Soundpacks', 'Custom sound packs'],
  slots: ['Plätze im Sprachordner', 'Slots in language folder'],
  free: ['Frei', 'Free'],
  assigned: ['Belegt', 'Assigned'],
  input: ['Soundpack prüfen', 'Preview sound pack'],
  guide: [
    'Wähle mehrere eigene TAF-Dateien oder ein ZIP. Achtstellige Hex-Dateinamen wie 0000000A.taf verwenden den gewählten Sprachordner. Ordner im ZIP oder 16-stellige Namen legen den Zielordner selbst fest.',
    'Select your own TAF files or one ZIP. Eight-digit hexadecimal names such as 0000000A.taf use the selected language folder. ZIP folders and 16-digit names specify their own destination folder.',
  ],
  limits: ['Maximal 8 MiB je Ton und 64 MiB insgesamt.', 'Up to 8 MiB per sound and 64 MiB total.'],
  export: ['Alle als ZIP', 'Export all as ZIP'],
  folder: ['Ordner als ZIP', 'Export folder as ZIP'],
  confirm: ['Ordner wirklich leeren?', 'Clear all assignments in this folder?'],
  clear: ['Ordner leeren', 'Clear folder'],
  kept: ['Titel und Tag-Daten bleiben erhalten.', 'Library audio and tag records are kept.'],
  clearNow: ['Zuordnungen lösen', 'Unlink sounds'],
  imported: ['Zuordnungen geändert', 'Assignments changed'],
  preview: ['Vorschau', 'Preview'],
  new: ['Neu', 'New'],
  same: ['Unverändert', 'Unchanged'],
  conflict: ['Konflikt', 'Conflict'],
  replace: [
    'Bestehende Zuordnungen bei Konflikten ersetzen',
    'Replace existing assignments on conflict',
  ],
  keep: ['Konflikte werden übersprungen.', 'Conflicting entries will be skipped.'],
  apply: ['Soundpack übernehmen', 'Apply sound pack'],
  cancel: ['Abbrechen', 'Cancel'],
  invalid: [
    'Prüfe TAF-Dateien, Größe und Dateinamen. Jeder Platz darf nur einmal vorkommen.',
    'Check TAFs, sizes and filenames. Each slot may occur only once.',
  ],
  changed: ['Zuordnungen geändert. Bitte erneut prüfen.', 'Assignments changed. Preview again.'],
  failed: [
    'Vorgang fehlgeschlagen. Prüfe Verbindung und Dateigrößen.',
    'Could not complete the request. Check the connection and file sizes.',
  ],
} as const
const text = (key: keyof typeof labels) => labels[key][locale.value === 'de' ? 0 : 1]
const slots = computed(() =>
  Array.from({ length: 25 }, (_, index) => {
    const name = index.toString(16).padStart(2, '0')
    const key = '0000000' + props.bank + '000000' + name
    return { index, name: name.toUpperCase(), key, id: library.tags.get(key)?.media_id }
  }),
)
const assigned = computed(() => slots.value.filter((row) => row.id))
const any = computed(() =>
  library.state.tags.some(
    (tag) => tag.media_id && /^0000000[0-3]000000(?:0[0-9a-f]|1[0-8])$/.test(tag.ruid),
  ),
)
const input = ref<HTMLInputElement>()
const report = ref<Report>()
const replace = ref(false)
const count = computed(
  () =>
    report.value?.entries.filter(
      (row) => row.status === 'new' || (row.status === 'conflict' && replace.value),
    ).length || 0,
)
const conflicts = computed(
  () => report.value?.entries.filter((row) => row.status === 'conflict').length || 0,
)
const busy = ref(false)
const message = ref<'invalid' | 'changed' | 'failed'>()
const saved = ref<number>()
const clearing = ref<Record<string, string>>()
const audio = ref('')
let form: FormData | undefined
let revision = 0

function reset() {
  revision++
  if (audio.value) URL.revokeObjectURL(audio.value)
  audio.value = ''
  report.value = undefined
  form = undefined
  clearing.value = undefined
  replace.value = false
  message.value = undefined
  saved.value = undefined
}
watch(() => props.bank, reset)
onUnmounted(reset)

async function run(action: () => Promise<void>) {
  const current = revision
  busy.value = true
  message.value = undefined
  saved.value = undefined
  try {
    await action()
  } catch (error) {
    if (revision !== current) return
    const code = error instanceof ApiError ? error.status : 0
    message.value = code === 409 ? 'changed' : [400, 413, 422].includes(code) ? 'invalid' : 'failed'
  } finally {
    busy.value = false
  }
}
function inspect() {
  const files = Array.from(input.value?.files || [])
  if (!input.value || !files.length) return
  input.value.value = ''
  reset()
  if (
    files.length > 100 ||
    files.reduce((total, file) => total + file.size, 0) > 64 * 1024 ** 2 + 65536
  ) {
    message.value = 'invalid'
    return
  }
  form = new FormData()
  for (const file of files) form.append('files', file)
  const current = revision
  void run(async () => {
    const data = await api<Report>('/sounds/pack?bank=' + props.bank, 'POST', form)
    if (current === revision) report.value = data
  })
}
function apply() {
  if (!report.value || !form || !count.value) return
  const path =
    '/sounds/pack?bank=' +
    props.bank +
    '&revision=' +
    report.value.revision +
    '&replace=' +
    replace.value
  void run(async () => {
    const result = await api<Report>(path, 'POST', form)
    reset()
    saved.value = result.changed
    await library.refresh()
  })
}
function clear() {
  if (!clearing.value) {
    reset()
    clearing.value = Object.fromEntries(assigned.value.map((row) => [row.key, row.id!]))
    return
  }
  const slots = clearing.value
  void run(async () => {
    await api('/sounds/unlink', 'POST', { slots })
    reset()
    saved.value = Object.keys(slots).length
    await library.refresh()
  })
}
function transfer(folder: boolean, listen?: string) {
  const current = revision
  void run(async () => {
    const query = folder ? '?bank=' + props.bank : ''
    const result = await fetch(
      '/api/sounds/pack' + query + (listen ? '&listen=' + listen : ''),
      listen ? { method: 'POST', body: form } : {},
    )
    if (!result.ok) throw new ApiError(result.status)
    const blob = await result.blob()
    if (current !== revision) return
    const url = URL.createObjectURL(blob)
    if (listen) {
      if (audio.value) URL.revokeObjectURL(audio.value)
      audio.value = url
    } else {
      const link = document.createElement('a')
      link.href = url
      link.download = 'sounds-v1' + (folder ? '-' + props.bank : '') + '.zip'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 10000)
    }
  })
}
</script>

<template>
  <section class="panel bc-stack">
    <div class="section-head wrap">
      <h2>{{ text('slots') }} {{ bank }}</h2>
      <small>{{ text('assigned') }} · {{ assigned.length }} / 25</small>
    </div>
    <div class="sound-slots">
      <button
        v-for="row in slots"
        :key="row.key"
        :disabled="busy"
        :class="{ filled: row.id }"
        :aria-pressed="slot === row.index"
        @click="emit('select', row.key)"
        :aria-label="row.name + ' · ' + (row.id ? text('assigned') : text('free'))"
        :title="row.id ? library.indexed.get(row.id)?.title : text('free')"
      >
        {{ row.name }}<span aria-hidden="true">{{ row.id ? '●' : '○' }}</span>
      </button>
    </div>
    <div class="inline-actions">
      <Button variant="outline" :disabled="busy || !assigned.length" @click="transfer(true)"
        ><Download />{{ text('folder') }}</Button
      >
      <Button variant="outline" :disabled="busy || !any" @click="transfer(false)"
        ><Download />{{ text('export') }}</Button
      >
      <Button v-if="!clearing" variant="ghost" :disabled="busy || !assigned.length" @click="clear"
        ><Unlink />{{ text('clear') }}</Button
      >
    </div>
    <div v-if="clearing" class="bc-stack">
      <p>{{ text('confirm') }} {{ text('kept') }}</p>
      <div class="inline-actions">
        <Button :disabled="busy" @click="clear"
          >{{ text('clearNow') }} · {{ Object.keys(clearing).length }}</Button
        >
        <Button variant="outline" :disabled="busy" @click="reset">{{ text('cancel') }}</Button>
      </div>
    </div>
  </section>
  <section class="panel bc-stack">
    <h2>{{ text('pack') }}</h2>
    <p>{{ text('guide') }} {{ text('limits') }}</p>
    <input hidden ref="input" type="file" multiple @change="inspect" />
    <div class="inline-actions">
      <Button variant="outline" :disabled="busy" @click="input?.click()"
        ><FileUp />{{ text('input') }}</Button
      >
      <small v-if="saved !== undefined" role="status">{{ text('imported') }} · {{ saved }}</small>
    </div>
    <p v-if="message" role="alert" class="alert">{{ text(message) }}</p>
    <template v-if="report">
      <strong>{{ text('preview') }} · {{ report.entries.length }}</strong>
      <div class="scroll-list">
        <div v-for="row in report.entries" :key="row.slot" class="bc-line wrap">
          <button
            class="icon"
            :disabled="busy"
            :aria-label="text('preview') + ' ' + row.slot"
            @click="transfer(true, row.slot)"
          >
            <Play />
          </button>
          <code>{{ row.slot.slice(0, 8) }}/{{ row.slot.slice(8).toUpperCase() }}</code>
          <small>{{ duration(row.duration_ms) }} · {{ row.audio_id }}</small>
          <strong :class="{ danger: row.status === 'conflict' }">{{ text(row.status) }}</strong>
          <small v-if="row.previous">{{ library.indexed.get(row.previous)?.title }}</small>
        </div>
      </div>
      <audio v-if="audio" controls autoplay :src="audio" />
      <label class="toggle" v-if="conflicts"
        ><input type="checkbox" v-model="replace" :disabled="busy" />{{ text('replace') }} ·
        {{ conflicts }}</label
      >
      <small v-if="conflicts && !replace">{{ text('keep') }}</small>
      <div class="inline-actions">
        <Button :disabled="busy || !count" @click="apply">{{ text('apply') }} · {{ count }}</Button>
        <Button variant="outline" :disabled="busy" @click="reset">{{ text('cancel') }}</Button>
      </div>
    </template>
  </section>
</template>
<style scoped>
.sound-slots {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(65px, 1fr));
  gap: 7px;
}
.sound-slots button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px;
  font-variant-numeric: tabular-nums;
  border: 1px solid var(--line);
  border-radius: 10px;
  color: var(--sub);
}
.sound-slots button[aria-pressed='true'] {
  border-color: var(--accent);
  color: var(--text);
  font-weight: 800;
}
.sound-slots .filled {
  background: var(--tint);
  color: var(--accent);
}
audio,
.scroll-list {
  min-width: 0;
  max-width: 100%;
}
</style>

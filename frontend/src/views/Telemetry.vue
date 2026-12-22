<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Check, Download, Pause, Play } from 'lucide-vue-next'
import { api } from '../api'
import { useLibrary, useInterface } from '../store'
import { date } from '../format'
import Button from '../components/ui/button/Button.vue'
type Row = {
  at: string
  kind: string
  box: string
  seq: number
  ruid: string | null
  detail: string | null
}
const { locale, t } = useI18n(),
  l = useLibrary()
const de = computed(() => locale.value === 'de')
const list = ref<Row[]>([]),
  box = ref(''),
  filter = ref(''),
  paused = ref(false),
  failed = ref(false)
type LogSettings = {
  enabled: boolean
  file: boolean
  level: string
  color: boolean
}
type LogStatus = {
  settings: LogSettings
  size: number
  limit: number
  failed: boolean
  dropped: number
  preview: string[]
}
const ui = useInterface()
const current = ref<LogStatus>()
const draft = ref<LogSettings>()
const saving = ref(false)
const saveError = ref(false)
const dirty = computed(
  () => JSON.stringify(current.value?.settings) !== JSON.stringify(draft.value),
)
const endpoints = '/system/rtnl/settings'
async function save() {
  if (!draft.value || saving.value) return
  saving.value = true
  saveError.value = false
  try {
    current.value = await api<LogStatus>(endpoints, 'PUT', draft.value)
    draft.value = { ...current.value.settings }
    if (!current.value.settings.enabled) list.value = []
    ui.notify('saved')
  } catch {
    saveError.value = true
  } finally {
    saving.value = false
  }
}
let timer: number
const shown = computed(() =>
  list.value.filter(
    (e) =>
      (!box.value || box.value === e.box) &&
      [e.detail, e.kind, e.ruid, e.box]
        .join(' ')
        .toLowerCase()
        .includes(filter.value.toLowerCase().trim()),
  ),
)
async function load() {
  try {
    const before = current.value
    const [rows, status] = await Promise.all([
      api<Row[]>('/system/rtnl'),
      api<LogStatus>(endpoints),
    ])
    if (paused.value || saving.value || before !== current.value) return
    if (!current.value || !dirty.value) draft.value = { ...status.settings }
    current.value = status
    list.value = rows
    failed.value = false
  } catch {
    failed.value = true
  }
}
onMounted(() => {
  void load()
  timer = window.setInterval(() => {
    if (!paused.value) void load()
  }, 3000)
})
onUnmounted(() => window.clearInterval(timer))
function download() {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(shown.value, null, 2)], { type: 'application/json' }),
  )
  const a = document.createElement('a')
  a.href = url
  a.download = 'rtnl.json'
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 2000)
}
function toggle() {
  paused.value = !paused.value
  if (!paused.value) void load()
}
</script>
<template>
  <header>
    <h1>{{ t('bcLog') }}</h1>
    <button class="icon" :aria-label="paused ? 'Live' : 'Pause'" @click="toggle">
      <Play v-if="paused" /><Pause v-else />
    </button>
  </header>
  <form v-if="draft && current" class="panel bc-stack" @submit.prevent="save">
    <h2>{{ de ? 'Protokollierung' : 'Logging' }}</h2>
    <fieldset class="fields" :disabled="saving">
      <div class="bc-cols">
        <label
          >{{ de ? 'GrizzlyCloud-Konsolenstufe' : 'GrizzlyCloud console level' }}
          <select v-model="draft.level">
            <option v-for="level in ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']" :key="level">
              {{ level }}
            </option>
          </select>
        </label>
        <label class="toggle"
          ><input type="checkbox" v-model="draft.color" />{{
            de ? 'Farben in Ansicht und Terminal' : 'Colors in the viewer and terminal'
          }}</label
        >
      </div>
      <label class="toggle"
        ><input
          type="checkbox"
          v-model="draft.enabled"
          @change="draft.file = draft.enabled && draft.file"
        />{{ de ? 'Dekodierte Ereignisse protokollieren' : 'Log decoded events' }}</label
      >
      <label class="toggle"
        ><input type="checkbox" v-model="draft.file" :disabled="!draft.enabled" />{{
          de ? 'Zusätzlich als Textdatei speichern' : 'Also save a text file'
        }}</label
      >
      <p>
        {{
          de
            ? 'Beim Ausschalten wird die Live-Liste geleert. Vorhandene Dateien bleiben erhalten. Ab INFO gibt GrizzlyCloud auch Ereignisse in der Konsole aus.'
            : 'Turning off logging clears the live list. Existing files remain available. INFO and DEBUG also print events to the console.'
        }}
      </p>
      <p v-if="saveError" role="alert" class="alert">{{ t('saveError') }}</p>
      <div class="inline-actions">
        <Button type="submit" :disabled="!dirty"><Check />{{ t('save') }}</Button>
      </div>
    </fieldset>
    <div
      v-if="current.size || current.settings.file || current.failed || current.dropped"
      class="bc-stack"
    >
      <div class="bc-fields">
        <h2>rtnl.log</h2>
        <small
          >{{ current.size.toLocaleString(locale) }} /
          {{ current.limit.toLocaleString(locale) }} Bytes</small
        >
        <a
          v-if="current.size"
          class="inline-actions accent"
          href="/api/system/rtnl/file"
          download="rtnl.log"
          ><Download />{{ de ? 'Text herunterladen' : 'Download text' }}</a
        >
      </div>
      <p>
        {{
          de
            ? 'Zwei Dateien mit je 256 KiB. Der Download enthält beide, ohne Tag- oder Geräte-IDs.'
            : 'Two files of 256 KiB each. The download combines both without tag or device IDs.'
        }}
      </p>
      <p class="alert" role="alert" v-if="current.failed">
        {{
          de
            ? 'Dateizugriff fehlgeschlagen. Prüfe den Datenordner.'
            : 'File access failed. Check the data directory.'
        }}
      </p>
      <p v-if="current.dropped">
        {{ de ? 'Nicht gespeichert' : 'Unsaved lines' }} · {{ current.dropped }}
      </p>
      <pre v-if="current.preview.length">{{ current.preview.join('\n') }}</pre>
    </div>
  </form>
  <section class="panel bc-stack">
    <p>
      {{
        de
          ? 'Die letzten 1.000 dekodierten Box-Ereignisse seit dem Start. Exporte können Tag-IDs enthalten.'
          : 'The last 1,000 decoded speaker events since startup. Exports may include tag IDs.'
      }}
    </p>
    <div class="bc-fields">
      <input
        style="flex: 2 1 200px"
        v-model="filter"
        type="search"
        :placeholder="de ? 'Ereignis, Tag oder Wert suchen' : 'Search event, tag or value'"
      />
      <select style="flex: 1 1 150px" v-model="box" :aria-label="t('devices')">
        <option value="">{{ de ? 'Alle Boxen' : 'All devices' }}</option>
        <option v-for="b in l.boxes" :key="b.id" :value="b.id">{{ b.name || b.id }}</option>
      </select>
      <Button :disabled="!shown.length" @click="download"><Download />JSON</Button>
    </div>
    <p v-if="failed">{{ t('loadError') }}</p>
    <small>{{ paused ? 'Pause' : 'Live' }} · {{ shown.length }} / {{ list.length }}</small>
    <div>
      <div class="bc-line" v-for="row in shown" :key="row.seq">
        <div>
          <strong
            :class="
              current?.settings.color && (row.kind === 'tag.invalid' ? 'invalid-tag' : 'accent')
            "
            >{{ row.kind }}</strong
          >
          {{ row.detail }}
          <p>{{ row.box }} · {{ row.ruid }}</p>
        </div>
        <small>{{ date(row.at) }}</small>
      </div>
      <p v-if="!shown.length">
        {{ de ? 'Keine passenden RTNL-Ereignisse.' : 'No matching RTNL events.' }}
        <RouterLink class="accent" to="/devices">{{ t('devices') }} →</RouterLink>
      </p>
    </div>
  </section>
</template>

<style scoped>
pre {
  background: var(--field);
  color: var(--text);
  border-radius: 12px;
  padding: 14px;
  font-size: 0.85rem;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.invalid-tag {
  color: var(--danger);
}
</style>

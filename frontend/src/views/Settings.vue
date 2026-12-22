<script setup lang="ts">
import { computed, onMounted, ref, watch, nextTick } from 'vue'
import { useI18n } from 'vue-i18n'
import { onBeforeRouteLeave } from 'vue-router'
import { Search, RotateCcw, Check, LockKeyhole, SlidersHorizontal } from 'lucide-vue-next'
import RuntimeControl from '../components/RuntimeControl.vue'
import Button from '../components/ui/button/Button.vue'
import { api, ApiError } from '../api'
import { useInterface, useLibrary } from '../store'
import { describeSettings, type SettingsData, type Value } from './settingsFields'

const { locale } = useI18n()
const ui = useInterface()
const library = useLibrary()
const de = computed(() => locale.value.startsWith('de'))
const t = (a: string, b: string) => (de.value ? a : b)
const data = ref<SettingsData>()
const draft = ref<Record<string, Value>>({})
const level = ref(0)
const search = ref('')
const modified = ref(false)
const busy = ref(false)
const error = ref('')
const dirty = computed(() =>
  Object.keys(draft.value).filter((k) => draft.value[k] !== data.value?.values[k]),
)
const warning = ref<HTMLElement>()
watch(dirty, (items) => {
  if (items.length && ui.message === 'saved') ui.message = ''
})
watch(error, async (message) => {
  if (!message) return
  await nextTick()
  warning.value?.scrollIntoView({ block: 'center' })
})
const matches = computed(() => {
  const doc = data.value
  if (!doc) return []
  const needle = search.value.trim().toLowerCase()
  return describeSettings(de.value)
    .map((group) => ({
      ...group,
      rows: group.rows.filter((row) => {
        const key = row.key
        if (!(key in doc.values || key in doc.facts)) return false
        if (modified.value && !dirty.value.includes(key) && draft.value[key] === doc.defaults[key])
          return false
        return needle
          ? [group.title, row.label, row.hint, key].join(' ').toLowerCase().includes(needle)
          : modified.value || row.tier <= level.value
      }),
    }))
    .filter((g) => g.rows.length)
})
const count = computed(() => matches.value.reduce((sum, g) => sum + g.rows.length, 0))
const invalid = computed(() => {
  const items: string[] = []
  if (!data.value) return items
  for (const [key, [lo, hi]] of Object.entries(data.value.limits)) {
    const value = draft.value[key]
    if (typeof value !== 'number' || !Number.isInteger(value) || value < lo || value > hi)
      items.push(key)
  }
  if (Number(draft.value.heartbeat_seconds) >= Number(draft.value.online_seconds))
    items.push('heartbeat_seconds')
  return items
})
function accept(doc: SettingsData) {
  data.value = doc
  draft.value = { ...doc.values }
  error.value = ''
}
async function load() {
  busy.value = true
  try {
    accept(await api<SettingsData>('/settings'))
  } catch {
    error.value = t('Einstellungen konnten nicht geladen werden.', 'Unable to load settings.')
  } finally {
    busy.value = false
  }
}
async function save() {
  if (!data.value || busy.value || !dirty.value.length || invalid.value.length) return
  const values = Object.fromEntries(dirty.value.map((k) => [k, draft.value[k]]))
  if (
    Number(draft.value.history_length) < Number(data.value.values.history_length) &&
    !window.confirm(
      t(
        'Ein kürzerer Verlauf kann ältere Ereignisse dauerhaft löschen. Fortfahren?',
        'A shorter history may permanently delete older events. Continue?',
      ),
    )
  )
    return
  busy.value = true
  try {
    accept(await api<SettingsData>('/settings', 'PUT', { values, revision: data.value.revision }))
    ui.notify('saved')
    void library.refresh()
  } catch (e) {
    error.value =
      e instanceof ApiError && e.status === 409
        ? t(
            'Einstellungen wurden zwischenzeitlich geändert. Bitte neu laden.',
            'Settings changed elsewhere. Please reload.',
          )
        : t('Speichern fehlgeschlagen. Prüfe die Eingaben.', 'Unable to save. Check the values.')
  } finally {
    busy.value = false
  }
}
function selectLevel(index: number) {
  level.value = index
  search.value = ''
  modified.value = false
}
function reset() {
  if (
    data.value &&
    window.confirm(
      t(
        'Alle globalen Vorgaben auf Standardwerte setzen? Erst Speichern übernimmt die Änderungen.',
        'Restore all global defaults? Changes apply when you save.',
      ),
    )
  ) {
    draft.value = { ...data.value.defaults }
    modified.value = true
    search.value = ''
  }
}
onBeforeRouteLeave(
  () =>
    !dirty.value.length ||
    window.confirm(t('Ungespeicherte Änderungen verwerfen?', 'Discard unsaved changes?')),
)
onMounted(load)
</script>
<template>
  <header>
    <div>
      <h1>{{ t('Einstellungen', 'Settings') }}</h1>
      <p>
        {{
          t(
            'Globale Vorgaben für Server, Medien und Boxen',
            'Global defaults for server, media and boxes',
          )
        }}
      </p>
    </div>
    <Button variant="outline" :disabled="busy || !data" @click="reset"
      ><RotateCcw />{{ t('Alle zurücksetzen', 'Reset all') }}</Button
    >
  </header>
  <div class="bc-fields jump">
    <RouterLink to="/interface">{{ t('Oberfläche', 'Interface') }}</RouterLink>
    <RouterLink to="/accounts">Web-Login</RouterLink>
    <RouterLink to="/certificates">{{ t('Zertifikate', 'Certificates') }}</RouterLink>
    <RouterLink to="/notifications">{{ t('Benachrichtigungen', 'Notifications') }}</RouterLink>
    <RouterLink to="/integrations">{{ t('Integrationen', 'Integrations') }}</RouterLink>
    <RouterLink to="/reference"
      >{{ t('TeddyCloud-Wegweiser', 'TeddyCloud reference') }} →</RouterLink
    >
  </div>
  <div v-if="error" ref="warning" class="alert" role="alert">
    {{ error }} <Button variant="outline" @click="load">{{ t('Neu laden', 'Reload') }}</Button>
  </div>
  <div v-if="data" class="pref">
    <div class="tools">
      <label class="query"
        ><Search /><input
          v-model="search"
          type="search"
          :placeholder="t('Alle Stufen durchsuchen', 'Search all levels')"
          :aria-label="t('Einstellungen durchsuchen', 'Search settings')"
      /></label>
      <div class="levels">
        <button
          v-for="(label, i) in [
            t('Basis', 'Basic'),
            t('Erweitert', 'Advanced'),
            t('Experte', 'Expert'),
          ]"
          :key="i"
          :aria-pressed="level === i && !search && !modified"
          @click="selectLevel(i)"
        >
          {{ label }}
        </button>
      </div>
      <button class="chip" :aria-pressed="modified" @click="modified = !modified">
        <SlidersHorizontal />{{ t('Geändert', 'Modified') }}
      </button>
    </div>
    <div class="statusline" aria-live="polite">
      {{ count }} {{ t('Einträge', 'entries') }}
      <span v-if="search.trim() || modified"> · {{ t('alle Stufen', 'all levels') }}</span>
    </div>
    <div v-if="!count" class="panel">
      {{ t('Keine passenden Einstellungen.', 'No matching settings.') }}
    </div>
    <section v-for="group in matches" :key="group.title" class="panel groupcard">
      <div class="heading">
        <component :is="group.icon" />
        <h2>{{ group.title }}</h2>
      </div>
      <p v-if="group.note">{{ group.note }}</p>
      <div
        v-for="r in group.rows"
        :key="r.key"
        class="setting"
        :class="{ changed: dirty.includes(r.key) }"
      >
        <div>
          <label :for="'pref-' + r.key">{{ r.label }}</label>
          <small v-if="r.hint">{{ r.hint }}</small>
          <small
            v-if="data.limits[r.key] && !r.options"
            :class="{ danger: invalid.includes(r.key) }"
            >{{ data.limits[r.key].join(' – ') }}</small
          >
        </div>
        <div class="controls">
          <output v-if="r.key in data.facts"
            ><LockKeyhole />{{
              typeof data.facts[r.key] === 'boolean'
                ? data.facts[r.key]
                  ? t('Ja', 'Yes')
                  : t('Nein', 'No')
                : data.facts[r.key]
            }}</output
          >
          <template v-else>
            <select
              v-if="r.options"
              :id="'pref-' + r.key"
              v-model.number="draft[r.key]"
              :disabled="busy"
            >
              <option v-for="(opt, i) in r.options" :key="i" :value="i">{{ opt }}</option>
            </select>
            <input
              v-else-if="typeof data.defaults[r.key] === 'boolean'"
              :id="'pref-' + r.key"
              v-model="draft[r.key]"
              type="checkbox"
              role="switch"
              :disabled="busy"
            />
            <input
              v-else
              :id="'pref-' + r.key"
              v-model.number="draft[r.key]"
              type="number"
              :min="data.limits[r.key][0]"
              :max="data.limits[r.key][1]"
              :aria-invalid="invalid.includes(r.key)"
              :disabled="
                busy || ((r.key === 'field2' || r.key === 'field6') && !draft.override_fields)
              "
            />
            <button
              class="revert"
              :disabled="busy || draft[r.key] === data.defaults[r.key]"
              :aria-label="r.label + ' ' + t('zurücksetzen', 'reset')"
              :title="t('Zurücksetzen', 'Reset')"
              @click="draft[r.key] = data.defaults[r.key]"
            >
              <RotateCcw />
            </button>
          </template>
        </div>
      </div>
    </section>
    <section
      v-if="
        !modified &&
        !dirty.length &&
        ((!search && level === 2) || (search && /restart|neustart|neu starten/i.test(search)))
      "
      class="panel"
    >
      <h2>{{ t('Dienst', 'Service') }}</h2>
      <RuntimeControl restart :enabled="!!data.facts.accounts" />
    </section>
    <div v-if="dirty.length" class="savebar panel" :class="{ playerOpen: ui.current || ui.radio }">
      <strong role="status">{{
        invalid.length
          ? t('Ungültige Eingaben', 'Invalid entries')
          : dirty.length + ' ' + t('geändert', 'changed')
      }}</strong>
      <Button variant="ghost" :disabled="busy" @click="accept(data)">{{
        t('Verwerfen', 'Discard')
      }}</Button>
      <Button :disabled="busy || !!invalid.length" @click="save"
        ><Check />{{ t('Speichern', 'Save') }}</Button
      >
    </div>
  </div>
</template>
<style scoped>
.jump {
  gap: 7px;
  margin: 0 0 20px;
}
.jump a {
  padding: 7px 11px;
  font-size: 0.81rem;
  border: 1px solid var(--line);
  border-radius: 11px;
  background: var(--card);
  font-weight: 650;
}
.jump a:hover,
.jump a:last-child {
  color: var(--accent);
  border-color: var(--accent);
}
.pref {
  display: grid;
  gap: 14px;
}
.tools,
.levels,
.chip,
.query,
.heading,
.controls,
output,
.savebar {
  display: flex;
  align-items: center;
  gap: 10px;
}
.tools,
.savebar {
  flex-wrap: wrap;
}
.query {
  flex: 1 1 200px;
  position: relative;
}
.query svg {
  position: absolute;
  left: 15px;
  color: var(--sub);
}
.query input {
  padding-left: 42px;
  width: 100%;
}
.levels,
.chip {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 4px;
  gap: 3px;
}
.levels button,
.chip {
  border-radius: 10px;
  font-weight: 700;
  font-size: 0.84rem;
  padding: 9px 13px;
  color: var(--sub);
}
.chip {
  padding: 12px;
  gap: 8px;
}
[aria-pressed='true'] {
  color: var(--accent) !important;
  background: var(--tint) !important;
}
.statusline,
.setting small,
.groupcard p,
output {
  color: var(--sub);
  font-size: 0.84rem;
}
.groupcard {
  margin: 0;
  padding: 20px 24px 6px;
}
.heading {
  margin-bottom: 10px;
}
.heading h2 {
  margin: 0;
  font-size: 1.08rem;
}
.heading svg,
.changed label {
  color: var(--accent);
}
.groupcard p {
  margin: 0 0 15px;
}
.setting {
  display: grid;
  grid-template-columns: 1fr auto;
  align-items: center;
  gap: 12px;
  padding: 14px 0;
  border-top: 1px solid var(--line);
}
.setting label {
  font-size: 0.92rem;
  font-weight: 650;
}
.setting small {
  display: block;
  margin-top: 3px;
  line-height: 1.5;
}
.controls input[type='number'],
.controls select {
  width: 140px;
  padding: 9px 11px;
}
.controls [role='switch'] {
  appearance: none;
  display: flex;
  align-items: center;
  width: 44px;
  height: 26px;
  padding: 3px;
  border-radius: 20px;
  background: var(--sub);
  cursor: pointer;
}
.controls [role='switch']::after {
  content: '';
  height: 18px;
  width: 18px;
  border-radius: 50%;
  background: var(--bg);
  transition: transform 0.16s;
}
.controls [role='switch']:checked {
  background: var(--accent);
}
.controls [role='switch']:checked::after {
  transform: translateX(18px);
}
.revert {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  color: var(--accent);
}
.revert:disabled {
  opacity: 0.22;
}
.savebar {
  position: sticky;
  bottom: 16px;
  z-index: 3;
  background: var(--nav);
  border-color: color-mix(in srgb, var(--accent) 25%, var(--line));
  box-shadow: 0 10px 24px #0003;
  padding: 12px 16px;
}
.savebar.playerOpen {
  bottom: 112px;
}
@media (max-width: 900px) {
  .savebar {
    bottom: calc(86px + env(safe-area-inset-bottom));
  }
  .savebar.playerOpen {
    bottom: calc(162px + env(safe-area-inset-bottom));
  }
}
.savebar strong {
  margin-right: auto;
  font-size: 0.88rem;
}
.setting small.danger,
[aria-invalid='true'] {
  color: var(--danger);
  border-color: var(--danger);
}
@media (max-width: 650px) {
  .groupcard {
    padding: 16px 16px 4px;
  }
  .query {
    flex-basis: 100%;
  }
  .levels button,
  .chip {
    font-size: 0.78rem;
    padding: 8px;
  }
  .setting {
    grid-template-columns: 1fr;
  }
  .controls {
    justify-content: space-between;
  }
  .savebar {
    padding: 8px 10px;
    gap: 4px;
  }
  .savebar strong {
    font-size: 0.79rem;
  }
  .savebar .btn {
    padding: 8px 12px;
  }
  .savebar .btn svg {
    display: none;
  }
}
</style>

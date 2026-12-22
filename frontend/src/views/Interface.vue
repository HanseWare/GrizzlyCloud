<script setup lang="ts">
import { ref, watch, computed, nextTick } from 'vue'
import { useI18n } from 'vue-i18n'
import { Moon, Sun, Download, Upload, Undo2, Check, ArrowRight } from 'lucide-vue-next'
import { useAppearance } from '../appearance'
import VersionPreferences from '../components/VersionPreferences.vue'
import Button from '../components/ui/button/Button.vue'
import {
  defaults,
  exportInterface,
  filename,
  inspectInterface,
  type Appearance,
} from '../interface-file'

const prefs = useAppearance()
const { locale, t } = useI18n({ useScope: 'global' })
const de = computed(() => locale.value === 'de')
const motion = ref(localStorage.getItem('reduceMotion') === 'true')
watch(motion, (v) => {
  localStorage.setItem('reduceMotion', String(v))
  document.documentElement.dataset.reduce = v ? 'yes' : 'no'
})
const view = ref<Appearance['mediaView']>(
  localStorage.getItem('mediaList') === 'true' ? 'list' : 'grid',
)
watch(view, (v) => localStorage.setItem('mediaList', String(v === 'list')))
const splitModelContent = ref(localStorage.getItem('splitModelContent') !== 'false')
const confirmAudioPlayerClose = ref(localStorage.getItem('confirmAudioPlayerClose') === 'true')
watch(splitModelContent, (v) => localStorage.setItem('splitModelContent', String(v)))
watch(confirmAudioPlayerClose, (v) => localStorage.setItem('confirmAudioPlayerClose', String(v)))
const current = computed<Appearance>(() => ({
  theme: prefs.dark ? 'dark' : 'light',
  language: de.value ? 'de' : 'en',
  reduceMotion: motion.value,
  mediaView: view.value,
  splitModelContent: splitModelContent.value,
  confirmAudioPlayerClose: confirmAudioPlayerClose.value,
}))
const picker = ref<HTMLInputElement>()
const review = ref<HTMLElement>()
const draft = ref<{ source: 'file' | 'reset'; values: Appearance }>()
const reading = ref(false)
const error = ref(false)
const applied = ref(false)
const labels = computed(() => ({
  language: de.value ? 'Sprache' : 'Language',
  theme: de.value ? 'Farbschema' : 'Theme',
  reduceMotion: de.value ? 'Animationen reduzieren' : 'Reduce motion',
  splitModelContent: de.value
    ? 'Verknüpften Titel neben dem Tag-Modell anzeigen'
    : 'Show linked title next to tag model',
  confirmAudioPlayerClose: de.value
    ? 'Vor dem Schließen bei laufender Wiedergabe fragen'
    : 'Ask before closing during playback',
  mediaView: de.value ? 'Ansicht der Mediathek' : 'Library view',
}))
function describe(p: Appearance) {
  return {
    language: p.language === 'de' ? 'Deutsch' : 'English',
    theme: t(p.theme),
    splitModelContent: t(p.splitModelContent ? 'on' : 'off'),
    confirmAudioPlayerClose: t(p.confirmAudioPlayerClose ? 'on' : 'off'),
    reduceMotion: p.reduceMotion ? (de.value ? 'Ein' : 'On') : de.value ? 'Aus' : 'Off',
    mediaView:
      p.mediaView === 'grid' ? (de.value ? 'Raster' : 'Grid') : de.value ? 'Liste' : 'List',
  }
}
function download() {
  const blob = new Blob([exportInterface(current.value)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
async function preview(file?: File) {
  if (reading.value) return
  draft.value = undefined
  error.value = applied.value = false
  reading.value = true
  try {
    draft.value = file
      ? { source: 'file', values: await inspectInterface(file) }
      : { source: 'reset', values: defaults }
    await nextTick()
    review.value?.focus()
  } catch {
    error.value = true
  } finally {
    reading.value = false
  }
}
function selectFile() {
  const input = picker.value
  const file = input?.files?.[0]
  if (!file || !input) return
  input.value = ''
  void preview(file)
}
function apply() {
  if (!draft.value) return
  const values = draft.value.values
  prefs.dark = values.theme === 'dark'
  locale.value = values.language
  motion.value = values.reduceMotion
  view.value = values.mediaView
  splitModelContent.value = values.splitModelContent
  confirmAudioPlayerClose.value = values.confirmAudioPlayerClose
  draft.value = undefined
  applied.value = true
}
</script>
<template>
  <header>
    <h1>{{ t('bcUI') }}</h1>
  </header>
  <div class="bc-stack">
    <section class="panel">
      <h2>{{ de ? 'Dieser Browser' : 'This browser' }}</h2>
      <p>
        {{
          de
            ? 'Diese Einstellungen gelten für die Oberfläche auf diesem Gerät.'
            : 'These settings apply to the interface on this device.'
        }}
      </p>
      <label class="bc-line"
        >{{ labels.language
        }}<select style="width: auto" v-model="locale">
          <option value="de">Deutsch</option>
          <option value="en">English</option>
        </select></label
      >
      <div class="bc-line">
        <b>{{ labels.theme }}</b><button class="bc-fields" @click="prefs.dark = !prefs.dark">
          <Moon v-if="prefs.dark" /><Sun v-else />{{ prefs.dark ? t('dark') : t('light') }}
        </button>
      </div>
      <label class="bc-line"
        >{{ labels.reduceMotion }}<input type="checkbox" v-model="motion"
      /></label>
      <label class="bc-line"
        >{{ labels.mediaView }}
        <select v-model="view" style="width: auto">
          <option value="grid">{{ de ? 'Raster' : 'Grid' }}</option>
          <option value="list">{{ de ? 'Liste' : 'List' }}</option>
        </select>
      </label>
      <label class="bc-line"
        >{{ labels.splitModelContent }}<input type="checkbox" v-model="splitModelContent"
      /></label>
      <label class="bc-line"
        >{{ labels.confirmAudioPlayerClose
        }}<input type="checkbox" v-model="confirmAudioPlayerClose"
      /></label>
      <RouterLink to="/notifications" class="bc-line accent">{{ t('bcAlerts') }} →</RouterLink>
    </section>
    <section class="panel">
      <h2>{{ de ? 'Einstellungen übertragen' : 'Transfer settings' }}</h2>
      <p>
        {{
          de
            ? 'Die JSON-Datei enthält nur diese sechs Einstellungen. Sie bleibt auf deinem Gerät.'
            : 'The JSON file includes only these six preferences. It stays on your device.'
        }}
      </p>
      <div class="bc-fields actions">
        <Button variant="outline" @click="download"
          ><Download />{{ de ? 'Einstellungen exportieren' : 'Export settings' }}</Button
        >
        <input
          ref="picker"
          id="interface-file"
          type="file"
          accept=".json,application/json"
          hidden
          @change="selectFile"
        />
        <Button variant="outline" :disabled="reading" @click="picker?.click()"
          ><Upload />{{ de ? 'Einstellungen importieren' : 'Import settings' }}</Button
        >
        <Button variant="ghost" :disabled="reading" @click="preview()"
          ><Undo2 />{{ de ? 'Oberfläche zurücksetzen' : 'Reset interface' }}</Button
        >
      </div>
      <p v-if="error" class="bc-error" role="alert">
        {{
          de
            ? 'Ungültige Einstellungsdatei. Bitte wähle eine GrizzlyCloud-JSON-Datei bis 4 KiB.'
            : 'Invalid settings file. Choose a GrizzlyCloud JSON file up to 4 KiB.'
        }}
      </p>
      <p v-if="applied" class="success" role="status">
        <Check />{{ de ? 'Einstellungen übernommen.' : 'Settings applied.' }}
      </p>
      <section
        v-if="draft"
        ref="review"
        tabindex="-1"
        class="preview"
        aria-labelledby="interface-preview"
        @keydown.esc="draft = undefined"
      >
        <h3 id="interface-preview">{{ de ? 'Vorschau' : 'Preview' }}</h3>
        <p>
          {{
            draft.source === 'reset'
              ? de
                ? 'Mit Übernehmen stellst du die Standardwerte für diesen Browser wieder her.'
                : 'Apply to restore the default settings for this browser.'
              : de
                ? 'Prüfe die Änderungen vor dem Import.'
                : 'Review the changes before importing.'
          }}
        </p>
        <dl>
          <div class="bc-line" v-for="(label, key) in labels" :key="key">
            <dt>{{ label }}</dt>
            <dd>
              <template v-if="current[key] !== draft.values[key]">
                <span>{{ describe(current)[key] }}</span><ArrowRight aria-hidden="true" />
              </template>
              <strong :class="{ accent: current[key] !== draft.values[key] }">{{
                describe(draft.values)[key]
              }}</strong>
            </dd>
          </div>
        </dl>
        <div class="bc-fields actions">
          <Button @click="apply"><Check />{{ de ? 'Übernehmen' : 'Apply' }}</Button>
          <Button variant="ghost" @click="draft = undefined">{{
            de ? 'Abbrechen' : 'Cancel'
          }}</Button>
        </div>
      </section>
    </section>
    <VersionPreferences />
  </div>
</template>

<style scoped>
.actions {
  margin: 16px 0 6px;
}
.preview {
  margin-top: 20px;
  padding: 18px;
  border: 1px solid var(--line);
  border-radius: 16px;
  background: var(--field);
}
.preview:focus {
  outline: 1px solid var(--accent);
}
h3 {
  font-weight: 750;
  font-size: 1.12rem;
  margin-bottom: 4px;
}
dd,
.success {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
dd {
  justify-content: flex-end;
}
dd span {
  color: var(--sub);
}
.success {
  color: var(--green);
  margin-top: 12px;
}
@media (max-width: 550px) {
  .preview .bc-line {
    align-items: flex-start;
    flex-direction: column;
    gap: 4px;
  }
  .actions :deep(button) {
    width: 100%;
    white-space: normal;
  }
}
</style>

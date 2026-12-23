<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  ArchiveRestore,
  Download,
  FileArchive,
  FolderOpen,
  Check,
  Loader2,
  ScanSearch,
} from 'lucide-vue-next'
import { api, multipart, type Report } from '../api'
import { useLibrary } from '../store'
import { size } from '../format'
import Button from '../components/ui/button/Button.vue'
import LibraryCheck from '../components/LibraryCheck.vue'
import ImportArtwork from '../components/ImportArtwork.vue'
import SectionHead from '../components/SectionHead.vue'
const { t, locale } = useI18n()
const conflictDE: Record<string, string> = {
  'existing assignment kept': 'Bestehende Tag-Zuordnung beibehalten',
  'existing tag options kept': 'Bestehende Tag-Optionen beibehalten',
  'existing folder kept': 'Bestehender Ordner beibehalten',
  'existing folder assignment kept': 'Bestehende Ordnerzuordnung beibehalten',
  'existing title kept': 'Bestehender Titel beibehalten',
  'title details skipped': 'Titeldetails übersprungen',
  'cover skipped': 'Cover übersprungen',
  'tag picture skipped': 'Tag-Bild übersprungen',
  'figure model skipped': 'Figurenmodell übersprungen',
  'existing figure kept': 'Bestehende Figur beibehalten',
  'existing figure picture kept': 'Bestehendes Figurenbild beibehalten',
  'local figure picture unavailable': 'Lokales Figurenbild nicht verfügbar',
  'invalid figure picture skipped': 'Ungültiges Figurenbild übersprungen',
  'existing figure override kept': 'Bestehende Figurenanpassung beibehalten',
  'existing figure link kept': 'Bestehende Figurenverknüpfung beibehalten',
  'figure link target missing from archive': 'Ziel der Figurenverknüpfung fehlt im Archiv',
}
function note(entry: string) {
  if (locale.value !== 'de') return entry
  const start = entry.lastIndexOf(': ') + 2
  const reason = entry.slice(start)
  if (Object.hasOwn(conflictDE, reason)) return entry.slice(0, start) + conflictDE[reason]
  return entry
    .replace(
      'Multiple library paths for one title, first location kept',
      'Ein Titel liegt mehrfach vor. Der erste Speicherort bleibt erhalten.',
    )
    .replace(
      'Unsupported folder name or depth, title imported without a folder',
      'Ordnername oder Tiefe nicht unterstützt. Der Titel bleibt ohne Ordner.',
    )
    .replace('possible legacy duplicate', 'Mögliches Duplikat')
    .replace(
      'source unavailable, no external request made',
      'Quelle nicht verfügbar. Es wurde keine externe Anfrage gesendet.',
    )
}
const library = useLibrary()
const mode = ref('restore')
const file = ref<File>()
const input = ref<HTMLInputElement>()
const report = ref<Report>()
const done = ref(false)
const busy = ref(false)
const error = ref(false)
function reset(nextMode: string) {
  mode.value = nextMode
  report.value = undefined
  done.value = false
  file.value = undefined
  error.value = false
  if (input.value) input.value.value = ''
}
function choose(files?: FileList | null) {
  const candidate = files?.[0]
  if (!candidate || busy.value) return
  const valid =
    files.length === 1 &&
    candidate.size <= 4 * 1024 ** 3 &&
    candidate.name.toLowerCase().endsWith('.zip')
  reset(mode.value)
  if (valid) file.value = candidate
  else error.value = true
}
async function submit(preview: boolean) {
  if (!file.value || busy.value || (!preview && (!report.value || done.value))) return
  busy.value = true
  error.value = false
  try {
    const path = mode.value === 'restore' ? '/restore' : '/import/teddycloud'
    report.value = await api<Report>(path + '?preview=' + preview, 'POST', multipart(file.value))
    if (!preview) {
      done.value = true
      await library.refresh()
    }
  } catch {
    error.value = true
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <header>
    <h1>{{ t('backup') }}</h1>
  </header>
  <div class="sections">
    <section class="panel">
      <SectionHead :title="t('exportLibrary')" />
      <div class="row backup-export">
        <span class="tile"><FileArchive /></span>
        <div class="grow">
          <p>{{ t('backupHint') }}</p>
          <p>{{ t('excluded') }}</p>
        </div>
        <a class="btn primary inline-flex items-center gap-2 rounded-xl" href="/api/backup" download
          ><Download />{{ t('downloadZip') }}</a
        >
      </div>
    </section>
    <section class="panel">
      <SectionHead :title="t('importLibrary')" />
      <fieldset :disabled="busy" class="fields">
        <div class="segment">
          <button
            v-for="name in ['restore', 'teddy']"
            :aria-pressed="mode === name"
            @click="reset(name)"
          >
            {{ t(name) }}
          </button>
        </div>
        <p>{{ t(mode === 'restore' ? 'restoreHint' : 'teddyHint') }}</p>
        <button
          class="drop"
          @click="input?.click()"
          @dragover.prevent
          @drop.prevent="choose($event.dataTransfer?.files)"
        >
          <FileArchive v-if="file" class="accent" /><FolderOpen v-else class="accent" />
          <strong>{{ file?.name || t('selectArchive') }}</strong>
          <small v-if="file">{{ size(file.size) }}</small>
          <small>{{ t('archiveLimit') }}</small>
        </button>
        <input ref="input" type="file" hidden accept=".zip" @change="choose(input?.files)" />
        <p class="alert" role="alert" v-if="error">{{ t('archiveError') }}</p>
        <div v-if="report" class="report">
          <h3>{{ t(done ? 'imported' : 'previewArchive') }}</h3>
          <dl class="facts">
            <div v-for="key in ['media', 'tags', 'images', 'figures'] as const">
              <dt>{{ t(key) }}</dt>
              <dd>{{ report[key] }}</dd>
            </div>
            <div v-if="report.folders">
              <dt>{{ t('archiveFolders') }}</dt>
              <dd>{{ report.folders }}</dd>
            </div>
            <div v-if="report.placements">
              <dt>{{ t('archivePlacements') }}</dt>
              <dd>{{ report.placements }}</dd>
            </div>
          </dl>
          <template v-for="key in ['conflicts', 'warnings'] as const">
            <details v-if="report[key].length">
              <summary>{{ t(key) }} · {{ report[key].length }}</summary>
              <ul class="scroll-list">
                <li v-for="entry in report[key]" class="wrap-anywhere">{{ note(entry) }}</li>
              </ul>
            </details>
          </template>
        </div>
        <p v-if="busy" role="status" class="inline-actions">
          <Loader2 class="animate-spin" />{{ t('working') }}
        </p>
        <Button v-else-if="!report" :disabled="!file" @click="submit(true)"
          ><ScanSearch />{{ t('inspect') }}</Button
        >
        <template v-else-if="!done">
          <p>{{ t('mergeHint') }}</p>
          <Button
            :disabled="
              !report.media &&
              !report.tags &&
              !report.figures &&
              !report.folders &&
              !report.placements
            "
            @click="submit(false)"
            ><ArchiveRestore />{{ t('confirmImport') }}</Button
          >
        </template>
        <template v-else>
          <ImportArtwork v-if="mode === 'teddy'" />
          <Button variant="outline" @click="reset(mode)"><Check />{{ t('finish') }}</Button>
        </template>
      </fieldset>
    </section>
    <LibraryCheck :key="Number(done)" />
  </div>
</template>

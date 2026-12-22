<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ArrowRight, CheckCircle2, Loader2, ScanSearch, TriangleAlert } from 'lucide-vue-next'
import { api } from '../api'
import { useInterface, useLibrary } from '../store'
import SectionHead from './SectionHead.vue'
import Button from './ui/button/Button.vue'
type Issue = { kind: string; media_id?: string; ruid?: string; chapter?: number; block?: number }
type Check = {
  media: number
  tags: number
  images: number
  issues: Issue[]
  checks?: {
    pages: number
    sources: number
    positions: number
    full_taf_validation: boolean
    tap_taf_validation: boolean
    track_pos_taf_validation: boolean
  }
}
const library = useLibrary()
const ui = useInterface()
const busy = ref(false)
const failed = ref(false)
const result = ref<Check>()
const { t, locale } = useI18n()
const options = ref({
  full_taf_validation: true,
  tap_taf_validation: true,
  track_pos_taf_validation: true,
})
const labels: Record<string, [string, string]> = {
  full_taf_validation: [
    'TAF vollständig prüfen, einschließlich Ogg-Seiten und Prüfsummen',
    'Check full TAFs, including Ogg pages and checksums',
  ],
  tap_taf_validation: [
    'Quellen von Playlists und Hörbüchern prüfen',
    'Check playlist and audiobook sources',
  ],
  track_pos_taf_validation: ['Kapitelpositionen streng prüfen', 'Check chapter positions strictly'],
  pages: ['Gültige Ogg-Seiten', 'Verified Ogg pages'],
  sources: ['Quellen', 'Sources'],
  positions: ['Positionen', 'Positions'],
  chapter: ['Kapitel', 'Chapter'],
  block: ['Block', 'Block'],
  payload_invalid: ['TAF-Prüfsumme stimmt nicht', 'TAF checksum mismatch'],
  ogg_no_eos: ['Ogg-Endkennzeichen fehlt', 'Missing Ogg end marker'],
  eosHint: [
    'Prüfsummen und Paketgrenzen sind gültig. Prüfe das Titelende beim Abspielen. Die Zuordnung bleibt gültig.',
    'Checksums and packet boundaries are valid. Listen to the end of the title. Its assignment remains valid.',
  ],
  ogg_invalid: ['Ungültige Ogg-Seitenfolge', 'Invalid Ogg page sequence'],
  ogg_crc_invalid: ['Prüfsumme der Ogg-Seite stimmt nicht', 'Ogg page checksum mismatch'],
  track_position_invalid: ['Ungültige Kapitelposition', 'Invalid chapter position'],
  playlist_source_missing: ['Playlist-Quelle fehlt', 'Playlist source missing'],
  playlist_source_invalid: [
    'Playlist-Quelle beschädigt oder selbstreferenziell',
    'Damaged or self-referencing playlist source',
  ],
  playlist_limit: ['Mehr als 99 Playlist-Einträge', 'More than 99 playlist entries'],
  metadata_orphan: ['Metadaten ohne Titel', 'Metadata without a library item'],
  restore: [
    'Prüfe das Original und stelle eine gültige Kopie aus einer Sicherung wieder her.',
    'Check the original and restore a valid copy from a backup.',
  ],
  rebuild: [
    'Ersetze das betroffene Kapitel in einer neuen Zusammenstellung.',
    'Replace the affected chapter in a new collection.',
  ],
  newMix: ['Zusammenstellung bearbeiten', 'Revise collection'],
  tag: ['Tag-Zuordnung prüfen', 'Review tag assignment'],
  metadata: ['Titel bearbeiten', 'Edit media'],
  collision: [
    'Vergleiche die Titel und konvertiere bei Bedarf einen davon erneut.',
    'Compare titles and re-encode one if necessary.',
  ],
  review: [
    'Prüfe die Verknüpfung oder ersetze das Bild.',
    'Review the assignment or replace the picture.',
  ],
  inspect: ['Vergleiche den Eintrag mit einer Sicherung.', 'Compare the record with a backup.'],
}
const text = (key: string) => labels[key]?.[locale.value === 'de' ? 0 : 1] ?? t('issue.' + key)
async function inspect() {
  if (busy.value) return
  busy.value = true
  result.value = undefined
  failed.value = false
  try {
    const query = new URLSearchParams()
    for (const [key, active] of Object.entries(options.value)) if (active) query.set(key, 'true')
    result.value = await api<Check>('/library/check?' + query, 'POST')
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
function name(issue: Issue) {
  if (issue.ruid) {
    const tag = library.tags.get(issue.ruid)
    return [tag?.name, tag?.uid || issue.ruid].filter(Boolean).join(' · ')
  }
  if (issue.media_id) return library.indexed.get(issue.media_id)?.title || issue.media_id
  return t('media')
}
function action(issue: Issue) {
  if (issue.ruid && library.tags.has(issue.ruid)) return 'tag'
  const id = issue.media_id
  if (!id || !library.details[id] || !library.indexed.has(id)) return ''
  if (issue.kind.startsWith('playlist_')) return 'newMix'
  if (issue.kind === 'cover_invalid') return 'metadata'
  return ''
}
function edit(issue: Issue) {
  const tag = library.tags.get(issue.ruid || '')
  const media = library.indexed.get(issue.media_id || '')
  if (tag) ui.show({ type: 'tag', tag })
  else if (media && action(issue) === 'newMix') ui.show({ type: 'mix', media })
  else if (media) ui.show({ type: 'media', media })
}
function hint(issue: Issue) {
  if (issue.kind === 'ogg_no_eos') return text('eosHint')
  if (issue.kind.startsWith('playlist_')) return text('rebuild')
  if (issue.kind === 'audio_id_collision') return text('collision')
  if (issue.ruid || issue.kind === 'cover_invalid') return text('review')
  if (issue.kind.startsWith('metadata_')) return text('inspect')
  return text('restore')
}
</script>
<template>
  <section class="panel">
    <SectionHead :title="t('integrity')" />
    <p>{{ t('integrityHint') }}</p>
    <fieldset class="mt-4 grid gap-2" :disabled="busy">
      <label v-for="(_, key) in options" :key="key" class="toggle">
        <input type="checkbox" v-model="options[key]" />{{ text(key) }}
      </label>
    </fieldset>
    <Button class="mt-4" variant="outline" @click="inspect" :disabled="busy">
      <Loader2 v-if="busy" class="animate-spin" /><ScanSearch v-else />{{
        t(busy ? 'working' : 'checkLibrary')
      }}
    </Button>
    <p v-if="failed" class="alert" role="alert">{{ t('loadError') }}</p>
    <template v-if="result">
      <dl class="facts">
        <div v-for="key in ['media', 'tags', 'images'] as const" :key="key">
          <dt>{{ t(key) }}</dt>
          <dd>{{ result[key] }}</dd>
        </div>
        <div v-if="result.checks?.full_taf_validation">
          <dt>{{ text('pages') }}</dt>
          <dd>{{ result.checks.pages }}</dd>
        </div>
        <div v-if="result.checks?.tap_taf_validation">
          <dt>{{ text('sources') }}</dt>
          <dd>{{ result.checks.sources }}</dd>
        </div>
        <div v-if="result.checks?.track_pos_taf_validation">
          <dt>{{ text('positions') }}</dt>
          <dd>{{ result.checks.positions }}</dd>
        </div>
      </dl>
      <div role="status" class="inline-actions">
        <template v-if="result.issues.length"
          ><TriangleAlert class="danger" />{{ t('warnings') }} ·
          {{ result.issues.length }}</template
        >
        <template v-else><CheckCircle2 class="accent" />{{ t('noIssues') }}</template>
      </div>
      <div v-if="result.issues.length" class="scroll-list mt-4">
        <article class="py-2" v-for="(issue, index) in result.issues" :key="index">
          <RouterLink
            class="row pick"
            :to="{
              path: issue.ruid ? '/tags' : '/media',
              query: { q: issue.ruid || issue.media_id || undefined },
            }"
          >
            <div class="grow min-w-0">
              <strong>{{ text(issue.kind) }}</strong>
              <p>
                {{ name(issue) }}
                <span v-if="issue.chapter"> · {{ text('chapter') }} {{ issue.chapter }}</span
                ><span v-if="issue.block !== undefined">
                  · {{ text('block') }} {{ issue.block }}</span
                >
              </p>
            </div>
            <small>{{ t(issue.ruid ? 'tags' : 'media') }}</small><ArrowRight />
          </RouterLink>
          <p>{{ hint(issue) }}</p>
          <button v-if="action(issue)" class="text-action" @click="edit(issue)">
            {{ text(action(issue)) }} <ArrowRight />
          </button>
        </article>
      </div>
    </template>
  </section>
</template>
<style scoped>
article {
  overflow-wrap: anywhere;
  border-top: 1px solid var(--line);
}
</style>

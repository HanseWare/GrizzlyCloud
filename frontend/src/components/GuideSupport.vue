<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ArrowUpRight, Download, RefreshCw } from 'lucide-vue-next'
import { api, type Diagnostics } from '../api'
import { supportSummary, references, type SupportTopic } from '../guide'
import Button from './ui/button/Button.vue'
const { locale, t } = useI18n()
const tr = (de: string, en: string) => (locale.value === 'de' ? de : en)
const topic = ref<SupportTopic>('connection')
const diagnostics = ref<Diagnostics | null>(null)
const busy = ref(false)
const failed = ref(false)
const preview = computed(() => supportSummary(topic.value, diagnostics.value))
const query = ref('')
const questions = computed(() =>
  [
    [
      tr('Warum bleibt eine vorbereitete Box offline?', 'Why is a prepared speaker still offline?'),
      tr(
        'Prüfe, ob der Geräteport aktiv ist und die TLS-Anmeldung gelingt. Das Profil allein startet keinen Gerätezugang. Vergleiche abgelehnte und erfolgreiche Anmeldungen in den Statistiken.',
        'Check whether the device listener is active and TLS authentication succeeds. Preparing a profile does not start a listener. Compare rejected and successful connections in statistics.',
      ),
      'statistics',
      'bcStats',
    ],
    [
      tr('Warum startet die Figur keinen Titel?', 'Why does a figure fail to play?'),
      tr(
        'Teste den Titel im Audioplayer. Prüfe dann, ob die Box den Tag erkennt und ob ihm der richtige Titel zugeordnet ist. Ein Cover allein löst keine Wiedergabe aus.',
        'Test the track in the player. Then check whether the speaker recognises the tag and whether the correct track is assigned. Artwork alone does not trigger playback.',
      ),
      'tags',
      'tags',
    ],
    [
      tr('Warum passt das Cover nicht?', 'Why is the artwork incorrect?'),
      tr(
        'Mehrere Ausgaben können dieselbe Audio-ID verwenden. Suche das passende Modell und verknüpfe es manuell mit dem Tag. Eigene Bilder haben Vorrang.',
        'Several editions can share an audio ID. Find the right model and link it to the tag manually. Personal artwork takes priority.',
      ),
      'catalog',
      'catalog',
    ],
    [
      tr('Wie nutze ich Cover offline?', 'How do I use covers offline?'),
      tr(
        'Lade eigene Bilder hoch oder aktiviere Online-Cover und starte den Vorabruf. Schalte Online-Cover anschließend aus, um nur gespeicherte Bilder anzuzeigen.',
        'Upload personal artwork or enable online covers and run a preload. Then turn online covers off to display saved images only.',
      ),
      'catalog',
      'catalog',
    ],
    [
      tr('Wie mache ich Änderungen rückgängig?', 'How do I undo changes?'),
      tr(
        'Unter Eigene Modelle kannst du einen früheren lokalen Stand wiederherstellen. Vor dem Ersetzen wird der aktuelle Stand gesichert. Für einen Umzug brauchst du eine vollständige Sicherung.',
        'Use Custom models to restore a previous local version. The current version is saved before replacement. Use a full backup when moving to another installation.',
      ),
      'models',
      'models',
    ],
    [
      tr('Wo sehe ich neue Ereignisse?', 'Where can I see recent events?'),
      tr(
        'Öffne das RTNL-Protokoll und grenze die Ansicht ein. Prüfe vor dem Teilen eines Exports jedes Feld auf personenbezogene Daten.',
        'Open the RTNL log and narrow the results. Review every field for personal data before sharing an export.',
      ),
      'rtnl',
      'bcLog',
    ],
  ].filter(([title, answer]) =>
    (title + ' ' + answer).toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase()),
  ),
)
async function load() {
  busy.value = true
  failed.value = false
  diagnostics.value = null
  try {
    diagnostics.value = await api<Diagnostics>('/device/diagnostics')
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
function download() {
  const blob = new Blob([preview.value], { type: 'text/plain;charset=utf-8' })
  const link = document.createElement('a')
  link.download = 'grizzlycloud-support.txt'
  link.href = URL.createObjectURL(blob)
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
</script>
<template>
  <div class="bc-cols">
    <section class="panel">
      <h2>{{ tr('Häufige Fragen', 'Frequently asked questions') }}</h2>
      <label
        >{{ tr('Fragen durchsuchen', 'Search questions')
        }}<input type="search" v-model="query" maxlength="100"
      /></label>
      <details v-for="[title, answer, path, key] in questions" :key="title">
        <summary>{{ title }}</summary>
        <p>{{ answer }}</p>
        <RouterLink class="accent" :to="'/' + path">{{ t(key) }}</RouterLink>
      </details>
      <p v-if="!questions.length">{{ t('noResults') }}</p>
      <a class="bc-line" :href="references.faq" target="_blank" rel="noopener noreferrer"
        >RevvoX · FAQ<ArrowUpRight
      /></a>
    </section>
    <section class="panel fields">
      <div>
        <h2>{{ tr('Supportanfrage vorbereiten', 'Prepare a support request') }}</h2>
        <p>
          {{
            tr(
              'Prüfe den englischen Entwurf und ergänze die Schritte nach dem Download. Die Vorschau enthält optional lokale Zähler. Es wird nichts versendet.',
              'Review the English draft and add the steps after downloading. The preview can include local counters. Nothing is sent.',
            )
          }}
        </p>
      </div>
      <label
        >{{ tr('Thema', 'Topic')
        }}<select v-model="topic">
          <option value="connection">{{ tr('Verbindung', 'Connection') }}</option>
          <option value="playback">{{ tr('Wiedergabe', 'Playback') }}</option>
          <option value="catalog">{{ t('catalog') }}</option>
          <option value="other">{{ tr('Sonstiges', 'Other') }}</option>
        </select></label
      >
      <div class="bc-fields">
        <Button variant="outline" :disabled="busy" @click="load"
          ><RefreshCw />{{ tr('Lokale Zähler abrufen', 'Read local counters') }}</Button
        >
        <button class="text-action" v-if="diagnostics" @click="diagnostics = null">
          {{ tr('Zähler entfernen', 'Remove counters') }}
        </button>
      </div>
      <p v-if="failed" role="alert" class="alert">{{ t('loadError') }}</p>
      <pre lang="en" aria-live="polite">{{ preview }}</pre>
      <Button :disabled="busy" @click="download"
        ><Download />{{ tr('Entwurf speichern', 'Download draft') }}</Button
      >
      <p>
        {{
          tr(
            'Suche zuerst nach vorhandenen Themen. Beschreibe dein Problem auf Englisch und nenne das betroffene Projekt. Entferne Namen, Adressen, Geräte-IDs und Schlüssel. Teile keine Rohprotokolle, Zertifikate oder Audiodateien.',
            'Search existing topics first. Describe the issue in English and name the affected project. Remove names, addresses, device IDs and keys. Keep raw logs, certificates and audio files private.',
          )
        }}
      </p>
      <a class="bc-line" :href="references.rules" target="_blank" rel="noopener noreferrer"
        >RevvoX · {{ tr('Forenregeln', 'Forum rules') }}<ArrowUpRight
      /></a>
    </section>
  </div>
</template>
<style scoped>
.fields {
  align-content: start;
}
details {
  margin-top: 1rem;
}
pre {
  white-space: pre-wrap;
  background: var(--field);
  border-radius: 12px;
  padding: 14px;
  font-size: 0.84rem;
  line-height: 1.55;
}
</style>

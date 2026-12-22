<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { ArrowLeft, PackagePlus, Puzzle, Trash2, Play, Square, ExternalLink } from 'lucide-vue-next'
import Button from '../components/ui/button/Button.vue'
import Modal from '../components/Modal.vue'
import { api, multipart } from '../api'
import { usePlugins, standaloneDocument, type Extension } from '../plugins'

const store = usePlugins()
const router = useRouter()
const { locale } = useI18n()
const l = (de: string, en: string) => (locale.value === 'de' ? de : en)
const picker = ref<HTMLInputElement>()
const draft = ref<{ file: File; info: Extension }>()
const removal = ref<Extension>()
const busy = ref(false)
const failed = ref(false)
const current = computed(() => store.current)
const html = ref('')
let run = 0
function stop() {
  run++
  html.value = ''
}
watch(() => [current.value?.id, current.value?.enabled].join(':'), stop)
async function perform(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  failed.value = false
  try {
    await fn()
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
function selectFile() {
  const file = picker.value?.files?.[0]
  if (picker.value) picker.value.value = ''
  if (!file) return
  void perform(async () => {
    if (file.size > 8 * 1024 ** 2) throw new Error()
    draft.value = { file, info: await api<Extension>('/plugins', 'POST', multipart(file)) }
  })
}
function install() {
  void perform(async () => {
    if (!draft.value) return
    await api('/plugins?preview=false', 'POST', multipart(draft.value.file))
    draft.value = undefined
    await store.load()
  })
}
function change(entry: Extension, remove = false) {
  void perform(async () => {
    await api(
      '/plugins/' + entry.id,
      remove ? 'DELETE' : 'PUT',
      remove ? undefined : { enabled: !entry.enabled },
    )
    removal.value = undefined
    await store.load()
  })
}
function start(entry: Extension) {
  void perform(async () => {
    const n = ++run
    const doc = await standaloneDocument(entry.id)
    if (run === n && current.value?.enabled) html.value = doc
  })
}
const failure = computed(() =>
  l(
    'Aktion fehlgeschlagen. Prüfe Paket, Größe und doppelte Namen.',
    'Action failed. Check the package, size and duplicate names.',
  ),
)
</script>
<template>
  <header>
    <div>
      <h1>Plugins</h1>
      <p>
        {{ l('Lokale Erweiterungen für deine Mediathek', 'Local extensions for your library') }}
      </p>
    </div>
    <Button v-if="current" variant="outline" @click="router.push('/plugins')"
      ><ArrowLeft />{{ l('Alle Plugins', 'All plugins') }}</Button
    >
    <Button v-else :disabled="busy" @click="picker?.click()"
      ><PackagePlus />{{ l('ZIP auswählen', 'Choose ZIP') }}</Button
    >
    <input ref="picker" hidden type="file" accept=".zip" @change="selectFile" />
  </header>
  <p v-if="failed || store.error" role="alert" class="alert">{{ failure }}</p>
  <div class="sections">
    <article v-if="current" class="panel">
      <div class="section-head wrap">
        <h2 class="inline-actions"><Puzzle />{{ current.pluginName }}</h2>
        <Button v-if="!html" :disabled="busy || !current.enabled" @click="start(current)"
          ><Play />{{ l('Starten', 'Run') }}</Button
        >
      </div>
      <p>{{ current.description }}</p>
      <div v-if="html" class="extension" :class="{ standalone: current.standalone }">
        <Button variant="outline" @click="stop"><Square />{{ l('Beenden', 'Stop') }}</Button>
        <iframe
          :title="current.pluginName"
          sandbox="allow-scripts"
          referrerpolicy="no-referrer"
          :srcdoc="html"
        />
      </div>
    </article>
    <template v-else>
      <article v-for="entry in store.list" :key="entry.id" class="panel">
        <div class="section-head wrap">
          <h2 class="inline-actions"><Puzzle class="accent" />{{ entry.pluginName }}</h2>
          <div class="inline-actions">
            <Button v-if="entry.enabled" @click="router.push('/plugins/' + entry.id)"
              ><Play />{{ l('Öffnen', 'Open') }}</Button
            >
            <Button variant="outline" :disabled="busy" @click="change(entry)">{{
              entry.enabled ? l('Deaktivieren', 'Disable') : l('Aktivieren', 'Enable')
            }}</Button>
            <button
              class="icon danger"
              :aria-label="l('Entfernen', 'Remove') + ' · ' + entry.pluginName"
              @click="removal = entry"
            >
              <Trash2 />
            </button>
          </div>
        </div>
        <p>{{ entry.description }}</p>
        <small>{{
          [entry.author, entry.version, entry.teddyCloudSection].filter(Boolean).join(' · ')
        }}</small>
      </article>
      <article class="panel fields">
        <h2>{{ l('Erweiterung hinzufügen', 'Add an extension') }}</h2>
        <p>
          {{
            l(
              'Ein ZIP mit plugin.json und index.html genügt. Bis zu 8 MiB, nur lokale Inhalte. Neue Plugins sind zunächst deaktiviert.',
              'Choose a ZIP containing plugin.json and index.html. Local assets only, up to 8 MiB. New plugins start disabled.',
            )
          }}
        </p>
        <a
          class="inline-actions accent"
          href="https://github.com/henryk86/TeddyCloudPlugins"
          target="_blank"
          rel="noopener noreferrer"
          ><ExternalLink />{{ l('Community-Verzeichnis', 'Community directory') }}</a
        >
      </article>
    </template>
    <p>
      {{
        l(
          'Starte nur geprüfte Pakete. Plugins laufen in einem separaten Frame ohne Zugriff auf die GrizzlyCloud-API. Erweiterungen mit Serverfunktionen benötigen Anpassungen.',
          'Run trusted packages only. Plugins run in a separate frame without GrizzlyCloud API access. Extensions using server features need adaptation.',
        )
      }}
    </p>
  </div>
  <Modal
    v-if="draft"
    :title="l('Paket prüfen', 'Review package')"
    :busy="busy"
    @close="draft = undefined"
  >
    <div class="fields">
      <h3>{{ draft.info.pluginName }}</h3>
      <p>{{ draft.info.description }}</p>
      <small>{{
        [draft.info.author, draft.info.version, draft.info.teddyCloudSection]
          .filter(Boolean)
          .join(' · ')
      }}</small>
      <code class="break-all">SHA-256 · {{ draft.info.id }}</code>
      <p class="alert" role="alert" v-if="failed">{{ failure }}</p>
      <Button :disabled="busy" @click="install">{{ l('Installieren', 'Install') }}</Button>
    </div>
  </Modal>
  <Modal
    v-if="removal"
    :title="l('Plugin entfernen?', 'Remove plugin?')"
    :busy="busy"
    @close="removal = undefined"
  >
    <div class="fields">
      <strong>{{ removal.pluginName }}</strong>
      <Button variant="outline" :disabled="busy" @click="change(removal!, true)">{{
        l('Entfernen', 'Remove')
      }}</Button>
    </div>
  </Modal>
</template>
<style scoped>
article {
  overflow-wrap: anywhere;
}
.extension {
  display: grid;
  gap: 12px;
  justify-items: end;
  margin-top: 1rem;
}
.extension.standalone {
  position: fixed;
  inset: 0;
  z-index: 90;
  background: var(--panel);
  padding: 16px;
  margin: 0;
  grid-template-rows: auto 1fr;
}
iframe {
  width: 100%;
  height: 64dvh;
  background: white;
  border-radius: 12px;
  border: 1px solid var(--line);
}
.standalone iframe {
  height: 100%;
}
</style>

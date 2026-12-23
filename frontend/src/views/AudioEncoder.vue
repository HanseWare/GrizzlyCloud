<script setup lang="ts">
import { computed, ref, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { Upload, AudioLines, Download, SlidersHorizontal, X, Play } from 'lucide-vue-next'
import { useTools } from '../locales/tools'
import { useInterface, useLibrary } from '../store'
import { size } from '../format'
import { uploadJob } from '../api'
import Button from '../components/ui/button/Button.vue'
import AudioWorkbench from '../components/AudioWorkbench.vue'
import Jobs from '../components/Jobs.vue'
import EncodingSettings from '../components/EncodingSettings.vue'
import PcmDiagnostics from '../components/PcmDiagnostics.vue'
import { pcmWave, rates, useEncoding } from '../encoding'
const x = useTools()
const e = useEncoding()
const { t } = useI18n()
const ui = useInterface()
const library = useLibrary()
const files = ref<File[]>([])
const input = ref<HTMLInputElement>()
const rate = ref(48000)
const channels = ref(2)
const raw = (file: File) => /\.(pcm|raw)$/i.test(file.name)
const hasRaw = computed(() => files.value.some(raw))
function downloadWave(file: File) {
  error.value = ''
  try {
    const wav = pcmWave(file, rate.value, channels.value)
    const link = document.createElement('a')
    link.href = URL.createObjectURL(wav)
    link.download = wav.name
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(link.href), 10000)
  } catch {
    error.value = e('invalid')
  }
}
const studio = ref(false)
const sending = ref('')
const progress = ref(0)
const error = ref('')
const over = ref(false)
const ids = computed(() => library.jobs.filter((j) => j.kind === 'upload').map((j) => j.id))
const results = computed(() =>
  library.state.media.filter((m) =>
    library.jobs.some((j) => j.media_id === m.id && j.kind === 'upload'),
  ),
)
let controller: AbortController | undefined
function add(list?: FileList | null) {
  over.value = false
  if (sending.value || !list) return
  error.value = ''
  for (const file of Array.from(list)) {
    if (
      !/\.(mp3|wav|flac|ogg|m4a|m4b|opus|taf|pcm|raw)$/i.test(file.name) ||
      !file.size ||
      file.size > 512 * 1024 ** 2
    )
      error.value = t('invalid')
    else files.value.push(file)
  }
  if (input.value) input.value.value = ''
}
async function convert() {
  if (sending.value) return
  error.value = ''
  controller = new AbortController()
  while (files.value.length && !controller.signal.aborted) {
    const first = files.value[0]
    sending.value = first.name
    progress.value = 0
    try {
      const source = raw(first) ? pcmWave(first, rate.value, channels.value) : first
      const job = await uploadJob(source, (n) => (progress.value = n), controller.signal)
      library.received(job)
      files.value.shift()
    } catch (reason) {
      if (!controller.signal.aborted)
        error.value = reason instanceof RangeError ? e('invalid') : t('uploadError')
      break
    }
  }
  sending.value = ''
}
onUnmounted(() => controller?.abort())
</script>
<template>
  <header class="wrap">
    <div>
      <h1>{{ x('encoder') }}</h1>
      <p>{{ x('encodeHint') }}</p>
    </div>
    <RouterLink class="text-action" to="/settings"
      ><SlidersHorizontal />{{ x('settings') }}</RouterLink
    >
  </header>
  <div class="segment mb-5">
    <button :aria-pressed="!studio" @click="studio = false">{{ x('encoder') }}</button><button
      :aria-pressed="studio"
      @click="studio = true"
    >
      {{ x('studio') }}
    </button>
  </div>
  <EncodingSettings v-show="!studio" />
  <AudioWorkbench v-show="studio" :visible="studio" />
  <div v-show="!studio" class="tools-layout">
    <section class="panel fields">
      <div class="section-head">
        <h2>{{ x('inputs') }}</h2>
        <small>{{ size(files.reduce((a, f) => a + f.size, 0)) }}</small>
      </div>
      <button
        class="drop"
        :disabled="!!sending"
        :class="{ dragOver: over }"
        @click="input?.click()"
        @dragover.prevent="over = true"
        @dragleave="over = false"
        @drop.prevent.stop="add($event.dataTransfer?.files)"
      >
        <Upload class="accent" /><strong>{{ x('drag') }}</strong
        ><small>MP3 · WAV · FLAC · M4A · OGG · Opus · TAF · PCM · RAW<br />512 MiB</small>
      </button>
      <input
        type="file"
        hidden
        multiple
        ref="input"
        accept=".mp3,.wav,.flac,.m4a,.m4b,.ogg,.opus,.taf,.pcm,.raw"
        @change="add(input?.files)"
      />
      <fieldset v-if="hasRaw" class="fields" :disabled="!!sending">
        <h3>{{ e('pcm') }}</h3>
        <p>{{ e('hint') }}</p>
        <div class="inline-actions">
          <label
            >{{ e('hz') }}
            <select v-model.number="rate">
              <option v-for="hz in rates" :key="hz" :value="hz">{{ hz }} Hz</option>
            </select>
          </label>
          <label
            >{{ e('channels') }}
            <select v-model.number="channels">
              <option :value="1">Mono</option>
              <option :value="2">Stereo</option>
            </select>
          </label>
        </div>
        <PcmDiagnostics
          v-if="!studio"
          :files="files.filter(raw)"
          :rate="rate"
          :channels="channels"
        />
      </fieldset>
      <div class="scroll-list" v-if="files.length">
        <div class="row py-2" v-for="(file, i) in files">
          <span class="truncate grow">{{ file.name }}</span><small>{{ size(file.size) }}</small>
          <button
            v-if="raw(file)"
            class="icon"
            :title="e('wav')"
            :aria-label="e('wav') + ' · ' + file.name"
            @click="downloadWave(file)"
          >
            <Download />WAV
          </button>
          <button
            class="icon"
            :aria-label="x('remove')"
            :disabled="!!sending"
            @click="files.splice(i, 1)"
          >
            <X />
          </button>
        </div>
      </div>
      <p role="alert" class="alert" v-if="error">{{ error }}</p>
      <template v-if="sending"
        ><progress class="w-full" :value="progress" max="100" /><Button
          variant="outline"
          @click="controller?.abort()"
          >{{ t('cancel') }}</Button
        ></template
      >
      <Button v-else :disabled="!files.length" @click="convert"
        ><AudioLines />{{ x('encode') }}</Button
      >
    </section>
    <section class="panel">
      <h2 class="mb-3">{{ x('jobs') }}</h2>
      <div class="tool-queue"><Jobs :ids="ids" /></div>
    </section>
  </div>
  <section v-if="!studio && results.length" class="panel mt-6">
    <h2 class="mb-3">{{ x('server') }}</h2>
    <div class="row py-2" v-for="media in results" :key="media.id">
      <button class="icon" :aria-label="x('listen')" @click="ui.play(media.id)"><Play /></button>
      <strong class="truncate grow">{{ media.title }}</strong>
      <a :href="'/api/media/' + media.id + '/download'" class="text-action" download
        ><Download />{{ x('download') }}</a
      >
    </div>
  </section>
</template>

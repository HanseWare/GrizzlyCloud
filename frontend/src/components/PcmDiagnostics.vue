<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { inspectPcm } from '../pcm'
import { wave, type Clip } from '../studio'
import Button from './ui/button/Button.vue'

const props = defineProps<{ files?: File[]; clips?: Clip[]; rate: number; channels: number }>()
const { locale } = useI18n()
const de = computed(() => locale.value === 'de')
const selected = ref(0)
const busy = ref(false)
const failed = ref(false)
const result = ref<Awaited<ReturnType<typeof inspectPcm>>>()
const link = ref('')
const logged = ref(false)
let run = 0
let timer: number | undefined
function clear() {
  run++
  window.clearTimeout(timer)
  if (link.value) URL.revokeObjectURL(link.value)
  link.value = ''
  result.value = undefined
  logged.value = false
  failed.value = false
  busy.value = false
}
watch(
  () => [props.rate, props.channels, props.clips, props.files?.[selected.value], selected.value],
  clear,
  { deep: true },
)
watch(
  () => props.files?.length,
  () => {
    selected.value = 0
    clear()
  },
)
onUnmounted(clear)
async function inspect() {
  clear()
  const generation = run
  busy.value = true
  try {
    const raw = props.clips
      ? new Blob([wave(props.clips)]).slice(44, undefined, 'application/octet-stream')
      : props.files?.[selected.value]?.slice(0, undefined, 'application/octet-stream')
    if (!raw) throw new RangeError()
    const info = await inspectPcm(raw, props.rate, props.channels)
    if (generation !== run) return
    result.value = info
    link.value = URL.createObjectURL(raw)
    timer = window.setTimeout(clear, 60000)
  } catch {
    if (generation === run) failed.value = true
  } finally {
    if (generation === run) busy.value = false
  }
}
function log() {
  if (!link.value) return
  console.info('PCM s16le', props.rate, 'Hz', props.channels, 'ch', link.value)
  logged.value = true
}
function db(value: number) {
  return value ? (20 * Math.log10(value)).toFixed(1) + ' dBFS' : '−∞ dBFS'
}
</script>
<template>
  <details @toggle="!($event.target as HTMLDetailsElement).open && clear()">
    <summary>{{ de ? 'PCM-Diagnose' : 'PCM diagnostics' }}</summary>
    <div class="fields">
      <p>
        {{
          de
            ? 'Nur im Browser. Die Messung umfasst bis zu 10 Sekunden. Der Download enthält alle PCM-Daten und läuft nach 60 Sekunden ab.'
            : 'Runs in this browser. The analysis covers up to 10 seconds. The download contains the full PCM and expires after 60 seconds.'
        }}
      </p>
      <label v-if="files && files.length > 1">
        {{ de ? 'Rohdatei' : 'Raw file' }}
        <select v-model.number="selected">
          <option v-for="(file, index) in files" :value="index" :key="index">
            {{ file.name }}
          </option>
        </select>
      </label>
      <div class="inline-actions">
        <Button :disabled="busy" variant="outline" @click="inspect">{{
          de ? 'Pegel messen' : 'Measure levels'
        }}</Button>
        <button v-if="link" class="text-action" type="button" @click="clear">
          {{ de ? 'Verwerfen' : 'Clear' }}
        </button>
      </div>
      <p role="alert" v-if="failed">{{ de ? 'Ungültige PCM-Daten.' : 'Invalid PCM data.' }}</p>
      <template v-if="result && link">
        <small
          >{{ rate }} Hz · {{ channels }} ch · {{ result.examined.toFixed(2) }} /
          {{ result.seconds.toFixed(2) }} s</small
        >
        <dl class="facts">
          <div>
            <dt>{{ de ? 'Spitze' : 'Peak' }}</dt>
            <dd>{{ db(result.peak) }}</dd>
          </div>
          <div>
            <dt>RMS</dt>
            <dd>{{ db(result.rms) }}</dd>
          </div>
          <div>
            <dt>{{ de ? 'Samples am Limit' : 'Full-scale samples' }}</dt>
            <dd>{{ result.fullScale }}</dd>
          </div>
        </dl>
        <div class="inline-actions">
          <a class="text-action" download="audio.pcm" :href="link">{{
            de ? 'PCM herunterladen' : 'Download PCM'
          }}</a>
          <button type="button" class="text-action" @click="log" :disabled="logged">
            {{
              de
                ? 'Lokale URL in der Browserkonsole anzeigen'
                : 'Print local URL in browser console'
            }}
          </button>
        </div>
      </template>
    </div>
  </details>
</template>

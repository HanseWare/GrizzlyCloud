<script setup lang="ts">
import { computed, ref, onUnmounted, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  FileAudio,
  Mic,
  Square,
  ArrowUp,
  ArrowDown,
  Trash2,
  Copy,
  Play,
  Download,
  Save,
  Plus,
  AudioLines,
} from 'lucide-vue-next'
import { useTools } from '../locales/tools'
import { useInterface, useLibrary } from '../store'
import { api, multipart, type Job } from '../api'
import { formatTime } from '../model'
import { wave, waveform, rate, limit, validClip, type Clip } from '../studio'
import Button from './ui/button/Button.vue'
import Jobs from './Jobs.vue'
import PcmDiagnostics from './PcmDiagnostics.vue'
const props = defineProps<{ visible: boolean }>()
const x = useTools()
const { t } = useI18n()
const library = useLibrary()
const ui = useInterface()
const clips = ref<Clip[]>([])
const title = ref(x('untitled'))
const selected = ref('')
const recording = ref(false)
const source = ref<HTMLInputElement>()
const busy = ref(false)
const error = ref('')
const seconds = ref(0)
const preview = ref('')
const player = ref<HTMLAudioElement>()
const jobs = ref<string[]>([])
const dirty = ref(false)
const raw = computed(() => clips.value.reduce((sum, c) => sum + c.left.length / rate, 0))
const valid = computed(() => clips.value.length > 0 && clips.value.every(validClip))
const total = computed(() => clips.value.reduce((sum, c) => sum + c.to - c.from, 0))
watch(
  () => props.visible,
  (value) => {
    if (!value) {
      stop()
      player.value?.pause()
    }
  },
)
let recorder: MediaRecorder | undefined
let timer: number | undefined
let serial = 0
let saving = ''
let trim: 'from' | 'to' | undefined
function drag(clip: Clip, event: PointerEvent) {
  if (busy.value || recording.value) return
  const target = event.currentTarget as HTMLElement
  const bounds = target.getBoundingClientRect()
  const length = clip.left.length / rate
  const value =
    Math.round(
      Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)) * length * 1000,
    ) / 1000
  if (event.type === 'pointerdown') {
    target.setPointerCapture(event.pointerId)
    trim = Math.abs(value - clip.from) < Math.abs(value - clip.to) ? 'from' : 'to'
  }
  if (!target.hasPointerCapture(event.pointerId)) return
  if (trim === 'from') clip.from = Math.max(0, Math.min(clip.to - 0.001, value))
  if (trim === 'to')
    clip.to = Math.min(Math.floor(length * 1000) / 1000, Math.max(clip.from + 0.001, value))
}
let disposed = false
function clearPreview() {
  if (preview.value) URL.revokeObjectURL(preview.value)
  preview.value = ''
}
watch(
  clips,
  () => {
    clearPreview()
    dirty.value = !!clips.value.length
    saving = ''
  },
  { deep: true },
)
watch(title, () => {
  saving = ''
  dirty.value = !!clips.value.length
})
watch(
  () => library.jobs,
  (rows) => {
    if (saving && rows.find((j) => j.id === saving)?.status === 'completed') {
      dirty.value = false
      saving = ''
    }
  },
)
function pauseOther() {
  if (ui.radio) ui.endRadio()
  if (ui.current && ui.playing) ui.play(ui.current)
}
watch(
  () => ui.playing,
  (v) => {
    if (v) player.value?.pause()
  },
)
async function add(blob: Blob, name: string) {
  if (blob.size > 64 * 1024 ** 2) {
    error.value = x('tooLong')
    return
  }
  busy.value = true
  error.value = ''
  try {
    const file = /\.taf$/i.test(name) ? blob.slice(4096, undefined, 'audio/ogg') : blob
    const decoder = new OfflineAudioContext(2, 1, rate)
    const audio = await decoder.decodeAudioData(await file.arrayBuffer())
    if (disposed) return
    if (raw.value + audio.duration > limit) {
      error.value = x('tooLong')
      return
    }
    const left = audio.getChannelData(0)
    const right = audio.numberOfChannels > 1 ? audio.getChannelData(1) : left
    clips.value.push({
      id: ++serial,
      name,
      left,
      right,
      from: 0,
      to: Math.floor(audio.duration * 1000) / 1000,
      gain: 100,
      fade: 0,
      bars: waveform(left),
    })
  } catch {
    error.value = x('decode')
  } finally {
    busy.value = false
  }
}
async function fromFiles(list?: FileList | null) {
  if (!list || busy.value || recording.value) return
  const files = Array.from(list)
  if (source.value) source.value.value = ''
  for (const file of files) {
    await add(file, file.name)
    if (error.value || disposed) break
  }
}
async function fromLibrary() {
  const item = library.indexed.get(selected.value)
  if (!item) return
  if ((library.details[item.id]?.duration_ms ?? 0) / 1000 + raw.value > limit) {
    error.value = x('tooLong')
    return
  }
  busy.value = true
  try {
    const response = await fetch('/api/media/' + encodeURIComponent(item.id) + '/audio')
    if (!response.ok) throw Error()
    await add(await response.blob(), item.title + ' · Ogg')
  } catch {
    error.value = t('loadError')
  } finally {
    busy.value = false
  }
}
function move(i: number, to: number) {
  const [clip] = clips.value.splice(i, 1)
  clips.value.splice(to, 0, clip)
}
function duplicate(i: number) {
  const c = clips.value[i]
  if (raw.value + c.left.length / rate > limit) {
    error.value = x('tooLong')
    return
  }
  clips.value.splice(i + 1, 0, { ...c, id: ++serial })
}
function stop() {
  clearInterval(timer)
  if (recorder?.state === 'recording') recorder.stop()
  recorder?.stream.getTracks().forEach((track) => track.stop())
  recording.value = false
}
async function capture() {
  if (recording.value) {
    stop()
    return
  }
  if (raw.value >= limit) {
    error.value = x('tooLong')
    return
  }
  pauseOther()
  player.value?.pause()
  let stream: MediaStream | undefined
  busy.value = true
  error.value = ''
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    if (disposed || !props.visible) {
      stream.getTracks().forEach((track) => track.stop())
      return
    }
    const active = new MediaRecorder(stream)
    recorder = active
    seconds.value = 0
    const parts: Blob[] = []
    active.ondataavailable = (event) => parts.push(event.data)
    active.onstop = () => {
      clearInterval(timer)
      active.stream.getTracks().forEach((track) => track.stop())
      recording.value = false
      if (!disposed)
        void add(new Blob(parts, { type: active.mimeType }), x('untitled') + ' ' + (serial + 1))
    }
    active.start()
    recording.value = true
    timer = window.setInterval(() => {
      seconds.value++
      if (seconds.value >= limit - raw.value - 1) stop()
    }, 1000)
  } catch {
    stream?.getTracks().forEach((track) => track.stop())
    error.value = x('micError')
  } finally {
    busy.value = false
  }
}
async function output(kind: 'preview' | 'wav' | 'taf') {
  if (!valid.value || busy.value || recording.value) return
  busy.value = true
  error.value = ''
  try {
    const name = title.value.trim() || x('untitled')
    const file = new File([wave(clips.value)], name.replace(/[\\/:*?"<>|]/g, '-') + '.wav', {
      type: 'audio/wav',
    })
    if (kind === 'preview') {
      pauseOther()
      clearPreview()
      preview.value = URL.createObjectURL(file)
    } else if (kind === 'wav') {
      const a = document.createElement('a')
      a.href = URL.createObjectURL(file)
      a.download = file.name
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 30000)
      dirty.value = false
    } else {
      const body = multipart(file)
      body.set('title', name)
      const job = await api<Job>('/jobs/upload', 'POST', body)
      library.received(job)
      jobs.value.unshift(job.id)
      saving = job.id
    }
  } catch {
    error.value = t('uploadError')
  } finally {
    busy.value = false
  }
}
onBeforeRouteLeave(() => !(dirty.value || recording.value) || window.confirm(x('dropConfirm')))
onUnmounted(() => {
  disposed = true
  stop()
  clearPreview()
})
</script>
<template>
  <div class="tools-layout workbench">
    <section class="panel fields">
      <div>
        <h2>{{ x('studio') }}</h2>
        <p>{{ x('studioHint') }}</p>
      </div>
      <div class="inline-actions">
        <Button :disabled="busy || recording" @click="source?.click()"
          ><FileAudio />{{ x('capture') }}</Button
        >
        <input
          hidden
          type="file"
          multiple
          ref="source"
          accept="audio/*,.taf"
          @change="fromFiles(source?.files)"
        />
        <Button variant="outline" :disabled="busy" @click="capture" :class="{ danger: recording }"
          ><component :is="recording ? Square : Mic" />{{
            recording ? x('stop') + ' ' + formatTime(seconds) : x('mic')
          }}</Button
        >
      </div>
      <div v-if="library.state.media.length" class="row">
        <select v-model="selected" :aria-label="x('library')" class="min-w-0">
          <option value="">{{ x('library') }}</option>
          <option v-for="item in library.state.media" :value="item.id">{{ item.title }}</option>
        </select>
        <button
          class="icon"
          :disabled="!selected || busy || recording"
          @click="fromLibrary"
          :aria-label="x('select')"
        >
          <Plus />
        </button>
      </div>
      <div @dragover.prevent @drop.prevent.stop="fromFiles($event.dataTransfer?.files)">
        <div class="empty" v-if="!clips.length"><AudioLines />{{ x('empty') }}</div>
        <fieldset class="clip-list" :disabled="busy || recording">
          <article v-for="(clip, i) in clips" :key="clip.id" class="fields clip">
            <div class="row">
              <strong class="truncate grow">{{ i + 1 }} · {{ clip.name }}</strong>
              <button
                class="icon"
                :disabled="!i"
                @click="move(i, i - 1)"
                :aria-label="x('earlier')"
              >
                <ArrowUp />
              </button>
              <button
                class="icon"
                :disabled="i === clips.length - 1"
                @click="move(i, i + 1)"
                :aria-label="x('later')"
              >
                <ArrowDown />
              </button>
              <button class="icon" @click="duplicate(i)" :aria-label="x('duplicate')">
                <Copy />
              </button>
              <button class="icon" @click="clips.splice(i, 1)" :aria-label="x('remove')">
                <Trash2 />
              </button>
            </div>
            <div
              class="waveform"
              aria-hidden="true"
              @pointerdown="drag(clip, $event)"
              @pointermove="drag(clip, $event)"
            >
              <i
                v-for="marker in [clip.from, clip.to]"
                :style="{ left: ((marker * rate) / clip.left.length) * 100 + '%' }"
              />
              <span
                v-for="(bar, n) in clip.bars"
                :style="{
                  height: Math.max(3, 100 * Math.sqrt(bar)) + '%',
                  opacity:
                    (n / 128) * clip.left.length < clip.from * rate ||
                    (n / 128) * clip.left.length > clip.to * rate
                      ? 0.15
                      : 1,
                }"
              />
            </div>
            <div class="clip-fields">
              <label
                >{{ x('start')
                }}<input
                  type="number"
                  step=".001"
                  min="0"
                  :max="clip.to"
                  v-model.number="clip.from"
              /></label>
              <label
                >{{ x('end')
                }}<input
                  type="number"
                  step=".001"
                  :min="clip.from"
                  :max="clip.left.length / rate"
                  v-model.number="clip.to"
              /></label>
              <label
                >{{ x('gain') }} · {{ clip.gain }} %<input
                  type="range"
                  min="0"
                  max="200"
                  v-model.number="clip.gain"
              /></label>
              <label
                >{{ x('fade')
                }}<input type="number" min="0" max="5" step=".1" v-model.number="clip.fade"
              /></label>
            </div>
            <p class="danger" v-if="!validClip(clip)">{{ x('invalid') }}</p>
          </article>
        </fieldset>
      </div>
    </section>
    <section class="panel fields">
      <div class="section-head">
        <h2>{{ x('clips') }} · {{ clips.length }}</h2>
        <strong>{{ formatTime(valid ? total : 0) }}</strong>
      </div>
      <label>{{ t('nameTitle') }}<input v-model="title" maxlength="180" :disabled="busy" /></label>
      <div class="inline-actions">
        <Button variant="outline" :disabled="!valid || busy || recording" @click="output('preview')"
          ><Play />{{ x('render') }}</Button
        >
        <Button variant="outline" :disabled="!valid || busy || recording" @click="output('wav')"
          ><Download />{{ x('wav') }}</Button
        >
      </div>
      <audio
        v-if="preview"
        ref="player"
        class="w-full"
        :src="preview"
        controls
        autoplay
        @play="pauseOther"
      />
      <p role="alert" class="alert" v-if="error">{{ error }}</p>
      <Button :disabled="!valid || busy || recording || !title.trim()" @click="output('taf')"
        ><Save />{{ x('send') }}</Button
      >
      <PcmDiagnostics
        v-if="visible && valid && !recording"
        :clips="clips"
        :rate="rate"
        :channels="2"
      />
      <Jobs v-if="jobs.length" :ids="jobs" />
    </section>
  </div>
</template>
<style scoped>
.clip {
  padding: 16px 0;
  border-top: 1px solid var(--line);
  margin-top: 12px;
}
.clip .row {
  gap: 4px;
}
.clip .icon {
  padding: 5px;
}
.clip-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 13px;
}
.clip-fields input[type='range'] {
  width: 100%;
  margin-top: 10px;
}
.waveform i {
  position: absolute;
  height: 100%;
  width: 2px;
  top: 0;
  background: var(--accent);
  box-shadow: 0 0 8px #32a6dfaa;
}
.waveform {
  position: relative;
  cursor: ew-resize;
  touch-action: pan-y;
  height: 65px;
  background: var(--field);
  display: flex;
  align-items: center;
  gap: 1px;
  border-radius: 12px;
  overflow: hidden;
  padding: 7px;
}
.waveform span {
  flex: 1;
  background: var(--accent);
  border-radius: 8px;
}
.waveform span:nth-child(4n) {
  background: #b686ee;
}
</style>

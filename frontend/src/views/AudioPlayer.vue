<script setup lang="ts">
import { allowPlayerClose } from '../interface-file'
import { onBeforeRouteLeave } from 'vue-router'
import { computed, ref, watch, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  Volume2,
  VolumeX,
  Square,
  FileAudio,
  Play,
  Pause,
  SkipBack,
  SkipForward,
  Radio,
  RotateCcw,
  X,
  Search,
} from 'lucide-vue-next'
import { useTools } from '../locales/tools'
import { playhead, playbackRate, ended, volume, muted, stopRequest } from '../transport'
import { useLibrary, useInterface } from '../store'
import { duration, matches } from '../format'
import { formatTime } from '../model'
import Button from '../components/ui/button/Button.vue'
import Cover from '../components/Cover.vue'
const x = useTools()
const { t, locale } = useI18n()
const library = useLibrary()
const ui = useInterface()
const query = ref('')
const auto = ref(true)
const input = ref<HTMLInputElement>()
const previewAudio = ref<HTMLAudioElement>()
function canClosePreview() {
  const el = previewAudio.value
  return allowPlayerClose(Boolean(el && !el.paused && !el.ended), locale.value)
}
function stopSelected() {
  if (allowPlayerClose(ui.playing, locale.value)) stopRequest.value++
}
onBeforeRouteLeave(canClosePreview)
const local = ref('')
const localName = ref('')
const error = ref(false)
const filtered = computed(() =>
  library.state.media.filter((item) =>
    matches(query.value, item.title, library.details[item.id]?.artist),
  ),
)
const selected = computed(() => library.indexed.get(ui.current) ?? filtered.value[0])
const info = computed(() => selected.value && library.details[selected.value.id])
const index = computed(() => filtered.value.findIndex((item) => item.id === selected.value?.id))
const chapter = computed(() =>
  info.value?.chapters.reduce((n, c, i) => (c.start_ms <= playhead.value * 1000 ? i : n), 0),
)
function move(delta: number) {
  const item = filtered.value[index.value + delta]
  if (item) ui.play(item.id, 0)
}
watch(ended, () => {
  if (auto.value && index.value >= 0 && !local.value) move(1)
})
watch(
  () => ui.playing,
  (value) => {
    if (value) close()
  },
)
function close() {
  if (local.value) URL.revokeObjectURL(local.value)
  local.value = ''
  error.value = false
}
function quiet() {
  if (ui.radio) ui.endRadio()
  if (ui.current) stopRequest.value++
}
function choose(id: string) {
  close()
  ui.play(id)
}
function preview() {
  const file = input.value?.files?.[0]
  if (!file) return
  quiet()
  close()
  localName.value = file.name
  local.value = URL.createObjectURL(
    /\.taf$/i.test(file.name) ? file.slice(4096, undefined, 'audio/ogg') : file,
  )
  input.value!.value = ''
}
onUnmounted(close)
</script>
<template>
  <header class="wrap">
    <h1>{{ x('player') }}</h1>
    <div class="inline-actions">
      <Button variant="outline" @click="ui.show({ type: 'radio' })"
        ><Radio />{{ t('webRadio') }}</Button
      >
      <Button @click="input?.click()"><FileAudio />{{ x('files') }}</Button>
      <input hidden type="file" accept="audio/*,.taf" ref="input" @change="preview" />
    </div>
  </header>
  <div class="tools-layout">
    <section class="panel fields audio-deck">
      <template v-if="local">
        <div class="section-head">
          <h2>{{ localName }}</h2>
          <button class="icon" @click="canClosePreview() && close()" :aria-label="x('close')">
            <X />
          </button>
        </div>
        <audio
          ref="previewAudio"
          class="w-full"
          :src="local"
          controls
          @play="quiet"
          @error="error = true"
        />
        <p :class="{ danger: error }">{{ error ? x('decode') : x('local') }}</p>
      </template>
      <template v-else-if="selected">
        <Cover :id="selected.id" />
        <div>
          <h2>{{ selected.title }}</h2>
          <p>
            {{
              [info?.artist, info?.album, duration(info?.duration_ms)].filter(Boolean).join(' · ')
            }}
          </p>
        </div>
        <div class="deck-controls">
          <button class="icon" :aria-label="x('restart')" @click="ui.play(selected.id, 0)">
            <RotateCcw />
          </button>
          <button class="icon" :aria-label="x('previous')" :disabled="index <= 0" @click="move(-1)">
            <SkipBack />
          </button>
          <Button
            class="round-play"
            :aria-label="t(ui.playing && ui.current === selected.id ? 'pause' : 'play')"
            @click="ui.play(selected.id)"
            ><component
              :is="ui.playing && ui.current === selected.id ? Pause : Play"
              fill="currentColor"
          /></Button>
          <button
            class="icon"
            :aria-label="x('next')"
            :disabled="index < 0 || index >= filtered.length - 1"
            @click="move(1)"
          >
            <SkipForward />
          </button>
          <select :aria-label="x('speed')" v-model.number="playbackRate">
            <option v-for="speed in [0.75, 1, 1.25, 1.5, 2]" :value="speed">{{ speed }}×</option>
          </select>
        </div>
        <div class="deck-seek">
          <small>{{ formatTime(ui.current ? playhead : 0) }}</small>
          <input
            :aria-label="t('seek')"
            type="range"
            min="0"
            :max="(info?.duration_ms || 0) / 1000"
            step=".1"
            :value="ui.current ? playhead : 0"
            @change="ui.play(selected.id, ($event.target as HTMLInputElement).valueAsNumber)"
          />
          <small>{{ duration(info?.duration_ms) }}</small>
        </div>
        <div class="deck-volume">
          <button
            class="icon"
            :aria-label="t('mute')"
            :aria-pressed="muted"
            @click="muted = !muted"
          >
            <component :is="muted ? VolumeX : Volume2" />
          </button>
          <input
            type="range"
            min="0"
            max="1"
            step=".01"
            v-model.number="volume"
            :aria-label="t('volume')"
            @input="muted = false"
          />
          <small>{{ muted ? 0 : Math.round(volume * 100) }} %</small>
          <button
            class="icon"
            :disabled="!ui.current"
            :aria-label="t('stop')"
            @click="stopSelected"
          >
            <Square />
          </button>
        </div>
        <div v-if="info && info.chapters.length > 1" class="scroll-list">
          <button
            v-for="(c, i) in info.chapters"
            :key="i"
            class="row pick"
            :class="{ accent: i === chapter }"
            @click="ui.play(selected.id, c.start_ms / 1000)"
          >
            <small>{{ i + 1 }}</small><strong class="truncate grow text-left">{{ c.title }}</strong
            ><small>{{ formatTime(c.start_ms / 1000) }}</small>
          </button>
        </div>
      </template>
      <div class="empty" v-else>
        <FileAudio />{{ t('noMedia')
        }}<Button @click="ui.show({ type: 'upload' })">{{ t('addMedia') }}</Button>
      </div>
    </section>
    <section class="panel fields">
      <div class="section-head">
        <h2>{{ x('queue') }}</h2>
        <small>{{ filtered.length }}</small>
      </div>
      <label class="search"
        ><Search /><input
          type="search"
          v-model="query"
          :placeholder="x('search')"
          :aria-label="x('search')"
      /></label>
      <label class="toggle"><input type="checkbox" v-model="auto" />{{ x('auto') }}</label>
      <div class="tool-queue">
        <button
          v-for="item in filtered"
          :key="item.id"
          class="row pick"
          :class="{ accent: ui.current === item.id }"
          @click="choose(item.id)"
        >
          <Cover :id="item.id" /><strong class="truncate grow text-left">{{ item.title }}</strong
          ><small>{{ duration(library.details[item.id]?.duration_ms) }}</small>
        </button>
        <p v-if="!filtered.length">{{ t('noResults') }}</p>
      </div>
    </section>
  </div>
</template>

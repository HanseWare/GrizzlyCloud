<script setup lang="ts">
import { allowPlayerClose } from '../interface-file'
import { useRoute } from 'vue-router'
import { playhead as current, playbackRate, ended, volume, muted, stopRequest } from '../transport'
import { useProgress } from '../progress'
import { Radio, Square, RotateCcw } from 'lucide-vue-next'
import { computed, ref, watch, nextTick, onMounted, onUnmounted } from 'vue'
import { Play, Pause, X, SkipBack, SkipForward, ListMusic, Volume2, VolumeX } from 'lucide-vue-next'
import { useI18n } from 'vue-i18n'
import { formatTime } from '../model'
import { useLibrary, useInterface } from '../store'
import Cover from './Cover.vue'
import Modal from './Modal.vue'
const { t, locale } = useI18n()
const library = useLibrary()
const ui = useInterface()
const audio = ref<HTMLAudioElement>()
const progress = useProgress()
let interval: number
function commit() {
  const el = audio.value
  const id = el?.dataset.id
  if (!el || !id || !library.indexed.has(id) || el.readyState < 1 || el.error) return
  const seconds = el.currentTime
  const durationMs = library.details[id]?.duration_ms
  const finished = el.ended || (!!durationMs && seconds * 1000 >= durationMs)
  void progress.save(id, seconds < 1 ? 0 : seconds, finished)
}
function userStop() {
  if (allowPlayerClose(ui.playing, locale.value)) stop()
}
function stop() {
  commit()
  audio.value?.pause()
  ui.endRadio()
  ui.current = ''
  ui.playing = false
}
function paused() {
  ui.playing = false
  commit()
}
function liveError() {
  ui.notify('audioError')
  ui.endRadio()
}
defineExpose({ stop })
watch(
  () => ui.current,
  (id, old) => {
    if (old && id !== old) commit()
  },
  { flush: 'sync' },
)
function finish() {
  paused()
  ended.value++
}
const duration = ref(0)
const route = useRoute()
watch(stopRequest, stop)
const item = computed(() => library.indexed.get(ui.current))
const chapters = computed(() => library.details[ui.current]?.chapters ?? [])
const chapter = computed(() =>
  chapters.value.reduce((index, c, i) => (c.start_ms <= current.value * 1000 ? i : index), 0),
)
watch(
  () => ui.request,
  async (request) => {
    if (!request) return
    const { id, position } = request
    const changing = id !== ui.current
    if (changing) {
      ui.current = id
      duration.value = current.value = 0
      await nextTick()
    } else if (position === undefined && ui.playing) {
      audio.value?.pause()
      return
    }
    const el = audio.value
    if (!el) return
    const start = position ?? (changing ? progress.resume(id) : undefined)
    if (start !== undefined) el.currentTime = start
    if (position === 0) void progress.save(id, 0)
    try {
      await el.play()
    } catch (e) {
      if (!(e instanceof DOMException && e.name === 'AbortError')) ui.notify('audioError')
    }
  },
)
watch(item, (value) => {
  if (!value) {
    ui.current = ''
    ui.playing = false
  }
})
watch(
  () => ui.radio,
  async (session) => {
    if (!session) return
    await nextTick()
    try {
      await audio.value?.play()
    } catch {
      if (ui.radio === session) {
        ui.notify('audioError')
        ui.endRadio()
      }
    }
  },
)
onMounted(() => {
  window.addEventListener('pagehide', stop)
  interval = window.setInterval(() => {
    if (ui.playing) commit()
  }, 15000)
})
onUnmounted(() => {
  window.clearInterval(interval)
  window.removeEventListener('pagehide', stop)
  stop()
})
function jump(index: number) {
  const chapter = chapters.value[index]
  if (chapter) ui.play(ui.current, chapter.start_ms / 1000)
}
function choose(index: number) {
  jump(index)
  ui.close()
}
function update() {
  if (!audio.value) return
  duration.value = audio.value.duration
  current.value = audio.value.currentTime
}
</script>
<template>
  <section
    v-if="item || ui.radio"
    v-show="route.name !== 'player' || !!ui.radio"
    class="player"
    :aria-label="t('preview')"
  >
    <audio
      v-if="ui.radio"
      ref="audio"
      :src="ui.radio.stream_url"
      :volume="volume"
      :muted="muted"
      @play="ui.playing = true"
      @ended="ui.endRadio()"
      @error="liveError"
    />
    <audio
      v-else
      :key="ui.current"
      :data-id="ui.current"
      ref="audio"
      :src="'/api/media/' + encodeURIComponent(ui.current) + '/audio'"
      :volume="volume"
      :muted="muted"
      @play="ui.playing = true"
      @pause="paused"
      @ended="finish"
      :playbackRate="playbackRate"
      @seeked="update"
      @durationchange="update"
      @timeupdate="update"
      @error="ui.notify('audioError')"
    />
    <template v-if="ui.radio">
      <span class="cover tile"><Radio /></span>
      <div class="now-title">
        <strong class="truncate block">{{ ui.radio.title }}</strong><small class="truncate block">{{
          t('webRadio')
        }}</small>
      </div>
      <div class="controls">
        <button class="play" :aria-label="t('stop')" @click="userStop">
          <Square fill="currentColor" />
        </button>
      </div>
      <div class="position accent">{{ t(ui.playing ? 'liveRadio' : 'loading') }}</div>
    </template>
    <template v-else-if="item">
      <Cover :id="item.id" />
      <div class="now-title">
        <strong class="truncate block">{{ item.title }}</strong>
        <small class="truncate block">{{
          chapters.length > 1 ? chapters[chapter]?.title : t('preview')
        }}</small>
      </div>
      <div class="controls">
        <button :title="t('restart')" :aria-label="t('restart')" @click="ui.play(ui.current, 0)">
          <RotateCcw />
        </button>
        <button
          v-if="chapters.length > 1"
          :disabled="chapter === 0"
          :aria-label="t('previous')"
          @click="jump(chapter - 1)"
        >
          <SkipBack />
        </button>
        <button
          class="play"
          :aria-label="t(ui.playing ? 'pause' : 'play')"
          @click="ui.play(ui.current)"
        >
          <component :is="ui.playing ? Pause : Play" fill="currentColor" />
        </button>
        <button
          v-if="chapters.length > 1"
          :disabled="chapter === chapters.length - 1"
          :aria-label="t('next')"
          @click="jump(chapter + 1)"
        >
          <SkipForward />
        </button>
        <button
          v-if="chapters.length > 1"
          :aria-label="t('trackOrder')"
          @click="ui.show({ type: 'chapters' })"
        >
          <ListMusic />
        </button>
      </div>
      <div class="position">
        <small>{{ formatTime(current) }}</small>
        <input
          :aria-label="t('seek')"
          type="range"
          min="0"
          :max="duration || 0"
          :value="current"
          step=".1"
          @input="audio && (audio.currentTime = ($event.target as HTMLInputElement).valueAsNumber)"
        />
        <small>{{ formatTime(duration) }}</small>
      </div>
    </template>
    <div class="volume">
      <button :aria-label="t('mute')" :aria-pressed="muted" @click="muted = !muted">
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
    </div>
    <button class="icon" :aria-label="t('close')" @click="userStop">
      <X />
    </button>
    <Modal v-if="item && ui.overlay?.type === 'chapters'" :title="item.title">
      <button
        class="row pick"
        v-for="(ch, i) in chapters"
        :key="i"
        :class="{ accent: i === chapter }"
        @click="choose(i)"
      >
        <Play /><span class="truncate grow">{{ ch.title }}</span
        ><small>{{ formatTime(ch.start_ms / 1000) }}</small>
      </button>
    </Modal>
  </section>
</template>

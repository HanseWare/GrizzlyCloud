<script setup lang="ts">
import { ref } from 'vue'
import { maxBatch } from '../folders'
import { Folder } from 'lucide-vue-next'
import { useI18n } from 'vue-i18n'
import { Play, Pause, Link2, Ellipsis, Plus, FileAudio, Disc3 } from 'lucide-vue-next'
import { useInterface, useLibrary } from '../store'
import { useProgress } from '../progress'
import { CheckCircle2 } from 'lucide-vue-next'
import { formatTime, type Media } from '../model'
import { size, duration } from '../format'
import Cover from './Cover.vue'
defineProps<{
  items: Media[]
  compact?: boolean
  list?: boolean
  filtered?: boolean
  selection?: Set<string>
  selectLabel?: string
  folderLabel?: (id: string) => { name: string; path: string } | undefined
}>()
const emit = defineEmits<{ toggle: [id: string] }>()
const library = useLibrary()
const progress = useProgress()
function action(id: string) {
  if (toggle(id)) return t('pause')
  if (progress.resume(id)) return t('resumeAt', { time: formatTime(progress.resume(id)) })
  return t('play')
}
const ui = useInterface()
const { t } = useI18n()
const dropping = ref(false)
function toggle(id: string) {
  return ui.playing && ui.current === id
}
function drop(event: DragEvent) {
  dropping.value = false
  const files = Array.from(event.dataTransfer?.files ?? [])
  if (files.length) ui.show({ type: 'upload', files })
}
function subtitle(item: Media) {
  const info = library.details[item.id]
  return [
    info?.artist || info?.album || t(info?.kind || 'track'),
    info?.duration_ms ? duration(info.duration_ms) : size(item.size),
  ].join(' · ')
}
</script>
<template>
  <div v-if="items.length" :class="list ? 'media-list' : 'media-grid'">
    <article
      v-for="item in items"
      :key="item.id"
      class="media-card"
      draggable="true"
      @dragstart="$event.dataTransfer?.setData('application/x-grizzlycloud', item.id)"
    >
      <label
        v-if="selection"
        class="cover-button select-cover"
        :class="{ marked: selection.has(item.id) }"
      >
        <Cover :id="item.id" />
        <input
          type="checkbox"
          :aria-label="selectLabel + ' · ' + item.title"
          :checked="selection.has(item.id)"
          :disabled="!selection.has(item.id) && selection.size >= maxBatch"
          @change="emit('toggle', item.id)"
        />
      </label>
      <button
        v-else
        class="cover-button"
        :aria-label="action(item.id) + ' · ' + item.title"
        :title="action(item.id)"
        @click="ui.play(item.id)"
      >
        <Cover :id="item.id" />
        <span v-if="progress.marks[item.id]?.finished" class="bookmark"
          ><CheckCircle2 /> <span v-if="!list">{{ t('finished') }}</span></span
        >
        <span v-else-if="progress.resume(item.id)" class="bookmark">{{
          formatTime(progress.resume(item.id))
        }}</span>
        <span
          class="meter"
          v-if="progress.resume(item.id) && library.details[item.id]?.duration_ms"
          :style="{
            width:
              Math.min(
                100,
                (progress.resume(item.id) * 100000) / library.details[item.id].duration_ms,
              ) + '%',
          }"
        />
        <span class="play" :class="{ playing: toggle(item.id) }"
          ><component :is="toggle(item.id) ? Pause : Play" fill="currentColor"
        /></span>
      </button>
      <div class="media-content">
        <button
          class="media-title"
          @click="selection ? emit('toggle', item.id) : ui.show({ type: 'media', media: item })"
          :title="item.title"
        >
          <strong class="truncate block">{{ item.title }}</strong>
          <small class="truncate block">{{ subtitle(item) }}</small>
          <small
            v-if="folderLabel?.(item.id)"
            class="folder-line"
            :title="folderLabel(item.id)?.path"
          >
            <Folder /><span class="truncate">{{ folderLabel(item.id)?.name }}</span></small
          >
        </button>
        <small v-if="list" class="not-small"
          >{{ item.chapters }} {{ t(item.chapters === 1 ? 'chapter' : 'chapters') }} ·
          {{ size(item.size) }}</small
        >
        <button
          v-if="!selection"
          class="icon"
          :title="t('link')"
          :aria-label="t('link') + ' · ' + item.title"
          @click="ui.show({ type: 'tag', media: item })"
        >
          <Link2 />
        </button>
        <button
          v-if="!selection"
          class="icon"
          :title="t('mediaEdit')"
          :aria-label="t('mediaEdit') + ' · ' + item.title"
          @click="ui.show({ type: 'media', media: item })"
        >
          <Ellipsis />
        </button>
      </div>
    </article>
    <button
      class="drop extra"
      v-if="!filtered && (!compact || items.length < 4)"
      :class="{ dragOver: dropping }"
      @dragover.prevent="dropping = true"
      @dragleave="dropping = false"
      @drop.prevent="drop"
      @click="ui.show({ type: 'upload' })"
    >
      <Plus class="accent" /><span>{{ t('upload') }}</span>
    </button>
  </div>
  <div v-else-if="library.state.media.length" class="empty">{{ t('noResults') }}</div>
  <button
    v-else
    class="drop"
    :class="{ dragOver: dropping }"
    @dragover.prevent="dropping = true"
    @dragleave="dropping = false"
    @drop.prevent="drop"
    @click="ui.show({ type: 'upload' })"
  >
    <span class="album"><Disc3 /><FileAudio /></span>
    <strong>{{ t('drop') }}</strong><span>{{ t('browse') }}</span>
    <small>{{ t('dropDetail') }}</small>
  </button>
</template>
<style scoped>
.media-title .folder-line {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--accent);
  font-weight: 600;
}
.media-title .folder-line svg {
  width: 13px;
  height: 13px;
  flex: none;
}
.select-cover {
  display: block;
  cursor: pointer;
  isolation: isolate;
}
.select-cover.marked {
  outline: 3px solid var(--accent);
  outline-offset: 2px;
}
.select-cover input[type='checkbox'] {
  position: absolute;
  top: 10px;
  left: 10px;
  width: 23px;
  padding: 0;
  height: 23px;
  cursor: pointer;
  accent-color: var(--accent);
  margin: 0;
  box-shadow: 0 0 0 3px #091735aa;
  border-radius: 4px;
}
.select-cover.marked:after {
  position: absolute;
  content: '';
  inset: 0;
  pointer-events: none;
  background: #00819a22;
  z-index: -1;
}
.media-list .select-cover input[type='checkbox'] {
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
}
.media-list .media-title .folder-line {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--accent);
  font-weight: 600;
}
.media-title .folder-line svg {
  width: 13px;
  height: 13px;
  flex: none;
}
.select-cover {
  display: block;
  flex: none;
}
</style>

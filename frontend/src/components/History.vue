<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { Nfc, Box, Disc3, Activity, AudioLines, Play, CheckCircle2 } from 'lucide-vue-next'
import { type LiveEvent } from '../model'
import { useLibrary } from '../store'
import { useCatalog } from '../catalog'
import { ref } from 'vue'
import { date } from '../format'
import Cover from './Cover.vue'
defineProps<{ items: LiveEvent[]; compact?: boolean }>()
const { t, te } = useI18n()
const library = useLibrary()
const catalog = useCatalog()
const failed = ref(new Set<string>())
function label(event: LiveEvent) {
  const key = 'event.' + event.kind.replaceAll('.', '_')
  return te(key) ? t(key) : event.kind
}
function details(event: LiveEvent) {
  const tag = event.ruid && library.tags.get(event.ruid)
  const box = library.boxes.find((item) => item.id === event.box)
  const fields = [
    event.title,
    event.detail,
    tag ? catalog.tagName(tag) || tag.uid : event.ruid,
    box?.name || event.box,
  ].filter(Boolean)
  return [...new Set(fields)].join(' · ')
}
function picture(event: LiveEvent) {
  const url = event.ruid && catalog.tagPicture(library.tags.get(event.ruid))
  return url && !failed.value.has(url) ? url : undefined
}
function icon(kind: string) {
  const key = kind.split('.')[0]
  return (
    (
      { tag: Nfc, box: Box, media: Disc3, playback: Play, job: CheckCircle2 } as Record<
        string,
        typeof Nfc
      >
    )[key] ?? Activity
  )
}
</script>
<template>
  <ol v-if="items.length">
    <li v-for="event in items" :key="event.id" class="row">
      <Cover v-if="event.media_id && library.indexed.has(event.media_id)" :id="event.media_id" />
      <img
        v-else-if="picture(event)"
        class="tile"
        loading="lazy"
        :src="picture(event)!"
        alt=""
        @error="failed.add(($event.target as HTMLImageElement).getAttribute('src') || '')"
      />
      <span v-else class="tile"><component :is="icon(event.kind)" /></span>
      <div class="min-w-0">
        <strong>{{ label(event) }}</strong>
        <p :class="{ truncate: compact }" :title="details(event)">{{ details(event) }}</p>
      </div>
      <time :datetime="event.at" :title="date(event.at)">{{ date(event.at, compact) }}</time>
    </li>
  </ol>
  <div v-else class="empty feed">
    <span class="pulse"><AudioLines /></span>
    <strong>{{ t('emptyActivity') }}</strong>
    <p>{{ t('hintActivity') }}</p>
  </div>
</template>

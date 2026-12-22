<script setup lang="ts">
import { computed } from 'vue'
import { Play, Pause, RotateCcw } from 'lucide-vue-next'
import { useI18n } from 'vue-i18n'
import { useLibrary, useInterface } from '../store'
import { useProgress } from '../progress'
import { formatTime } from '../model'
import Cover from './Cover.vue'
import SectionHead from './SectionHead.vue'
const progress = useProgress()
const library = useLibrary()
const ui = useInterface()
const { t } = useI18n()
const items = computed(() =>
  library.state.media
    .filter((item) => progress.resume(item.id) > 0)
    .sort((a, b) => progress.marks[b.id].updated_at.localeCompare(progress.marks[a.id].updated_at))
    .slice(0, 3),
)
</script>
<template>
  <section class="panel" v-if="items.length">
    <SectionHead :title="t('continueListening')" path="/media" compact />
    <div class="row py-3" v-for="item in items" :key="item.id">
      <Cover :id="item.id" />
      <div class="grow min-w-0">
        <strong class="truncate block">{{ item.title }}</strong>
        <small>{{ t('resumeAt', { time: formatTime(progress.resume(item.id)) }) }}</small>
      </div>
      <button
        class="icon"
        :title="t('restart')"
        :aria-label="t('restart') + ' · ' + item.title"
        @click="ui.play(item.id, 0)"
      >
        <RotateCcw />
      </button>
      <button
        class="play shrink-0"
        :aria-label="
          t(ui.current === item.id && ui.playing ? 'pause' : 'continueListening') +
          ' · ' +
          item.title
        "
        @click="ui.play(item.id)"
      >
        <component :is="ui.current === item.id && ui.playing ? Pause : Play" fill="currentColor" />
      </button>
    </div>
  </section>
</template>

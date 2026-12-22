<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { Upload } from 'lucide-vue-next'
import { useInterface, useLibrary } from './store'
import Button from './components/ui/button/Button.vue'
import Speaker from './components/Speaker.vue'
import ContinueListening from './components/ContinueListening.vue'
import MediaGrid from './components/MediaGrid.vue'
import TagList from './components/TagList.vue'
import StatsPanel from './components/StatsPanel.vue'
import History from './components/History.vue'
import SectionHead from './components/SectionHead.vue'
const { t } = useI18n()
const library = useLibrary()
const ui = useInterface()
</script>
<template>
  <header>
    <h1>{{ t('home') }}</h1>
    <Button @click="ui.show({ type: 'upload' })"><Upload />{{ t('addMedia') }}</Button>
  </header>
  <Speaker />
  <div class="sections overview">
    <div class="left-column">
      <ContinueListening />
      <section class="panel library-panel">
        <SectionHead :title="t('latest')" path="/media" />
        <MediaGrid :items="library.state.media.slice(0, 4)" compact />
      </section>
      <section class="panel">
        <SectionHead :title="t('tags')" path="/tags" />
        <TagList :items="library.state.tags.slice(0, 4)" compact />
      </section>
    </div>
    <div class="left-column">
      <StatsPanel v-if="library.weekly && library.weekly.plays" :stats="library.weekly" compact />
      <section class="panel activity">
        <SectionHead :title="t('recent')" path="/activity" compact />
        <History :items="library.state.events.slice(0, library.weekly?.plays ? 4 : 6)" compact />
      </section>
    </div>
  </div>
</template>

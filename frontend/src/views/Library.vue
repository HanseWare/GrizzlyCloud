<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  Headphones,
  AudioLines,
  Upload,
  LayoutGrid,
  List,
  Radio,
  ListMusic,
  ChevronsDown,
} from 'lucide-vue-next'
import { useProgress } from '../progress'
import { useLibrary, useInterface } from '../store'
import { matches, size } from '../format'
import FilterBar from '../components/FilterBar.vue'
import Button from '../components/ui/button/Button.vue'
import MediaGrid from '../components/MediaGrid.vue'
import { useFolders } from '../useFolders'
import { useFolderText } from '../locales/folders'
import LibraryFolders from '../components/LibraryFolders.vue'
import { useTools } from '../locales/tools'
const x = useTools()
const folders = useFolders()
const folderText = useFolderText()
const { t, locale } = useI18n()
const library = useLibrary()
const progress = useProgress()
const ui = useInterface()
const kind = ref('allTypes')
const sort = ref('recentFirst')
const initial = useRoute().query.q
const query = ref(typeof initial === 'string' ? initial : '')
const limit = ref(48)
const list = ref(localStorage.getItem('mediaList') === 'true')
watch(list, (v) => localStorage.setItem('mediaList', String(v)))
watch([kind, query, sort, () => folders.scope], () => {
  limit.value = 48
})
watch([kind, query], () => folders.selection?.clear())
const rows = computed(() => {
  const items = library.state.media.filter((item) => {
    if (!folders.contains(item.id)) return false
    const details = library.details[item.id]
    return (
      (kind.value === 'allTypes' ||
        (details?.kind || 'track') === kind.value ||
        (kind.value === 'finished' && progress.marks[item.id]?.finished) ||
        (kind.value === 'continueListening' && progress.resume(item.id) > 0)) &&
      matches(
        query.value,
        item.id,
        item.title,
        String(item.audio_id),
        details?.artist,
        details?.album,
      )
    )
  })
  if (sort.value === 'alpha')
    items.sort((a, b) => a.title.localeCompare(b.title, locale.value, { numeric: true }))
  else if (sort.value === 'largest') items.sort((a, b) => b.size - a.size)
  else if (sort.value === 'longest')
    items.sort(
      (a, b) =>
        (library.details[b.id]?.duration_ms ?? 0) - (library.details[a.id]?.duration_ms ?? 0),
    )
  return items
})
</script>
<template>
  <header>
    <div>
      <h1>{{ t('media') }}</h1>
      <p>
        {{ t('itemCount', { n: library.state.media.length }) }} ·
        {{ size(library.state.media.reduce((sum, m) => sum + m.size, 0)) }}
      </p>
    </div>
    <Button @click="ui.show({ type: 'upload' })"><Upload />{{ t('addMedia') }}</Button>
  </header>
  <section class="panel">
    <div class="section-head wrap">
      <div class="inline-actions">
        <RouterLink class="icon" :title="x('player')" :aria-label="x('player')" to="/player"
          ><Headphones
        /></RouterLink>
        <RouterLink class="icon" :title="x('encoder')" :aria-label="x('encoder')" to="/encoder"
          ><AudioLines
        /></RouterLink>
        <Button
          variant="outline"
          @click="ui.show({ type: 'mix' })"
          :disabled="!library.state.media.length"
          ><ListMusic />{{ t('newMix') }}</Button
        >
        <Button variant="outline" @click="ui.show({ type: 'radio' })"
          ><Radio />{{ t('webRadio') }}</Button
        >
      </div>
      <div class="segment icon-group" v-if="library.state.media.length">
        <button :aria-label="t('grid')" :aria-pressed="!list" @click="list = false">
          <LayoutGrid />
        </button>
        <button :aria-label="t('list')" :aria-pressed="list" @click="list = true"><List /></button>
      </div>
    </div>
    <LibraryFolders :folders="folders" :ids="rows.map((item) => item.id)" />
    <FilterBar v-if="library.state.media.length" v-model="query">
      <select v-model="kind" :aria-label="t('kind')">
        <option
          v-for="type in [
            'allTypes',
            'track',
            'playlist',
            'audiobook',
            'radio',
            'continueListening',
            'finished',
          ]"
          :value="type"
        >
          {{ t(type) }}
        </option>
      </select>
      <select v-model="sort" :aria-label="t('sort')">
        <option v-for="mode in ['recentFirst', 'alpha', 'largest', 'longest']" :value="mode">
          {{ t(mode) }}
        </option>
      </select>
    </FilterBar>
    <div
      v-if="folders.scope !== 'all' && !rows.length && !query && kind === 'allTypes'"
      class="empty"
    >
      <strong>{{ folderText(folders.scope === 'none' ? 'emptyNone' : 'empty') }}</strong>
      <p v-if="folders.current && library.state.media.length">{{ folderText('guide') }}</p>
      <Button
        v-if="library.state.media.length"
        class="mt-4"
        variant="outline"
        @click="folders.go('all')"
        >{{ folderText('back') }}</Button
      >
    </div>
    <MediaGrid
      v-else
      :selection="folders.selection"
      :folder-label="folders.scope === 'all' ? folders.label : undefined"
      :select-label="folderText('select')"
      @toggle="folders.toggle"
      :items="rows.slice(0, limit)"
      :list="list"
      :filtered="!!query || kind !== 'allTypes' || folders.scope !== 'all' || !!folders.selection"
    />
    <Button v-if="limit < rows.length" class="w-full mt-6" variant="outline" @click="limit += 48"
      ><ChevronsDown />{{ t('more') }}</Button
    >
  </section>
</template>

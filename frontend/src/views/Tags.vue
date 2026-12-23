<script setup lang="ts">
import { useCatalog } from '../catalog'
import { BookOpenText } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Plus, GripVertical } from 'lucide-vue-next'
import { useLibrary, useInterface } from '../store'
import { matches } from '../format'
import { tagSource } from '../model'
import SectionHead from '../components/SectionHead.vue'
import FilterBar from '../components/FilterBar.vue'
import QuickAssignment from '../components/QuickAssignment.vue'
import TagList from '../components/TagList.vue'
import Cover from '../components/Cover.vue'
import Button from '../components/ui/button/Button.vue'
const { t, locale } = useI18n()
const library = useLibrary()
const catalog = useCatalog()
const ui = useInterface()
const group = ref('allTags')
const initial = useRoute().query.q
const query = ref(typeof initial === 'string' ? initial : '')
const audio = ref('')
const counts = computed(() => {
  const sources = { localAudio: 0, originalAudio: 0, unlinked: 0 }
  for (const tag of library.state.tags) sources[tagSource(tag)]++
  return sources
})
const tags = computed(() =>
  library.state.tags.filter(
    (tag) =>
      (group.value === 'allTags' ||
        (group.value === 'live' && tag.live) ||
        (group.value === 'nocloud' && tag.nocloud) ||
        (group.value === 'shuffle' && tag.shuffle) ||
        (group.value === 'claimed' && tag.claimed) ||
        (group.value === 'unclaimed' && !tag.claimed) ||
        group.value === tagSource(tag) ||
        (group.value === 'conflicts' && library.conflicts.has(tag.ruid))) &&
      matches(
        query.value,
        catalog.tagName(tag),
        tag.uid,
        tag.ruid,
        tag.media_id ? library.indexed.get(tag.media_id)?.title : t(tagSource(tag)),
      ),
  ),
)
const tracks = computed(() =>
  library.state.media.filter((media) =>
    matches(audio.value, media.title, library.details[media.id]?.artist),
  ),
)
</script>
<template>
  <header>
    <div>
      <h1>{{ t('tags') }}</h1>
      <p>
        {{ library.state.tags.length }} {{ t(library.state.tags.length === 1 ? 'nfc' : 'tags') }} ·
        {{
          t('sourceCounts', {
            local: counts.localAudio,
            original: counts.originalAudio,
            missing: counts.unlinked,
          })
        }}
      </p>
    </div>
    <Button @click="ui.show({ type: 'tag' })"><Plus />{{ t('tagNew') }}</Button>
  </header>
  <QuickAssignment />
  <div class="sections" :class="{ overview: library.state.media.length }">
    <section class="panel">
      <div class="section-head">
        <h2>{{ t('fig.assignments') }}</h2>
        <RouterLink to="/catalog" class="text-action"
          ><BookOpenText />{{ t('catalog') }}</RouterLink
        >
      </div>
      <FilterBar v-if="library.state.tags.length" v-model="query">
        <select :aria-label="t('filter')" v-model="group">
          <option
            v-for="type in ['allTags', 'localAudio', 'originalAudio', 'unlinked', 'conflicts']"
            :value="type"
          >
            {{ t(type) }}
          </option>
          <option value="live">Live</option>
          <option value="shuffle">{{ locale === 'de' ? 'Zufall' : 'Random' }}</option>
          <option value="nocloud">
            {{ locale === 'de' ? 'Cloud gesperrt' : 'Cloud blocked' }}
          </option>
          <option value="claimed">
            {{ locale === 'de' ? 'Lokal beansprucht' : 'Claimed locally' }}
          </option>
          <option value="unclaimed">{{ locale === 'de' ? 'Nicht markiert' : 'Unmarked' }}</option>
        </select>
      </FilterBar>
      <TagList :items="tags" />
    </section>
    <section v-if="library.state.media.length" class="panel sticky-media">
      <SectionHead :title="t('link')" path="/media" compact />
      <FilterBar v-model="audio" />
      <div class="scroll-list">
        <button
          v-for="item in tracks"
          :key="item.id"
          class="row pick"
          draggable="true"
          @dragstart="$event.dataTransfer?.setData('application/x-grizzlycloud', item.id)"
          @click="ui.show({ type: 'tag', media: item })"
        >
          <Cover :id="item.id" /><span class="truncate grow">{{ item.title }}</span
          ><GripVertical />
        </button>
        <div v-if="!tracks.length" class="empty">{{ t('noResults') }}</div>
      </div>
    </section>
  </div>
</template>

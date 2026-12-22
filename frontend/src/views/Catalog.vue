<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  BookOpenText,
  CloudDownload,
  ChevronLeft,
  ChevronRight,
  Search,
  SlidersHorizontal,
  Loader2,
  X,
} from 'lucide-vue-next'
import { api } from '../api'
import { useCatalog, label, type Results, type Figure } from '../catalog'
import { date } from '../format'
import CatalogPreload from '../components/CatalogPreload.vue'
import Button from '../components/ui/button/Button.vue'
import CatalogSources from '../components/CatalogSources.vue'
import FigurePicture from '../components/FigurePicture.vue'
import FigureDialog from '../components/FigureDialog.vue'
const props = defineProps<{ custom?: boolean }>()
const { t } = useI18n()
const catalog = useCatalog()
const query = ref('')
const language = ref('')
const category = ref('')
const audioId = ref('')
const offset = ref(0)
const limit = 36
const items = ref<Figure[]>([])
const total = ref(0)
const failed = ref(false)
const loading = ref(false)
const sources = ref(false)
const selected = ref<Figure>()
const filters = ref<HTMLElement>()
function clear() {
  query.value = language.value = category.value = audioId.value = ''
}
function page(dir: number) {
  offset.value = Math.max(0, offset.value + limit * dir)
  filters.value?.scrollIntoView({ block: 'start' })
}
watch([query, language, category, audioId], () => (offset.value = 0))
watch(
  [query, language, category, audioId, offset, () => catalog.version],
  (_v, _prev, cleanup) => {
    let stale = false
    const search = new URLSearchParams({ limit: String(limit), offset: String(offset.value) })
    if (props.custom) search.set('custom', 'true')
    if (query.value.trim()) search.set('q', query.value.trim())
    if (language.value) search.set('language', language.value)
    if (category.value) search.set('category', category.value)
    if (audioId.value !== '') search.set('audio_id', String(audioId.value))
    loading.value = true
    failed.value = false
    const timer = window.setTimeout(
      async () => {
        try {
          const result = await api<Results>('/catalog?' + search)
          if (stale) return
          if (result.total <= offset.value && offset.value > 0) {
            offset.value = 0
            return
          }
          items.value = result.items
          total.value = result.total
        } catch {
          if (!stale) failed.value = true
        } finally {
          if (!stale) loading.value = false
        }
      },
      query.value || audioId.value ? 220 : 0,
    )
    cleanup(() => {
      stale = true
      clearTimeout(timer)
    })
  },
  { immediate: true },
)
</script>
<template>
  <header v-if="!custom" class="wrap">
    <div>
      <h1>{{ t('catalog') }}</h1>
      <p v-if="catalog.status?.total">
        {{ t('fig.amount', { n: catalog.status.total }) }} · {{ catalog.status.custom }}
        {{ t('fig.local')
        }}<template v-if="catalog.status.updated_at">
          · {{ date(catalog.status.updated_at) }}</template
        >
      </p>
    </div>
    <Button
      v-if="catalog.status?.total"
      variant="outline"
      :aria-expanded="sources"
      @click="sources = !sources"
      ><CloudDownload />{{ t('fig.sources') }}</Button
    >
  </header>
  <div v-if="catalog.failed" class="alert" role="alert">
    {{ t('loadError') }}
    <button class="underline" @click="catalog.refresh">{{ t('retry') }}</button>
  </div>
  <div v-else-if="catalog.status" class="sections">
    <div v-if="!custom && !catalog.status.total" class="catalog-intro">
      <span><BookOpenText /></span>
      <div>
        <h2>{{ t('fig.start') }}</h2>
        <p>{{ t('fig.startHint') }}</p>
      </div>
    </div>
    <CatalogSources v-if="!custom && (sources || !catalog.status.total)" />
    <CatalogPreload v-if="!custom && catalog.status.total" />
    <section v-if="catalog.status.total" class="panel">
      <div class="filter-bar catalog-filters" ref="filters">
        <label class="search"
          ><Search /><input
            type="search"
            :placeholder="t('fig.find')"
            :aria-label="t('fig.find')"
            v-model="query"
            maxlength="120"
        /></label>
        <select :aria-label="t('fig.language')" v-model="language">
          <option value="">{{ t('fig.languages') }}</option>
          <option v-for="lang in catalog.status.languages" :value="lang">{{ lang }}</option>
        </select>
        <select :aria-label="t('fig.category')" v-model="category">
          <option value="">{{ t('fig.categories') }}</option>
          <option v-for="name in catalog.status.categories" :value="name">{{ name }}</option>
        </select>
        <input
          type="number"
          placeholder="Audio-ID"
          aria-label="Audio-ID"
          min="0"
          max="4294967295"
          v-model="audioId"
        />
      </div>
      <div class="section-head">
        <small v-if="loading" class="inline-actions"
          ><Loader2 class="animate-spin" />{{ t('working') }}</small
        >
        <small v-else
          >{{ total ? offset + 1 : 0 }} – {{ offset + items.length }} {{ t('fig.of') }}
          {{ total }}</small
        >
        <button
          class="text-action"
          v-if="query || language || category || audioId !== ''"
          @click="clear"
        >
          <X />{{ t('fig.clear') }}
        </button>
      </div>
      <p v-if="failed" class="alert">{{ t('loadError') }}</p>
      <div v-else-if="items.length" class="figures-grid" :aria-busy="loading">
        <button
          v-for="figure in items"
          :key="figure.id"
          class="fig-card"
          @click="selected = figure"
        >
          <FigurePicture :figure="figure" />
          <div class="fig-info">
            <small class="truncate">{{ figure.series || figure.category || figure.model }}</small>
            <strong :title="label(figure)">{{ label(figure) }}</strong>
            <small class="truncate">{{
              [figure.language, figure.model].filter(Boolean).join(' · ')
            }}</small>
          </div>
          <span class="fig-custom" v-if="figure.custom">{{ t('fig.local') }}</span>
        </button>
      </div>
      <div v-else-if="!loading" class="empty"><SlidersHorizontal />{{ t('noResults') }}</div>
      <div v-if="total > limit" class="pagination">
        <Button
          variant="outline"
          :disabled="!offset || loading"
          :aria-label="t('fig.back')"
          @click="page(-1)"
          ><ChevronLeft
        /></Button>
        <span>{{ Math.floor(offset / limit) + 1 }} / {{ Math.ceil(total / limit) }}</span>
        <Button
          variant="outline"
          :disabled="offset + limit >= total || loading"
          :aria-label="t('fig.next')"
          @click="page(1)"
          ><ChevronRight
        /></Button>
      </div>
    </section>
  </div>
  <FigureDialog v-if="selected" :figure="selected" @close="selected = undefined" />
</template>

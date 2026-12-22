<script setup lang="ts">
import { ref, watch, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Link2Off, RotateCcw } from 'lucide-vue-next'
import { api } from '../api'
import { useCatalog, label, type Figure, type Target, type Results } from '../catalog'
import FigurePicture from './FigurePicture.vue'
const props = defineProps<{ target: Target; identifier: string }>()
const choice = defineModel<Figure | null>()
const { t } = useI18n()
const catalog = useCatalog()
const query = ref('')
const matches = ref<Figure[]>([])
const error = ref(false)
const loaded = ref(false)
const linked = computed(() => catalog.links[props.target][props.identifier])
const chosen = computed(() => (choice.value === undefined ? linked.value : choice.value))
const manual = computed(() => catalog.manual(props.target, props.identifier))
watch(query, (value, _old, cleanup) => {
  loaded.value = false
  error.value = false
  matches.value = []
  if (!value.trim()) return
  let stale = false
  const timer = window.setTimeout(async () => {
    try {
      const rows = await api<Results>(
        '/catalog?' + new URLSearchParams({ q: value.trim(), limit: '8' }),
      )
      if (!stale) matches.value = rows.items
    } catch {
      if (!stale) error.value = true
    } finally {
      if (!stale) loaded.value = true
    }
  }, 220)
  cleanup(() => {
    stale = true
    clearTimeout(timer)
  })
})
function change(value: Figure | null | undefined) {
  choice.value = value
  query.value = ''
}
</script>
<template>
  <details v-if="catalog.status?.total" class="figure-picker">
    <summary>
      {{ t('fig.figure') }} ·
      {{ label(chosen || undefined) || t(choice === null ? 'fig.auto' : 'fig.select') }}
    </summary>
    <div class="fields mt-4">
      <div class="row" v-if="chosen">
        <FigurePicture :figure="chosen" />
        <div class="grow min-w-0">
          <strong>{{ label(chosen) }}</strong>
          <p>{{ chosen.model }} · {{ t(choice || manual ? 'fig.manual' : 'fig.auto') }}</p>
        </div>
        <button
          v-if="choice || manual"
          type="button"
          class="icon"
          :title="t('fig.resetLink')"
          :aria-label="t('fig.resetLink')"
          @click="change(manual ? null : undefined)"
        >
          <Link2Off />
        </button>
      </div>
      <button v-if="choice === null" type="button" class="text-action" @click="change(undefined)">
        <RotateCcw />{{ t('undo') }}
      </button>
      <p>{{ t('fig.preference') }}</p>
      <input
        type="search"
        maxlength="180"
        v-model="query"
        @keydown.enter.prevent
        :placeholder="t('fig.find')"
        :aria-label="t('fig.find')"
      />
      <div v-if="matches.length" class="scroll-list">
        <button
          class="row pick"
          v-for="figure in matches"
          :key="figure.id"
          type="button"
          @click="change(figure)"
        >
          <FigurePicture :figure="figure" />
          <span class="min-w-0"
            ><strong class="block truncate">{{ label(figure) }}</strong
            ><small>{{ figure.model }} · {{ figure.language }}</small></span
          >
        </button>
      </div>
      <p v-else-if="loaded">{{ t(error ? 'loadError' : 'noResults') }}</p>
    </div>
  </details>
</template>

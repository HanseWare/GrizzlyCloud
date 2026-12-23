<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ChevronsDown, RefreshCw } from 'lucide-vue-next'
import { api, type Stats } from '../api'
import { type LiveEvent } from '../model'
import { useLibrary } from '../store'
import History from '../components/History.vue'
import StatsPanel from '../components/StatsPanel.vue'
import Button from '../components/ui/button/Button.vue'
import SectionHead from '../components/SectionHead.vue'
const { t } = useI18n()
const library = useLibrary()
const days = ref(30)
const box = ref('')
const tag = ref('')
const kind = ref('')
const stats = ref<Stats>()
const events = ref<LiveEvent[]>([])
const more = ref(false)
const busy = ref(false)
const failed = ref(false)
const statError = ref(false)
let generation = 0
let statGeneration = 0
const count = 50
async function history(append = false) {
  const token = ++generation
  busy.value = true
  const query = new URLSearchParams({ limit: String(count) })
  if (box.value) query.set('box', box.value)
  if (tag.value) query.set('ruid', tag.value)
  if (kind.value) query.set('kind', kind.value)
  if (append && events.value.length) query.set('before', String(events.value.at(-1)!.id))
  try {
    const result = await api<LiveEvent[]>('/history?' + query)
    if (token !== generation) return
    events.value = append ? [...events.value, ...result] : result
    more.value = result.length === count
    failed.value = false
  } catch {
    if (token === generation) failed.value = true
  } finally {
    if (token === generation) busy.value = false
  }
}
async function loadStats() {
  const token = ++statGeneration
  try {
    const result = await api<Stats>('/stats?days=' + days.value)
    if (token !== statGeneration) return
    stats.value = result
    statError.value = false
  } catch {
    if (token === statGeneration) statError.value = true
  }
}
watch(days, loadStats, { immediate: true })
watch(
  [box, tag, kind],
  () => {
    events.value = []
    void history()
  },
  { immediate: true },
)
watch(
  () => library.state.events[0]?.id,
  (id, previous) => {
    if (!id || !previous || id <= previous) return
    const latest = library.state.events.filter((item) => item.id > previous)
    if (latest.some((item) => item.kind.startsWith('playback.'))) void loadStats()
    const matches = latest.filter(
      (item) =>
        (!box.value || box.value === item.box) &&
        (!tag.value || item.ruid === tag.value) &&
        (!kind.value || item.kind === kind.value),
    )
    events.value = [
      ...matches,
      ...events.value.filter((event) => !matches.some((item) => item.id === event.id)),
    ]
  },
)
</script>
<template>
  <header>
    <h1>{{ t('activity') }}</h1>
  </header>
  <div class="sections">
    <p v-if="statError" class="alert">
      {{ t('loadError') }} <button class="underline" @click="loadStats">{{ t('retry') }}</button>
    </p>
    <StatsPanel v-if="stats" :stats="stats">
      <select :aria-label="t('range')" v-model.number="days" class="period">
        <option v-for="n in [7, 30, 90]" :value="n">{{ t('days', { n }) }}</option>
      </select>
    </StatsPanel>
    <section class="panel activity">
      <SectionHead :title="t('history')"
        ><button class="icon" :aria-label="t('refresh')" @click="history()"><RefreshCw /></button
      ></SectionHead>
      <div class="filter-bar">
        <select :aria-label="t('devices')" v-model="box">
          <option value="">{{ t('allDevices') }}</option>
          <option v-for="item in library.boxes" :value="item.id">{{ item.name || item.id }}</option>
        </select>
        <select :aria-label="t('tags')" v-model="tag">
          <option value="">{{ t('allTags') }}</option>
          <option v-for="item in library.state.tags" :value="item.ruid">
            {{ item.name || item.uid }}
          </option>
        </select>
        <select :aria-label="t('filter')" v-model="kind">
          <option value="">{{ t('allEvents') }}</option>
          <option
            v-for="key in [
              'playback.started',
              'playback.stopped',
              'tag.valid',
              'content.requested',
              'content.missing',
              'redownload.queued',
              'redownload.cancelled',
              'redownload.sent',
              'media.added',
              'job.failed',
            ]"
            :value="key"
          >
            {{ t('event.' + key.replace('.', '_')) }}
          </option>
        </select>
      </div>
      <p class="alert" v-if="failed">{{ t('loadError') }}</p>
      <History :items="events" />
      <Button
        v-if="more"
        class="w-full mt-4"
        variant="outline"
        @click="history(true)"
        :disabled="busy"
        ><ChevronsDown />{{ t('more') }}</Button
      >
    </section>
  </div>
</template>

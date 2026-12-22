<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { CheckCircle2, CircleAlert, CircleSlash, Clock, Loader2, Link2, X } from 'lucide-vue-next'
import { useInterface, useLibrary, active } from '../store'
import { api, type Job } from '../api'
import { date } from '../format'
import Button from './ui/button/Button.vue'
const props = defineProps<{ ids?: string[] }>()
const { t } = useI18n()
const library = useLibrary()
const ui = useInterface()
const error = ref('')
const icons = {
  queued: Clock,
  running: Loader2,
  completed: CheckCircle2,
  failed: CircleAlert,
  cancelled: CircleSlash,
}
const rows = computed(() => library.jobs.filter((job) => !props.ids || props.ids.includes(job.id)))
function jobProblem(job: Job) {
  if (job.error?.includes('512 MiB')) return t('outputSize')
  if (job.kind === 'radio') return t('stationError')
  if (job.kind === 'playlist' || job.kind === 'audiobook') return t('mixError')
  return t('convertError')
}
async function stop(job: Job) {
  error.value = ''
  try {
    await api('/jobs/' + job.id, 'DELETE')
  } catch {
    error.value = 'jobCancelError'
  } finally {
    await library.refreshJobs()
  }
}
</script>
<template>
  <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
  <div v-if="!rows.length" class="empty">{{ t('emptyJobs') }}</div>
  <div v-for="job in rows" :key="job.id" class="row py-4">
    <span class="tile" :class="job.status"
      ><component :is="icons[job.status]" :class="{ 'animate-spin': job.status === 'running' }"
    /></span>
    <div class="grow min-w-0">
      <strong class="block truncate">{{ job.title }}</strong>
      <p>
        {{ t(job.status === 'running' ? 'processing' : job.status) }}
        <template v-if="active(job)">· {{ job.progress }} %</template
        ><small v-else> · {{ date(job.created_at, true) }}</small>
      </p>
      <progress v-if="active(job)" :value="job.progress" max="100" class="w-full" />
      <small v-if="job.error" class="danger" :title="job.error">{{ jobProblem(job) }}</small>
    </div>
    <button v-if="active(job)" class="icon" :aria-label="t('cancel')" @click="stop(job)">
      <X />
    </button>
    <Button
      v-else-if="job.media_id && library.indexed.has(job.media_id)"
      variant="outline"
      @click="ui.show({ type: 'tag', media: library.indexed.get(job.media_id!) })"
      :aria-label="t('link')"
      ><Link2 /><span class="not-small">{{ t('link') }}</span></Button
    >
  </div>
</template>

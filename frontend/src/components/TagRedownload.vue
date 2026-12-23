<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Download, RefreshCw } from 'lucide-vue-next'
import { api, ApiError } from '../api'
import { useLibrary } from '../store'
import messages from '../locales/redownload'
import Button from './ui/button/Button.vue'

type Entry = {
  box_id: string
  name: string
  source: 'local' | 'cloud' | null
  pending: boolean
  reason: 'blocked' | 'missing' | 'private' | 'disabled' | 'excluded' | null
}
const props = defineProps<{ ruid: string; edited: boolean }>()
const busy = defineModel<boolean>('busy', { required: true })
const { t } = useI18n({ useScope: 'local', messages })
const library = useLibrary()
const path = '/tags/' + encodeURIComponent(props.ruid) + '/redownloads'
const entries = ref<Entry[]>([])
const selected = ref('')
const row = computed(() => entries.value.find((entry) => entry.box_id === selected.value))
const count = computed(() => entries.value.filter((entry) => entry.pending).length)
const expanded = ref(false)
const loading = ref(false)
const error = ref('')
const notice = ref('')
async function refresh() {
  if (busy.value || loading.value) return
  loading.value = true
  try {
    const next = await api<Entry[]>(path)
    if (!entries.value.length && next.length === 1) selected.value = next[0].box_id
    else if (!next.some((entry) => entry.box_id === selected.value)) selected.value = ''
    entries.value = next
    error.value = ''
  } catch (e) {
    entries.value = []
    error.value = e instanceof ApiError && e.status === 404 ? 'unknown' : 'failed'
  } finally {
    loading.value = false
  }
}
function reload() {
  notice.value = ''
  void refresh()
}
onMounted(refresh)
watch(expanded, (open) => {
  if (open) void refresh()
})
watch(
  () => library.state,
  () => {
    if (expanded.value || count.value) void refresh()
  },
)
watch(selected, () => {
  notice.value = ''
})
async function change(cancel: boolean) {
  const target = row.value
  if (busy.value || loading.value || !target || cancel !== target.pending) return
  if (!cancel && (props.edited || !target.source || target.reason)) return
  busy.value = true
  notice.value = ''
  let reload = false
  try {
    const updated = await api<Entry>(
      path + '/' + encodeURIComponent(target.box_id),
      cancel ? 'DELETE' : 'PUT',
    )
    entries.value = entries.value.map((entry) =>
      entry.box_id === updated.box_id ? updated : entry,
    )
    if (cancel && !updated.pending) notice.value = 'canceled'
  } catch (e) {
    if (e instanceof ApiError && e.status === 404 && e.detail !== 'Unknown box') {
      entries.value = []
      error.value = 'unknown'
    } else {
      notice.value = e instanceof ApiError && e.status === 409 ? 'denied' : 'failed'
      reload = true
    }
  } finally {
    busy.value = false
  }
  if (reload) await refresh()
  void library.refresh(false)
}
</script>

<template>
  <details
    class="advanced-settings"
    @toggle="expanded = ($event.target as HTMLDetailsElement).open"
  >
    <summary class="cursor-pointer font-semibold">
      {{ t('title') }}<span v-if="count"> · {{ t('pending') }} ({{ count }})</span>
    </summary>
    <div class="grid min-w-0 gap-3 pt-3">
      <div class="flex items-end gap-2">
        <label v-if="entries.length" class="grow"
          >{{ t('choose') }}
          <select v-model="selected">
            <option value="" disabled>{{ t('choose') }}</option>
            <option v-for="entry in entries" :key="entry.box_id" :value="entry.box_id">
              {{ entry.name ? entry.name + ' · ' : '' }}{{ entry.box_id
              }}{{ entry.pending ? ' · ' + t('pending') : '' }}
            </option>
          </select>
        </label>
        <p v-else class="grow" role="status">{{ t(error || (loading ? 'loading' : 'none')) }}</p>
        <button
          type="button"
          class="icon"
          :disabled="loading"
          :aria-label="t('refresh')"
          @click="reload"
        >
          <RefreshCw />
        </button>
      </div>
      <template v-if="row">
        <p role="status">
          <strong v-if="row.pending">{{ t('pending') }} · </strong>
          {{ t(row.reason || row.source || 'failed') }}
        </p>
        <template v-if="row.pending">
          <p v-if="row.source && !row.reason">{{ t('sync') }}</p>
          <small>{{ t('received') }}</small>
          <Button type="button" variant="outline" :disabled="loading" @click="change(true)">{{
            t('cancel')
          }}</Button>
        </template>
        <template v-else-if="row.source && !row.reason">
          <small v-if="edited">{{ t('edited') }}</small>
          <small v-else>{{ t('caution') }}</small>
          <Button
            type="button"
            variant="outline"
            :disabled="loading || edited"
            @click="change(false)"
          >
            <Download />{{ t('queue') }}
          </Button>
        </template>
        <p v-if="notice && !row.pending" role="status">{{ t(notice) }}</p>
      </template>
    </div>
  </details>
</template>

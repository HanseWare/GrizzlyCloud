<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { Upload, X } from 'lucide-vue-next'
import { useLibrary } from '../store'
import { ApiError, uploadJob } from '../api'
import Modal from './Modal.vue'
import Jobs from './Jobs.vue'
const props = defineProps<{ files?: File[] }>()
const library = useLibrary()
const { t } = useI18n()
const input = ref<HTMLInputElement>()
const sending = ref('')
const progress = ref(0)
const ids = ref<string[]>([])
const failures = ref<{ name: string; key: string }[]>([])
const over = ref(false)
let ctrl: AbortController
async function send(files: File[]) {
  over.value = false
  if (!files.length || sending.value) return
  ctrl = new AbortController()
  if (input.value) input.value.value = ''
  failures.value = []
  for (const file of files) {
    if (ctrl.signal.aborted) break
    if (
      !/\.(taf|wav|mp3|m4a|m4b|flac|ogg|opus)$/i.test(file.name) ||
      !file.size ||
      file.size > 512 * 1024 * 1024
    ) {
      failures.value.push({ name: file.name, key: 'invalid' })
      continue
    }
    sending.value = file.name
    progress.value = 0
    try {
      const job = await uploadJob(file, (n) => (progress.value = n), ctrl.signal)
      ids.value.unshift(job.id)
      library.received(job)
    } catch (error) {
      if (!ctrl.signal.aborted)
        failures.value.push({
          name: file.name,
          key: error instanceof ApiError && error.status === 429 ? 'queueFull' : 'uploadError',
        })
    }
  }
  sending.value = ''
}
onMounted(() => {
  if (props.files) void send(props.files)
})
</script>
<template>
  <Modal :title="t('addMedia')" :busy="!!sending">
    <div v-if="sending" class="row">
      <div class="grow min-w-0">
        <strong class="block truncate">{{ sending }}</strong>
        <progress class="w-full mt-2" :value="progress" max="100" />
        <p>{{ progress >= 100 ? t('working') : progress + '%' }}</p>
      </div>
      <button class="icon" :aria-label="t('cancel')" @click="ctrl.abort()"><X /></button>
    </div>
    <template v-else>
      <button
        class="drop"
        :class="{ dragOver: over }"
        @dragover.prevent="over = true"
        @dragleave="over = false"
        @drop.prevent="send(Array.from($event.dataTransfer?.files ?? []))"
        @click="input?.click()"
      >
        <Upload class="accent" /><strong>{{ t('drop') }}</strong
        ><span>{{ t('browse') }}</span
        ><small>{{ t('dropDetail') }}</small>
      </button>
      <input
        ref="input"
        type="file"
        multiple
        hidden
        accept=".taf,.mp3,.flac,.wav,.m4a,.m4b,.ogg,.opus"
        @change="send(Array.from(input?.files ?? []))"
      />
    </template>
    <p v-for="failure in failures" class="alert" role="alert">
      {{ failure.name }} · {{ t(failure.key) }}
    </p>
    <template v-if="ids.length">
      <p class="mt-4">{{ t('jobsHint') }}</p>
      <Jobs :ids="ids" />
    </template>
  </Modal>
</template>

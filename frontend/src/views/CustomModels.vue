<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Download, Plus, FileUp, Boxes } from 'lucide-vue-next'
import { useTools } from '../locales/tools'
import { useCatalog, parseAudioIds, type Results } from '../catalog'
import { api, multipart } from '../api'
import { useInterface } from '../store'
import CatalogHistory from '../components/CatalogHistory.vue'
import Button from '../components/ui/button/Button.vue'
import Modal from '../components/Modal.vue'
import Catalog from './Catalog.vue'
const x = useTools()
const { t } = useI18n()
const catalog = useCatalog()
const ui = useInterface()
const show = ref(false)
const busy = ref(false)
const error = ref('')
const input = ref<HTMLInputElement>()
const empty = () => ({
  model: '',
  title: '',
  series: '',
  episodes: '',
  category: '',
  language: '',
  tracks: '',
  ids: '',
})
const draft = ref(empty())
async function upload(file?: File) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (!file) {
      const { tracks, ids, ...props } = draft.value
      const audio_id = parseAudioIds(ids)
      if (!audio_id) {
        error.value = t('fig.invalidIds')
        return
      }
      const rows = await api<Results>('/catalog?limit=100&q=' + encodeURIComponent(props.model))
      if (rows.items.some((item) => item.model.toLowerCase() === props.model.toLowerCase())) {
        error.value = x('exists')
        return
      }
      const json = JSON.stringify([
        {
          ...props,
          audio_id,
          tracks: tracks
            .split('\n')
            .map((v) => v.trim())
            .filter(Boolean),
        },
      ])
      file = new File([json], 'tonies.custom.json', { type: 'application/json' })
    }
    if (file.size > 32 * 1024 * 1024) throw Error()
    await api('/catalog/import', 'POST', multipart(file))
    await catalog.refresh()
    ui.notify('saved')
    show.value = false
    draft.value = empty()
  } catch {
    error.value = t('fig.invalidJson')
  } finally {
    busy.value = false
    if (input.value) input.value.value = ''
  }
}
function open() {
  error.value = ''
  show.value = true
}
</script>
<template>
  <header class="wrap">
    <div>
      <h1>{{ x('models') }}</h1>
      <p>{{ x('custom') }} · {{ catalog.status?.custom ?? 0 }}</p>
    </div>
    <div class="inline-actions">
      <a
        class="icon"
        :title="x('export')"
        :aria-label="x('export')"
        href="/api/catalog/export/custom"
        download
        ><Download
      /></a>
      <input
        hidden
        ref="input"
        type="file"
        accept=".json"
        @change="input?.files?.length && upload(input.files[0])"
      />
      <Button variant="outline" :disabled="busy" @click="input?.click()"><FileUp />JSON</Button>
      <Button :disabled="busy" @click="open"><Plus />{{ x('addModel') }}</Button>
    </div>
  </header>
  <CatalogHistory />
  <p class="alert" role="alert" v-if="error && !show">{{ error }}</p>
  <section class="panel empty" v-if="!catalog.status?.total">
    <Boxes />{{ x('noCustom') }}
    <p>{{ x('modelHint') }}</p>
  </section>
  <Catalog custom />
  <Modal v-if="show" :busy="busy" wide :title="x('addModel')" @close="show = false">
    <form class="fields" @submit.prevent="upload()">
      <p>{{ x('modelHint') }}</p>
      <div class="paired">
        <label>{{ x('model') }}<input v-model.trim="draft.model" required maxlength="128" /></label>
        <label
          >{{ t('nameTitle') }}<input v-model.trim="draft.title" required maxlength="512"
        /></label>
        <label v-for="name in ['series', 'episodes', 'category', 'language'] as const"
          >{{ t('fig.' + name)
          }}<input
            v-model.trim="draft[name]"
            :maxlength="name === 'language' ? 32 : name === 'category' ? 128 : 512"
        /></label>
      </div>
      <label>Audio-IDs<input v-model="draft.ids" placeholder="123, 456" /></label>
      <label
        >{{ t('fig.tracks')
        }}<textarea v-model="draft.tracks" rows="3" :placeholder="t('fig.lines')" />
      </label>
      <p v-if="error" role="alert" class="alert">{{ error }}</p>
      <Button :disabled="busy || !draft.model || !draft.title" type="submit"
        ><Plus />{{ x('addModel') }}</Button
      >
    </form>
  </Modal>
</template>

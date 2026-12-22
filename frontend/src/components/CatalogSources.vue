<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { CloudDownload, FileUp, Loader2, ImageIcon } from 'lucide-vue-next'
import { useCatalog } from '../catalog'
import { api, multipart } from '../api'
import { useInterface } from '../store'
import Button from './ui/button/Button.vue'
const { t } = useI18n()
const catalog = useCatalog()
const ui = useInterface()
const url = ref('')
const online = ref(catalog.status?.online_covers ?? false)
const resetSource = ref(false)
const hours = ref(catalog.status?.auto_update_hours ?? 0)
const busy = ref(false)
const error = ref('')
const input = ref<HTMLInputElement>()
async function run(action: 'refresh' | 'import' | 'settings', files?: FileList | null) {
  if (busy.value) return
  const file = files?.[0]
  if (
    action === 'import' &&
    (!file ||
      files?.length !== 1 ||
      !file.name.toLowerCase().endsWith('.json') ||
      file.size > 32 * 1024 * 1024)
  ) {
    error.value = 'fig.invalidJson'
    return
  }
  busy.value = true
  error.value = ''
  let applied = false
  try {
    if (action === 'import' && file) await api('/catalog/import', 'POST', multipart(file))
    if (action === 'refresh')
      await api(
        '/catalog/refresh',
        'POST',
        resetSource.value ? { url: '' } : url.value.trim() ? { url: url.value.trim() } : {},
      )
    applied = true
    if (action === 'settings' || online.value !== catalog.status?.online_covers)
      await api('/catalog/settings', 'PUT', {
        online_covers: online.value,
        ...(action === 'settings' ? { auto_update_hours: hours.value } : {}),
      })
    if (action === 'refresh') {
      url.value = ''
      resetSource.value = false
    }
    ui.notify(action === 'settings' ? 'saved' : 'fig.loaded')
  } catch {
    error.value = applied ? 'saveError' : action === 'import' ? 'fig.invalidJson' : 'fig.offline'
  } finally {
    await catalog.refresh()
    if (input.value) input.value.value = ''
    busy.value = false
  }
}
</script>
<template>
  <section class="panel source-panel">
    <fieldset :disabled="busy" class="fields">
      <div class="source-grid">
        <form class="fields" @submit.prevent="run('refresh')">
          <h3 class="inline-actions"><CloudDownload />{{ t('fig.online') }}</h3>
          <p>{{ t('fig.onlineHint') }}</p>
          <label v-if="!resetSource"
            >{{ t('fig.location')
            }}<input
              type="url"
              pattern="https://.+"
              v-model.trim="url"
              :placeholder="catalog.status?.source_url"
              maxlength="2048"
          /></label>
          <label class="toggle"
            ><input type="checkbox" v-model="resetSource" />{{ t('fig.standard') }}</label
          >
          <Button type="submit"><CloudDownload />{{ t('fig.fetch') }}</Button>
        </form>
        <div class="fields">
          <h3 class="inline-actions"><FileUp />{{ t('fig.import') }}</h3>
          <p>{{ t('fig.localHint') }}</p>
          <button
            class="drop"
            @click="input?.click()"
            @dragover.prevent
            @drop.prevent="run('import', $event.dataTransfer?.files)"
          >
            <FileUp class="accent" /><strong>{{ t('fig.drop') }}</strong
            ><small>JSON · 32 MiB</small>
          </button>
          <input
            type="file"
            hidden
            ref="input"
            accept=".json,application/json"
            @change="run('import', input?.files)"
          />
        </div>
      </div>
      <div class="cover-setting">
        <span class="tile"><ImageIcon /></span>
        <div class="grow">
          <label class="toggle"
            ><input type="checkbox" v-model="online" />{{ t('fig.allowCovers') }}</label
          >
          <p>{{ t('fig.coverHint') }}</p>
        </div>
      </div>
      <div class="cover-setting">
        <div class="grow">
          <label
            >{{ t('fig.autoUpdate')
            }}<input type="number" v-model.number="hours" min="0" max="168" step="1" required
          /></label>
          <p>{{ t('fig.autoHint') }}</p>
          <p v-if="catalog.status?.last_error" role="alert" class="danger">
            {{ t('fig.offline') }}
          </p>
        </div>
        <Button
          :disabled="
            !Number.isInteger(hours) ||
            hours < 0 ||
            hours > 168 ||
            (online === catalog.status?.online_covers &&
              hours === catalog.status?.auto_update_hours)
          "
          variant="outline"
          @click="run('settings')"
          >{{ t('save') }}</Button
        >
      </div>
      <p class="inline-actions" role="status" v-if="busy">
        <Loader2 class="animate-spin" />{{ t('working') }}
      </p>
      <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
    </fieldset>
  </section>
</template>

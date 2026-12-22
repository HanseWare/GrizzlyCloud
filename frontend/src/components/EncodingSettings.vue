<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { api } from '../api'
import { useEncoding, type Encoding } from '../encoding'
import Button from './ui/button/Button.vue'

const label = useEncoding()
const { t, locale } = useI18n()
const options = ref<Encoding>()
const busy = ref(false)
const failed = ref(false)
const saved = ref(false)

async function sync(write: boolean) {
  busy.value = true
  failed.value = false
  saved.value = false
  try {
    options.value = await api<Encoding>(
      '/encoding',
      write ? 'PUT' : 'GET',
      write ? options.value : undefined,
    )
    saved.value = write
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
function reset() {
  options.value = {
    bitrate: 124400,
    stream_buffer_ms: 4000,
    stream_restart: false,
    sweep_startup_buffer: false,
    sweep_delay_ms: 2000,
    stream_max_mib: 192,
    capture_max_mib: 12,
  }
  saved.value = false
}
onMounted(() => sync(false))
</script>

<template>
  <details class="panel mb-5">
    <summary>{{ label('heading') }}</summary>
    <form v-if="options" @submit.prevent="sync(true)" @input="saved = false">
      <fieldset class="fields" :disabled="busy">
        <p>{{ label('scope') }}</p>
        <div class="encoding-grid">
          <label>
            {{ label('rate') }}
            <select v-model.number="options.bitrate">
              <option v-for="rate in [64000, 96000, 124400, 128000]" :key="rate" :value="rate">
                {{ (rate / 1000).toLocaleString(locale) }} kbit/s
                {{ rate === 124400 ? ' · ' + label('recommended') : '' }}
              </option>
            </select>
            <small>{{ label('compatibility') }}</small>
          </label>
          <label>
            {{ label('burst') }}
            <input
              v-model.number="options.stream_buffer_ms"
              type="number"
              min="0"
              max="4000"
              required
            />
            <small>{{ label('burstHint') }}</small>
          </label>
          <label>
            {{ label('live') }}
            <input
              v-model.number="options.stream_max_mib"
              type="number"
              min="1"
              max="192"
              required
            />
          </label>
          <label>
            {{ label('capture') }}
            <input
              v-model.number="options.capture_max_mib"
              type="number"
              min="1"
              max="12"
              required
            />
          </label>
        </div>
        <div class="encoding-grid">
          <div class="grid gap-2">
            <label class="toggle"
              ><input type="checkbox" v-model="options.stream_restart" />{{
                label('reconnect')
              }}</label
            >
            <small>{{ label('retryHint') }}</small>
          </div>
          <div class="grid gap-2">
            <label class="toggle"
              ><input type="checkbox" v-model="options.sweep_startup_buffer" />{{
                label('sweep')
              }}</label
            >
            <small>{{ label('sweepHint') }}</small>
            <label v-if="options.sweep_startup_buffer"
              >{{ label('delay') }}
              <input
                v-model.number="options.sweep_delay_ms"
                type="number"
                min="0"
                max="10000"
                required
              />
            </label>
          </div>
        </div>
        <div class="inline-actions">
          <Button type="submit">{{ t('save') }}</Button>
          <Button type="button" variant="outline" @click="reset">{{ label('reset') }}</Button>
          <small v-if="saved" role="status">{{ label('saved') }}</small>
        </div>
      </fieldset>
    </form>
    <p v-if="failed" class="alert" role="alert">{{ t('saveError') }}</p>
  </details>
</template>

<style scoped>
.encoding-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 230px), 1fr));
  align-items: start;
  gap: 18px;
}
.encoding-grid input[type='number'],
.encoding-grid select {
  min-width: 0;
  width: 100%;
}
</style>

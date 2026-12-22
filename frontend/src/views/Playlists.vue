<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ListMusic, Plus, Download, Play, Pencil, Nfc, FileUp, FileDown } from 'lucide-vue-next'
import { useLibrary, useInterface } from '../store'
import { useTools } from '../locales/tools'
import { matches, duration } from '../format'
import Button from '../components/ui/button/Button.vue'
import FilterBar from '../components/FilterBar.vue'
import Cover from '../components/Cover.vue'
import CollectionEditor from '../components/CollectionEditor.vue'
import { usePlaylists, type TapPreview } from '../playlists'
const x = useTools()
const { t } = useI18n()
const library = useLibrary()
const ui = useInterface()
const tap = usePlaylists()
const picker = ref<HTMLInputElement>()
const preview = ref<TapPreview>()
const reading = ref(false)
const warning = ref<'invalid' | 'failed' | 'unavailable'>()
const exported = ref(false)

async function openTap() {
  const file = picker.value?.files?.[0]
  if (!file || !picker.value) return
  picker.value.value = ''
  warning.value = undefined
  exported.value = false
  if (file.size > 256 * 1024) {
    warning.value = 'invalid'
    return
  }
  reading.value = true
  try {
    const response = await fetch('/api/playlists/tap/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: file,
    })
    if (response.status === 401) return window.location.replace('/login')
    if (!response.ok) {
      warning.value = [413, 422].includes(response.status) ? 'invalid' : 'failed'
      return
    }
    preview.value = await response.json()
  } catch {
    warning.value = 'failed'
  } finally {
    reading.value = false
  }
}

async function downloadTap(id: string) {
  warning.value = undefined
  exported.value = false
  try {
    const response = await fetch('/api/media/' + id + '/tap')
    if (response.status === 401) return window.location.replace('/login')
    if (!response.ok) {
      warning.value = response.status === 409 ? 'unavailable' : 'failed'
      return
    }
    const link = document.createElement('a')
    link.href = URL.createObjectURL(await response.blob())
    link.download = id + '.tap'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(link.href), 10000)
    exported.value = true
  } catch {
    warning.value = 'failed'
  }
}

const query = ref('')
const kind = ref('allTypes')
const items = computed(() =>
  library.state.media.filter((item) => {
    const d = library.details[item.id]
    return (
      d &&
      ['playlist', 'audiobook'].includes(d.kind) &&
      (kind.value === 'allTypes' || d.kind === kind.value) &&
      matches(query.value, item.title, d.artist, d.album, ...d.chapters.map((c) => c.title))
    )
  }),
)
</script>
<template>
  <header class="wrap">
    <div>
      <h1>{{ x('playlists') }}</h1>
      <p>{{ x('mixHint') }}</p>
    </div>
    <div class="inline-actions">
      <input
        hidden
        ref="picker"
        type="file"
        accept=".tap,.json,application/json"
        @change="openTap"
      />
      <Button variant="outline" :disabled="reading" @click="picker?.click()"
        ><FileUp />{{ tap(reading ? 'read' : 'open') }}</Button
      >
      <Button @click="ui.show(library.state.media.length ? { type: 'mix' } : { type: 'upload' })"
        ><Plus />{{ t(library.state.media.length ? 'newMix' : 'addMedia') }}</Button
      >
    </div>
  </header>
  <p v-if="warning" class="alert" role="alert">{{ tap(warning) }}</p>
  <p v-if="exported" role="status">{{ tap('exported') }}</p>
  <CollectionEditor v-if="preview" :tap="preview" @close="preview = undefined" />
  <section class="panel">
    <FilterBar v-model="query"
      ><select v-model="kind" :aria-label="t('kind')">
        <option v-for="value in ['allTypes', 'playlist', 'audiobook']" :value="value">
          {{ t(value) }}
        </option>
      </select></FilterBar
    >
    <div class="empty" v-if="!items.length">
      <ListMusic />{{ query || kind !== 'allTypes' ? t('noResults') : x('emptyMix') }}
    </div>
    <article v-for="m in items" :key="m.id" class="row collection-row">
      <button @click="ui.play(m.id)" :aria-label="x('listen') + ' · ' + m.title">
        <Cover :id="m.id" />
      </button>
      <div class="grow min-w-0">
        <small
          >{{ t(library.details[m.id].kind) }} ·
          {{ duration(library.details[m.id].duration_ms) }}</small
        >
        <h3 class="truncate">{{ m.title }}</h3>
        <details>
          <summary>{{ x('chapters') }} · {{ m.chapters }}</summary>
          <button
            class="row pick"
            v-for="(c, i) in library.details[m.id].chapters"
            :key="i"
            @click="ui.play(m.id, c.start_ms / 1000)"
          >
            <Play />{{ c.title }}
          </button>
        </details>
      </div>
      <div class="inline-actions">
        <Button variant="outline" @click="ui.show({ type: 'mix', media: m })"
          ><ListMusic />{{ x('edit') }}</Button
        >
        <button class="icon" :aria-label="t('link')" @click="ui.show({ type: 'tag', media: m })">
          <Nfc />
        </button>
        <button
          class="icon"
          :aria-label="t('nameTitle')"
          @click="ui.show({ type: 'media', media: m })"
        >
          <Pencil />
        </button>
        <button
          class="icon"
          :aria-label="tap('save') + ' · ' + m.title"
          :title="tap('save')"
          @click="downloadTap(m.id)"
        >
          <FileDown />TAP
        </button>
        <a
          class="icon"
          :aria-label="x('download')"
          :href="'/api/media/' + m.id + '/download'"
          download
          ><Download
        /></a>
      </div>
    </article>
  </section>
</template>

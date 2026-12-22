<script setup lang="ts">
import { ref, computed, nextTick } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  ArrowUp,
  ArrowDown,
  Plus,
  X,
  GripVertical,
  AudioLines,
  Play,
  Replace,
} from 'lucide-vue-next'
import { useInterface, useLibrary } from '../store'
import { ApiError, api, type Job } from '../api'
import { matches, duration } from '../format'
import { type Media } from '../model'
import Modal from './Modal.vue'
import Button from './ui/button/Button.vue'
import Cover from './Cover.vue'
import FilterBar from './FilterBar.vue'
import { usePlaylists, type TapPreview, type TapTrack } from '../playlists'
const props = defineProps<{ media?: Media; radio?: boolean; tap?: TapPreview }>()
const emit = defineEmits<{ close: [] }>()
const p = usePlaylists()
const { t } = useI18n()
const library = useLibrary()
const ui = useInterface()
const sources = props.media ? library.details[props.media.id] : undefined
const live = ref(false)
const moveLinks = ref(false)
const title = ref(props.tap?.name || props.media?.title || '')
const kind = ref(sources?.kind || 'playlist')
const url = ref('')
const seconds = ref(60)
const query = ref('')
const original =
  sources?.chapters?.map((chapter) =>
    chapter.media_id ? library.indexed.get(chapter.media_id) : undefined,
  ) ?? []
const missing = original.filter((item) => !item).length
function local(item: Media): TapTrack {
  return { media_id: item.id, name: item.title, match: 'manual', filename: '' }
}
const items = ref<TapTrack[]>(
  props.tap
    ? props.tap.tracks.map((track) => ({
        ...track,
        name: track.name || library.indexed.get(track.media_id ?? '')?.title || '',
      }))
    : original.filter((item): item is Media => !!item).map(local),
)
const selecting = ref<TapTrack>()
const listening = ref<TapTrack>()
const picker = ref<HTMLElement>()
const unresolved = computed(
  () =>
    items.value.filter((track) => !track.media_id || !library.indexed.has(track.media_id)).length,
)
const total = computed(() =>
  items.value.reduce(
    (sum, item) => sum + (library.details[item.media_id ?? '']?.duration_ms ?? 0),
    0,
  ),
)
function replace(item: TapTrack) {
  selecting.value = item
  query.value = ''
  nextTick(() => picker.value?.querySelector('input')?.focus())
}
function choose(item: Media) {
  const target = selecting.value
  if (target) {
    if (!target.name.trim() || target.name === library.indexed.get(target.media_id ?? '')?.title)
      target.name = item.title
    target.media_id = item.id
    target.match = 'manual'
    selecting.value = undefined
    query.value = ''
  } else if (items.value.length < 99) items.value.push(local(item))
}
function remove(index: number) {
  const [removed] = items.value.splice(index, 1)
  if (removed === selecting.value) selecting.value = undefined
  if (removed === listening.value) listening.value = undefined
}
const choices = computed(() =>
  library.state.media.filter((item) =>
    matches(query.value, item.title, library.details[item.id]?.artist),
  ),
)
const unpicked = computed(() => {
  const added = new Set(items.value.map((item) => item.media_id))
  return choices.value
    .filter((item) => !added.has(item.id))
    .sort((a, b) => a.title.localeCompare(b.title, undefined, { numeric: true }))
})
function addSelection() {
  items.value.push(...unpicked.value.slice(0, 99 - items.value.length).map(local))
}
const busy = ref(false)
const error = ref('')
function move(from: number, to: number) {
  if (from < 0 || from >= items.value.length || to < 0 || to >= items.value.length) return
  const [item] = items.value.splice(from, 1)
  items.value.splice(to, 0, item)
}
function drop(event: DragEvent, to: number) {
  const index = event.dataTransfer?.getData('application/x-grizzlycloud-index')
  if (index && /^\d+$/.test(index)) move(Number(index), to)
}
async function submit() {
  if (!props.radio && (unresolved.value || selecting.value)) return
  busy.value = true
  try {
    if (live.value) {
      const session = await api<{ id: string; stream_url: string }>('/radio/live', 'POST', {
        url: url.value.trim(),
      })
      ui.endRadio()
      ui.current = ''
      ui.radio = { ...session, title: title.value.trim() || t('webRadio') }
      ui.close()
      return
    }
    const path = props.radio ? '/jobs/radio' : '/jobs/playlist'
    const body = props.radio
      ? { url: url.value.trim(), seconds: seconds.value }
      : {
          media_ids: items.value.map((item) => item.media_id),
          chapter_titles: props.tap ? items.value.map((item) => item.name.trim()) : undefined,
          kind: kind.value,
          replace_media_id: moveLinks.value ? props.media?.id : undefined,
        }
    const job = await api<Job>(path, 'POST', { ...body, title: title.value.trim() })
    library.received(job)
    emit('close')
    ui.show({ type: 'jobs' })
  } catch (e) {
    error.value = e instanceof ApiError && e.status === 429 ? 'queueFull' : 'saveError'
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <Modal
    @close="emit('close')"
    :title="tap ? p('preview') : t(radio ? 'webRadio' : media ? 'editMix' : 'newMix')"
    :busy="busy"
    :wide="!radio"
  >
    <form @submit.prevent="submit">
      <fieldset :disabled="busy" class="fields">
        <template v-if="!radio">
          <div class="segment">
            <button
              v-for="type in ['playlist', 'audiobook']"
              type="button"
              :aria-pressed="kind === type"
              @click="kind = type"
            >
              {{ t(type) }}
            </button>
          </div>
          <p>{{ tap ? p('hint') : t('collectionHint') }}</p>
          <p role="alert" class="danger" v-if="missing">{{ t('missing', { n: missing }) }}</p>
          <label class="toggle" v-if="media"
            ><input type="checkbox" v-model="moveLinks" />{{ t('replaceLinks') }}</label
          >
          <p v-if="media">{{ t(moveLinks ? 'replaceHint' : 'copyHint') }}</p>
        </template>
        <div v-else class="segment">
          <button type="button" :aria-pressed="!live" @click="live = false">
            {{ t('record') }}
          </button>
          <button type="button" :aria-pressed="live" @click="live = true">
            {{ t('liveRadio') }}
          </button>
        </div>
        <label
          >{{ t('nameTitle') }}<input :required="!live" maxlength="180" v-model="title"
        /></label>
        <template v-if="radio">
          <p>{{ t(live ? 'liveHint' : 'radioHint') }}</p>
          <label
            >{{ t('streamUrl')
            }}<input required type="url" pattern="https://.+" v-model="url" placeholder="https://…"
          /></label>
          <label v-if="!live"
            >{{ t('length') }} · {{ seconds }} s<input
              type="range"
              min="5"
              max="180"
              step="5"
              v-model.number="seconds"
          /></label>
        </template>
        <template v-else>
          <strong>{{ t('trackOrder') }} · {{ items.length }} / 99 · {{ duration(total) }}</strong>
          <p v-if="tap && unresolved" role="status" class="danger">
            {{ p('review') }} · {{ unresolved }}
          </p>
          <div v-if="items.length" class="scroll-list" :class="{ 'tap-list': tap }">
            <div
              v-for="(item, index) in items"
              :key="index"
              class="row draggable"
              :class="{ 'tap-row': tap, selected: selecting === item }"
              :draggable="!tap"
              @dragstart="
                $event.dataTransfer?.setData('application/x-grizzlycloud-index', String(index))
              "
              @dragover.prevent
              @drop.prevent="drop($event, index)"
            >
              <GripVertical v-if="!tap" /><small>{{ index + 1 }}</small>
              <span v-if="!tap" class="truncate grow">{{ item.name }}</span>
              <div v-else class="tap-source">
                <small class="truncate" :class="{ danger: !item.media_id }">
                  {{ p(item.match) }} {{ item.filename ? ' · ' + item.filename : '' }}
                </small>
                <input
                  v-model="item.name"
                  required
                  maxlength="180"
                  :placeholder="p('chapter')"
                  :aria-label="p('chapter') + ' ' + (index + 1)"
                />
                <span v-if="item.media_id" class="truncate"
                  >{{ p('source') }} · {{ library.indexed.get(item.media_id)?.title }}</span
                >
              </div>
              <template v-if="tap">
                <button
                  type="button"
                  class="text-action"
                  @click="replace(item)"
                  :aria-label="p('replace') + ' ' + (index + 1)"
                >
                  <Replace />{{ p('replace') }}
                </button>
                <button
                  v-if="item.media_id"
                  type="button"
                  class="icon"
                  @click="listening = listening === item ? undefined : item"
                  :aria-pressed="listening === item"
                  :aria-label="p('listen') + ' ' + (index + 1)"
                >
                  <Play />
                </button>
              </template>
              <button
                type="button"
                class="icon"
                :disabled="index === 0"
                @click="move(index, index - 1)"
                :aria-label="t('up')"
              >
                <ArrowUp />
              </button>
              <button
                type="button"
                class="icon"
                :disabled="index === items.length - 1"
                @click="move(index, index + 1)"
                :aria-label="t('down')"
              >
                <ArrowDown />
              </button>
              <button type="button" class="icon" @click="remove(index)" :aria-label="t('remove')">
                <X />
              </button>
              <audio
                v-if="item.media_id && listening === item"
                :key="item.media_id"
                controls
                autoplay
                :src="'/api/media/' + item.media_id + '/audio'"
              />
            </div>
          </div>
          <div ref="picker">
            <div v-if="selecting" class="section-head">
              <strong>{{ p('selecting') }} {{ items.indexOf(selecting) + 1 }}</strong>
              <button
                type="button"
                class="icon"
                @click="selecting = undefined"
                :aria-label="t('cancel')"
              >
                <X />
              </button>
            </div>
            <FilterBar v-model="query">
              <button
                v-if="!selecting"
                class="text-action"
                type="button"
                :disabled="items.length >= 99 || !unpicked.length"
                @click="addSelection"
              >
                <Plus />{{ t('addVisible') }}
              </button>
            </FilterBar>
          </div>
          <div class="scroll-list">
            <button
              type="button"
              class="row pick"
              v-for="item in choices"
              :key="item.id"
              @click="choose(item)"
              :disabled="!selecting && items.length >= 99"
            >
              <Cover :id="item.id" /><span class="truncate grow">{{ item.title }}</span
              ><small>{{ duration(library.details[item.id]?.duration_ms) }}</small
              ><Replace v-if="selecting" /><Plus v-else />
            </button>
            <p v-if="!choices.length">{{ t('noResults') }}</p>
          </div>
        </template>
        <p class="alert" v-if="error" role="alert">{{ t(error) }}</p>
        <Button
          type="submit"
          :disabled="
            (!live && !title.trim()) ||
            (!radio &&
              (!items.length ||
                !!unresolved ||
                !!selecting ||
                items.some((item) => !item.name.trim())))
          "
          ><AudioLines />{{ t(live ? 'listen' : radio ? 'record' : 'createMix') }}</Button
        >
      </fieldset>
    </form>
  </Modal>
</template>
<style scoped>
.tap-list {
  max-height: 36vh;
}
.tap-row {
  cursor: default;
  flex-wrap: wrap;
  padding-inline: 5px;
}
.tap-row.selected {
  background: var(--tint);
}
.tap-row > .tap-source,
.tap-row > audio {
  pointer-events: auto;
  min-width: 0;
  flex: 1 1 100%;
}
.tap-row > .tap-source {
  display: grid;
  gap: 4px;
  flex-basis: 210px;
  grid-template-columns: minmax(0, 1fr);
}
.tap-row input {
  min-width: 0;
}
.tap-row .text-action {
  margin-right: auto;
}
@media (max-width: 640px) {
  .tap-row > .tap-source {
    flex-basis: calc(100% - 32px);
  }
  .tap-row .text-action svg {
    display: none;
  }
}
</style>

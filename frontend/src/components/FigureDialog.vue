<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Nfc, Disc3, Link2, Link2Off, Check, RotateCcw } from 'lucide-vue-next'
import { useInterface, useLibrary } from '../store'
import { api, multipart } from '../api'
import { useCatalog, label, localCover, parseAudioIds, type Figure, type Target } from '../catalog'
import Button from './ui/button/Button.vue'
import DeleteGuard from './DeleteGuard.vue'
import Modal from './Modal.vue'
import ImagePicker from './ImagePicker.vue'
import FigurePicture from './FigurePicture.vue'
const props = defineProps<{ figure: Figure }>()
const emit = defineEmits<{ close: [] }>()
const { t } = useI18n()
const library = useLibrary()
const ui = useInterface()
const catalog = useCatalog()
const path = '/catalog/' + encodeURIComponent(props.figure.id)
const tab = ref<'info' | 'link' | 'edit'>('info')
const target = ref<Target>('tags')
const selected = ref('')
const copyTitle = ref(false)
const copyAlbum = ref(false)
const copyChapters = ref(false)
const info = computed(() => library.details[selected.value])
const linked = computed(() => catalog.links[target.value][selected.value])
const explicit = computed(() => catalog.manual(target.value, selected.value))
const exact = computed(() => linked.value?.id === props.figure.id && explicit.value)
const draft = ref({ ...props.figure })
const ids = ref(props.figure.audio_ids.join(', '))
const tracks = ref(props.figure.tracks.join('\n'))
const image = ref<File | null>()
const pictureUrl = ref('')
const reset = ref(false)
const error = ref('')
const busy = ref(false)
const titleLimit = computed(() => (target.value === 'tags' ? 120 : 180))
const canName = computed(() => !!selected.value && props.figure.title.length <= titleLimit.value)
const canChapters = computed(
  () =>
    info.value &&
    props.figure.tracks.length > 0 &&
    info.value.chapters.length === props.figure.tracks.length &&
    props.figure.tracks.every((value) => value.trim() && value.length <= 180),
)
function choose(kind: Target) {
  target.value = kind
  selected.value = ''
  resetChecks()
}
function resetChecks() {
  copyTitle.value = copyAlbum.value = copyChapters.value = false
}
function finish() {
  ui.notify('saved')
  emit('close')
}
async function assign(remove = false) {
  const key = selected.value
  if (!key || busy.value) return
  busy.value = true
  error.value = ''
  let applied = false
  try {
    await catalog.assign(target.value, key, remove ? null : props.figure)
    applied = true
    if (!remove) {
      if (target.value === 'tags') {
        if (copyTitle.value && canName.value)
          await api('/tags/' + key, 'PUT', { name: props.figure.title })
      } else {
        if (copyTitle.value && canName.value)
          await api('/media/' + key, 'PATCH', { title: props.figure.title })
        const updateAlbum =
          copyAlbum.value && props.figure.series && props.figure.series.length <= 180
        const updateChapters = copyChapters.value && canChapters.value
        if (updateAlbum || updateChapters)
          await api('/media/' + key + '/details', 'PATCH', {
            album: updateAlbum ? props.figure.series : undefined,
            chapter_titles: updateChapters ? props.figure.tracks : undefined,
          })
      }
    }
    await library.refresh()
    finish()
  } catch {
    error.value = applied ? 'fig.copyError' : 'saveError'
  } finally {
    busy.value = false
  }
}
function newEntry(type: 'tag' | 'upload') {
  emit('close')
  if (type === 'tag') ui.show({ type: 'tag', figure: props.figure })
  else ui.show({ type: 'upload' })
}
async function remove() {
  busy.value = true
  try {
    await api(path, 'DELETE')
    await catalog.refresh()
    ui.notify('deleted')
    emit('close')
  } catch {
    error.value = 'saveError'
  } finally {
    busy.value = false
  }
}
async function edit(clear = false) {
  if (busy.value) return
  const patch: Record<string, string | string[] | number[]> = {}
  if (!clear) {
    for (const key of ['title', 'series', 'episodes', 'language', 'category'] as const) {
      const value = draft.value[key].trim()
      if (value !== props.figure[key]) patch[key] = value
    }
    if (tracks.value !== props.figure.tracks.join('\n'))
      patch.tracks = tracks.value
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
    if (ids.value !== props.figure.audio_ids.join(', ')) {
      const parsed = parseAudioIds(ids.value)
      if (!parsed) {
        error.value = 'fig.invalidIds'
        return
      }
      patch.audio_ids = parsed
    }
    if (pictureUrl.value.trim()) patch.pic = pictureUrl.value.trim()
  }
  busy.value = true
  error.value = ''
  let changed = false
  try {
    if (clear) await api(path + '/override', 'DELETE')
    else {
      if (Object.keys(patch).length) {
        await api(path + '/override', 'PUT', patch)
        changed = true
      }
      if (image.value) await api(path + '/cover', 'PUT', multipart(image.value))
      else if (image.value === null) await api(path + '/cover', 'DELETE')
    }
    await catalog.refresh()
    finish()
  } catch {
    error.value = changed ? 'imageError' : 'saveError'
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <Modal :title="t('fig.figure')" wide :busy="busy" @close="emit('close')">
    <fieldset class="fields" :disabled="busy">
      <div class="row figure-heading">
        <FigurePicture :figure="figure" />
        <div class="min-w-0">
          <small>{{ [figure.language, figure.category].filter(Boolean).join(' · ') }}</small>
          <h3>{{ label(figure) }}</h3>
          <p>
            {{ figure.model }} ·
            {{ t(figure.source === 'custom' ? 'fig.custom' : 'fig.community') }}
          </p>
        </div>
      </div>
      <div class="segment">
        <button
          v-for="name in ['info', 'link', 'edit'] as const"
          :aria-pressed="tab === name"
          @click="tab = name"
        >
          {{ t('fig.' + name) }}
        </button>
      </div>
      <template v-if="tab === 'info'">
        <dl class="catalog-fields">
          <template v-for="key in ['series', 'episodes'] as const"
            ><template v-if="figure[key]"
              ><dt>{{ t('fig.' + key) }}</dt>
              <dd>{{ figure[key] }}</dd></template
            ></template
          >
          <dt>Audio-ID</dt>
          <dd>{{ figure.audio_ids.join(', ') || '–' }}</dd>
        </dl>
        <div v-if="figure.tracks.length">
          <h3 class="mb-3">{{ t('fig.tracks') }} · {{ figure.tracks.length }}</h3>
          <ol class="scroll-list">
            <li v-for="(track, i) in figure.tracks" class="row">
              <small>{{ i + 1 }}</small>{{ track }}
            </li>
          </ol>
        </div>
        <Button @click="tab = 'link'"><Link2 />{{ t('fig.connect') }}</Button>
      </template>
      <template v-else-if="tab === 'link'">
        <div class="segment">
          <button
            v-for="kind in ['tags', 'media'] as const"
            :aria-pressed="target === kind"
            @click="choose(kind)"
          >
            {{ t(kind) }}
          </button>
        </div>
        <p>{{ t('fig.preference') }}</p>
        <label v-if="target === 'tags'"
          >{{ t('chooseTag') }}
          <select v-model="selected" @change="resetChecks">
            <option value="">{{ t('fig.select') }}</option>
            <option v-for="tag in library.state.tags" :value="tag.ruid">
              {{ catalog.tagName(tag) || t('unknownTag') }} · {{ tag.uid }}
            </option>
          </select>
        </label>
        <label v-else
          >{{ t('media') }}
          <select v-model="selected" @change="resetChecks">
            <option value="">{{ t('fig.select') }}</option>
            <option v-for="item in library.state.media" :value="item.id">
              {{ item.title }} · {{ item.audio_id }}
            </option>
          </select>
        </label>
        <p v-if="linked">{{ t(explicit ? 'fig.manual' : 'fig.auto') }} · {{ label(linked) }}</p>
        <template v-if="selected">
          <p>{{ t('fig.overwrite') }}</p>
          <label class="toggle"
            ><input v-model="copyTitle" type="checkbox" :disabled="!canName" />{{
              t(target === 'tags' ? 'fig.useName' : 'fig.useTitle')
            }}</label
          >
          <template v-if="target === 'media'">
            <label class="toggle" v-if="figure.series"
              ><input
                v-model="copyAlbum"
                type="checkbox"
                :disabled="figure.series.length > 180"
              />{{ t('fig.useAlbum') }}</label
            >
            <label class="toggle" v-if="figure.tracks.length"
              ><input v-model="copyChapters" type="checkbox" :disabled="!canChapters" />{{
                t('fig.useChapters')
              }}</label
            >
            <small v-if="figure.tracks.length && !canChapters">{{ t('fig.trackMismatch') }}</small>
          </template>
          <Button :disabled="exact && !copyTitle && !copyAlbum && !copyChapters" @click="assign()"
            ><Link2 />{{ t('fig.apply') }}</Button
          >
          <button class="text-action" v-if="explicit" @click="assign(true)">
            <Link2Off />{{ t('fig.resetLink') }}
          </button>
        </template>
        <Button v-else-if="target === 'tags'" @click="newEntry('tag')"
          ><Nfc />{{ t('tagNew') }}</Button
        >
        <Button v-else-if="!library.state.media.length" @click="newEntry('upload')"
          ><Disc3 />{{ t('addMedia') }}</Button
        >
      </template>
      <form v-else class="fields" @submit.prevent="edit()">
        <ImagePicker :src="figure.cover_custom ? localCover(figure) : undefined" v-model="image"
          ><Disc3
        /></ImagePicker>
        <label>{{ t('nameTitle') }}<input v-model="draft.title" maxlength="512" required /></label>
        <div class="paired">
          <label v-for="key in ['series', 'episodes', 'category', 'language'] as const"
            >{{ t('fig.' + key) }}
            <input
              v-model="draft[key]"
              :maxlength="key === 'language' ? 32 : key === 'category' ? 128 : 512"
            />
          </label>
        </div>
        <label>Audio-IDs<input v-model="ids" placeholder="123, 456" /></label>
        <label
          >{{ t('fig.tracks') }}<textarea v-model="tracks" rows="4" :placeholder="t('fig.lines')" />
        </label>
        <label
          >{{ t('fig.pic')
          }}<input
            v-model.trim="pictureUrl"
            type="url"
            pattern="https://.+"
            maxlength="2048"
            placeholder="https://…"
        /></label>
        <p>{{ t('fig.localOnly') }}</p>
        <Button type="submit" :disabled="!draft.title.trim()"><Check />{{ t('save') }}</Button>
        <button
          v-if="figure.overridden && !reset"
          type="button"
          class="text-action danger"
          @click="reset = true"
        >
          <RotateCcw />{{ t('fig.reset') }}
        </button>
        <div v-if="reset" class="confirm">
          <p>{{ t('fig.resetHint') }}</p>
          <div class="inline-actions">
            <Button variant="ghost" @click="reset = false">{{ t('cancel') }}</Button><Button
              class="destructive"
              @click="edit(true)"
              >{{ t('fig.reset') }}</Button
            >
          </div>
        </div>
        <DeleteGuard
          v-if="figure.source === 'custom'"
          :hint="t('fig.removeHint')"
          @confirm="remove"
        />
      </form>
      <p role="alert" class="alert" v-if="error">{{ t(error) }}</p>
    </fieldset>
  </Modal>
</template>

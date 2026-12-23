<script setup lang="ts">
import { computed, ref } from 'vue'
import { ListMusic } from 'lucide-vue-next'
import { useProgress } from '../progress'
import { useCatalog, type Figure } from '../catalog'
import FigurePicker from './FigurePicker.vue'
import { useI18n } from 'vue-i18n'
import { Check, Download, Play, Nfc, Disc3 } from 'lucide-vue-next'
import { useInterface, useLibrary } from '../store'
import { api, multipart, ApiError } from '../api'
import { date, size, duration } from '../format'
import { formatTime, type Media } from '../model'
import Modal from './Modal.vue'
import Button from './ui/button/Button.vue'
import ImagePicker from './ImagePicker.vue'
import DeleteGuard from './DeleteGuard.vue'
const props = defineProps<{ media: Media }>()
const { t } = useI18n()
const library = useLibrary()
const catalog = useCatalog()
const choice = ref<Figure | null>()
const ui = useInterface()
const progress = useProgress()
const info = library.details[props.media.id]
const path = '/media/' + props.media.id
const title = ref(props.media.title)
const artist = ref(info?.artist ?? '')
const album = ref(info?.album ?? '')
const chapterTitles = ref(info?.chapters?.map((c) => c.title) ?? [])
const picture = ref<File | null>()
const linked = computed(() => library.state.tags.filter((tag) => tag.media_id === props.media.id))
const valid = computed(
  () => title.value.trim() && chapterTitles.value.every((chapter) => chapter.trim()),
)
const error = ref('')
const busy = ref(false)
async function apply(remove = false) {
  if (busy.value || (!remove && !valid.value)) return
  busy.value = true
  let saved = false
  let linking = false
  try {
    if (remove) {
      await api(path, 'DELETE')
      delete progress.marks[props.media.id]
    } else {
      if (title.value.trim() !== props.media.title)
        await api(path, 'PATCH', { title: title.value.trim() })
      if (
        info &&
        (artist.value !== info.artist ||
          album.value !== info.album ||
          chapterTitles.value.some((c, index) => c !== info.chapters[index].title))
      ) {
        await api(path + '/details', 'PATCH', {
          artist: artist.value.trim(),
          album: album.value.trim(),
          chapter_titles: chapterTitles.value.map((c) => c.trim()),
        })
      }
      saved = true
      if (choice.value !== undefined) {
        linking = true
        await catalog.assign('media', props.media.id, choice.value)
        linking = false
      }
      if (picture.value !== undefined) {
        if (picture.value) await api(path + '/cover', 'PUT', multipart(picture.value))
        else await api(path + '/cover', 'DELETE')
      }
    }
    ui.close()
    ui.notify(remove ? 'deleted' : 'saved')
  } catch (e) {
    error.value = linking
      ? 'fig.linkError'
      : e instanceof ApiError && e.status === 409
        ? 'linkedError'
        : saved
          ? 'imageError'
          : 'saveError'
  } finally {
    await library.refresh()
    busy.value = false
  }
}
function listen(position: number) {
  ui.play(props.media.id, position)
  ui.close()
}
</script>
<template>
  <Modal :title="t('mediaEdit')" :busy="busy" wide>
    <form @submit.prevent="apply()">
      <fieldset class="fields" :disabled="busy">
        <FigurePicker target="media" :identifier="media.id" v-model="choice" />
        <ImagePicker :src="info?.cover_url" v-model="picture"><Disc3 /></ImagePicker>
        <label>{{ t('nameTitle') }}<input v-model="title" maxlength="180" required /></label>
        <div class="paired" v-if="info">
          <label>{{ t('artist') }}<input v-model="artist" maxlength="180" /></label>
          <label>{{ t('album') }}<input v-model="album" maxlength="180" /></label>
        </div>
        <p>
          {{ t(info?.kind || 'track') }} · {{ duration(info?.duration_ms) }} · {{ size(media.size)
          }}<br />{{ date(media.created_at) }} · Audio-ID {{ media.audio_id }}
        </p>
        <button
          type="button"
          v-if="info?.kind === 'playlist' || info?.kind === 'audiobook'"
          class="text-action"
          @click="ui.show({ type: 'mix', media })"
        >
          <ListMusic />{{ t('editMix') }}
        </button>
        <details v-if="chapterTitles.length">
          <summary>{{ t('editChapters') }} · {{ chapterTitles.length }}</summary>
          <div v-for="(chapter, i) of info.chapters" :key="i" class="row py-2">
            <button
              type="button"
              class="icon"
              :title="t('play')"
              :aria-label="t('play')"
              @click="listen(chapter.start_ms / 1000)"
            >
              <Play />
            </button>
            <small>{{ formatTime(chapter.start_ms / 1000) }}</small>
            <input
              v-model="chapterTitles[i]"
              :aria-label="t('chapter') + ' ' + (i + 1)"
              required
              maxlength="180"
            />
          </div>
        </details>
        <p v-if="linked.length">
          {{ t('assigned') }} · {{ linked.map((tag) => catalog.tagName(tag) || tag.uid).join(', ') }}
        </p>
        <div class="flex gap-4 flex-wrap">
          <a class="text-action" :href="'/api' + path + '/download'" download
            ><Download />{{ t('download') }}</a
          >
          <button type="button" class="text-action" @click="ui.show({ type: 'tag', media })">
            <Nfc />{{ t('link') }}
          </button>
        </div>
        <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
        <Button type="submit" :disabled="!valid"><Check />{{ t('save') }}</Button>
        <DeleteGuard
          :hint="t(linked.length ? 'linkedError' : 'deleteMedia')"
          :blocked="linked.length > 0"
          @confirm="apply(true)"
        />
      </fieldset>
    </form>
  </Modal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useCatalog, type Figure } from '../catalog'
import FigurePicker from './FigurePicker.vue'
import { useI18n } from 'vue-i18n'
import { Nfc, Check } from 'lucide-vue-next'
import { useInterface, useLibrary } from '../store'
import { api, multipart } from '../api'
import { validHex, reverseId, isOriginalTag, needsOverride, type Tag, type Media } from '../model'
import OriginalOverride from './OriginalOverride.vue'
import Modal from './Modal.vue'
import AudioIdWarning from './AudioIdWarning.vue'
import TagRedownload from './TagRedownload.vue'
import Button from './ui/button/Button.vue'
import DeleteGuard from './DeleteGuard.vue'
import ImagePicker from './ImagePicker.vue'
const props = defineProps<{ tag?: Tag; media?: Media; figure?: Figure }>()
const { t, locale } = useI18n()
const de = computed(() => locale.value === 'de')
const live = ref(false)
const claimed = ref(false)
const nocloud = ref(false)
const shuffle = ref(false)
const initialFlags = ref({ live: false, claimed: false, nocloud: false, shuffle: false })
const library = useLibrary()
const catalog = useCatalog()
const choice = ref<Figure | null>()
const ui = useInterface()
const kind = ref<'uid' | 'ruid'>('uid')
const selection = ref('')
const name = ref('')
const value = ref('')
const mediaId = ref('')
const busy = ref(false)
const error = ref('')
const picture = ref<File | null>()
const current = computed(() => library.tags.get(selection.value))
const edited = computed(
  () =>
    !current.value ||
    name.value !== current.value.name ||
    mediaId.value !== (current.value.media_id ?? '') ||
    live.value !== !!current.value.live ||
    claimed.value !== !!current.value.claimed ||
    nocloud.value !== !!current.value.nocloud ||
    shuffle.value !== !!current.value.shuffle ||
    choice.value !== undefined ||
    picture.value !== undefined,
)
const pool = computed(() => {
  const details = library.details[mediaId.value]
  if (!details || !['playlist', 'audiobook'].includes(details.kind)) return 0
  const ids = details.chapters.map((chapter) => chapter.media_id)
  return new Set(ids.filter((id) => id && library.indexed.has(id))).size
})
const ruid = computed(() =>
  validHex(value.value)
    ? kind.value === 'uid'
      ? reverseId(value.value)
      : value.value.toLowerCase()
    : '',
)
const duplicate = computed(() => !selection.value && library.tags.has(ruid.value))
const confirmed = ref(false)
const localOriginal = computed(() => isOriginalTag(ruid.value) && !!mediaId.value)
const replacing = computed(() => needsOverride(ruid.value, mediaId.value, current.value))
const originalOption = computed(() => current.value?.original_available && !nocloud.value)
watch([ruid, mediaId, () => current.value?.media_id], () => (confirmed.value = false), {
  flush: 'sync',
})
function select(key: string) {
  choice.value = props.figure
  selection.value = key
  const tag = current.value
  live.value = !!tag?.live
  claimed.value = !!tag?.claimed
  nocloud.value = !!tag?.nocloud
  shuffle.value = !!tag?.shuffle
  initialFlags.value = {
    live: live.value,
    claimed: claimed.value,
    nocloud: nocloud.value,
    shuffle: shuffle.value,
  }
  value.value = tag?.uid ?? ''
  name.value = tag?.name ?? ''
  mediaId.value = props.media?.id ?? tag?.media_id ?? ''
  picture.value = undefined
  error.value = ''
  kind.value = 'uid'
}
select(props.tag?.ruid ?? '')
async function apply(remove = false) {
  if (!ruid.value || duplicate.value || busy.value) return
  if (!remove && replacing.value && !confirmed.value) return
  busy.value = true
  error.value = ''
  let saved = false
  let linking = false
  const path = '/tags/' + ruid.value
  try {
    if (remove) await api(path, 'DELETE')
    else {
      const tag = await api<Tag>(path, 'PUT', {
        name: name.value.trim(),
        media_id: mediaId.value || null,
        ...(live.value !== initialFlags.value.live ? { live: live.value } : {}),
        ...(localOriginal.value
          ? { nocloud: true }
          : nocloud.value !== initialFlags.value.nocloud
            ? { nocloud: nocloud.value }
            : {}),
        ...(claimed.value !== initialFlags.value.claimed ? { claimed: claimed.value } : {}),
        ...(shuffle.value !== initialFlags.value.shuffle ? { shuffle: shuffle.value } : {}),
      })
      saved = true
      selection.value = tag.ruid
      kind.value = 'uid'
      value.value = tag.uid
      if (choice.value !== undefined) {
        linking = true
        await catalog.assign('tags', tag.ruid, choice.value)
        linking = false
      }
      if (picture.value !== undefined) {
        if (picture.value) await api(path + '/image', 'POST', multipart(picture.value))
        else await api(path + '/image', 'DELETE')
      }
    }
    ui.notify(remove ? 'deleted' : 'tagSaved')
    ui.close()
  } catch {
    error.value = linking ? 'fig.linkError' : saved ? 'imageError' : 'saveError'
  } finally {
    await library.refresh()
    busy.value = false
  }
}
</script>
<template>
  <Modal :title="t(media ? 'link' : selection ? 'tagEdit' : 'tagNew')" :busy="busy">
    <form @submit.prevent="apply()">
      <fieldset :disabled="busy" class="fields">
        <label v-if="media && library.state.tags.length"
          >{{ t('chooseTag') }}
          <select :value="selection" @change="select(($event.target as HTMLSelectElement).value)">
            <option value="">{{ t('new') }}</option>
            <option v-for="item in library.state.tags" :key="item.ruid" :value="item.ruid">
              {{ catalog.tagName(item) || t('unknownTag') }} · {{ item.uid }}
            </option>
          </select>
        </label>
        <div>
          <div class="flex gap-2">
            <select
              v-model="kind"
              class="max-w-24"
              :disabled="!!selection"
              aria-label="UID / rUID"
              @change="value = ''"
            >
              <option value="uid">UID</option>
              <option value="ruid">rUID</option>
            </select>
            <input
              v-model.trim="value"
              class="font-mono min-w-0"
              :aria-label="kind === 'uid' ? 'UID' : 'rUID'"
              :placeholder="t('idHint')"
              :readonly="!!selection"
              required
              pattern="[0-9A-Fa-f]{16}"
              autocomplete="off"
            />
          </div>
          <small v-if="ruid" class="font-mono">{{
            kind === 'uid' ? 'rUID ' + ruid : 'UID ' + reverseId(ruid).toUpperCase()
          }}</small>
          <p v-if="duplicate" class="alert">{{ t('duplicate') }}</p>
          <p v-else-if="library.conflicts.has(ruid)" class="alert">{{ t('conflictHint') }}</p>
        </div>
        <label
          >{{ t('label') }}<input :placeholder="t('optional')" v-model="name" maxlength="120"
        /></label>
        <label
          >{{ t('title')
          }}<select v-model="mediaId">
            <option value="">{{ t(originalOption ? 'originalAudio' : 'unlinked') }}</option>
            <option v-for="item in library.state.media" :key="item.id" :value="item.id">
              {{ item.title }} · {{ item.audio_id }}
            </option>
          </select></label
        >
        <OriginalOverride
          v-if="replacing"
          v-model="confirmed"
          :title="library.indexed.get(mediaId)?.title || ''"
        />
        <small v-else-if="!mediaId && originalOption">{{ t('originalHint') }}</small>
        <small v-else-if="current?.original_available && (localOriginal || nocloud)">{{
          t('unblockOriginal')
        }}</small>
        <AudioIdWarning
          :previous="library.indexed.get(current?.media_id || '')"
          :next="library.indexed.get(mediaId)"
          :de="de"
        />
        <div v-if="pool > 1 || shuffle" class="fields">
          <label class="bc-line"
            >{{
              de ? 'Zufall · Einen Titel der Playlist spielen' : 'Random · Play one playlist title'
            }}<input type="checkbox" v-model="shuffle"
          /></label>
          <small v-if="pool > 1">{{
            de
              ? `Die Box lädt nach jedem Abgleich einen anderen der ${pool} Titel. Dafür braucht sie WLAN.`
              : `The speaker downloads another of the ${pool} titles after each sync. This needs Wi-Fi.`
          }}</small>
          <p v-else class="alert">
            {{
              de
                ? 'Zufall braucht eine Playlist mit mindestens zwei Titeln, die noch in der Bibliothek liegen.'
                : 'Random needs a playlist with at least two titles that are still in the library.'
            }}
          </p>
        </div>
        <TagRedownload
          v-if="selection"
          :key="selection"
          :ruid="selection"
          :edited="edited"
          v-model:busy="busy"
        />
        <details class="tag-policy">
          <summary class="cursor-pointer font-semibold">
            {{ de ? 'Cloud & Wiedergabe' : 'Cloud & playback' }}
          </summary>
          <div class="fields mt-3">
            <label class="bc-line"
              >{{ de ? 'Cloud für diesen Tag sperren' : 'Block cloud for this tag'
              }}<input v-if="localOriginal" type="checkbox" checked disabled /><input
                v-else
                type="checkbox"
                v-model="nocloud"
            /></label>
            <small>{{
              de
                ? 'Sperrt Inhaltsabruf, Claim und Inventarweitergabe für diesen Tag. Die Freigaben der Box bleiben wirksam.'
                : 'Blocks content, claims and inventory forwarding for this tag. Speaker permissions still apply.'
            }}</small>
            <label class="bc-line"
              >{{
                de
                  ? 'Live · Lokalen Titel immer aktualisieren'
                  : 'Live · Always refresh local title'
              }}<input type="checkbox" v-model="live"
            /></label>
            <small>{{
              de
                ? 'Markiert die lokale Datei bei jedem Abgleich für einen erneuten Download, auch bei gleicher Audio-ID.'
                : 'Requests a new download of an available local file on every sync, even for an unchanged audio ID.'
            }}</small>
            <label class="bc-line"
              >{{ de ? 'Lokal als beansprucht markieren' : 'Mark as claimed locally'
              }}<input type="checkbox" v-model="claimed"
            /></label>
            <small>{{
              de
                ? 'Der lokale Status ändert keine Zuordnung im Herstellerkonto.'
                : 'This local status does not change ownership in the vendor account.'
            }}</small>
          </div>
        </details>
        <FigurePicker target="tags" :identifier="selection" v-model="choice" />
        <ImagePicker :src="current?.image" v-model="picture"><Nfc /></ImagePicker>
        <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
        <Button type="submit" :disabled="!ruid || duplicate || (replacing && !confirmed)"
          ><Check />{{ t('save') }}</Button
        >
        <DeleteGuard v-if="selection && !media" :hint="t('deleteTag')" @confirm="apply(true)" />
      </fieldset>
    </form>
  </Modal>
</template>

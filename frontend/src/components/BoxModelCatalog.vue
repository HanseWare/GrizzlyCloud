<script setup lang="ts">
import { computed, ref, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { Download, FileUp, Plus, Pencil, Trash2, ImagePlus, ImageOff } from 'lucide-vue-next'
import { api, ApiError, multipart } from '../api'
import { useLibrary } from '../store'
import type { BoxModel, BoxModels } from '../boxModel'
import BoxModelPicture from './BoxModelPicture.vue'
import Modal from './Modal.vue'
import Button from './ui/button/Button.vue'
const emit = defineEmits<{ assignments: [Map<string, BoxModel>] }>()
const library = useLibrary()
const { locale, t } = useI18n()
const tr = (de: string, en: string) => (locale.value === 'de' ? de : en)
const base = '/box-models'
const data = ref<BoxModels>({ items: [], assignments: {} })
const busy = ref(false)
const failed = ref(0)
const search = ref('')
const found = computed(() =>
  data.value.items.filter((row) =>
    (row.id + ' ' + row.name).toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()),
  ),
)
const intended = ref<BoxModel>()
const removal = ref<'model' | 'cover'>()
const editing = ref(false)
const source = ref<BoxModel['source']>('custom')
const file = ref<HTMLInputElement>()
const picture = ref<HTMLInputElement>()
const pictureKey = ref('')
async function request(
  path = '',
  method: 'GET' | 'POST' | 'PUT' | 'DELETE' = 'GET',
  body?: unknown,
) {
  if (busy.value) return
  busy.value = true
  failed.value = 0
  try {
    data.value = await api<BoxModels>(base + path, method, body)
    const byId = new Map(data.value.items.map((row) => [row.id, row]))
    const mapping = new Map<string, BoxModel>()
    for (const [box, key] of Object.entries(data.value.assignments)) {
      const model = byId.get(key)
      if (model) mapping.set(box, model)
    }
    emit('assignments', mapping)
    intended.value = undefined
  } catch (error) {
    failed.value = error instanceof ApiError ? error.status || 500 : 500
  } finally {
    busy.value = false
  }
}
function open(row?: BoxModel, remove?: 'model' | 'cover') {
  editing.value = Boolean(row)
  failed.value = 0
  removal.value = remove
  intended.value = row
    ? { ...row, crop: row.crop ? [...row.crop] : null }
    : { id: '', name: '', img_src: '', crop: null, digest: null, source: 'custom' }
}
function save() {
  if (!intended.value) return
  const { id, name, img_src, crop } = intended.value
  if (removal.value)
    return request('/' + id + (removal.value === 'cover' ? '/cover' : ''), 'DELETE')
  return request(editing.value ? '/' + id : '', editing.value ? 'PUT' : 'POST', {
    id,
    name,
    img_src,
    crop,
  })
}
function selectPicture(id: string) {
  pictureKey.value = id
  picture.value?.click()
}
async function upload(input?: HTMLInputElement, art = false) {
  const current = input?.files?.[0]
  if (!input || !current) return
  input.value = ''
  if (current.size > (art ? 8 : 2) * 1024 * 1024) {
    failed.value = 413
    return
  }
  if (art) return request('/' + pictureKey.value + '/cover', 'PUT', multipart(current))
  try {
    const rows: unknown = JSON.parse(await current.text())
    if (!Array.isArray(rows)) throw Error()
    await request('/import/' + source.value, 'POST', rows)
  } catch {
    failed.value = 422
  }
}
const message = computed(() =>
  failed.value === 409
    ? tr(
        'Die Nummer ist schon vergeben oder das Modell ist noch zugeordnet.',
        'The ID is taken or the model is still assigned.',
      )
    : failed.value === 413
      ? tr('Datei oder Bildspeicher zu groß.', 'File or artwork storage limit exceeded.')
      : failed.value === 422
        ? tr(
            'Prüfe Modellnummer, Bild, URL und JSON-Format.',
            'Check model number, image, URL and JSON format.',
          )
        : t('loadError'),
)
onMounted(() => request())
</script>
<template>
  <details class="panel bc-stack model-catalog">
    <summary>{{ tr('Boxmodelle', 'Speaker models') }} · {{ data.items.length }}</summary>
    <fieldset class="fields" :disabled="busy">
      <p>
        {{
          tr(
            'Ordne jeder Box ein Modell zu. Das ändert nur die Darstellung. Beim Import werden gleiche Nummern derselben Quelle aktualisiert. Externe Bilder werden nicht geladen.',
            'Assign a model to each speaker. This only changes its appearance. Imports update matching IDs from the same source. External images are never loaded.',
          )
        }}
      </p>
      <div class="paired" v-if="library.boxes.length">
        <label v-for="box in library.boxes" :key="box.id"
          >{{ box.name || box.id }}
          <select
            :value="data.assignments[box.id] || ''"
            @change="
              request('/assignments/' + encodeURIComponent(box.id), 'PUT', {
                model: ($event.target as HTMLSelectElement).value || null,
              })
            "
          >
            <option value="">{{ tr('Keine Zuordnung', 'Unassigned') }}</option>
            <option v-for="row in data.items" :key="row.id" :value="row.id">
              {{ row.name }} · {{ row.id }}
            </option>
          </select>
        </label>
      </div>
      <div class="paired">
        <label
          >{{ tr('Datei für Import und Export', 'File for import and export') }}
          <select v-model="source">
            <option value="community">tonieboxes.json</option>
            <option value="custom">tonieboxes_custom.json</option>
          </select>
        </label>
        <label
          >{{ tr('Name oder Modellnummer', 'Name or model ID')
          }}<input type="search" v-model="search" maxlength="160"
        /></label>
      </div>
      <div class="bc-fields">
        <input hidden ref="file" type="file" accept=".json" @change="upload(file)" />
        <input
          hidden
          ref="picture"
          type="file"
          accept="image/png,image/jpeg,image/webp"
          @change="upload(picture, true)"
        />
        <Button variant="outline" @click="file?.click()"
          ><FileUp />{{ tr('Importieren', 'Import') }} · 2 MiB</Button
        >
        <a class="inline-actions accent" :href="'/api/box-models/export/' + source" download
          ><Download />{{ tr('Exportieren', 'Export') }}</a
        >
        <Button @click="open()"><Plus />{{ tr('Modell hinzufügen', 'Add model') }}</Button>
      </div>
      <p>
        {{
          tr(
            'Lokale Bilder und Zuordnungen sind nicht im JSON-Export enthalten.',
            'Local images and assignments are excluded from JSON exports.',
          )
        }}
        <a
          href="https://github.com/toniebox-reverse-engineering/tonies-json/blob/release/tonieboxes.json"
          target="_blank"
          rel="noopener noreferrer"
          class="accent"
          >RevvoX · tonieboxes.json ↗</a
        >
      </p>
      <p class="alert" role="alert" v-if="failed && !intended">
        {{ message }} <button class="underline" @click="request()">{{ t('refresh') }}</button>
      </p>
      <div class="model-rows">
        <div class="bc-line" v-for="row in found" :key="row.id">
          <BoxModelPicture :model="row" />
          <div class="grow min-w-0">
            <strong>{{ row.name }}</strong>
            <p>
              {{ row.id }} ·
              {{ row.source === 'custom' ? tr('Eigenes Modell', 'Custom model') : 'Community' }}
            </p>
          </div>
          <div class="bc-fields">
            <button
              class="icon"
              :aria-label="tr('Bild hochladen', 'Upload artwork') + ' ' + row.id"
              @click="selectPicture(row.id)"
            >
              <ImagePlus />
            </button>
            <button
              v-if="row.digest"
              class="icon"
              :aria-label="tr('Bild entfernen', 'Remove artwork') + ' ' + row.id"
              @click="open(row, 'cover')"
            >
              <ImageOff />
            </button>
            <button
              v-if="row.source === 'custom'"
              class="icon"
              :aria-label="tr('Bearbeiten', 'Edit') + ' ' + row.id"
              @click="open(row)"
            >
              <Pencil />
            </button>
            <button
              class="icon danger"
              :aria-label="tr('Modell löschen', 'Delete model') + ' ' + row.id"
              @click="open(row, 'model')"
            >
              <Trash2 />
            </button>
          </div>
        </div>
        <p v-if="!found.length">{{ t('noResults') }}</p>
      </div>
    </fieldset>
  </details>
  <Modal
    v-if="intended"
    :title="tr('Boxmodell', 'Speaker model')"
    :busy="busy"
    @close="intended = undefined"
  >
    <form class="fields" @submit.prevent="save">
      <p v-if="removal">
        {{
          removal === 'cover'
            ? tr('Lokales Bild löschen?', 'Delete local artwork?')
            : tr('Modell mit Bild löschen?', 'Delete model and artwork?')
        }}
        {{ intended.name }} · {{ intended.id }}
      </p>
      <template v-else>
        <label
          >{{ tr('Modellnummer', 'Model ID')
          }}<input
            required
            :disabled="editing"
            v-model.trim="intended.id"
            maxlength="64"
            pattern="[a-zA-Z0-9][a-zA-Z0-9._\-]{0,63}"
        /></label>
        <label>Name<input required maxlength="160" v-model.trim="intended.name" /></label>
        <label
          >{{ tr('Bildadresse für Export (optional)', 'Image URL for export (optional)')
          }}<input type="url" v-model.trim="intended.img_src" maxlength="2048"
        /></label>
        <label class="toggle"
          ><input
            type="checkbox"
            :checked="!!intended.crop"
            @change="intended.crop = intended.crop ? null : [0, 0, 1]"
          />{{ tr('Bildausschnitt anpassen', 'Adjust crop') }}</label
        >
        <div v-if="intended.crop" class="paired">
          <label v-for="(key, i) in ['X (%)', 'Y (%)', tr('Skalierung', 'Scale')]" :key="key"
            >{{ key
            }}<input
              type="number"
              step="any"
              :min="i === 2 ? 0.01 : -1000"
              :max="i === 2 ? 20 : 1000"
              required
              v-model.number="intended.crop[i]"
          /></label>
          <BoxModelPicture :model="intended" />
        </div>
      </template>
      <p v-if="failed" role="alert" class="alert">{{ message }}</p>
      <Button type="submit" :disabled="busy">{{
        removal ? tr('Dauerhaft löschen', 'Delete permanently') : t('save')
      }}</Button>
    </form>
  </Modal>
</template>
<style scoped>
.model-catalog {
  display: block;
}
.model-rows {
  max-height: 26rem;
  overflow: auto;
}
.bc-line {
  flex-wrap: wrap;
}
</style>

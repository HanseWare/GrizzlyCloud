<script setup lang="ts">
import { computed, ref, reactive, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useI18n } from 'vue-i18n'
import { FileDown, Printer, ImagePlus, Copy, Trash2, Grid2x2 } from 'lucide-vue-next'
import { api } from '../api'
import { useCatalog, label, localCover, type Results, type Figure } from '../catalog'
import { useLibrary } from '../store'
import { documentPdf, layout, paint, type Paper, type Sticker } from '../labels'
import FigurePicture from '../components/FigurePicture.vue'
import Button from '../components/ui/button/Button.vue'
import '../tools.css'
const { t, locale } = useI18n()
const l = (de: string, en: string) => (locale.value === 'de' ? de : en)
const catalog = useCatalog()
const library = useLibrary()
const paper = reactive<Paper>({
  width: 35,
  height: 35,
  left: 10,
  top: 10,
  gapX: 3,
  gapY: 3,
  shape: 'circle',
  lines: true,
  caption: true,
  crop: false,
})
const grid = computed(() => layout(paper))
const stickers = reactive<Record<number, Sticker>>({})
const selected = ref(0)
const current = computed(() => stickers[selected.value])
const used = computed(
  () => grid.value.filter((_, i) => stickers[i]?.src || stickers[i]?.title).length,
)
const query = ref('')
const items = ref<Figure[]>([])
const canvas = ref<HTMLCanvasElement>()
const input = ref<HTMLInputElement>()
const images = new Map<string, HTMLImageElement>()
const urls: string[] = []
const busy = ref(false)
const warning = ref('')
const printUrl = ref('')
const names = computed(() => ({
  width: l('Breite', 'Width'),
  height: l('Höhe', 'Height'),
  left: l('Rand links/rechts', 'Side margin'),
  top: l('Rand oben/unten', 'Top/bottom margin'),
  gapX: l('Spaltenabstand', 'Column gap'),
  gapY: l('Zeilenabstand', 'Row gap'),
}))
function draw() {
  if (canvas.value) paint(canvas.value, paper, stickers, images)
}
watch(
  [paper, stickers],
  () => {
    if (selected.value >= grid.value.length) selected.value = 0
    draw()
  },
  { deep: true },
)
onMounted(draw)
onUnmounted(() => urls.forEach((url) => URL.revokeObjectURL(url)))
watch(
  [query, () => catalog.version],
  (_value, _old, cleanup) => {
    let stale = false
    const timer = setTimeout(async () => {
      try {
        const result = await api<Results>('/catalog?limit=16&q=' + encodeURIComponent(query.value))
        if (!stale) items.value = result.items
      } catch {
        if (!stale) warning.value = t('loadError')
      }
    }, 180)
    cleanup(() => {
      clearTimeout(timer)
      stale = true
    })
  },
  { immediate: true },
)
async function choose(title: string, src?: string) {
  const index = selected.value
  warning.value = ''
  if (src && !images.has(src)) {
    busy.value = true
    try {
      const image = new Image()
      image.src = src
      await image.decode()
      if (image.naturalWidth * image.naturalHeight > 16000000) throw Error()
      images.set(src, image)
    } catch {
      warning.value = t('imageError')
      return
    } finally {
      busy.value = false
    }
  }
  stickers[index] = { title, src: src || '' }
}
function setTitle(event: Event) {
  stickers[selected.value] = {
    src: current.value?.src || '',
    title: (event.target as HTMLInputElement).value,
  }
}
async function fromFile(file?: File) {
  if (input.value) input.value.value = ''
  if (!file) return
  if (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > 8 * 1024 ** 2) {
    warning.value = t('imageError')
    return
  }
  const src = URL.createObjectURL(file)
  urls.push(src)
  await choose(current.value?.title || file.name.replace(/\.[^.]+$/, ''), src)
}
function fill() {
  const item = current.value
  if (!item) return
  grid.value.forEach((_, i) => {
    if (!stickers[i]?.src && !stickers[i]?.title) stickers[i] = { ...item }
  })
}
function clear() {
  if (!window.confirm(l('Alle Etiketten entfernen?', 'Clear all labels?'))) return
  for (const i of Object.keys(stickers)) delete stickers[Number(i)]
}
async function output(print = false) {
  busy.value = true
  try {
    const c = document.createElement('canvas')
    paint(c, paper, stickers, images, true)
    const jpeg = await new Promise<Blob>((resolve, reject) =>
      c.toBlob((blob) => (blob ? resolve(blob) : reject()), 'image/jpeg', 0.98),
    )
    if (print) {
      printUrl.value = URL.createObjectURL(jpeg)
      await nextTick()
      await document.querySelector<HTMLImageElement>('.printed-labels')?.decode()
      window.print()
      URL.revokeObjectURL(printUrl.value)
      printUrl.value = ''
    } else {
      const a = document.createElement('a')
      a.href = URL.createObjectURL(
        documentPdf(new Uint8Array(await jpeg.arrayBuffer()), c.width, c.height),
      )
      a.download = 'labels-a4.pdf'
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 30000)
    }
  } catch {
    warning.value = t('imageError')
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <header class="wrap">
    <div>
      <h1>{{ l('Etikettenstudio', 'Label studio') }}</h1>
      <p>A4 · 210 × 297 mm · {{ l('Bei 100 % drucken', 'Print at 100% scale') }}</p>
    </div>
    <div class="inline-actions">
      <Button variant="outline" :disabled="!used || busy" @click="output(true)"
        ><Printer />{{ l('Drucken', 'Print') }}</Button
      ><Button :disabled="!used || busy" @click="output()"><FileDown />PDF</Button>
    </div>
  </header>
  <div class="tools-layout sticker-layout">
    <section class="panel">
      <div class="section-head">
        <h2>{{ l('Druckbogen', 'Sheet') }}</h2>
        <small>{{ used }} / {{ grid.length }}</small
        ><button class="icon" @click="clear" :aria-label="l('Alles löschen', 'Clear all')">
          <Trash2 />
        </button>
      </div>
      <div
        class="paper"
        @dragover.prevent
        @drop.stop.prevent="fromFile($event.dataTransfer?.files[0])"
      >
        <canvas ref="canvas" />
        <button
          v-for="(slot, i) in grid"
          :key="i"
          :aria-pressed="selected === i"
          :aria-label="l('Etikett ', 'Label ') + (i + 1)"
          @click="selected = i"
          :style="{
            left: (slot.x / 210) * 100 + '%',
            top: (slot.y / 297) * 100 + '%',
            width: (slot.width / 210) * 100 + '%',
            height: (slot.height / 297) * 100 + '%',
            borderRadius: paper.shape === 'circle' ? '50%' : paper.shape === 'round' ? '9%' : '0',
          }"
        >
          {{ stickers[i]?.src || stickers[i]?.title ? '' : i + 1 }}
        </button>
      </div>
      <p v-if="!grid.length" role="alert" class="danger">
        {{ l('Die Maße passen nicht auf die Seite.', 'The dimensions do not fit on the page.') }}
      </p>
    </section>
    <section class="panel fields">
      <details class="advanced-settings">
        <summary>
          {{ l('Raster und Maße', 'Grid and dimensions') }} · {{ paper.width }} ×
          {{ paper.shape === 'circle' ? paper.width : paper.height }} mm
        </summary>
        <div class="fields mt-4">
          <div class="segment">
            <button
              v-for="(title, key) in {
                circle: l('Rund', 'Circle'),
                round: l('Abgerundet', 'Rounded'),
                rect: l('Rechteck', 'Rectangle'),
              }"
              :aria-pressed="paper.shape === key"
              @click="paper.shape = key"
            >
              {{ title }}
            </button>
          </div>
          <div class="paired">
            <label
              v-for="(title, key) in names"
              v-show="!(key === 'height' && paper.shape === 'circle')"
              >{{ title }} (mm)<input
                type="number"
                step=".1"
                :min="key === 'width' || key === 'height' ? 10 : 0"
                :disabled="key === 'height' && paper.shape === 'circle'"
                v-model.number="paper[key]"
            /></label>
          </div>
          <label class="toggle"
            ><input type="checkbox" v-model="paper.lines" />{{
              l('Schnittlinien', 'Cut lines')
            }}</label
          >
          <label class="toggle"
            ><input type="checkbox" v-model="paper.caption" />{{
              l('Beschriftungen', 'Captions')
            }}</label
          >
          <label class="toggle"
            ><input type="checkbox" v-model="paper.crop" />{{
              l('Bilder flächenfüllend zuschneiden', 'Crop images to fill')
            }}</label
          >
        </div>
      </details>
      <h2 class="inline-actions"><Grid2x2 />{{ l('Etikett', 'Label') }} {{ selected + 1 }}</h2>
      <label
        >{{ l('Beschriftung', 'Caption')
        }}<input :value="current?.title || ''" maxlength="180" @input="setTitle"
      /></label>
      <div class="inline-actions">
        <Button :disabled="busy" @click="input?.click()"
          ><ImagePlus />{{ l('Eigenes Bild', 'Own image') }}</Button
        >
        <input
          hidden
          ref="input"
          type="file"
          accept="image/png,image/webp,image/jpeg"
          @change="fromFile(input?.files?.[0])"
        />
        <Button variant="outline" :disabled="!current || busy" @click="fill"
          ><Copy />{{ l('Leere füllen', 'Fill empty') }}</Button
        >
        <button
          class="icon"
          :aria-label="l('Entfernen', 'Remove')"
          :disabled="!current"
          @click="delete stickers[selected]"
        >
          <Trash2 />
        </button>
      </div>
      <p v-if="warning" role="alert" class="alert">{{ warning }}</p>
      <div v-if="library.state.tags.length" class="scroll-list">
        <button
          class="row pick"
          v-for="tag in library.state.tags"
          :disabled="busy"
          @click="choose(catalog.tagName(tag) || tag.uid, catalog.tagPicture(tag))"
        >
          <img
            v-if="catalog.tagPicture(tag)"
            :src="catalog.tagPicture(tag)"
            class="tile"
            alt=""
          /><span class="truncate">{{ catalog.tagName(tag) || tag.uid }}</span>
        </button>
      </div>
      <h3>{{ t('catalog') }}</h3>
      <template v-if="catalog.status?.total">
        <input
          type="search"
          v-model="query"
          :placeholder="t('fig.find')"
          :aria-label="t('fig.find')"
          maxlength="180"
        />
        <div class="sticker-shelf">
          <button
            v-for="item in items"
            :disabled="busy"
            @click="choose(label(item) || item.model, localCover(item))"
          >
            <FigurePicture :figure="item" /><small class="block truncate">{{ label(item) }}</small>
          </button>
        </div>
        <p v-if="!items.length">{{ t('noResults') }}</p>
      </template>
      <RouterLink v-else to="/catalog" class="text-action">{{ t('fig.start') }}</RouterLink>
    </section>
  </div>
  <Teleport to="body"
    ><img v-if="printUrl" class="printed-labels" alt="" :src="printUrl"
  /></Teleport>
</template>
<style>
.printed-labels {
  display: none;
}
@media print {
  @page {
    size: A4;
    margin: 0;
  }
  body:has(.printed-labels) #app {
    display: none !important;
  }
  .printed-labels {
    display: block;
    width: 210mm;
    height: 296.95mm;
  }
  body:has(.printed-labels) {
    padding: 0 !important;
    margin: 0 !important;
    background: white;
  }
}
</style>

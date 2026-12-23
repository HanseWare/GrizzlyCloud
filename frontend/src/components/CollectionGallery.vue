<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ArrowUpRight, Images, Nfc, Play, Shuffle } from 'lucide-vue-next'
import { useLibrary, useInterface } from '../store'
import { label, useCatalog } from '../catalog'
import { figureTags, picture, sampleFigures } from '../gallery'
import Button from './ui/button/Button.vue'

const { locale, t } = useI18n()
const de = computed(() => locale.value === 'de')
const library = useLibrary()
const ui = useInterface()
const catalog = useCatalog()
const failed = ref(new Set<string>())
const order = ref<string[]>([])
const picturesOnly = ref(false)

void catalog.refreshLinks()
const entries = computed(() => {
  const cached = new Set(catalog.links.cached_covers)
  const tags = figureTags(library.state.tags)
  return tags.map((tag) => {
    const id = tag.media_id || ''
    const figure = catalog.links.tags[tag.ruid] || catalog.links.media[id]
    const media = library.indexed.get(id)
    const src = picture(tag, figure, library.details[id]?.cover_url, cached)
    const name = tag.name || label(figure) || media?.title || t('unknownTag')
    return {
      key: tag.ruid,
      name,
      media,
      src: src && !failed.value.has(src) ? src : undefined,
      initials: name
        .trim()
        .split(/\s+/)
        .slice(0, 2)
        .map((s) => Array.from(s)[0])
        .join('')
        .toLocaleUpperCase(),
      hue: (parseInt(tag.ruid.slice(0, 8), 16) + parseInt(tag.ruid.slice(-8), 16)) % 360,
    }
  })
})
const eligible = computed(() => entries.value.filter((item) => !picturesOnly.value || item.src))
const byKey = computed(() => new Map(eligible.value.map((item) => [item.key, item])))
const shown = computed(() => order.value.flatMap((key) => byKey.value.get(key) || []))
function shuffle() {
  order.value = sampleFigures(Array.from(byKey.value.keys()), order.value[0])
}
// Refreshes of unrelated device or playback state must not move any tiles.
watch(() => Array.from(byKey.value.keys()).sort().join(','), shuffle, { immediate: true })
</script>
<template>
  <section class="gallery">
    <div class="section-head wrap">
      <small role="status"
        >{{ shown.length }} / {{ entries.length }} {{ de ? 'Figuren' : 'figures' }}</small
      >
      <div v-if="entries.length" class="inline-actions">
        <label class="toggle"
          ><input type="checkbox" v-model="picturesOnly" />{{
            de ? 'Nur mit Bild' : 'Pictures only'
          }}</label
        >
        <Button :disabled="shown.length < 2" @click="shuffle"
          ><Shuffle />{{ de ? 'Neu mischen' : 'Shuffle' }}</Button
        >
      </div>
    </div>
    <div v-if="!shown.length" class="panel empty">
      <Images />
      <p>
        {{
          de
            ? 'Füge deinen Tags eigene Fotos oder lokale Cover hinzu.'
            : 'Add your own photos or local covers to your tags.'
        }}
      </p>
      <RouterLink class="text-action" to="/tags">{{ t('tags') }}<ArrowUpRight /></RouterLink>
    </div>
    <div v-else class="wall">
      <article
        v-for="item in shown"
        :key="item.key"
        :style="{ '--tone': 'hsl(' + item.hue + ' 75% 62%)' }"
      >
        <RouterLink :to="{ path: '/tags', query: { q: item.key } }" :title="item.name">
          <div class="portrait">
            <img
              v-if="item.src"
              :src="item.src"
              alt=""
              loading="lazy"
              decoding="async"
              @error="failed.add(item.src)"
            />
            <span v-else class="monogram" aria-hidden="true">{{ item.initials }}<Nfc /></span>
            <ArrowUpRight class="arrow" />
          </div>
          <strong class="truncate">{{ item.name }}</strong>
        </RouterLink>
        <button
          v-if="item.media"
          class="listen"
          :aria-label="t('player') + ' · ' + item.media.title"
          :title="item.media.title"
          @click="ui.play(item.media.id)"
        >
          <Play />
        </button>
      </article>
    </div>
  </section>
</template>
<style scoped>
.section-head {
  gap: 12px;
}
.wall {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 150px), 1fr));
  gap: 16px;
}
article {
  min-width: 0;
  position: relative;
  border-radius: 20px;
  background: var(--card);
  border: 1px solid var(--line);
  overflow: hidden;
}
article:hover,
article:focus-within {
  border-color: var(--accent);
}
article > a {
  display: block;
  padding: 8px;
  border-radius: inherit;
  outline-offset: -3px;
}
.portrait {
  aspect-ratio: 1;
  border-radius: 13px;
  display: grid;
  place-items: center;
  position: relative;
  overflow: hidden;
  background: linear-gradient(
    145deg,
    color-mix(in srgb, var(--tone) 30%, var(--card)),
    var(--field)
  );
}
img {
  position: absolute;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.monogram {
  font-size: clamp(1.7rem, 3vw, 2.4rem);
  font-weight: 800;
  position: relative;
  color: var(--text);
  letter-spacing: -0.04em;
}
.monogram svg {
  position: absolute;
  top: -0.28em;
  right: -0.65em;
  color: var(--sub);
  width: 15px;
}
.arrow,
.listen {
  position: absolute;
  background: var(--card);
  border-radius: 50%;
  color: var(--accent);
}
.arrow {
  width: 24px !important;
  height: 24px !important;
  padding: 4px;
  right: 7px;
  top: 7px;
}
strong {
  display: block;
  font-size: 0.88rem;
  margin: 14px 5px 8px;
}
article:has(.listen) strong {
  margin-right: 34px;
}
.listen {
  right: 7px;
  bottom: 7px;
  padding: 8px;
  background: var(--tint);
}
.listen svg {
  width: 15px;
  height: 15px;
}
.listen:hover {
  color: var(--text);
}
@media (max-width: 600px) {
  .wall {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  strong {
    font-size: 0.8rem;
  }
}
</style>

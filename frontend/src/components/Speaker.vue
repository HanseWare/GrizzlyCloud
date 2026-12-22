<script setup lang="ts">
import { useCatalog } from '../catalog'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ArrowRight, Box, BatteryCharging, Nfc, SlidersHorizontal, Volume2 } from 'lucide-vue-next'
import { useInterface, useLibrary } from '../store'
import { date } from '../format'
import BoxArt from './BoxArt.vue'
import Button from './ui/button/Button.vue'
import Cover from './Cover.vue'
const { t } = useI18n()
const library = useLibrary()
const catalog = useCatalog()
const ui = useInterface()
const box = computed(() => library.box)
const tag = computed(() =>
  box.value?.online && box.value.ruid ? library.tags.get(box.value.ruid) : undefined,
)
const failed = ref('')
const picture = computed(() => {
  const src = catalog.tagPicture(tag.value)
  return src !== failed.value ? src : undefined
})
const media = computed(() => {
  if (!box.value?.online) return
  const matched = tag.value?.media_id ? library.indexed.get(tag.value.media_id) : undefined
  const id = box.value.audio_id
  return id == null || matched?.audio_id === id
    ? matched
    : library.state.media.find((item) => item.audio_id === id)
})
const playing = computed(() => box.value?.online && box.value.playback === 'playing')
const welcome = computed(() =>
  library.state.tags.some((item) => item.media_id)
    ? 'mapped'
    : library.state.media.length
      ? 'linkNext'
      : 'welcome',
)
const title = computed(() => {
  if (!box.value) return t('noBox')
  if (!box.value.enabled) return t('blocked')
  if (!box.value.online) return t('away')
  if (media.value) return media.value.title
  if (tag.value) return catalog.tagName(tag.value) || t('detected')
  return t(playing.value ? 'now' : 'ready')
})
</script>
<template>
  <section class="hero">
    <div v-if="media || picture" class="featured" :class="{ playing }">
      <div class="record" />
      <Cover v-if="media" :id="media.id" />
      <img v-else-if="picture" :src="picture" @error="failed = picture || ''" alt="" />
    </div>
    <BoxArt v-else />
    <div class="hero-copy">
      <div class="eyebrow flex items-center gap-2">
        <span class="dot" :class="{ active: box?.online && box.enabled }" />
        <template v-if="box">
          {{ t(playing ? 'now' : box.online ? 'online' : 'away') }} ·
          <select
            v-if="library.boxes.length > 1"
            :aria-label="t('select')"
            :value="box.id"
            @change="library.selected = ($event.target as HTMLSelectElement).value"
          >
            <option v-for="item in library.boxes" :key="item.id" :value="item.id">
              {{ item.name || item.id }}
            </option>
          </select>
          <span v-else class="truncate">{{ box.name || box.id }}</span>
        </template>
        <template v-else>{{ t('box') }}</template>
      </div>
      <h2 :title="title">{{ title }}</h2>
      <p v-if="!box">{{ t(welcome) }}</p>
      <p v-else-if="!box.last_seen">{{ t('neverSeen') }}</p>
      <p v-else-if="!box.online || !box.enabled">{{ t('lastSeen') }} · {{ date(box.last_seen) }}</p>
      <p v-else-if="tag" class="flex items-center gap-2">
        <img
          v-if="picture"
          :src="picture"
          @error="failed = picture || ''"
          alt=""
          class="rounded-full object-cover size-8"
        />
        {{ catalog.tagName(tag) || t('nfc') }} · {{ tag.uid }}
      </p>
      <p v-else-if="!playing">{{ t('boxIdle') }}</p>
      <div class="flex flex-wrap gap-3 items-center">
        <Button v-if="!box" variant="outline" @click="ui.show({ type: 'guide' })"
          ><Box />{{ t('guide') }}<ArrowRight
        /></Button>
        <template v-else>
          <Button
            v-if="box.online && box.enabled"
            variant="outline"
            @click="ui.show({ type: 'tag', tag })"
            ><Nfc />{{ t(tag ? 'tagEdit' : 'tagNew') }}</Button
          >
          <Button
            variant="outline"
            :aria-label="t('boxEdit')"
            :title="t('boxEdit')"
            @click="ui.show({ type: 'profile', profile: box })"
            ><SlidersHorizontal /><span v-if="!box.online || !box.enabled">{{
              t('boxEdit')
            }}</span></Button
          >
          <span
            v-if="box.volume !== null && box.online"
            class="flex gap-2 items-center"
            :title="t('volume')"
            ><Volume2 />{{ box.volume }}</span
          >
          <BatteryCharging v-if="box.charging && box.online" :aria-label="t('charging')" />
        </template>
      </div>
    </div>
  </section>
</template>

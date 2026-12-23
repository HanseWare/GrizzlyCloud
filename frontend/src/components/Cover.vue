<script setup lang="ts">
import { useCatalog, localCover } from '../catalog'
import { computed, ref } from 'vue'
import { AudioLines, BookOpen, ListMusic, Radio } from 'lucide-vue-next'
import { useLibrary } from '../store'
const props = defineProps<{ id: string }>()
const library = useLibrary()
const catalog = useCatalog()
const info = computed(() => library.details[props.id])
const src = computed(() => {
  const direct = info.value?.cover_url || localCover(catalog.links.media[props.id])
  if (direct) return direct
  // Different figures can share one file. Only borrow an unambiguous cover.
  return library.assignedArtwork.get(props.id)
})
const hue = computed(
  () => 180 + Array.from(props.id).reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 65, 0),
)
const variant = computed(() => parseInt(props.id.slice(-2), 16) % 4)
const failed = ref<string | null>()
</script>
<template>
  <span class="cover" :style="{ '--h': hue }" aria-hidden="true">
    <img
      v-if="src && failed !== src"
      loading="lazy"
      :src="src"
      alt=""
      draggable="false"
      @error="failed = src"
    />
    <template v-else>
      <svg viewBox="0 0 120 120" fill="none" stroke="white" stroke-width="0.5">
        <g v-if="variant === 1" transform="rotate(-27 60 60)">
          <path
            v-for="i in 20"
            :d="`M-20 ${10 + i * 5} Q30 ${100 - i * 3} 60 ${84 - i * 2} T140 ${6 + i * 5}`"
            :opacity="0.15 + i * 0.02"
            stroke-width=".8"
          />
        </g>
        <g v-else-if="variant === 2">
          <circle
            v-for="i in 16"
            :cx="18 + i * 2"
            :cy="29 + i"
            :r="i * 4.4"
            :opacity="0.16 + i * 0.023"
          />
          <path
            d="M0 94L36 68L64 94L103 64L120 81V120H0Z"
            fill="#030e2f"
            opacity=".22"
            stroke="none"
          />
          <path
            d="M0 106L21 82L42 98L62 89L104 106L120 94V120H0Z"
            fill="#030e2f"
            opacity=".36"
            stroke="none"
          />
        </g>
        <g v-else-if="variant === 3">
          <rect
            v-for="i in 16"
            :x="2 + i * 1.6"
            :y="2 + i * 1.6"
            :width="116 - i * 3.2"
            :height="116 - i * 3.2"
            :rx="i * 1.6"
            :opacity="0.28 + i * 0.02"
            :transform="`rotate(${i * 4} 60 60)`"
          />
        </g>
        <ellipse
          v-else
          v-for="j in 23"
          :key="j"
          cx="60"
          cy="60"
          :rx="32 + j"
          :ry="24 + j"
          :transform="`rotate(${(hue + j * 6) % 360} 60 60)`"
          :opacity="0.12 + j * 0.018"
        />
      </svg>
      <component
        :is="
          { playlist: ListMusic, audiobook: BookOpen, track: AudioLines, radio: Radio }[
            info?.kind || 'track'
          ]
        "
      />
    </template>
  </span>
</template>

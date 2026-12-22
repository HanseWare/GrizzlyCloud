<script setup lang="ts">
import { computed, ref } from 'vue'
import { Rocket, Bird, Crown, Headphones, Music2, TreePine, MoonStar, Ship } from 'lucide-vue-next'
import { type Figure, localCover } from '../catalog'
const props = defineProps<{ figure: Figure }>()
const failed = ref('')
const src = computed(() => localCover(props.figure))
const seed = computed(() =>
  Array.from(props.figure.id).reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 991, 12),
)
const icons = [Rocket, Bird, Crown, Headphones, Music2, TreePine, MoonStar, Ship]
</script>
<template>
  <span class="figure-art" aria-hidden="true" :style="{ '--fig': 178 + (seed % 100) }">
    <img
      v-if="src && failed !== src"
      loading="lazy"
      decoding="async"
      :src="src"
      alt=""
      @error="failed = src || ''"
    />
    <template v-else>
      <svg viewBox="0 0 160 160" fill="none" stroke="white" stroke-width=".6">
        <ellipse
          v-for="i in 10"
          :key="i"
          cx="80"
          cy="80"
          :rx="51 + i * 3"
          :ry="39 + i * 2"
          :transform="`rotate(${(seed + i * 6) % 360} 80 80)`"
          :opacity="0.1 + i * 0.014"
        />
      </svg>
      <component :is="icons[seed % icons.length]" />
    </template>
  </span>
</template>

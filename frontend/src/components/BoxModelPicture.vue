<script setup lang="ts">
import { Box } from 'lucide-vue-next'
import type { BoxModel } from '../boxModel'
defineProps<{ model?: BoxModel }>()
</script>
<template>
  <span v-if="model?.digest" class="model-art">
    <img
      alt=""
      loading="lazy"
      :src="
        '/api/box-models/' +
        encodeURIComponent(model.id) +
        '/cover?v=' +
        encodeURIComponent(model.digest)
      "
      :style="{
        transform: model.crop
          ? 'translate(' + model.crop[0] + '%, ' + model.crop[1] + '%) scale(' + model.crop[2] + ')'
          : undefined,
      }"
    />
  </span>
  <span v-else class="tile"><Box /></span>
</template>
<style scoped>
.model-art {
  display: inline-grid;
  width: 48px;
  height: 48px;
  flex: none;
  overflow: hidden;
  background: white;
  border-radius: 12px;
}
.model-art img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
</style>

<script setup lang="ts">
import { ArrowRight } from 'lucide-vue-next'
import { useI18n } from 'vue-i18n'
defineProps<{ title: string; path?: string; compact?: boolean }>()
const { t } = useI18n()
</script>
<template>
  <div class="section-head">
    <h2>{{ title }}</h2>
    <slot />
    <RouterLink v-if="path" :to="path" class="more" :title="t('all')" :aria-label="t('all')"
      ><template v-if="!compact">{{ t('all') }}</template
      ><ArrowRight
    /></RouterLink>
  </div>
</template>

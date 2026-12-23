<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { CloudOff } from 'lucide-vue-next'

defineProps<{ title: string }>()
const confirmed = defineModel<boolean>({ required: true })
const { t } = useI18n()
</script>

<template>
  <div class="confirm">
    <p class="break-words">
      <CloudOff class="inline mr-1" :size="16" aria-hidden="true" />
      {{ t('overrideHint', { title }) }}
    </p>
    <label class="bc-line font-semibold">
      {{ t('overrideOriginal') }}
      <input type="checkbox" v-model="confirmed" required />
    </label>
  </div>
</template>

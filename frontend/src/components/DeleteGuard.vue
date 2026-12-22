<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Trash2 } from 'lucide-vue-next'
import Button from './ui/button/Button.vue'
defineProps<{ hint: string; blocked?: boolean }>()
const emit = defineEmits<{ confirm: [] }>()
const { t } = useI18n()
const show = ref(false)
</script>
<template>
  <button v-if="!show" class="text-action danger" type="button" @click="show = true">
    <Trash2 />{{ t('remove') }}
  </button>
  <div v-else class="confirm">
    <p>{{ hint }}</p>
    <div class="flex flex-wrap gap-3 justify-end">
      <Button variant="ghost" @click="show = false">{{ t('cancel') }}</Button>
      <Button v-if="!blocked" class="destructive" @click="emit('confirm')">{{
        t('confirmDelete')
      }}</Button>
    </div>
  </div>
</template>

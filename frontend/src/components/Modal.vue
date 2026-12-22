<script setup lang="ts">
import { ref, onMounted, onUnmounted, useId } from 'vue'
import { useI18n } from 'vue-i18n'
import { X } from 'lucide-vue-next'
import { useInterface } from '../store'
const emit = defineEmits<{ close: [] }>()
const props = defineProps<{ title: string; busy?: boolean; wide?: boolean }>()
const el = ref<HTMLDialogElement>()
const ui = useInterface()
const id = useId()
const { t } = useI18n()
function close() {
  if (!props.busy) {
    emit('close')
    ui.close()
  }
}
onMounted(() => el.value?.showModal())
onUnmounted(() => el.value?.close())
</script>
<template>
  <dialog ref="el" :class="{ wide }" :aria-labelledby="id" @cancel.prevent="close">
    <div class="section-head">
      <h2 :id="id">{{ title }}</h2>
      <button type="button" class="icon" :disabled="busy" :aria-label="t('close')" @click="close">
        <X />
      </button>
    </div>
    <slot />
  </dialog>
</template>

<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from 'vue'
import { useI18n } from 'vue-i18n'
import { Camera, Trash2, Undo2 } from 'lucide-vue-next'
defineProps<{ src?: string | null }>()
const file = defineModel<File | null>()
const { t } = useI18n()
const control = ref<HTMLInputElement>()
const preview = ref('')
const error = ref(false)
function choose() {
  const selected = control.value?.files?.[0]
  if (!selected) return
  if (control.value) control.value.value = ''
  error.value =
    !['image/jpeg', 'image/webp', 'image/png'].includes(selected.type) ||
    selected.size > 8 * 1024 * 1024
  if (!error.value) file.value = selected
}
watch(file, (selected) => {
  if (preview.value) URL.revokeObjectURL(preview.value)
  preview.value = selected ? URL.createObjectURL(selected) : ''
})
onBeforeUnmount(() => {
  if (preview.value) URL.revokeObjectURL(preview.value)
})
</script>
<template>
  <div class="picture-picker row">
    <button type="button" class="picture" @click="control?.click()" :aria-label="t('image')">
      <img v-if="preview || (src && file !== null)" :src="preview || src || ''" alt="" />
      <slot v-else />
    </button>
    <div class="grow min-w-0">
      <button type="button" class="text-action" @click="control?.click()">
        <Camera />{{ t('image') }}
      </button>
      <small class="block" :class="{ danger: error }">{{
        file === null ? t('removeOnSave') : t('imageTypes')
      }}</small>
      <input
        ref="control"
        type="file"
        accept="image/jpeg,image/webp,image/png"
        hidden
        @change="choose"
      />
    </div>
    <button
      v-if="file !== undefined"
      type="button"
      class="icon"
      @click="file = undefined"
      :aria-label="t('undo')"
    >
      <Undo2 />
    </button>
    <button
      v-else-if="src"
      type="button"
      class="icon danger"
      @click="file = null"
      :aria-label="t('removeImage')"
    >
      <Trash2 />
    </button>
  </div>
</template>

<script setup lang="ts">
import { useCatalog } from '../catalog'
import { ref } from 'vue'
import { Cloud, Nfc, Plus, Pencil } from 'lucide-vue-next'
import { useI18n } from 'vue-i18n'
import { useLibrary, useInterface } from '../store'
import { tagSource, type Tag } from '../model'
import Cover from './Cover.vue'
import Button from './ui/button/Button.vue'
defineProps<{ items: Tag[]; compact?: boolean }>()
const library = useLibrary()
const catalog = useCatalog()
const ui = useInterface()
const { t } = useI18n()
const splitModelContent = localStorage.getItem('splitModelContent') !== 'false'
const hovered = ref('')
const failed = ref(new Set<string>())
function picture(tag: Tag) {
  const src = catalog.tagPicture(tag)
  return src && !failed.value.has(src) ? src : undefined
}
function link(tag: Tag, drag: DragEvent) {
  hovered.value = ''
  const id = drag.dataTransfer?.getData('application/x-grizzlycloud')
  const item = id && library.indexed.get(id)
  if (item) ui.show({ type: 'tag', tag, media: item })
}
</script>
<template>
  <div v-if="items.length">
    <p v-if="items.some((tag) => library.conflicts.has(tag.ruid))" role="status" class="alert">
      {{ t('conflictHint') }}
    </p>
    <p v-if="library.state.media.length" class="drop-hint">{{ t('dropTag') }}</p>
    <button
      v-for="tag in items"
      :key="tag.ruid"
      class="row tag-row"
      :class="{ dragOver: hovered === tag.ruid }"
      @click="ui.show({ type: 'tag', tag })"
      @dragover.prevent="hovered = tag.ruid"
      @dragleave="hovered = ''"
      @drop.prevent="link(tag, $event)"
    >
      <img
        v-if="picture(tag)"
        @error="failed.add(($event.target as HTMLImageElement).getAttribute('src') || '')"
        :src="picture(tag)"
        alt=""
        class="tile"
        loading="lazy"
        draggable="false"
      />
      <Cover v-else-if="tag.media_id" :id="tag.media_id" />
      <span v-else class="tile"><Nfc /></span>
      <span class="min-w-0">
        <strong class="block truncate">{{ catalog.tagName(tag) || t('unknownTag') }}</strong>
        <small class="block font-mono">UID {{ tag.uid }}</small>
        <small v-if="!compact" class="block font-mono">rUID {{ tag.ruid }}</small>
        <small v-if="library.conflicts.has(tag.ruid)" class="block danger">{{
          t('checkUid')
        }}</small>
      </span>
      <span
        v-if="splitModelContent && tagSource(tag) === 'originalAudio'"
        class="linked inline-flex gap-1 items-center accent"
        :title="t('originalHint')"
      >
        <Cloud :size="15" aria-hidden="true" />{{ t('originalAudio') }}
      </span>
      <span
        v-else-if="splitModelContent"
        class="linked truncate"
        :class="{ accent: tag.media_id }"
        >{{ tag.media_id ? library.indexed.get(tag.media_id)?.title : t('unlinked') }}</span
      >
      <Pencil :class="{ 'ml-auto': !splitModelContent }" />
    </button>
  </div>
  <div v-else-if="library.state.tags.length" class="empty">{{ t('noResults') }}</div>
  <div v-else class="row empty-tags">
    <span class="tile"><Nfc /></span>
    <div>
      <strong>{{ t('noTags') }}</strong>
      <p>{{ t('hintTags') }}</p>
    </div>
    <Button variant="outline" @click="ui.show({ type: 'tag' })"><Plus />{{ t('tagNew') }}</Button>
  </div>
</template>

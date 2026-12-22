<script setup lang="ts">
import type { Media } from '../model'

type Title = Pick<Media, 'id' | 'audio_id'>
defineProps<{ previous?: Title; next?: Title; de: boolean }>()
</script>

<template>
  <p
    v-if="previous && next && previous.id !== next.id && previous.audio_id === next.audio_id"
    class="alert"
    role="alert"
  >
    {{
      de
        ? `Beide Titel haben die Audio-ID ${next.audio_id}. Die Box kann den bisherigen Titel aus dem Speicher abspielen. Wähle möglichst einen Titel mit einer anderen Audio-ID.`
        : `Both titles have audio ID ${next.audio_id}. The speaker may play the previous title from its cache. Choose a title with a different audio ID if possible.`
    }}
  </p>
</template>

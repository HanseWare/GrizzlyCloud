<script setup lang="ts">
import type { Media } from '../model'

type Title = Pick<Media, 'id' | 'audio_id'>
defineProps<{ previous?: Title; next?: Title; de: boolean }>()
</script>

<template>
  <p
    v-if="previous && next && previous.id !== next.id && previous.audio_id === next.audio_id"
    class="alert"
    role="status"
  >
    {{
      de
        ? `Beide Titel haben die Audio-ID ${next.audio_id}. Nach dem Speichern merkt GrizzlyCloud für jede bekannte Box einen neuen Download vor. Bis zum nächsten Abgleich kann noch der bisherige Titel spielen.`
        : `Both titles have audio ID ${next.audio_id}. After saving, GrizzlyCloud queues a new download for every known speaker. The previous title may still play until the next sync.`
    }}
  </p>
</template>

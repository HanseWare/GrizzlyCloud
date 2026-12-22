import { ref } from 'vue'
// The full player and mini player share one media element and listening position.
export const playhead = ref(0)
export const playbackRate = ref(1)
export const ended = ref(0)
export const volume = ref(0.65)
export const muted = ref(false)
export const stopRequest = ref(0)

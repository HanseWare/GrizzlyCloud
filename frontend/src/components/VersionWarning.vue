<script setup lang="ts">
import { onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { useVersionChecks, clientVersion } from '../versionChecks'
const checks = useVersionChecks()
const { locale } = useI18n()
onMounted(() => {
  if (import.meta.env.PROD) void checks.check()
})
function reload() {
  window.location.reload()
}
</script>
<template>
  <div v-if="checks.mismatch" role="alert" class="alert version-warning">
    <span v-if="checks.result === 'bundle'">{{
      locale === 'de'
        ? 'Der Server liefert eine andere Oberfläche aus. Lade die Seite neu.'
        : 'The server is serving a different interface build. Reload this page.'
    }}</span>
    <span v-else
      >{{
        locale === 'de'
          ? 'Unterschiedliche Versionen. Prüfe, ob Oberfläche und Server gemeinsam aktualisiert wurden.'
          : 'Different versions detected. Check that the interface and server were updated together.'
      }}
      UI {{ clientVersion }} · API {{ checks.serverVersion }}</span
    >
    <button class="underline" @click="reload">
      {{ locale === 'de' ? 'Neu laden' : 'Reload' }}
    </button>
    <RouterLink class="underline" to="/interface">{{
      locale === 'de' ? 'Prüfung verwalten' : 'Manage check'
    }}</RouterLink>
  </div>
</template>
<style scoped>
.version-warning {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  margin-bottom: 1rem;
  overflow-wrap: anywhere;
}
</style>

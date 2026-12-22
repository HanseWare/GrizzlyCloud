<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ShieldPlus, Download } from 'lucide-vue-next'
import Button from './ui/button/Button.vue'
import { api } from '../api'

type State = {
  status: 'available' | 'created' | 'unavailable' | 'incomplete'
  password: boolean
  fingerprint: string | null
}
const state = ref<State>()
const { locale } = useI18n()
const l = (de: string, en: string) => (locale.value === 'de' ? de : en)
const checked = ref(false)
const busy = ref(false)
const failed = ref(false)
const current = ref('')
async function refresh() {
  try {
    state.value = await api<State>('/setup/authority')
  } catch {
    failed.value = true
  }
}
const tb2 = ref<{ sha256: string | null; port: number | null }>()
onMounted(async () => {
  await refresh()
  try {
    tb2.value = await api('/setup/tb2')
  } catch {
    failed.value = true
  }
})
async function create() {
  if (!checked.value || busy.value) return
  busy.value = true
  failed.value = false
  try {
    state.value = await api<State>('/setup/authority', 'POST', {
      confirm: 'create-new-ca',
      current: current.value,
    })
  } catch {
    failed.value = true
    await refresh()
  } finally {
    current.value = ''
    busy.value = false
    checked.value = false
  }
}
</script>
<template>
  <details v-if="tb2?.sha256" class="panel setup2">
    <summary>Toniebox 2 · HTTPS</summary>
    <p>
      {{
        tb2.port ? 'Port ' + tb2.port : l('Gerätezugang deaktiviert', 'Device listener disabled')
      }}
    </p>
    <code>{{ tb2.sha256 }}</code><a download="ca.der" href="/api/setup/tb2/ca.der"
      ><Download :size="16" /> {{ l('TB2 · ca.der speichern', 'TB2 · Save ca.der') }}</a
    >
  </details>
  <details v-if="state && state.status !== 'unavailable'" class="panel setup">
    <summary><ShieldPlus :size="18" /> {{ l('Eigene Geräte-CA', 'Private device CA') }}</summary>
    <template v-if="state.status === 'created'">
      <p>
        {{
          l(
            'Öffentliches Stammzertifikat für die Ersteinrichtung. Vergleiche den SHA-256-Fingerabdruck, bevor du es verwendest.',
            'Public root certificate for initial setup. Compare its SHA-256 fingerprint before use.',
          )
        }}
      </p>
      <code>{{ state.fingerprint }}</code>
      <a href="/api/setup/authority/ca.der" download="ca.der"
        ><Download :size="16" /> {{ l('ca.der speichern', 'Save ca.der') }}</a
      >
      <p>
        {{
          l(
            'Sichere den Ordner device-certs separat und geschützt. Die Auswahl der Geräte und die Freigabe des Geräteports erfolgen beim Serverstart.',
            'Back up the device-certs folder separately and securely. Device selection and access are set when starting the server.',
          )
        }}
      </p>
    </template>
    <p v-else-if="state.status === 'incomplete'" role="alert">
      {{
        l(
          'Prüfe den vorhandenen Zertifikatsordner. Es werden keine Dateien ersetzt.',
          'Check the existing certificate folder. No files will be replaced.',
        )
      }}
    </p>
    <form v-else class="fields" @submit.prevent="create">
      <p>
        {{
          l(
            'Für eine neue Installation ohne TeddyCloud. GrizzlyCloud erzeugt eine eigene CA und ein Serverzertifikat. Beide Schlüssel bleiben im privaten Datenordner. Es wird kein Port geöffnet.',
            'For a new installation without TeddyCloud. Create a private CA and a server certificate. Both keys stay in the private data directory. No port opens.',
          )
        }}
      </p>
      <label class="choice"
        ><input type="checkbox" v-model="checked" required />{{
          l(
            'Ich richte eine neue Installation ein und benötige keine vorhandene Geräte-CA.',
            'I am setting up a new installation and do not need an existing device CA.',
          )
        }}</label
      >
      <label v-if="state.password"
        >{{ l('Aktuelles Passwort', 'Current password')
        }}<input
          type="password"
          v-model="current"
          required
          autocomplete="current-password"
          maxlength="256"
      /></label>
      <Button :disabled="busy || !checked || (state.password && !current)" type="submit">{{
        busy ? l('Wird erzeugt …', 'Generating …') : l('Geräte-CA erzeugen', 'Create device CA')
      }}</Button>
    </form>
  </details>
  <p v-if="failed" class="alert" role="alert">
    {{
      l(
        'Geräte-CA konnte nicht vorbereitet werden. Prüfe Anmeldung und Datenordner.',
        'Unable to prepare device CA. Check sign-in and the data folder.',
      )
    }}
  </p>
</template>
<style scoped>
.setup2 {
  margin-bottom: 1rem;
  overflow-wrap: anywhere;
}
.setup2 a {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  margin-top: 1rem;
}
.setup {
  margin-bottom: 1rem;
}
.setup summary,
.choice,
.setup a {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  cursor: pointer;
  font-weight: 600;
}
.setup p {
  margin: 1rem 0;
  max-width: 75ch;
}
.setup code {
  display: block;
  overflow-wrap: anywhere;
  margin-bottom: 1rem;
}
.setup input[type='checkbox'] {
  width: 1rem;
  flex-shrink: 0;
}
.setup button {
  justify-self: start;
}
</style>

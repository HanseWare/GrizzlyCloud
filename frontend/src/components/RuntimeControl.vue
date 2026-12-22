<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { RefreshCw, Power } from 'lucide-vue-next'
import Button from './ui/button/Button.vue'
import Modal from './Modal.vue'
import { api, ApiError } from '../api'

const props = defineProps<{ restart?: boolean; enabled: boolean }>()
const { locale } = useI18n()
const l = (de: string, en: string) => (locale.value === 'de' ? de : en)
const label = computed(() =>
  props.restart
    ? l('GrizzlyCloud neu starten', 'Restart GrizzlyCloud')
    : l('Sitzung erneuern', 'Renew session'),
)
const busy = ref(false)
const modal = ref(false)
const success = ref(false)
const password = ref('')
const error = ref('')
function open() {
  modal.value = true
  success.value = false
}
function reset() {
  modal.value = false
  password.value = ''
  error.value = ''
}
async function submit() {
  if (!password.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await api(props.restart ? '/system/restart' : '/auth/refresh-token', 'POST', {
      current: password.value,
    })
    password.value = ''
    if (props.restart) {
      for (let i = 0; i < 30; i++) {
        await new Promise((resolve) => setTimeout(resolve, 500))
        try {
          const state = await fetch('/api/auth/status', {
            cache: 'no-store',
            signal: AbortSignal.timeout(1000),
          })
          if (state.ok && !(await state.json()).user) {
            window.location.replace('/login')
            return
          }
        } catch {
          /* Wait for the new administration listener. */
        }
      }
      error.value = l(
        'Neustart noch nicht bestätigt. Bitte Seite neu laden.',
        'Restart unconfirmed. Reload the page.',
      )
    } else {
      success.value = true
      reset()
    }
  } catch (e) {
    error.value =
      e instanceof ApiError && e.status === 409
        ? l(
            'Eine Box ist verbunden oder ein Auftrag läuft. Bitte später versuchen.',
            'A speaker is connected or a job is active. Try again later.',
          )
        : l(
            'Aktion abgelehnt. Prüfe dein Passwort und versuche es später erneut.',
            'Action denied. Check your password and try again later.',
          )
  } finally {
    busy.value = false
    password.value = ''
  }
}
</script>
<template>
  <div class="bc-line">
    <div>
      <p v-if="!enabled">
        {{ l('Nur mit eingerichteter Web-Anmeldung verfügbar.', 'Requires web sign-in.') }}
      </p>
      <p v-else-if="restart">
        {{
          l(
            'Startet den Dienst mit denselben Optionen neu und beendet alle Web-Sitzungen.',
            'Restarts the service with the same options and ends all web sessions.',
          )
        }}
      </p>
      <p v-else-if="success" role="status">{{ l('Sitzung erneuert.', 'Session renewed.') }}</p>
      <p v-else>
        {{
          l(
            'Verlängert deine aktuelle Sitzung um zwölf Stunden ab jetzt.',
            'Renews this session for twelve hours from now.',
          )
        }}
      </p>
    </div>
    <Button
      variant="outline"
      type="button"
      :disabled="!enabled || busy"
      @click="open"
      ><Power v-if="restart" /><RefreshCw v-else />{{ label }}</Button
    >
  </div>
  <Modal v-if="modal" :title="label" :busy="busy" @close="reset">
    <form class="fields" @submit.prevent="submit">
      <p v-if="restart">
        {{
          l(
            'Alle Nutzer müssen sich erneut anmelden. Speichere offene Änderungen vor dem Neustart.',
            'Everyone will need to sign in again. Save pending changes first.',
          )
        }}
      </p>
      <label
        >{{ l('Dein aktuelles Passwort', 'Your current password')
        }}<input
          type="password"
          autocomplete="current-password"
          maxlength="256"
          v-model="password"
          :disabled="busy"
          required
      /></label>
      <p v-if="error" class="alert" role="alert">{{ error }}</p>
      <Button type="submit" :disabled="!password || busy"
        ><RefreshCw v-if="busy" class="animate-spin" />{{ label }}</Button
      >
    </form>
  </Modal>
</template>

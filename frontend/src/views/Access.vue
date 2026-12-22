<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { UserPlus, Trash, KeyRound, Shield } from 'lucide-vue-next'
import { api } from '../api'
import AdminAccessRules from '../components/AdminAccessRules.vue'
import RuntimeControl from '../components/RuntimeControl.vue'
import Button from '../components/ui/button/Button.vue'
const { locale, t } = useI18n()
const de = computed(() => locale.value === 'de')
const auth = ref<{ enabled: boolean; user: string | null }>()
const names = ref<string[]>([])
const action = ref(''),
  name = ref(''),
  current = ref(''),
  password = ref(''),
  verify = ref('')
const failed = ref(false),
  saved = ref(false),
  busy = ref(false)
async function load() {
  try {
    auth.value = await api('/auth/status')
    names.value = await api('/auth/users')
  } catch {
    failed.value = true
  }
}
onMounted(load)
function open(mode: string, username = '') {
  action.value = mode
  name.value = username
  password.value = ''
  verify.value = ''
  current.value = ''
  failed.value = false
  saved.value = false
}
async function submit() {
  if (busy.value || password.value !== verify.value) return
  busy.value = true
  try {
    await api('/auth/users/' + encodeURIComponent(name.value), 'POST', {
      action: action.value,
      current: current.value,
      password: password.value,
    })
    open('')
    saved.value = true
    await load()
  } catch {
    failed.value = true
    current.value = ''
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <header>
    <h1>{{ t('bcWeb') }}</h1>
    <Button v-if="auth?.enabled" @click="open('add')" :disabled="busy"
      ><UserPlus />{{ de ? 'Konto anlegen' : 'Add account' }}</Button
    >
  </header>
  <div class="bc-stack">
    <section class="panel" v-if="auth">
      <div class="bc-fields">
        <Shield class="accent" /><b>{{
          auth.enabled
            ? de
              ? 'Anmeldung aktiv'
              : 'Sign-in enabled'
            : de
              ? 'Anmeldung ausgeschaltet'
              : 'Sign-in disabled'
        }}</b>
      </div>
      <template v-if="!auth.enabled">
        <p class="mt-4">
          {{
            de
              ? 'Für den ersten Administrator ist lokaler Zugriff auf den Server erforderlich. Lege die private Kontendatei außerhalb des Projekts an.'
              : 'Create the first administrator locally on the server. Keep the private account file outside the project.'
          }}
        </p>
        <pre class="mt-4">python -m grizzlycloud.accounts "/private/accounts.json" set admin</pre>
        <p class="mt-4">
          {{
            de
              ? 'Ersetze den Beispielpfad. Starte GrizzlyCloud anschließend mit dem zusätzlichen Parameter'
              : 'Replace the example path. Restart GrizzlyCloud with the additional flag'
          }}
          <code>--accounts "/private/accounts.json"</code>.
        </p>
      </template>
      <template v-else
        ><p class="mt-3">
          {{
            de
              ? 'Alle Konten haben Administratorrechte. Änderungen erfordern dein aktuelles Passwort.'
              : 'All accounts have administrator permissions. Changes require your current password.'
          }}
        </p>
        <RuntimeControl :enabled="true" />
        <div v-for="user in names" :key="user" class="bc-line">
          <b
            >{{ user }}<small v-if="user === auth.user"> · {{ de ? 'Du' : 'You' }}</small></b
          >
          <div class="flex">
            <button
              class="icon"
              :disabled="busy"
              :aria-label="(de ? 'Passwort ändern ' : 'Change password ') + user"
              @click="open('change', user)"
            >
              <KeyRound />
            </button>
            <button
              v-if="user !== auth.user"
              class="icon"
              :disabled="busy"
              :aria-label="(de ? 'Löschen ' : 'Remove ') + user"
              @click="open('remove', user)"
            >
              <Trash />
            </button>
          </div></div
      ></template>
    </section>
    <form v-if="action" class="panel bc-stack" @submit.prevent="submit">
      <h2>
        {{
          action === 'add'
            ? de
              ? 'Konto hinzufügen'
              : 'Add administrator'
            : action === 'change'
              ? de
                ? 'Passwort ändern'
                : 'Change password'
              : de
                ? 'Konto löschen'
                : 'Delete administrator'
        }}
        {{ action === 'add' ? '' : name }}
      </h2>
      <label v-if="action === 'add'"
        >{{ de ? 'Name' : 'Name'
        }}<input
          required
          v-model.trim="name"
          autocomplete="off"
          pattern="[a-zA-Z0-9._\-]{1,60}"
          maxlength="60"
      /></label>
      <label
        >{{ de ? 'Dein aktuelles Passwort' : 'Your current password'
        }}<input
          type="password"
          v-model="current"
          required
          autocomplete="current-password"
          maxlength="256"
      /></label>
      <template v-if="action !== 'remove'">
        <label
          >{{
            de ? 'Neues Passwort (mindestens 15 Zeichen)' : 'New password (at least 15 characters)'
          }}<input
            type="password"
            required
            minlength="15"
            maxlength="256"
            v-model="password"
            autocomplete="new-password"
        /></label>
        <label
          >{{ de ? 'Passwort wiederholen' : 'Confirm password'
          }}<input type="password" required v-model="verify" autocomplete="new-password"
        /></label>
        <p v-if="verify && verify !== password">
          {{ de ? 'Passwörter stimmen nicht überein.' : 'Passwords differ.' }}
        </p>
      </template>
      <div class="bc-fields">
        <Button type="submit" :disabled="busy || verify !== password">{{
          action === 'remove'
            ? de
              ? 'Endgültig löschen'
              : 'Delete permanently'
            : de
              ? 'Speichern'
              : 'Save'
        }}</Button>
        <button type="button" class="icon" :disabled="busy" @click="open('')">
          {{ t('cancel') }}
        </button>
      </div>
    </form>
    <p v-if="failed" role="alert" class="bc-error">
      {{
        de
          ? 'Kontozugriff fehlgeschlagen. Prüfe Name und Passwort.'
          : 'Account operation failed. Check username and password.'
      }}
    </p>
    <p v-if="saved" role="status">{{ de ? 'Konto aktualisiert.' : 'Account updated.' }}</p>
    <AdminAccessRules />
  </div>
</template>
<style scoped>
pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: var(--field);
  padding: 14px;
  border-radius: 10px;
  font-size: 0.85rem;
}
form {
  max-width: 640px;
}
</style>

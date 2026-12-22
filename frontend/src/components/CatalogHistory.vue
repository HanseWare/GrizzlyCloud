<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { Archive, RefreshCw, RotateCcw, Trash2 } from 'lucide-vue-next'
import { api, ApiError } from '../api'
import { useCatalog } from '../catalog'
import { date, size } from '../format'
import Button from './ui/button/Button.vue'
import Modal from './Modal.vue'

type Snapshot = {
  id: number
  created_at: string
  entries: number
  pictures: number
  links: number
  size: number
}
type History = {
  hours: number
  keep: number
  checked_at: string | null
  error: 'limit' | 'failed' | null
  snapshots: Snapshot[]
}
type Decision = { action: 'restore' | 'delete'; row: Snapshot } | { action: 'prune' }
const { locale, t } = useI18n()
const tr = (de: string, en: string) => (locale.value === 'de' ? de : en)
const catalog = useCatalog()
const history = ref<History>()
const hours = ref(0)
const keep = ref(5)
const busy = ref(false)
const failed = ref<'limit' | 'failed'>()
const decision = ref<Decision>()
const base = '/catalog/backups'

async function run(action: 'load' | 'save' | 'settings' | 'confirm') {
  if (busy.value) return
  const choiceConfirmed = action === 'confirm'
  busy.value = true
  failed.value = undefined
  try {
    const choice = decision.value
    if (action === 'settings' && keep.value < (history.value?.snapshots.length ?? 0)) {
      decision.value = { action: 'prune' }
      return
    }
    if (action === 'confirm' && choice) {
      if (choice.action === 'restore') {
        history.value = await api<History>(base + '/' + choice.row.id + '/restore', 'POST', {
          replace: 'personal-catalog',
        })
        await catalog.refresh()
        return
      }
      if (choice.action === 'delete') await api(base + '/' + choice.row.id, 'DELETE')
      if (choice.action === 'prune') action = 'settings'
    }
    if (action === 'settings') {
      history.value = await api<History>(base + '/settings', 'PUT', {
        hours: hours.value,
        keep: keep.value,
      })
    } else {
      history.value = await api<History>(base, action === 'save' ? 'POST' : 'GET')
    }
    if (action === 'load') {
      hours.value = history.value.hours
      keep.value = history.value.keep
    }
  } catch (error) {
    failed.value = error instanceof ApiError && error.status === 413 ? 'limit' : 'failed'
  } finally {
    if (choiceConfirmed) decision.value = undefined
    busy.value = false
  }
}
onMounted(() => run('load'))
</script>
<template>
  <details class="panel">
    <summary>
      {{ tr('Lokale Sicherungen', 'Local backups') }}
      <small v-if="history">
        · {{ history.snapshots.length }} / {{ history.keep }} ·
        {{
          history.hours ? tr('alle', 'every') + ' ' + history.hours + ' h' : tr('manuell', 'manual')
        }}</small
      >
    </summary>
    <div class="fields">
      <p>
        {{
          tr(
            'Sichert eigene Modelle, Änderungen, Bilder und Verknüpfungen in der lokalen Datenbank. Identische Stände werden übersprungen. Für einen Gerätewechsel nutze die vollständige Sicherung.',
            'Saves custom models, edits, artwork and links in the local database. Unchanged versions are skipped. Use the full backup to move to a new device.',
          )
        }}
      </p>
      <template v-if="history">
        <form class="fields" @submit.prevent="run('settings')">
          <div class="paired">
            <label
              >{{ tr('Intervall in Stunden (0 = aus)', 'Interval in hours (0 = off)') }}
              <input v-model.number="hours" type="number" min="0" max="168" required />
            </label>
            <label
              >{{ tr('Anzahl aufbewahrter Stände', 'Versions to keep') }}
              <input v-model.number="keep" type="number" min="1" max="16" required />
            </label>
          </div>
          <div class="inline-actions">
            <Button
              type="submit"
              variant="outline"
              :disabled="busy || (hours === history.hours && keep === history.keep)"
              >{{ t('save') }}</Button
            >
            <Button :disabled="busy" @click="run('save')"
              ><Archive />{{ tr('Jetzt sichern', 'Back up now') }}</Button
            >
          </div>
        </form>
        <div class="inline-actions">
          <small v-if="history.checked_at"
            >{{ tr('Zuletzt geprüft', 'Last checked') }} · {{ date(history.checked_at) }}</small
          >
          <small v-else>{{ tr('Noch keine Prüfung', 'No checks yet') }}</small>
          <button
            class="icon"
            :aria-label="tr('Liste aktualisieren', 'Refresh list')"
            :disabled="busy"
            @click="run('load')"
          >
            <RefreshCw />
          </button>
        </div>
        <div class="version" v-for="row in history.snapshots" :key="row.id">
          <div>
            <strong>#{{ row.id }} · {{ date(row.created_at) }}</strong>
            <p>
              {{ row.entries }} {{ tr('Einträge', 'entries') }} · {{ row.pictures }}
              {{ tr('Bilder', 'images') }} · {{ row.links }} {{ tr('Verknüpfungen', 'links') }} ·
              {{ size(row.size) }}
            </p>
          </div>
          <div class="inline-actions">
            <Button
              variant="outline"
              :disabled="busy"
              @click="decision = { action: 'restore', row }"
              ><RotateCcw />{{ tr('Wiederherstellen', 'Restore') }}</Button
            >
            <button
              class="icon danger"
              :aria-label="tr('Sicherung löschen', 'Delete backup') + ' #' + row.id"
              :disabled="busy"
              @click="decision = { action: 'delete', row }"
            >
              <Trash2 />
            </button>
          </div>
        </div>
      </template>
      <p class="alert" v-if="failed || history?.error" role="alert">
        {{
          (failed ?? history?.error) === 'limit'
            ? tr(
                'Die Sicherung überschreitet 32 MiB. Nutze die vollständige Sicherung.',
                'This backup exceeds 32 MiB. Use the full backup instead.',
              )
            : tr('Sicherung oder Abruf fehlgeschlagen.', 'The backup operation or request failed.')
        }}
        <button class="underline" @click="run('load')">{{ t('retry') }}</button>
      </p>
    </div>
  </details>
  <Modal
    v-if="decision"
    :busy="busy"
    :title="tr('Änderung bestätigen', 'Confirm change')"
    @close="decision = undefined"
  >
    <div class="fields">
      <strong v-if="decision.action !== 'prune'"
        >#{{ decision.row.id }} · {{ date(decision.row.created_at) }}</strong
      >
      <p v-if="decision.action === 'restore'">
        {{
          tr(
            'Der ausgewählte Stand ersetzt alle persönlichen Katalogdaten. Der aktuelle Stand wird vorher gesichert. Die Aufbewahrungsgrenze gilt auch dafür.',
            'This version replaces all personal catalog data. The current version will be saved first. The retention limit applies to this backup too.',
          )
        }}
      </p>
      <p v-else-if="decision.action === 'delete'">
        {{ tr('Diese Sicherung dauerhaft löschen?', 'Permanently delete this backup?') }}
      </p>
      <p v-else>
        {{
          tr(
            'Ältere Sicherungen werden sofort gelöscht. Nur die neuesten bleiben erhalten.',
            'Older backups will be deleted immediately. Only the newest will be kept.',
          )
        }}
      </p>
      <div class="inline-actions">
        <Button :disabled="busy" variant="outline" @click="decision = undefined">{{
          t('cancel')
        }}</Button>
        <Button :disabled="busy" @click="run('confirm')">{{
          decision.action === 'restore'
            ? tr('Daten ersetzen', 'Replace data')
            : tr('Löschen bestätigen', 'Confirm deletion')
        }}</Button>
      </div>
    </div>
  </Modal>
</template>
<style scoped>
.version {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  border-top: 1px solid var(--line);
  padding-top: 1rem;
}
.inline-actions {
  flex-wrap: wrap;
}
</style>

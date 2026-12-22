<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  ShieldCheck,
  KeyRound,
  Upload,
  Download,
  Trash2,
  Box,
  Plus,
  FileCheck2,
  X,
  RefreshCw,
} from 'lucide-vue-next'
import AuthoritySetup from '../components/AuthoritySetup.vue'
import { screenPublic } from '../publicCertificate'
import Button from '../components/ui/button/Button.vue'
import { api } from '../api'
import { useLibrary } from '../store'

const { t, locale } = useI18n({
  useScope: 'local',
  messages: {
    de: {
      title: 'Zertifikate',
      der: 'DER speichern',
      stage: 'Offline-Zuordnung',
      stagedHint:
        'Wähle für jede Generation eine öffentliche CA und ein Serverzertifikat aus dem lokalen Bestand. Das ändert weder TLS noch Gerätevertrauen. Auch abgelaufene Zertifikate lassen sich zur Prüfung zuordnen.',
      storeSet: 'Zuordnung speichern',
      clearSlot: 'Nicht zugeordnet',
      directIssue: 'Direkte Signatur bestätigt. Die vollständige Kette wurde nicht geprüft.',
      unknownIssue:
        'Keine direkte Signatur bestätigt. Prüfe die Auswahl und mögliche Zwischenzertifikate.',
      incomplete: 'Zuordnung unvollständig',
      inUse: 'Vor dem Löschen die Offline-Zuordnung lösen.',
      assigned: 'Offline-Zuordnung gespeichert.',
      batch: 'Auswahl gemeinsam übernehmen',
      expiry: 'Abgelaufen oder in den nächsten 30 Tagen fällig',
      savedBatch: 'Öffentliche Kopien gespeichert.',
      intro: 'Öffentliche Zertifikate für die Verbindung zwischen Server und Box.',
      pick: 'Zertifikat prüfen',
      active: 'Startkonfiguration',
      tlsOn: 'Geräte-TLS aktiv',
      tlsOff: 'Geräte-TLS aus · Konfiguration nur zur Ansicht',
      stored: 'Lokaler Bestand',
      preview: 'Vorschau',
      imported: 'Öffentliches Zertifikat',
      server: 'Server',
      client: 'Box',
      chain: 'Zertifikatskette',
      trust: 'Gerätevertrauen',
      local:
        'Importierte Zertifikate bleiben inaktiv. Nur die Startkonfiguration legt fest, welchen Geräten der Server vertraut.',
      hint: 'Bis zu 16 öffentliche PEM- oder DER-Dateien mit je einem Zertifikat bis 64 KiB auswählen. Private Schlüssel bleiben außerhalb der App.',
      noActive:
        'Keine öffentlichen Zertifikate beim Start konfiguriert. Neue Installation: Server mit --create-certificates starten. Vorhandene Dateien: --cert, --key und --trust angeben.',
      empty: 'Noch keine Zertifikate importiert.',
      valid: 'Gültig',
      future: 'Noch nicht gültig',
      expired: 'Abgelaufen',
      soon: 'Läuft bald ab',
      match: 'Serverschlüssel passt',
      mismatch: 'Falscher Serverschlüssel',
      unreadable: 'Schlüssel nicht lesbar',
      absent: 'Kein Serverschlüssel',
      pinned: 'Als Geräteblatt hinterlegt',
      direct: 'Direkt vom hinterlegten Aussteller signiert',
      unknown: 'Keine direkte Zuordnung zum Gerätevertrauen',
      ca: 'Zertifizierungsstelle',
      leaf: 'Endzertifikat',
      download: 'PEM speichern',
      downloadDer: 'ca.der für die Box speichern',
      caHint:
        'Diese Datei kommt auf Boxen mit Custom Firmware, damit sie diesem Server vertrauen. Sichere vorher das Original der Box.',
      remove: 'Kopie löschen',
      cancel: 'Abbrechen',
      save: 'In Bestand übernehmen',
      saved: 'Öffentliche Kopie gespeichert.',
      deleted: 'Lokale Kopie gelöscht.',
      ask: 'Nur diese lokale Kopie löschen? Profile und Startkonfiguration bleiben erhalten.',
      prepare: 'Box vorbereiten',
      name: 'Name der Box',
      create: 'Profil anlegen',
      info: 'Erstellt ein Profil ohne Zugriffsfreigabe. Bereits vorhandene Profile bleiben unverändert.',
      ready: 'Das Profil ist unter Geräte verfügbar.',
      reload: 'Aktualisieren',
      failure: 'Vorgang fehlgeschlagen. Prüfe die Datei und die Verbindung zum Server.',
      bad: 'Bitte ein einzelnes öffentliches PEM- oder DER-Zertifikat bis 64 KiB wählen.',
      failedConfig: 'Beim Start nicht lesbar',
      full: 'Bestand voll. Lösche zunächst eine lokale Kopie.',
    },
    en: {
      title: 'Certificates',
      der: 'Save DER',
      stage: 'Offline assignments',
      stagedHint:
        'Choose a public CA and server certificate from local inventory for each generation. This leaves TLS and device trust unchanged. Expired certificates can also be assigned for review.',
      storeSet: 'Save assignment',
      clearSlot: 'Unassigned',
      directIssue: 'Direct signature confirmed. The full chain has not been checked.',
      unknownIssue:
        'Direct signature unconfirmed. Review the selection and possible intermediate certificates.',
      incomplete: 'Incomplete assignment',
      inUse: 'Clear offline assignments before deleting.',
      assigned: 'Offline assignment saved.',
      batch: 'Save selection together',
      expiry: 'Expired or due in the next 30 days',
      savedBatch: 'Public copies saved.',
      intro: 'Public certificates for the connection between your server and speaker.',
      pick: 'Inspect certificate',
      active: 'Startup configuration',
      tlsOn: 'Device TLS active',
      tlsOff: 'Device TLS off · Configuration preview only',
      stored: 'Local inventory',
      preview: 'Preview',
      imported: 'Public certificate',
      server: 'Server',
      client: 'Speaker',
      chain: 'Certificate chain',
      trust: 'Device trust',
      local:
        'Imported certificates stay inactive. Only the startup configuration controls which speakers the server trusts.',
      hint: 'Select up to 16 public PEM or DER files, one certificate each, up to 64 KiB per file. Keep private keys outside the app.',
      noActive:
        'No public certificates configured at startup. New installation: start the server with --create-certificates. Existing files: provide --cert, --key and --trust.',
      empty: 'No certificates imported yet.',
      valid: 'Valid',
      future: 'Not yet valid',
      expired: 'Expired',
      soon: 'Expires soon',
      match: 'Server key matches',
      mismatch: 'Server key mismatch',
      unreadable: 'Unreadable key',
      absent: 'No server key',
      pinned: 'Configured device leaf',
      direct: 'Signed directly by the configured issuer',
      unknown: 'No direct match with device trust',
      ca: 'Certificate authority',
      leaf: 'End certificate',
      download: 'Save PEM',
      downloadDer: 'Save ca.der for the speaker',
      caHint:
        'Copy this file to speakers with custom firmware so they trust this server. Back up the original file from the speaker first.',
      remove: 'Delete copy',
      cancel: 'Cancel',
      save: 'Add to inventory',
      saved: 'Public copy saved.',
      deleted: 'Local copy deleted.',
      ask: 'Delete this local copy? Profiles and startup settings stay in place.',
      prepare: 'Prepare speaker',
      name: 'Speaker name',
      create: 'Create profile',
      info: 'Creates a profile without granting access. Existing profiles stay unchanged.',
      ready: 'The profile is available under Devices.',
      reload: 'Refresh',
      failure: 'Operation failed. Check the file and server connection.',
      bad: 'Select one public PEM or DER certificate up to 64 KiB.',
      failedConfig: 'Unreadable at startup',
      full: 'Inventory full. Delete a local copy first.',
    },
  },
})
type Cert = {
  role: string
  fingerprint: string
  valid_from: string
  valid_to: string
  status: string
  algorithm: string
  ca: boolean
  ca_candidate: boolean
  server_candidate: boolean
  may_provision: boolean
  trust_relation: string
}
type Generation = 'tb1' | 'tb2'
type Pair = { ca: string | null; server: string | null }
type Inventory = {
  staged: Partial<Record<Generation, Pair & { relation: 'direct' | 'unknown' | 'incomplete' }>>
  listening: boolean
  configured: Cert[]
  imported: Cert[]
  errors: string[]
  key_check: string
}
const library = useLibrary()
const inventory = ref<Inventory>()
const picker = ref<HTMLInputElement>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const preview = ref<Cert[]>([])
const files = ref<Blob[]>([])
const generations = ['tb1', 'tb2'] as const
const slots = ['ca', 'server'] as const
const choices = ref<Record<Generation, Pair>>({
  tb1: { ca: null, server: null },
  tb2: { ca: null, server: null },
})
function assigned(key: string) {
  return generations.some((g) => slots.some((slot) => inventory.value?.staged[g]?.[slot] === key))
}
const expiring = computed(
  () =>
    new Set(
      [...(inventory.value?.configured || []), ...(inventory.value?.imported || [])]
        .filter((c) => ['expired', 'soon'].includes(c.status))
        .map((c) => c.fingerprint),
    ).size,
)
function stage(g: Generation) {
  void run(async () => {
    const saved = await api<Pair & { relation: 'direct' | 'unknown' | 'incomplete' }>(
      '/certificates/staged/' + g,
      'PUT',
      choices.value[g],
    )
    if (inventory.value) inventory.value.staged[g] = saved
    notice.value = 'assigned'
  })
}
function changed(g: Generation) {
  return slots.some(
    (slot) => choices.value[g][slot] !== (inventory.value?.staged[g]?.[slot] ?? null),
  )
}
const action = ref('')
const name = ref('')
const date = (value: string) =>
  new Date(value).toLocaleString(locale.value, { dateStyle: 'medium', timeStyle: 'short' })
const groups = computed(() => [
  ...(preview.value.length ? [{ heading: 'preview', items: preview.value }] : []),
  { heading: 'active', items: inventory.value?.configured || [] },
  { heading: 'stored', items: inventory.value?.imported || [] },
])
const id = (c: Cert) => c.role + c.fingerprint

async function run(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = notice.value = action.value = ''
  try {
    await fn()
  } catch (e) {
    error.value = e instanceof Error && ['bad', 'full'].includes(e.message) ? e.message : 'failure'
  } finally {
    busy.value = false
  }
}
async function refresh() {
  inventory.value = await api<Inventory>('/certificates')
  for (const g of generations) {
    const saved = inventory.value.staged[g]
    choices.value[g] = { ca: saved?.ca ?? null, server: saved?.server ?? null }
  }
}
onMounted(() => run(refresh))

function beginProvision(cert: Cert) {
  action.value = 'add' + id(cert)
  name.value = ''
}
function clear() {
  preview.value = []
  files.value = []
}
async function upload(data: Blob, operation: 'inspect' | 'import') {
  const result = await fetch('/api/certificates/' + operation, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: data,
  })
  if (result.status === 401) window.location.replace('/login')
  if (!result.ok)
    throw new Error(
      result.status === 409 ? 'full' : [413, 422].includes(result.status) ? 'bad' : 'failure',
    )
  return (await result.json()) as Cert
}
async function inspect() {
  const input = picker.value
  const selected = Array.from(input?.files || [])
  if (!selected.length || !input) return
  input.value = ''
  clear()
  await run(async () => {
    if (selected.length > 16) throw new Error('bad')
    const snapshots: Blob[] = []
    for (const data of selected) {
      if (!data.size || data.size > 65536) throw new Error('bad')
      const raw = await data.arrayBuffer()
      screenPublic(new Uint8Array(raw))
      snapshots.push(new Blob([raw]))
    }
    const items: Cert[] = []
    for (const snapshot of snapshots) items.push(await upload(snapshot, 'inspect'))
    preview.value = items
    files.value = snapshots
  })
}
function save() {
  void run(async () => {
    const count = files.value.length
    if (!count) return
    if (count === 1) await upload(files.value[0], 'import')
    else {
      const data = new FormData()
      for (const blob of files.value) data.append('file', blob, 'public.cer')
      const result = await fetch('/api/certificates/batch', { method: 'POST', body: data })
      if (result.status === 401) window.location.replace('/login')
      if (!result.ok) throw new Error(result.status === 409 ? 'full' : 'failure')
    }
    clear()
    await refresh()
    notice.value = count === 1 ? 'saved' : 'savedBatch'
  })
}
function remove(cert: Cert) {
  void run(async () => {
    await api('/certificates/' + cert.fingerprint, 'DELETE')
    await refresh()
    notice.value = 'deleted'
  })
}
function provision(cert: Cert) {
  void run(async () => {
    await api('/certificates/' + cert.fingerprint + '/profile', 'POST', { name: name.value.trim() })
    await library.refresh(false)
    notice.value = 'ready'
  })
}
</script>
<template>
  <header class="wrap">
    <div>
      <h1>{{ t('title') }}</h1>
      <p>{{ t('intro') }}</p>
    </div>
    <div class="cert-actions">
      <Button variant="outline" :aria-label="t('reload')" :disabled="busy" @click="run(refresh)"
        ><RefreshCw
      /></Button>
      <Button :disabled="busy" @click="picker?.click()"><Upload />{{ t('pick') }}</Button>
      <input
        ref="picker"
        multiple
        hidden
        type="file"
        accept=".cer,.crt,.pem,.der"
        @change="inspect"
      />
    </div>
  </header>
  <RouterLink class="cert-link" to="/setup"
    ><Box />{{
      locale === 'de' ? 'Box Schritt für Schritt einrichten' : 'Set up a speaker step by step'
    }}</RouterLink
  >
  <AuthoritySetup />
  <p class="cert-hint"><ShieldCheck />{{ t('hint') }}</p>
  <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
  <p v-if="notice" class="cert-ok" role="status">{{ t(notice) }}</p>
  <div v-if="inventory" class="sections" :aria-busy="busy">
    <details class="panel stage-panel">
      <summary>{{ t('stage') }} · TB1 / TB2</summary>
      <p>{{ t('stagedHint') }}</p>
      <div class="paired mt-4">
        <form v-for="g in generations" :key="g" class="fields" @submit.prevent="stage(g)">
          <h3>{{ g.toUpperCase() }}</h3>
          <label v-for="slot in slots" :key="slot"
            >{{ t(slot) }}
            <select v-model="choices[g][slot]" :disabled="busy">
              <option :value="null">{{ t('clearSlot') }}</option>
              <option
                v-for="cert in inventory.imported.filter((c) =>
                  slot === 'ca' ? c.ca_candidate : c.server_candidate,
                )"
                :value="cert.fingerprint"
                :key="cert.fingerprint"
              >
                {{ cert.fingerprint.slice(0, 16) }}… · {{ t(cert.status) }} ·
                {{ date(cert.valid_to) }}
              </option>
            </select>
            <code v-if="choices[g][slot]">{{ choices[g][slot] }}</code>
          </label>
          <p v-if="!changed(g) && inventory.staged[g]" role="status">
            {{
              t(
                inventory.staged[g]?.relation === 'direct'
                  ? 'directIssue'
                  : inventory.staged[g]?.relation === 'unknown'
                    ? 'unknownIssue'
                    : 'incomplete',
              )
            }}
          </p>
          <Button type="submit" :disabled="busy || !changed(g)"
            >{{ t('storeSet') }} · {{ g.toUpperCase() }}</Button
          >
        </form>
      </div>
    </details>
    <p v-if="expiring" class="cert-fail" role="status">{{ t('expiry') }} · {{ expiring }}</p>
    <section
      v-for="group in groups"
      :key="group.heading"
      class="panel cert-panel"
      :class="{ preview: group.heading === 'preview' }"
    >
      <div class="cert-top">
        <h2>{{ t(group.heading) }}</h2>
        <span v-if="group.heading === 'active'" class="cert-key" :class="inventory.key_check"
          ><KeyRound />{{ t(inventory.key_check) }}</span
        >
      </div>
      <template v-if="group.heading === 'active'">
        <p class="cert-key" :class="{ match: inventory.listening }">
          <ShieldCheck /> {{ t(inventory.listening ? 'tlsOn' : 'tlsOff') }}
        </p>
        <p v-for="role in inventory.errors" :key="role" class="cert-fail">
          {{ t('failedConfig') }} · {{ t(role) }}
        </p>
        <p v-if="!group.items.length && !inventory.errors.length">{{ t('noActive') }}</p>
      </template>
      <template v-if="group.heading === 'stored'">
        <p>{{ t('local') }}</p>
        <p v-if="!group.items.length">{{ t('empty') }}</p>
      </template>
      <article v-for="(cert, index) in group.items" :key="id(cert) + index">
        <div class="cert-top">
          <strong><FileCheck2 />{{ t(cert.role) }} · {{ t(cert.ca ? 'ca' : 'leaf') }}</strong>
          <span class="cert-status" :class="cert.status">{{ t(cert.status) }}</span>
        </div>
        <p>{{ date(cert.valid_from) }} – {{ date(cert.valid_to) }} · {{ cert.algorithm }}</p>
        <small v-if="cert.trust_relation !== 'none'">{{ t(cert.trust_relation) }}</small>
        <code>SHA-256 · {{ cert.fingerprint }}</code>
        <p v-if="cert.ca && cert.role === 'chain'">{{ t('caHint') }}</p>
        <template v-if="cert.role === 'preview'">
          <div v-if="index === group.items.length - 1" class="cert-actions">
            <Button :disabled="busy" @click="save"
              ><Plus />{{ t(group.items.length > 1 ? 'batch' : 'save') }}</Button
            >
            <Button variant="ghost" :disabled="busy" @click="clear"><X />{{ t('cancel') }}</Button>
          </div>
        </template>
        <div v-else class="cert-actions">
          <a
            v-if="!cert.ca || cert.role !== 'chain'"
            class="cert-link"
            :href="'/api/certificates/' + cert.fingerprint + '/der'"
            :download="cert.ca ? 'ca.der' : 'public.der'"
            ><Download />{{ t('der') }}</a
          >
          <a
            class="cert-link"
            :href="'/api/certificates/' + cert.fingerprint + '/pem'"
            download="public.pem"
            ><Download />{{ t('download') }}</a
          >
          <a
            v-if="cert.ca && cert.role === 'chain'"
            class="cert-link"
            :href="'/api/certificates/' + cert.fingerprint + '/der'"
            download="ca.der"
            ><Download />{{ t('downloadDer') }}</a
          >
          <Button
            v-if="cert.may_provision"
            variant="outline"
            :disabled="busy"
            @click="beginProvision(cert)"
            ><Box />{{ t('prepare') }}</Button
          >
          <Button
            v-if="cert.role === 'imported'"
            variant="ghost"
            :disabled="busy || assigned(cert.fingerprint)"
            @click="action = 'remove' + id(cert)"
            ><Trash2 />{{ t('remove') }}</Button
          >
        </div>
        <small v-if="cert.role === 'imported' && assigned(cert.fingerprint)">{{
          t('inUse')
        }}</small>
        <form v-if="action === 'add' + id(cert)" @submit.prevent="provision(cert)">
          <p>{{ t('info') }}</p>
          <div class="cert-actions">
            <input
              v-model="name"
              required
              maxlength="80"
              :aria-label="t('name')"
              :placeholder="t('name')"
            />
            <Button type="submit" :disabled="busy || !name.trim()">{{ t('create') }}</Button>
            <Button variant="ghost" @click="action = ''">{{ t('cancel') }}</Button>
          </div>
        </form>
        <div v-if="action === 'remove' + id(cert)">
          <p>{{ t('ask') }}</p>
          <div class="cert-actions">
            <Button :disabled="busy" @click="remove(cert)">{{ t('remove') }}</Button><Button
              variant="ghost"
              @click="action = ''"
              >{{ t('cancel') }}</Button
            >
          </div>
        </div>
      </article>
    </section>
  </div>
</template>
<style scoped>
.stage-panel select {
  width: 100%;
  min-width: 0;
  max-width: 100%;
  background: var(--field);
  border: 1px solid var(--line);
  padding: 10px;
  border-radius: 12px;
}
.stage-panel form {
  align-content: start;
}
.stage-panel {
  min-width: 0;
}
.stage-panel code {
  margin-bottom: 0;
}

.cert-panel {
  min-width: 0;
  display: grid;
  gap: 12px;
  align-content: start;
}
.preview {
  border-color: var(--accent);
}
.cert-actions,
.cert-hint,
.cert-top,
.cert-key,
strong,
.cert-link {
  display: flex;
  align-items: center;
  gap: 10px;
}
.cert-actions,
.cert-top {
  flex-wrap: wrap;
}
.cert-top {
  justify-content: space-between;
}
.cert-link {
  font-weight: 700;
  color: var(--accent);
  padding: 8px 10px 8px 0;
}
.cert-hint {
  margin: 0 0 20px;
}
.cert-hint svg,
strong svg {
  color: var(--accent);
}
.cert-key {
  color: var(--sub);
  font-size: 0.87rem;
  font-weight: 650;
}
article {
  border-top: 1px solid var(--line);
  padding: 18px 0 6px;
  min-width: 0;
}
article p,
form {
  margin-top: 8px;
}
.cert-status {
  background: var(--field);
  padding: 5px 11px;
  border-radius: 20px;
  font-size: 0.81rem;
  font-weight: 700;
}
.cert-status,
.mismatch,
.unreadable,
.cert-fail {
  color: var(--danger);
}
.valid,
.match,
.cert-ok {
  color: var(--green);
}
.soon {
  color: var(--accent);
}
.cert-ok {
  margin: 0 0 20px;
}
code {
  display: block;
  overflow-wrap: anywhere;
  white-space: normal;
  font-size: 0.8rem;
  margin: 10px 0 16px;
  padding: 12px;
  border-radius: 10px;
  background: var(--field);
  color: var(--sub);
}
input:not([type='file']) {
  min-width: 0;
  max-width: 100%;
  padding: 10px 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--field);
}
form .cert-actions,
article p + .cert-actions {
  margin-top: 10px;
}
</style>

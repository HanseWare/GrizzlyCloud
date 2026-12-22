<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ShieldCheck, Check } from 'lucide-vue-next'
import { api, ApiError } from '../api'
import { useInterface } from '../store'
import Button from './ui/button/Button.vue'

type Rules = {
  warn_access: boolean
  lock_access: boolean
  https_only: boolean
  on_blacklist_domain: boolean
  on_crawler: boolean
  on_robots_txt: boolean
  domains: string[]
}
type View = {
  settings: Rules
  https: boolean
  warnings: number
  blocked: number
  last_reason: 'domain' | 'robots' | 'crawler' | 'http' | null
  last_at: string | null
}
const { locale, t } = useI18n()
const ui = useInterface()
const lang = (de: string, en: string) => (locale.value === 'de' ? de : en)
const path = '/system/admin-access'
const state = ref<View>()
const draft = ref<Rules>()
const names = ref('')
const error = ref(0)
const busy = ref(false)
const reasons = computed(() => ({
  domain: lang('Gesperrte Domain', 'Listed domain'),
  crawler: 'Crawler',
  robots: 'robots.txt',
  http: lang('Unverschlüsselte Verbindung', 'Unencrypted connection'),
}))
const payload = computed(() => ({
  ...draft.value,
  domains: names.value.split(/[\s,]+/).filter(Boolean),
}))
const dirty = computed(
  () => JSON.stringify(state.value?.settings) !== JSON.stringify(payload.value),
)
const inactive = computed(
  () =>
    draft.value &&
    !draft.value.lock_access &&
    !draft.value.warn_access &&
    (draft.value.on_blacklist_domain || draft.value.on_crawler || draft.value.on_robots_txt),
)
function adopt(view: View) {
  draft.value = { ...view.settings }
  names.value = view.settings.domains.join('\n')
}
async function load() {
  const prior = state.value
  try {
    const view = await api<View>(path)
    if (busy.value || state.value !== prior) return
    if (!draft.value || !dirty.value) adopt(view)
    state.value = view
    if (error.value === -1) error.value = 0
  } catch {
    error.value = -1
  }
}
async function save() {
  if (busy.value || !draft.value) return
  busy.value = true
  error.value = 0
  try {
    const view = await api<View>(path, 'PUT', payload.value)
    state.value = view
    adopt(view)
    ui.notify('saved')
  } catch (e) {
    error.value = e instanceof ApiError ? e.status : 500
  } finally {
    busy.value = false
  }
}
let timer: number
onMounted(() => {
  void load()
  timer = window.setInterval(() => {
    if (!busy.value) void load()
  }, 10000)
})
onUnmounted(() => window.clearInterval(timer))
</script>
<template>
  <section class="panel bc-stack">
    <h2 class="inline-actions">
      <ShieldCheck class="accent" />{{
        lang('Zugriffsregeln für die Verwaltung', 'Administration access rules')
      }}
    </h2>
    <p>
      {{
        lang(
          'Die Regeln gelten nur für Weboberfläche und Verwaltungs-API. Login und lokale Host-Beschränkung bleiben bestehen.',
          'These rules cover the web interface and administration API only. Sign-in and local host restrictions remain in effect.',
        )
      }}
    </p>
    <form v-if="draft && state" @submit.prevent="save">
      <fieldset class="fields" :disabled="busy">
        <label class="toggle"
          ><input type="checkbox" v-model="draft.warn_access" />{{
            lang('Bei Treffern warnen', 'Warn when a rule matches')
          }}</label
        >
        <label class="toggle"
          ><input type="checkbox" v-model="draft.lock_access" />{{
            lang('Passende Anfragen ablehnen (HTTP 403)', 'Reject matching requests (HTTP 403)')
          }}</label
        >
        <div class="fields checks">
          <label class="toggle"
            ><input type="checkbox" v-model="draft.on_crawler" />{{
              lang('Crawler am User-Agent erkennen', 'Detect crawlers by User-Agent')
            }}</label
          >
          <label class="toggle"
            ><input type="checkbox" v-model="draft.on_robots_txt" />{{
              lang('Aufrufe von /robots.txt erkennen', 'Detect requests for /robots.txt')
            }}</label
          >
          <label class="toggle"
            ><input type="checkbox" v-model="draft.on_blacklist_domain" />{{
              lang('Gesperrte Domains prüfen', 'Check listed domains')
            }}</label
          >
          <label v-if="draft.on_blacklist_domain"
            >{{ lang('Domainliste inklusive Subdomains', 'Domain list including subdomains') }}
            <textarea
              v-model="names"
              rows="3"
              placeholder="example.invalid"
              maxlength="13000"
              required
            />
            <small>{{
              lang(
                'Bis zu 48 DNS-Namen ohne Pfad oder Protokoll, je einer pro Zeile. Geprüft werden Host, Origin und Referer.',
                'Up to 48 DNS names, one per line, without protocol or path. Checks Host, Origin and Referer.',
              )
            }}</small>
          </label>
          <p v-if="inactive">
            {{
              lang(
                'Zum Anwenden der Prüfungen Warnungen oder Ablehnung einschalten.',
                'Enable warnings or rejection to apply these checks.',
              )
            }}
          </p>
        </div>
        <label class="toggle"
          ><input type="checkbox" v-model="draft.https_only" :disabled="!state.https" />{{
            lang('Nur HTTPS zulassen', 'Require HTTPS')
          }}</label
        >
        <p>
          {{
            lang(
              'Unabhängig von den Prüfungen. Nur über eine vom Server erkannte HTTPS-Verbindung aktivierbar. Weiterleitungsheader reichen nicht aus.',
              'Applies independently of the checks. Enable from a server-recognized HTTPS connection. Forwarded headers alone are insufficient.',
            )
          }}
        </p>
        <div class="inline-actions">
          <Button type="submit" :disabled="!dirty"><Check />{{ t('save') }}</Button>
        </div>
      </fieldset>
    </form>
    <p v-if="error" class="alert" role="alert">
      {{
        error === -1
          ? t('loadError')
          : error === 409
            ? lang(
                'Diese Regeln würden deinen Zugriff sperren.',
                'These rules would block your current session.',
              )
            : error === 422
              ? lang('Bitte prüfe die Domainliste.', 'Check the domain list.')
              : t('saveError')
      }}
    </p>
    <div v-if="state" class="checks" role="status">
      <p>
        {{ lang('Seit dem Start', 'Since startup') }} · {{ state.warnings }}
        {{ lang('Warnungen', 'warnings') }} · {{ state.blocked }} {{ lang('abgelehnt', 'blocked') }}
      </p>
      <p v-if="state.last_reason && state.last_at">
        {{ lang('Letzte Warnung', 'Last warning') }} · {{ reasons[state.last_reason] }} ·
        {{ new Date(state.last_at).toLocaleString(locale) }}
      </p>
    </div>
  </section>
</template>
<style scoped>
.checks {
  border-left: 2px solid var(--line);
  padding-left: 16px;
}
textarea {
  width: 100%;
  min-width: 0;
  resize: vertical;
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 12px;
  background: var(--field);
  color: var(--text);
  font: inherit;
}
</style>

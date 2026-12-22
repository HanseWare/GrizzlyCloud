<script setup lang="ts">
import { computed, ref, watch, onUnmounted } from 'vue'
import { useLibrary } from '../store'
import { useI18n } from 'vue-i18n'
import { date } from '../format'
import Button from '../components/ui/button/Button.vue'
import { api } from '../api'
import { ChevronLeft, ChevronRight, RefreshCw, Mail, MailOpen } from 'lucide-vue-next'
import { useNotice, type NoticePage } from '../notices'
const { locale, t } = useI18n()
const l = useLibrary(),
  n = useNotice()
const de = computed(() => locale.value === 'de')
const all = ref(false)
const query = ref('')
const speaker = ref('')
const page = ref<NoticePage>()
const cursors = ref<number[]>([])
const busy = ref(false)
const failed = ref(false)
const saving = ref(false)
const newer = computed(() => !!page.value && (l.state.events[0]?.id || 0) > page.value.latest)
let timer: number | undefined
let version = 0

function schedule(delay = 0) {
  clearTimeout(timer)
  const token = ++version
  busy.value = true
  failed.value = false
  timer = window.setTimeout(async () => {
    const args = new URLSearchParams(n.filters)
    args.set('unread_only', String(!all.value))
    if (query.value.trim()) args.set('q', query.value.trim())
    if (speaker.value) args.set('box', speaker.value)
    const cursor = cursors.value.at(-1)
    if (cursor) args.set('before', String(cursor))
    try {
      const data = await api<NoticePage>('/notifications?' + args)
      if (token !== version) return
      if (!data.items.length && cursor) {
        cursors.value.pop()
        schedule()
        return
      }
      page.value = data
    } catch {
      if (token === version) failed.value = true
    } finally {
      if (token === version) busy.value = false
    }
  }, delay)
}
function first() {
  cursors.value = []
  schedule()
}
function move(next: boolean) {
  if (next && page.value?.next_before) cursors.value.push(page.value.next_before)
  else cursors.value.pop()
  schedule()
}
watch(
  [() => n.filters, all, query, speaker],
  () => {
    cursors.value = []
    schedule(query.value ? 250 : 0)
  },
  { immediate: true },
)
watch(
  () => l.state.events[0]?.id,
  () => {
    if (!cursors.value.length && !busy.value && !saving.value) schedule()
  },
)
onUnmounted(() => {
  clearTimeout(timer)
  version++
})

async function mark(event?: NoticePage['items'][number]) {
  if (busy.value || saving.value || !page.value) return
  saving.value = true
  try {
    if (event) await api('/notifications/' + event.id + '/read', 'PUT', { read: !event.read })
    else await api('/notifications/read', 'PUT', { through: page.value.latest })
    void n.refresh()
    if (event) schedule()
    else first()
  } catch {
    failed.value = true
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <header>
    <h1>{{ t('bcAlerts') }}</h1>
  </header>
  <div class="bc-stack">
    <section class="panel">
      <h2>{{ de ? 'Im Browser anzeigen' : 'Show in this browser' }}</h2>
      <label
        v-for="(label, key) in de
          ? {
              issues: 'Fehler und fehlende Inhalte',
              boxes: 'Boxen und Wiedergabe',
              library: 'Mediathek und Sicherungen',
            }
          : {
              issues: 'Errors and missing content',
              boxes: 'Speakers and playback',
              library: 'Media and backups',
            }"
        :key="key"
        class="bc-line"
        >{{ label }}<input type="checkbox" v-model="n.enabled[key]"
      /></label>
    </section>
    <section class="panel">
      <div class="paired mb-4">
        <label
          >{{ de ? 'Verlauf durchsuchen' : 'Search history' }}
          <input
            type="search"
            v-model="query"
            maxlength="128"
            :placeholder="de ? 'Ereignis, Titel, rUID oder Text' : 'Event, title, rUID or text'"
          />
        </label>
        <label
          >{{ de ? 'Box' : 'Speaker' }}
          <select v-model="speaker">
            <option value="">{{ de ? 'Alle Boxen' : 'All speakers' }}</option>
            <option v-for="box in l.boxes" :value="box.id" :key="box.id">
              {{ box.name || box.id }}
            </option>
          </select>
        </label>
      </div>
      <div class="bc-fields mb-4">
        <label class="bc-fields">
          <input type="checkbox" v-model="all" />{{ de ? 'Gelesene einblenden' : 'Include read' }}
        </label>
        <Button variant="outline" :disabled="busy || saving" @click="first"
          ><RefreshCw />{{
            newer ? (de ? 'Neue Meldungen' : 'New notifications') : t('refresh')
          }}</Button
        >
        <Button
          class="ml-auto"
          :disabled="busy || saving || !page?.latest || failed"
          @click="mark()"
          >{{ de ? 'Alle als gelesen markieren' : 'Mark all as read' }}</Button
        >
      </div>
      <p v-if="page">
        <small
          >{{ de ? 'Gespeicherte Ereignisse bis' : 'Event retention limit' }} {{ page.retention }} ·
          {{
            de
              ? 'Alle markieren schließt ausgeblendete Meldungen ein.'
              : 'Mark all includes hidden notifications.'
          }}</small
        >
      </p>
      <p v-if="failed" role="alert" class="alert">
        {{ t('loadError') }} <button class="underline" @click="first">{{ t('retry') }}</button>
      </p>
      <div :aria-busy="busy">
        <div v-for="event in page?.items" class="bc-line notification" :key="event.id">
          <div class="grow min-w-0">
            <strong :class="{ accent: !event.read }">{{ event.kind }}</strong>
            <p v-if="event.title || event.detail">
              {{ [event.title, event.detail].filter(Boolean).join(' · ') }}
            </p>
            <small>{{ [date(event.at), event.box, event.ruid].filter(Boolean).join(' · ') }}</small>
          </div>
          <button
            class="icon"
            :disabled="busy || saving"
            @click="mark(event)"
            :title="
              event.read
                ? de
                  ? 'Als ungelesen markieren'
                  : 'Mark unread'
                : de
                  ? 'Als gelesen markieren'
                  : 'Mark read'
            "
            :aria-label="
              (event.read
                ? de
                  ? 'Als ungelesen markieren'
                  : 'Mark unread'
                : de
                  ? 'Als gelesen markieren'
                  : 'Mark read') +
              ' · ' +
              event.kind
            "
          >
            <component :is="event.read ? MailOpen : Mail" :class="{ accent: !event.read }" />
          </button>
        </div>
        <p v-if="!busy && !failed && !page?.items.length" class="mt-4">
          {{ de ? 'Keine passenden Benachrichtigungen.' : 'No matching notifications.' }}
        </p>
        <div class="pagination" v-if="cursors.length || page?.next_before">
          <Button
            variant="outline"
            :disabled="busy || saving || !cursors.length"
            @click="move(false)"
            :aria-label="de ? 'Neuere Meldungen' : 'Newer notifications'"
            ><ChevronLeft
          /></Button>
          {{ de ? 'Seite' : 'Page' }} {{ cursors.length + 1 }}
          <Button
            variant="outline"
            :disabled="busy || saving || !page?.next_before"
            @click="move(true)"
            :aria-label="de ? 'Ältere Meldungen' : 'Older notifications'"
            ><ChevronRight
          /></Button>
        </div>
      </div>
    </section>
  </div>
</template>
<style scoped>
.notification {
  overflow-wrap: anywhere;
}
</style>

<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { RefreshCw, Cloud, Boxes, AudioLines, Images, ArrowLeft } from 'lucide-vue-next'
import { useRoute } from 'vue-router'
import CollectionGallery from '../components/CollectionGallery.vue'
import { api, type Diagnostics } from '../api'
import { useLibrary } from '../store'
import { useCatalog } from '../catalog'
import { cloudLabel, useOperations } from '../operations'
import StatsPanel from '../components/StatsPanel.vue'
import { date, size } from '../format'
const library = useLibrary(),
  monitor = useOperations(),
  catalog = useCatalog()
const { locale, t } = useI18n()
const de = computed(() => locale.value === 'de')
const route = useRoute()
const gallery = computed(() => route.query.gallery === '1')
const galleryLabel = computed(() => (de.value ? 'Figurengalerie' : 'Figure gallery'))
const diag = ref<Diagnostics>()
const status = computed(() => monitor.snapshot)
const metrics = computed(() => [
  [de.value ? 'Box-Anfragen' : 'Device requests', diag.value?.http_requests],
  [de.value ? 'Cloud-Anfragen' : 'Cloud requests', status.value?.requests],
  [de.value ? 'Cloud-Antworten' : 'Cloud responses', status.value?.responses],
  [de.value ? 'Weiterleitung gesperrt' : 'Blocked forwarding', status.value?.denied],
  [de.value ? 'Cloud-Fehler' : 'Cloud errors', status.value?.failures],
  [de.value ? 'RTNL-Nachrichten' : 'RTNL frames', diag.value?.rtnl_frames],
])
const palettes = ['#38c8de', '#c98afa', '#f2a854', '#4fd6a4', '#f079a8', '#8695be']
function chart(title: string, values: string[]) {
  const counts = new Map<string, number>()
  for (const label of values) counts.set(label, (counts.get(label) || 0) + 1)
  const items = Array.from(counts.entries()).sort((a, b) => b[1] - a[1])
  if (items.length > 6)
    items.push([de.value ? 'Andere' : 'Other', items.splice(5).reduce((a, p) => a + p[1], 0)])
  let offset = 0
  const segments = items.map(([label, count], index) => {
    const start = offset
    offset += (count / values.length) * 100
    return {
      label,
      count,
      color: palettes[index],
      segment: palettes[index] + ' ' + start + '% ' + offset + '%',
    }
  })
  return {
    title,
    count: values.length,
    segments,
    background: values.length
      ? 'conic-gradient(' + segments.map((i) => i.segment).join(',') + ')'
      : 'var(--line)',
  }
}
const charts = computed(() => [
  chart(
    de.value ? 'Boxen' : 'Speakers',
    library.boxes.map((b) => (b.online ? 'Online' : 'Offline')),
  ),
  chart(
    de.value ? 'Zuordnungen' : 'Assignments',
    library.state.tags.map((tag) =>
      tag.media_id ? (de.value ? 'Mit Audio' : 'Linked') : de.value ? 'Ohne Audio' : 'Unassigned',
    ),
  ),
  chart(
    de.value ? 'Figurensprachen' : 'Figure languages',
    library.state.tags.map(
      (tag) =>
        (catalog.links.tags[tag.ruid] || catalog.links.media[tag.media_id || ''])?.language ||
        (de.value ? 'Unbekannt' : 'Unknown'),
    ),
  ),
  chart(
    de.value ? 'Cloud-Regel je Tag' : 'Tag cloud policy',
    library.state.tags.map((tag) =>
      tag.nocloud
        ? de.value
          ? 'Gesperrt'
          : 'Blocked'
        : tag.media_id
          ? de.value
            ? 'Lokale Datei'
            : 'Local file'
          : de.value
            ? 'Box-Regeln'
            : 'Speaker policy',
    ),
  ),
  chart(
    de.value ? 'Live-Aktualisierung' : 'Live updates',
    library.state.tags.map((tag) =>
      tag.live
        ? tag.media_id
          ? 'Live'
          : de.value
            ? 'Ohne Titel'
            : 'No title'
        : de.value
          ? 'Aus'
          : 'Off',
    ),
  ),
  chart(
    de.value ? 'Beansprucht · lokal' : 'Claimed locally',
    library.state.tags.map((tag) =>
      tag.claimed ? (de.value ? 'Ja' : 'Yes') : de.value ? 'Nicht markiert' : 'Unmarked',
    ),
  ),
  chart(
    de.value ? 'Cloud-Freigaben je Box' : 'Cloud per speaker',
    library.boxes.map((b) =>
      b.cloud.policy.enabled ? (de.value ? 'Erlaubt' : 'Allowed') : de.value ? 'Aus' : 'Off',
    ),
  ),
])
let id: number
const failed = ref(false)
async function reload() {
  try {
    diag.value = await api<Diagnostics>('/device/diagnostics')
    failed.value = false
  } catch {
    failed.value = true
  }
}
onMounted(() => {
  void reload()
  id = window.setInterval(reload, 10000)
})
onUnmounted(() => clearInterval(id))
function updateAll() {
  void reload()
  void monitor.reload()
  void library.refresh()
}
</script>
<template>
  <header class="wrap">
    <div>
      <h1>{{ gallery ? galleryLabel : t('bcStats') }}</h1>
      <p v-if="!gallery">
        {{ library.state.media.length }}
        {{ de ? (library.state.media.length === 1 ? 'Medium' : 'Medien') : 'media' }} ·
        {{ size(library.state.media.reduce((n, m) => n + m.size, 0)) }}
      </p>
    </div>
    <div class="inline-actions">
      <RouterLink v-if="gallery" class="text-action" to="/statistics">
        <ArrowLeft />{{ t('bcStats') }}
      </RouterLink>
      <RouterLink v-else class="text-action" to="/statistics?gallery=1">
        <Images />{{ galleryLabel }}
      </RouterLink>
      <button class="icon" :aria-label="t('retry')" @click="updateAll">
        <RefreshCw />
      </button>
    </div>
  </header>
  <CollectionGallery v-if="gallery" />
  <div v-else class="bc-stack">
    <p role="alert" v-if="failed || monitor.failed">{{ t('loadError') }}</p>
    <section class="panel">
      <div class="bc-fields mb-4">
        <Boxes class="accent" />
        <h2 style="margin: 0">{{ de ? 'Serverstatistik' : 'Server statistics' }}</h2>
        <small
          >{{ de ? 'seit dem Start' : 'since startup' }} ·
          {{ Math.floor((status?.uptime || 0) / 60) }} min</small
        >
      </div>
      <div class="counters">
        <div v-for="[label, count] in metrics" :key="String(label)">
          <small>{{ label }}</small><strong>{{ count ?? '–' }}</strong>
        </div>
      </div>
      <div class="bc-fields mt-5">
        <Cloud class="accent" /><b>Boxine · {{ cloudLabel(status?.state, de) }}</b
        ><small
          >{{ de ? 'Letzte HTTP-Antwort' : 'Last HTTP response' }} ·
          {{ status?.last_http ? date(status.last_http) : '–' }}</small
        >
        <RouterLink class="accent ml-auto" to="/devices">{{ t('devices') }} →</RouterLink>
      </div>
      <p class="mt-2">
        {{
          de
            ? 'Status aus dem tatsächlichen Boxverkehr. Es werden keine Testanfragen an die Cloud gesendet.'
            : 'Status from speaker traffic. No test requests are sent to the cloud.'
        }}
      </p>
    </section>
    <div class="rings">
      <section v-for="item in charts" :key="item.title" class="panel">
        <h3>{{ item.title }}</h3>
        <div class="donut" :style="{ background: item.background }">
          <b>{{ item.count }}</b>
        </div>
        <div v-for="row in item.segments" :key="row.label" class="legend">
          <i :style="{ background: row.color }" /><span>{{ row.label }}</span
          ><b>{{ row.count }} · {{ Math.round((row.count / item.count) * 100) }} %</b>
        </div>
        <small v-if="!item.count">{{ de ? 'Noch keine Daten' : 'No data yet' }}</small>
      </section>
    </div>
    <section v-if="library.weekly" class="panel">
      <div class="bc-fields mb-2">
        <AudioLines class="accent" />{{ de ? 'Letzte 7 Tage' : 'Last 7 days' }}
      </div>
      <StatsPanel :stats="library.weekly" />
    </section>
  </div>
</template>
<style scoped>
.counters,
.rings {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 130px), 1fr));
  gap: 12px;
}
.counters > div {
  background: var(--field);
  border-radius: 14px;
  padding: 14px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
.counters strong {
  font-size: 1.55rem;
  padding-top: 8px;
}
.rings {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 204px), 1fr));
}
.rings section {
  padding: 19px;
}
.donut {
  width: 128px;
  height: 128px;
  display: grid;
  place-items: center;
  margin: 22px auto;
  border-radius: 50%;
}
.donut b {
  display: grid;
  place-items: center;
  width: 102px;
  height: 102px;
  border-radius: 50%;
  background: var(--card);
  font-size: 1.8rem;
}
.legend {
  display: flex;
  align-items: center;
  font-size: 0.81rem;
  gap: 7px;
  margin: 6px 0;
}
.legend b {
  margin-left: auto;
}
.legend i {
  width: 9px;
  height: 9px;
  border-radius: 50%;
}
</style>

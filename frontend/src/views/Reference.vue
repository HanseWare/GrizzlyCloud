<script setup lang="ts">
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { ArrowRight } from 'lucide-vue-next'
import { reference } from '../reference'
const { locale, t } = useI18n()
const de = computed(() => locale.value === 'de')
const q = ref(''),
  filter = ref('')
const labels = computed<Record<string, string>>(() =>
  de.value
    ? {
        ui: 'Bedienbar',
        partial: 'Teilweise',
        fixed: 'Fest vorgegeben',
        operator: 'Beim Start',
        open: 'Offen',
        excluded: 'Nicht vorgesehen',
      }
    : {
        ui: 'Interactive',
        partial: 'Partial',
        fixed: 'Built in',
        operator: 'At startup',
        open: 'Open',
        excluded: 'Excluded',
      },
)
const options = computed(() =>
  reference
    .flatMap(([ids, state, route, en, ger]) =>
      ids.map((id) => ({ id, state, route, note: de.value ? ger : en })),
    )
    .sort((a, b) => a.id.localeCompare(b.id)),
)
const found = computed(() =>
  options.value.filter(
    (o) =>
      (!filter.value || o.state === filter.value) &&
      q.value
        .toLowerCase()
        .trim()
        .split(/\s+/)
        .every((word) => (o.id + ' ' + o.note).toLowerCase().includes(word)),
  ),
)
const destinations: Record<string, string> = {
  settings: 'bcSettings',
  plugins: 'bcPlugins',
  interface: 'bcUI',
  guide: 'bcGuide',
  certificates: 'bcCerts',
  accounts: 'bcWeb',
  content: 'bcContent',
  rtnl: 'bcLog',
}
</script>
<template>
  <header>
    <div>
      <h1>{{ t('bcReference') }}</h1>
      <p>
        {{
          de
            ? 'Suche nach einem bekannten Schlüssel oder Thema. Die Zuordnung beschreibt die Funktion. Werte und Einheiten können abweichen.'
            : 'Search by reference key or topic. The mapping describes related behavior. Values and units may differ.'
        }}
      </p>
    </div>
  </header>
  <div class="bc-stack">
    <section class="panel">
      <div class="bc-fields">
        <input
          style="flex: 3 1 260px"
          type="search"
          v-model="q"
          :aria-label="de ? 'Option suchen' : 'Find setting'"
          placeholder="toniebox.max_vol_spk, MQTT …"
        />
        <select
          style="flex: 1 1 180px"
          v-model="filter"
          :aria-label="de ? 'Umsetzung' : 'Implementation'"
        >
          <option value="">{{ de ? 'Alle Kategorien' : 'All categories' }}</option>
          <option v-for="(label, key) in labels" :key="key" :value="key">{{ label }}</option>
        </select>
        <small>{{ found.length }} / {{ options.length }}</small>
      </div>
      <div class="bc-line" v-for="o in found" :key="o.id">
        <div>
          <code>{{ o.id }}</code>
          <p>
            <strong :class="o.state">{{ labels[o.state] }}</strong> · {{ o.note }}
          </p>
        </div>
        <RouterLink v-if="o.route" :to="'/' + o.route" class="bc-fields accent"
          >{{ t(destinations[o.route] || o.route) }}<ArrowRight
        /></RouterLink>
      </div>
    </section>
  </div>
</template>
<style scoped>
.ui {
  color: var(--green);
}
.partial,
.operator {
  color: #e69740;
}
.open {
  color: var(--danger);
}
.bc-line {
  flex-wrap: wrap;
}
.bc-line a {
  font-size: 0.87rem;
  font-weight: 650;
}
.bc-line div {
  min-width: 0;
}
.bc-line code {
  font-size: 0.92rem;
}
</style>

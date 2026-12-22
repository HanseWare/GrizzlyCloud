<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useLibrary } from '../store'
import { type Stats } from '../api'
import SectionHead from './SectionHead.vue'
const props = defineProps<{ stats: Stats; compact?: boolean }>()
const library = useLibrary()
const { t, locale } = useI18n()
const hovered = ref('')
const day = computed(
  () => props.stats.days.find((d) => d.date === hovered.value) ?? props.stats.days.at(-1),
)
const peak = computed(() => Math.max(1, ...props.stats.days.map((d) => d.plays)))
function dayLabel(day: string, short = false) {
  return new Date(day).toLocaleDateString(locale.value === 'de' ? 'de-DE' : 'en-GB', {
    timeZone: 'UTC',
    ...(short ? { weekday: 'short' } : { dateStyle: 'medium' }),
  })
}
</script>
<template>
  <section class="panel statistics">
    <SectionHead
      :title="t(compact ? 'week' : 'statistics')"
      :path="compact ? '/activity' : undefined"
      compact
      ><slot
    /></SectionHead>
    <div class="stat-summary">
      <div>
        <strong>{{ stats.plays }}</strong><span>{{
          t(stats.plays === 1 ? 'onePlay' : 'plays')
        }}</span>
      </div>
      <div>
        <strong>{{ stats.minutes }}</strong><span>{{
          t(stats.minutes === 1 ? 'oneMinute' : 'minutes')
        }}</span>
      </div>
      <div v-if="!compact">
        <strong>{{ stats.boxes.length }}</strong><span>{{
          t(stats.boxes.length === 1 ? 'box' : 'devices')
        }}</span>
      </div>
    </div>
    <div class="chart" @mouseleave="hovered = ''">
      <button
        v-for="item in stats.days"
        :key="item.date"
        :aria-label="dayLabel(item.date) + ' · ' + item.plays"
        :class="{ highlight: item.date === day?.date }"
        @focus="hovered = item.date"
        @mouseover="hovered = item.date"
        @click="hovered = item.date"
      >
        <span
          :style="{ height: (item.plays / peak) * 100 + '%' }"
          :class="{ zero: item.plays === 0 }"
        />
        <small v-if="stats.days.length <= 7">{{ dayLabel(item.date, true) }}</small>
      </button>
    </div>
    <p v-if="day" class="chart-caption">
      {{ dayLabel(day.date) }} · {{ day.plays }} {{ t(day.plays === 1 ? 'onePlay' : 'plays') }}
    </p>
    <template v-if="!compact">
      <p>{{ t('statsHint') }}</p>
      <div class="paired mt-6" v-if="stats.titles.length || stats.boxes.length">
        <div v-if="stats.titles.length">
          <h3>{{ t('topTitles') }}</h3>
          <div v-for="(item, index) in stats.titles" class="row py-3" :key="item.title">
            <small>{{ index + 1 }}</small><strong class="truncate grow">{{ item.title }}</strong
            ><span class="accent">{{ item.plays }}</span>
          </div>
        </div>
        <div>
          <h3>{{ t('devices') }}</h3>
          <div v-for="item in stats.boxes" class="row py-3" :key="item.id">
            <strong class="truncate grow">{{
              library.boxes.find((profile) => profile.id === item.id)?.name || item.id
            }}</strong><span class="accent">{{ item.plays }}</span>
          </div>
        </div>
      </div>
    </template>
  </section>
</template>

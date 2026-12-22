<script setup lang="ts">
import { computed, onMounted, onUnmounted, watch } from 'vue'
import { Cloud, Settings2, Bell } from 'lucide-vue-next'
import { useI18n } from 'vue-i18n'
import { useOperations, cloudLabel } from '../operations'
import { useLibrary } from '../store'
const monitor = useOperations()
import { useNotice } from '../notices'
const n = useNotice()
const library = useLibrary()
const { locale, t } = useI18n()
let id: number
onMounted(() => {
  void monitor.reload()
  id = window.setInterval(() => {
    void monitor.reload()
    void n.refresh()
  }, 10000)
})
onUnmounted(() => window.clearInterval(id))
const current = computed(() => (monitor.failed ? undefined : monitor.snapshot?.state))
watch([() => library.state.events[0]?.id, () => n.filters], () => void n.refresh(), {
  immediate: true,
})
</script>
<template>
  <div class="bc-badge">
    <RouterLink to="/statistics" :class="current" :title="cloudLabel(current, locale === 'de')"
      ><Cloud /> Boxine · {{ cloudLabel(current, locale === 'de') }}</RouterLink
    >
    <RouterLink
      to="/notifications"
      :class="{ dot: n.unread }"
      :aria-label="t('bcAlerts')"
      :title="t('bcAlerts')"
      ><Bell
    /></RouterLink>
    <RouterLink
      class="quick-setting"
      to="/settings"
      :aria-label="t('bcSettings')"
      :title="t('bcSettings')"
      ><Settings2
    /></RouterLink>
  </div>
</template>
<style scoped>
@media (min-width: 901px) {
  .bc-badge .quick-setting {
    display: none;
  }
}
.bc-badge {
  display: flex;
  align-items: center;
  gap: 5px;
}
.bc-badge a {
  display: flex;
  position: relative;
  align-items: center;
  gap: 6px;
  padding: 7px 4px;
  color: var(--sub);
  font-weight: 700;
  font-size: 0.76rem;
}
.bc-badge a:first-child {
  margin-right: auto;
  padding-left: 10px;
  line-height: 1.25;
}
.bc-badge .failure {
  color: var(--danger);
}
.bc-badge .reply {
  color: var(--green);
}
.bc-badge a:hover {
  color: var(--accent);
}
.bc-badge .dot::after {
  content: '';
  position: absolute;
  top: 3px;
  right: 2px;
  background: var(--danger);
  width: 7px;
  height: 7px;
  border-radius: 50%;
}
.bc-badge svg {
  width: 16px;
  height: 16px;
}
@media (max-width: 900px) {
  .bc-badge a:first-child,
  .bc-badge a:nth-child(2) {
    display: none;
  }
}
@media (max-width: 430px) {
  .bc-badge {
    display: none;
  }
}
</style>

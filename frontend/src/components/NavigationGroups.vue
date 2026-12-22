<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  ChartNoAxesCombined,
  Headphones,
  AudioLines,
  ListMusic,
  Shapes,
  Printer,
  Folders,
  Volume2,
  ScrollText,
  Bell,
  PlugZap,
  ShieldCheck,
  KeyRound,
  PanelsTopLeft,
  LifeBuoy,
  LayoutGrid,
  BookOpenText,
  LibraryBig,
  Nfc,
  Box,
  Activity,
  ChevronRight,
  Wrench,
  Settings2,
  Plug,
  DatabaseBackup,
  BookMarked,
  RadioTower,
  SlidersHorizontal,
  Puzzle,
} from 'lucide-vue-next'
import { usePlugins } from '../plugins'
import { useLibrary } from '../store'

const props = defineProps<{ mobile?: boolean }>()
const emit = defineEmits<{ navigate: [] }>()
const library = useLibrary()
const plugins = usePlugins()
const route = useRoute()
const { t } = useI18n()
const id = useId()
const start = [
  { name: 'home', icon: LayoutGrid },
  { name: 'bcStats', icon: ChartNoAxesCombined },
]
const sections = computed(() => [
  {
    name: 'library',
    icon: BookMarked,
    items: [
      { name: 'media', icon: LibraryBig, count: library.state.media.length },
      { name: 'tags', icon: Nfc, count: library.state.tags.length },
      { name: 'catalog', icon: BookOpenText },
      { name: 'models', icon: Shapes },
    ],
  },
  {
    name: 'bcAudio',
    icon: Wrench,
    items: [
      { name: 'player', icon: Headphones },
      { name: 'encoder', icon: AudioLines },
      { name: 'playlists', icon: ListMusic },
      { name: 'studio', icon: Printer },
      { name: 'bcContent', icon: Folders },
      { name: 'bcSounds', icon: Volume2 },
    ],
  },
  {
    name: 'bcMonitoring',
    icon: RadioTower,
    items: [
      { name: 'devices', icon: Box, count: library.boxes.length },
      { name: 'activity', icon: Activity },
      { name: 'bcLog', icon: ScrollText },
      { name: 'bcAlerts', icon: Bell },
    ],
  },
  {
    name: 'system',
    icon: SlidersHorizontal,
    items: [
      ...(props.mobile ? [{ name: 'bcSettings', icon: Settings2 }] : []),
      { name: 'bcSetup', icon: PlugZap },
      { name: 'bcCerts', icon: ShieldCheck },
      { name: 'bcWeb', icon: KeyRound },
      { name: 'bcUI', icon: PanelsTopLeft },
      { name: 'integrations', icon: Plug },
      { name: 'backup', icon: DatabaseBackup },
      { name: 'bcPlugins', icon: Puzzle },
      { name: 'bcGuide', icon: LifeBuoy },
    ],
  },
])
const active = computed(() =>
  route.name === 'bcPlugins' && plugins.currentSection
    ? plugins.currentSection
    : route.name === 'bcReference'
      ? 'system'
      : sections.value.find((s) => s.items.some((item) => item.name === route.name))?.name,
)
const expanded = ref<string>()
watch(
  [() => route.name, active],
  () => {
    expanded.value = active.value
  },
  { immediate: true },
)
</script>
<template>
  <div class="groups" :class="{ mobile }">
    <div class="nav-label">{{ t('bcStart') }}</div>
    <RouterLink
      v-for="item in start"
      :key="item.name"
      :to="{ name: item.name }"
      class="nav-link"
      active-class="selected"
      @click="emit('navigate')"
      ><component :is="item.icon" />{{ t(item.name) }}</RouterLink
    >
    <RouterLink
      v-for="entry in plugins.shortcuts('home')"
      :key="entry.id"
      :to="'/plugins/' + entry.id"
      class="nav-link"
      active-class="selected"
      @click="emit('navigate')"
    >
      <Puzzle /><span class="truncate">{{ entry.pluginName }}</span>
    </RouterLink>
    <div class="sections-nav">
      <div v-for="section in sections" :key="section.name" class="branch">
        <button
          type="button"
          class="nav-link toggle"
          :class="{ current: active === section.name }"
          :aria-expanded="expanded === section.name"
          :aria-controls="id + '-' + section.name"
          @click="expanded = expanded === section.name ? undefined : section.name"
        >
          <component :is="section.icon" />{{ t(section.name) }}<ChevronRight class="chevron" />
        </button>
        <div v-show="expanded === section.name" :id="id + '-' + section.name" class="children">
          <RouterLink
            v-for="item in section.items"
            :key="item.name"
            :to="{ name: item.name }"
            class="nav-link"
            active-class="selected"
            @click="emit('navigate')"
          >
            <component :is="item.icon" />{{ t(item.name)
            }}<span v-if="'count' in item && item.count" class="count">{{ item.count }}</span>
          </RouterLink>
          <RouterLink
            v-for="entry in plugins.shortcuts(section.name)"
            :key="entry.id"
            :to="'/plugins/' + entry.id"
            class="nav-link"
            active-class="selected"
            @click="emit('navigate')"
          >
            <Puzzle /><span class="truncate">{{ entry.pluginName }}</span>
          </RouterLink>
        </div>
      </div>
    </div>
  </div>
</template>
<style scoped>
.sections-nav {
  border-top: 1px solid var(--line);
  margin-top: 14px;
  padding-top: 10px;
}
.branch {
  margin: 4px 0;
}
.toggle {
  width: 100%;
  text-align: left;
}
.toggle.current,
.toggle[aria-expanded='true'] {
  color: var(--accent);
}
.toggle .chevron {
  margin-left: auto;
  width: 15px;
  height: 15px;
  transition: transform 0.18s ease;
}
.toggle[aria-expanded='true'] .chevron {
  transform: rotate(90deg);
}
.children {
  margin: 2px 0 8px 20px;
  border-left: 1px solid var(--line);
  padding-left: 6px;
}
.groups .children .nav-link {
  font-size: 0.83rem;
  padding: 9px 8px;
  gap: 8px;
  overflow-wrap: anywhere;
}
.groups .children .nav-link svg {
  width: 15px;
  height: 15px;
}
.mobile .nav-link {
  flex-direction: row;
  gap: 12px;
  padding: 12px 10px;
  font-size: 0.94rem;
  margin: 0;
}
.mobile .children .nav-link {
  font-size: 0.88rem;
}
.mobile .nav-label {
  display: none;
}
@media (min-width: 901px) and (max-width: 1250px) {
  .groups .toggle.nav-link {
    gap: 7px;
    padding-inline: 8px;
    font-size: 0.83rem;
  }
  .children {
    margin-left: 15px;
    padding-left: 4px;
  }
  .groups .children .nav-link {
    padding: 8px 3px 8px 6px;
    gap: 6px;
    font-size: 0.8rem;
  }
}
@media (max-width: 900px) {
  .groups:not(.mobile) {
    display: none;
  }
}
</style>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watchEffect, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { storeToRefs } from 'pinia'
import { useAppearance } from './appearance'
import { LogOut } from 'lucide-vue-next'
import { api } from './api'
import { useRoute } from 'vue-router'
import {
  LayoutGrid,
  LibraryBig,
  Nfc,
  Box,
  Activity,
  Settings2,
  Sun,
  Moon,
  Globe2,
  Radio,
  WifiOff,
  Menu,
  ListChecks,
  Loader2,
} from 'lucide-vue-next'
import { useInterface, useLibrary } from './store'
import { useProgress } from './progress'
import NavigationGroups from './components/NavigationGroups.vue'
import VersionWarning from './components/VersionWarning.vue'
import StatusBadge from './components/StatusBadge.vue'
import Player from './components/Player.vue'
import Modal from './components/Modal.vue'
import Upload from './components/Upload.vue'
import Jobs from './components/Jobs.vue'
import MediaEditor from './components/MediaEditor.vue'
import TagEditor from './components/TagEditor.vue'
import BoxEditor from './components/BoxEditor.vue'
import CollectionEditor from './components/CollectionEditor.vue'
const { t, locale } = useI18n()
const library = useLibrary()
const ui = useInterface()
const route = useRoute()
const { dark } = storeToRefs(useAppearance())
const compact = [
  { name: 'home', icon: LayoutGrid },
  { name: 'media', icon: LibraryBig },
  { name: 'tags', icon: Nfc },
  { name: 'devices', icon: Box },
  { name: 'activity', icon: Activity },
]
const sidebar = ref<HTMLElement>()
watch(
  () => route.name,
  () => {
    if (window.innerWidth > 900)
      sidebar.value?.querySelector('.selected')?.scrollIntoView({ block: 'nearest' })
  },
  { flush: 'post' },
)
watchEffect(() => {
  document.documentElement.lang = locale.value
  document.documentElement.dataset.theme = dark.value ? 'dark' : 'light'
  document.documentElement.dataset.reduce =
    localStorage.getItem('reduceMotion') === 'true' ? 'yes' : 'no'
  document.title = t(String(route.name || 'home')) + ' · GrizzlyCloud'
  localStorage.setItem('language', locale.value)
  localStorage.setItem('theme', dark.value ? 'dark' : 'light')
})
watch(
  () => route.name,
  () => {
    if (ui.overlay?.type === 'menu') ui.close()
  },
)
const username = ref('')
const player = ref<InstanceType<typeof Player>>()
const progress = useProgress()
onMounted(async () => {
  library.connect()
  await progress.load()
  try {
    const auth = await api<{ enabled: boolean; user: string | null }>('/auth/status')
    if (auth.enabled && auth.user) username.value = auth.user
  } catch {
    ui.notify('loadError')
  }
})
async function logout() {
  try {
    player.value?.stop()
    await progress.drain()
    await api('/auth/logout', 'POST')
    window.location.replace('/login')
  } catch {
    ui.notify('saveError')
  }
}
onUnmounted(library.disconnect)
</script>
<template>
  <div class="shell">
    <aside>
      <RouterLink class="brand flex items-center gap-2" to="/"
        ><img src="/bear.svg" alt="" width="39" height="39" />GrizzlyCloud</RouterLink
      >
      <nav ref="sidebar" :aria-label="t('nav')">
        <NavigationGroups />
        <RouterLink
          v-for="item in compact"
          :key="item.name"
          :to="{ name: item.name }"
          class="nav-link quick-link"
          active-class="selected"
          ><component :is="item.icon" />{{ t(item.name) }}</RouterLink
        >
      </nav>
      <footer>
        <RouterLink to="/settings" class="nav-link desktop-only" active-class="selected"
          ><Settings2 />{{ t('bcSettings') }}</RouterLink
        >
        <StatusBadge />
        <button
          class="nav-link job-toggle"
          :class="{ working: library.activeCount }"
          :aria-label="t('jobs')"
          :title="t('jobs')"
          @click="ui.show({ type: 'jobs' })"
        >
          <Loader2 v-if="library.activeCount" class="animate-spin" /><ListChecks v-else /><span
            class="desktop-only"
            >{{ t('jobs') }}</span
          ><span class="job-number" v-if="library.activeCount">{{ library.activeCount }}</span>
        </button>
        <div class="live" :class="{ connected: library.online && !library.failed }" role="status">
          <component :is="library.online && !library.failed ? Radio : WifiOff" />
          {{
            t(!library.loaded ? 'loading' : library.online && !library.failed ? 'live' : 'offline')
          }}
        </div>
        <button
          class="nav-link desktop-only w-full"
          v-if="username"
          @click="logout"
          :title="t('logout')"
          :aria-label="t('logout')"
        >
          <LogOut /><span class="truncate">{{ username }}</span>
        </button>
        <div class="tools">
          <button
            :title="t('language')"
            :aria-label="t('language')"
            @click="locale = locale === 'en' ? 'de' : 'en'"
          >
            <Globe2 />{{ locale.toUpperCase() }}
          </button>
          <button
            :title="t(dark ? 'light' : 'dark')"
            :aria-label="t(dark ? 'light' : 'dark')"
            @click="dark = !dark"
          >
            <component :is="dark ? Sun : Moon" />
          </button>
          <button class="mobile-menu" :aria-label="t('nav')" @click="ui.show({ type: 'menu' })">
            <Menu />
          </button>
        </div>
      </footer>
    </aside>
    <main>
      <VersionWarning />
      <div v-if="library.failed" class="alert" role="alert">
        {{ t('noServer') }}
        <button class="underline" @click="library.refresh()">{{ t('retry') }}</button>
      </div>
      <div v-if="!library.loaded" class="empty" role="status">{{ t('loading') }}</div>
      <RouterView v-else />
    </main>
    <Player ref="player" />
    <Upload v-if="ui.overlay?.type === 'upload'" :files="ui.overlay.files" />
    <TagEditor
      v-else-if="ui.overlay?.type === 'tag'"
      :tag="ui.overlay.tag"
      :figure="ui.overlay.figure"
      :media="ui.overlay.media"
    />
    <MediaEditor v-else-if="ui.overlay?.type === 'media'" :media="ui.overlay.media" />
    <BoxEditor v-else-if="ui.overlay?.type === 'profile'" :profile="ui.overlay.profile" />
    <CollectionEditor v-else-if="ui.overlay?.type === 'mix'" :media="ui.overlay.media" />
    <CollectionEditor v-else-if="ui.overlay?.type === 'radio'" radio />
    <Modal v-else-if="ui.overlay?.type === 'jobs'" :title="t('jobs')" wide>
      <p>{{ t('jobHistory') }}</p>
      <Jobs />
    </Modal>
    <Modal v-else-if="ui.overlay?.type === 'guide'" :title="t('guide')">
      <p v-if="library.state.device">{{ t('running', { ...library.state.device }) }}</p>
      <p v-else>{{ t('guideDetail') }}</p>
      <ol class="grid gap-3 mt-4 list-decimal pl-5">
        <li v-for="i in library.state.device ? [1, 2] : [0, 1, 2]" :key="i">
          {{ t('steps.' + i) }}
        </li>
      </ol>
      <RouterLink class="accent" to="/setup" @click="ui.close()">{{ t('bcSetup') }}</RouterLink>
    </Modal>
    <Modal v-else-if="ui.overlay?.type === 'menu'" :title="t('nav')">
      <NavigationGroups mobile @navigate="ui.close()" />
      <button v-if="username" @click="logout" class="nav-link w-full">
        <LogOut />{{ t('logout') }} · {{ username }}
      </button>
    </Modal>
    <div v-if="ui.message" role="status" class="toast">{{ t(ui.message) }}</div>
  </div>
</template>

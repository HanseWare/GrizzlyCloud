<script setup lang="ts">
import { computed, ref, watch, nextTick } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  Folder,
  FolderPlus,
  FolderOpen,
  FolderSearch,
  FolderInput,
  FolderPen,
  Trash2,
  Check,
  ChevronRight,
  ChevronDown,
  ChevronUp,
  Music2,
  Inbox,
  CheckSquare,
  Search,
  X,
} from 'lucide-vue-next'
import { useFolderText } from '../locales/folders'
import { useLibrary } from '../store'
import { maxDepth, maxBatch, maxFolders } from '../folders'
import type { Folders } from '../useFolders'
import Button from './ui/button/Button.vue'
import Modal from './Modal.vue'
const { folders: f } = defineProps<{ folders: Folders; ids: string[] }>()
const x = useFolderText()
const { t } = useI18n()
const library = useLibrary()
const hover = ref('')
const query = ref('')
const crumbs = ref<HTMLDivElement>()
const expanded = ref(false)
const filtered = computed(() =>
  f.visibleNodes.filter((node) =>
    node.path.toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase()),
  ),
)
const visible = computed(() => (expanded.value ? f.children : f.children.slice(0, 8)))
const limitReached = computed(() =>
  f.visibleNodes.length >= maxFolders
    ? 'limit'
    : (f.current?.depth ?? 0) >= maxDepth
      ? 'depth'
      : undefined,
)
function over(event: DragEvent, id: string) {
  if (f.busy || !event.dataTransfer?.types.includes('application/x-grizzlycloud')) return
  event.preventDefault()
  event.dataTransfer.dropEffect = 'move'
  hover.value = id
}
function move(event: DragEvent, id: string) {
  hover.value = ''
  f.drop(event, id === 'none' ? null : id)
}
function browse() {
  query.value = ''
  f.open('browse')
}
watch(
  () => f.scope,
  () => (expanded.value = false),
)
watch(
  () => f.trail.map((node) => node.id).join('/'),
  async () => {
    await nextTick()
    if (crumbs.value) crumbs.value.scrollLeft = crumbs.value.scrollWidth
  },
  { immediate: true },
)
</script>
<template>
  <div v-if="f.failed" class="alert" role="alert">
    {{ x('failed') }} <button class="underline" @click="f.load">{{ x('again') }}</button>
  </div>
  <section v-if="f.snapshot" class="folder-section" :aria-label="x('folder')" :aria-busy="f.busy">
    <div class="folder-toolbar">
      <div class="folder-tabs">
        <button
          class="folder-tab"
          :aria-label="x('all')"
          :aria-pressed="f.scope === 'all'"
          @click="f.go('all')"
        >
          <Music2 />{{ x('all') }}<small>{{ library.state.media.length }}</small>
        </button>
        <button
          class="folder-tab"
          :aria-label="x('none')"
          :aria-pressed="f.scope === 'none'"
          :class="{ over: hover === 'none' }"
          @click="f.go('none')"
          @dragover="over($event, 'none')"
          @dragleave="hover = ''"
          @drop.prevent="move($event, 'none')"
        >
          <Inbox />{{ x('none') }}<small>{{ f.unfiled }}</small>
        </button>
      </div>
      <div class="folder-actions">
        <button
          v-if="f.visibleNodes.length"
          class="icon"
          :title="x('browse')"
          :aria-label="x('browse')"
          @click="browse"
        >
          <FolderSearch />
        </button>
        <button
          class="text-action"
          :disabled="!!limitReached || f.busy"
          :title="x(limitReached ?? 'new')"
          @click="f.open('new')"
        >
          <FolderPlus />{{ x('new') }}
        </button>
        <button
          class="text-action"
          v-if="!f.selection && ids.length"
          :disabled="f.busy"
          @click="f.selection = new Set<string>()"
        >
          <CheckSquare />{{ x('select') }}
        </button>
      </div>
    </div>
    <div class="folder-path" v-if="f.current">
      <div class="folder-trail" ref="crumbs">
        <button class="icon" @click="f.go('all')" :aria-label="x('root')" :title="x('root')">
          <FolderOpen />
        </button>
        <template v-for="node in f.trail" :key="node.id">
          <ChevronRight />
          <button
            class="truncate"
            :aria-current="f.current.id === node.id ? 'page' : undefined"
            :title="node.name"
            :class="{ over: hover === node.id }"
            @dragover="over($event, node.id)"
            @dragleave="hover = ''"
            @drop.prevent="move($event, node.id)"
            @click="f.go(node.id)"
          >
            {{ node.name }}
          </button>
        </template>
      </div>
      <button
        class="icon"
        :title="x('edit')"
        :aria-label="x('edit')"
        :disabled="f.busy"
        @click="f.open('edit')"
      >
        <FolderPen />
      </button>
      <button
        class="icon danger"
        :aria-label="x('delete')"
        :title="f.blocked ? x('nonempty') : x('delete')"
        :disabled="f.blocked || f.busy"
        @click="f.open('delete')"
      >
        <Trash2 />
      </button>
    </div>
    <div class="folder-cards" v-if="visible.length">
      <button
        class="folder-card"
        v-for="child in visible"
        :key="child.id"
        :aria-label="child.name"
        :title="child.name + ' · ' + x('drop')"
        :class="{ over: hover === child.id }"
        @click="f.go(child.id)"
        @dragover="over($event, child.id)"
        @dragleave="hover = ''"
        @drop.prevent="move($event, child.id)"
      >
        <Folder class="folder-symbol" />
        <span class="folder-title truncate">{{ child.name }}</span>
        <small v-if="f.index.children.has(child.id)" :title="x('subfolders')"
          ><FolderOpen />{{ f.index.children.get(child.id)?.length }}</small
        >
        <small>{{ f.index.nodes.get(child.id)?.count }}</small>
      </button>
    </div>
    <button class="text-action" v-if="f.children.length > 8" @click="expanded = !expanded">
      <component :is="expanded ? ChevronUp : ChevronDown" />{{
        x(expanded ? 'collapse' : 'expand')
      }}
      · {{ f.children.length }}
    </button>
    <div v-if="f.selection" class="folder-selection">
      <strong>{{ f.selectedCount }} {{ x('selected') }}</strong>
      <button class="text-action" @click="f.selectAll(ids)">
        {{
          x(
            f.selectedCount === Math.min(maxBatch, ids.length)
              ? 'clear'
              : ids.length > maxBatch
                ? 'first'
                : 'allMatches',
          )
        }}
      </button>
      <Button :disabled="!f.selectedCount || f.busy" @click="f.open('move')"
        ><FolderInput />{{ x('move') }}</Button
      >
      <button
        class="icon"
        :title="x('cancel')"
        :aria-label="x('cancel')"
        @click="f.selection = undefined"
      >
        <X />
      </button>
    </div>
    <p v-if="f.selectedCount >= maxBatch">{{ x('max') }}</p>
    <p role="status" v-if="f.notice" class="folder-notice"><Check />{{ f.notice }}</p>
    <p role="alert" class="alert" v-if="!f.modal && f.issue">{{ x(f.issue) }}</p>
  </section>
  <Modal v-if="f.modal" :title="x(f.modal)" :busy="f.busy" @close="f.close">
    <div class="fields" v-if="f.modal === 'browse'">
      <label class="search"
        ><Search /><input
          v-model="query"
          type="search"
          :placeholder="x('find')"
          :aria-label="x('find')"
          class="folder-search"
      /></label>
      <div class="scroll-list">
        <button class="row pick" v-for="node in filtered" :key="node.id" @click="f.go(node.id)">
          <Folder /><span class="grow text-left break-all">{{ node.path }}</span
          ><small>{{ node.count }}</small>
        </button>
        <p v-if="!filtered.length">{{ t('noResults') }}</p>
      </div>
    </div>
    <form v-else @submit.prevent="f.submit">
      <fieldset class="fields" :disabled="f.busy">
        <template v-if="f.modal === 'delete'">
          <p>{{ x('remove') }}</p>
          <strong class="break-all">{{ f.current?.path }}</strong>
        </template>
        <template v-else-if="f.modal === 'move'">
          <p>{{ f.selectedCount }} {{ x('selected') }}</p>
          <label
            >{{ x('target') }}
            <select v-model="f.destination" :aria-label="x('target')">
              <option value="choose" disabled>{{ x('pickTarget') }}</option>
              <option value="">{{ x('none') }}</option>
              <option v-for="node in f.visibleNodes" :value="node.id" :key="node.id">
                {{ node.path }}
              </option>
            </select>
          </label>
          <small v-if="f.destination !== 'choose' && !f.moveCount">{{ x('noChange') }}</small>
        </template>
        <template v-else>
          <label
            >{{ x('name')
            }}<input v-model="f.name" required autofocus maxlength="400" autocomplete="off"
          /></label>
          <p class="danger" v-if="f.name && f.invalidName">{{ x('invalid') }}</p>
          <label
            >{{ x('parent') }}
            <select v-model="f.destination" :aria-label="x('parent')">
              <option value="">{{ x('root') }}</option>
              <option v-for="node in f.parents" :value="node.id" :key="node.id">
                {{ node.path }}
              </option>
            </select>
          </label>
        </template>
        <p role="alert" class="alert" v-if="f.issue">{{ x(f.issue) }}</p>
        <div class="inline-actions justify-end">
          <Button variant="outline" type="button" @click="f.close">{{ x('cancel') }}</Button>
          <Button
            type="submit"
            :class="{ destructive: f.modal === 'delete' }"
            :disabled="
              f.modal === 'delete' ? f.blocked : f.modal === 'move' ? !f.moveCount : f.invalidName
            "
            >{{ x(f.modal === 'new' ? 'create' : f.modal === 'edit' ? 'save' : f.modal) }}</Button
          >
        </div>
      </fieldset>
    </form>
  </Modal>
</template>
<style scoped>
.folder-section {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 13px;
  border-block: 1px solid var(--line);
  margin: 0 0 20px;
  padding: 15px 0;
}
.folder-toolbar,
.folder-actions,
.folder-tabs,
.folder-selection,
.folder-notice,
.folder-path,
.folder-trail,
.folder-card,
.folder-tab {
  display: flex;
  align-items: center;
  gap: 8px;
}
.folder-toolbar,
.folder-selection {
  justify-content: space-between;
  flex-wrap: wrap;
}
.folder-actions {
  gap: 16px;
  flex-wrap: wrap;
}
.folder-tabs {
  gap: 4px;
  padding: 4px;
  border-radius: 12px;
  background: var(--field);
}
.folder-tab {
  color: var(--sub);
  font-size: 0.865rem;
  font-weight: 750;
  padding: 8px 12px;
  border-radius: 9px;
  white-space: nowrap;
  justify-content: center;
}
.folder-tab small,
.folder-card small {
  font-size: 0.76rem;
  color: var(--sub);
  font-variant-numeric: tabular-nums;
}
.folder-card small {
  display: flex;
  align-items: center;
  gap: 4px;
}
.folder-card small svg {
  width: 13px;
  height: 13px;
}
.folder-tab svg,
.folder-notice svg {
  width: 16px;
  height: 16px;
  flex: none;
}
.folder-tab[aria-pressed='true'],
.folder-selection {
  background: var(--tint);
  color: var(--accent);
}
.folder-tab[aria-pressed='true'] small {
  color: inherit;
}
.folder-trail {
  min-width: 0;
  gap: 4px;
  flex: 1;
  overflow-x: auto;
  scrollbar-width: thin;
}
.folder-trail > * {
  flex: none;
}
.folder-trail > svg {
  width: 15px;
  color: var(--sub);
}
.folder-trail button:not(.icon) {
  font-size: 0.92rem;
  font-weight: 750;
  color: var(--sub);
  padding: 7px;
  max-width: min(36vw, 300px);
  border-radius: 8px;
}
.folder-trail button[aria-current='page'] {
  color: var(--text);
}
.folder-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(204px, 100%), 1fr));
  gap: 10px;
}
.folder-card {
  min-width: 0;
  gap: 11px;
  padding: 12px 14px;
  font-size: 0.9rem;
  font-weight: 750;
  border: 1px solid var(--line);
  border-radius: 13px;
  background: color-mix(in srgb, var(--field) 62%, transparent);
  transition:
    background 0.15s,
    border-color 0.15s;
}
.folder-symbol {
  width: 23px;
  height: 23px;
  color: var(--accent);
  fill: color-mix(in srgb, var(--accent) 18%, transparent);
  flex: none;
  stroke-width: 1.55;
}
.folder-title {
  flex: 1;
  text-align: left;
}
.folder-card > *,
.folder-tab > * {
  pointer-events: none;
}
.folder-card:hover,
.folder-tab:hover,
.folder-trail button:hover {
  color: var(--accent);
  background: var(--tint);
  border-color: var(--accent);
}
.folder-section .over {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
  background: var(--tint);
}
.folder-notice {
  overflow-wrap: anywhere;
  color: var(--accent);
}
.folder-selection {
  border-radius: 12px;
  justify-content: flex-start;
  padding: 8px 10px 8px 14px;
  gap: 14px;
}
.folder-selection .btn {
  margin-left: auto;
}
.folder-search[type='search'] {
  padding-left: 44px;
}
.folder-actions .text-action,
.folder-selection .text-action {
  font-size: 0.85rem;
  min-height: 34px;
}
@media (max-width: 680px) {
  .folder-tabs {
    flex: 1 0 100%;
    min-width: 0;
  }
  .folder-tab {
    flex: auto;
    font-size: 0.81rem;
    padding: 9px 5px;
    gap: 5px;
  }
  .folder-actions {
    justify-content: space-between;
    width: 100%;
    gap: 8px;
  }
  .folder-cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
  }
  .folder-card {
    padding: 10px;
    gap: 7px;
    font-size: 0.82rem;
  }
  .folder-symbol {
    width: 19px;
    height: 19px;
  }
  .folder-card small:has(svg) {
    display: none;
  }
  .folder-selection {
    gap: 8px;
    font-size: 0.85rem;
  }
  .folder-selection .btn {
    margin-left: 0;
  }
  .folder-selection .icon {
    margin-left: auto;
  }
}
@media (max-width: 430px) {
  .folder-tab svg {
    display: none;
  }
  .folder-tab {
    font-size: 0.78rem;
  }
  .folder-actions .text-action {
    font-size: 0.79rem;
  }
}
</style>

import { ref, computed, reactive, shallowRef, onMounted, onUnmounted, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError } from './api'
import { useLibrary } from './store'
import {
  folderIndex,
  inFolder,
  movedIds,
  maxBatch,
  cleanName,
  type FolderSnapshot,
} from './folders'
import { useFolderText, type FolderText } from './locales/folders'
type Action = 'new' | 'edit' | 'delete' | 'move' | 'browse'

export function useFolders() {
  const { locale } = useI18n()
  const library = useLibrary()
  const route = useRoute()
  const router = useRouter()
  const text = useFolderText()
  const snapshot = shallowRef<FolderSnapshot>()
  const scope = computed(() =>
    typeof route.query.folder === 'string' && route.query.folder ? route.query.folder : 'all',
  )
  const index = computed(() =>
    folderIndex(snapshot.value ?? { folders: [], assignments: {}, revision: '' }, locale.value),
  )
  const current = computed(() => index.value.nodes.get(scope.value))
  const children = computed(() => index.value.children.get(current.value?.id ?? null) ?? [])
  const unfiled = computed(
    () => library.state.media.filter((m) => inFolder(snapshot.value, 'none', m.id)).length,
  )
  const trail = computed(() => index.value.trail(scope.value))
  const modal = ref<Action>()
  const selection = ref<Set<string>>()
  const busy = ref(false)
  const failed = ref(false)
  const issue = ref<FolderText>()
  const notice = ref('')
  const name = ref('')
  const destination = ref('')
  const blocked = computed(
    () => !!current.value && (current.value.count > 0 || children.value.length > 0),
  )
  const visibleNodes = computed(() => Array.from(index.value.nodes.values()))
  const parents = computed(() =>
    visibleNodes.value.filter((node) =>
      index.value.validParent(node, modal.value === 'edit' ? current.value : undefined),
    ),
  )
  const selectedCount = computed(() => selection.value?.size ?? 0)
  const moveCount = computed(() =>
    destination.value !== 'choose' && selection.value && snapshot.value
      ? movedIds(snapshot.value, selection.value, destination.value || null).length
      : 0,
  )
  const invalidName = computed(() => !cleanName(name.value))
  let sequence = 0
  let timer: number
  let draftRevision = ''
  let waiting = false
  function notify(message: string) {
    clearTimeout(timer)
    notice.value = message
    timer = window.setTimeout(() => (notice.value = ''), 3800)
  }
  function go(folder: string, replace = false) {
    const query = { ...route.query, folder: folder === 'all' ? undefined : folder }
    void router[replace ? 'replace' : 'push']({ query })
    selection.value = undefined
    modal.value = undefined
    issue.value = undefined
  }
  function apply(data: FolderSnapshot) {
    snapshot.value = data
    if (selection.value)
      for (const id of selection.value)
        if (!inFolder(data, scope.value, id)) selection.value.delete(id)
    failed.value = false
    if (!['none', 'all'].includes(scope.value) && !index.value.nodes.has(scope.value))
      go('all', true)
  }
  async function load() {
    if (modal.value || busy.value) {
      waiting = true
      return
    }
    const version = ++sequence
    try {
      const data = await api<FolderSnapshot>('/folders')
      if (version === sequence) apply(data)
    } catch {
      if (version === sequence) failed.value = true
    }
  }
  function retry() {
    if (waiting && !busy.value && !modal.value) {
      waiting = false
      void load()
    }
  }
  function close() {
    modal.value = undefined
    issue.value = undefined
    retry()
  }
  function open(action: Action) {
    if (!snapshot.value || busy.value) return
    ++sequence
    draftRevision = snapshot.value.revision
    name.value = action === 'edit' ? (current.value?.name ?? '') : ''
    destination.value =
      action === 'move'
        ? 'choose'
        : action === 'edit'
          ? (current.value?.parent_id ?? '')
          : (current.value?.id ?? '')
    modal.value = action
    issue.value = undefined
    notice.value = ''
  }
  function toggle(id: string) {
    const selected = selection.value
    if (!selected) return
    if (!selected.delete(id)) {
      if (selected.size >= maxBatch) {
        issue.value = 'max'
        return
      }
      selected.add(id)
    }
    issue.value = undefined
  }
  function selectAll(ids: string[]) {
    const values = ids.slice(0, maxBatch)
    selection.value = selection.value?.size === values.length ? new Set() : new Set(values)
  }
  async function send(ids?: string[], target?: string | null) {
    const data = snapshot.value
    if (!data || busy.value) return
    const action = ids ? 'move' : modal.value
    if (!action || action === 'browse') return
    const revision = ids ? data.revision : draftRevision
    const folder = current.value
    const title = cleanName(name.value)
    const dest = ids ? (target ?? null) : destination.value || null
    const path = '/folders' + (folder ? '/' + encodeURIComponent(folder.id) : '')
    let result: FolderSnapshot
    let message = ''
    if ((action === 'new' || action === 'edit') && !title) {
      issue.value = 'invalid'
      return
    }
    if ((action === 'edit' || action === 'delete') && !folder) return
    if (action === 'delete' && blocked.value) return
    ++sequence
    busy.value = true
    issue.value = undefined
    try {
      if (action === 'move') {
        const media_ids = movedIds(data, ids ?? selection.value ?? [], dest)
        if (!media_ids.length || media_ids.length > maxBatch) return
        result = await api<FolderSnapshot>('/folders/move', 'POST', {
          revision,
          media_ids,
          folder_id: dest,
        })
        message = text('moved') + ' · ' + (dest ? index.value.nodes.get(dest)?.name : text('none'))
        selection.value = undefined
      } else if (action === 'delete') {
        result = await api<FolderSnapshot>(
          path + '?revision=' + encodeURIComponent(revision),
          'DELETE',
        )
        message = text('deleted') + ' · ' + folder!.name
        go(folder!.parent_id ?? 'all', true)
      } else {
        result = await api<FolderSnapshot>(
          action === 'new' ? '/folders' : path,
          action === 'new' ? 'POST' : 'PUT',
          { name: title, parent_id: dest, revision },
        )
        message = text(action === 'new' ? 'created' : 'changed') + ' · ' + title
      }
      modal.value = undefined
      if (action === 'delete') {
        snapshot.value = result
        failed.value = false
      } else apply(result)
      notify(message)
    } catch (error) {
      if (error instanceof ApiError && [409, 404].includes(error.status)) {
        try {
          const fresh = await api<FolderSnapshot>('/folders')
          if (
            error.status === 409 &&
            fresh.revision === revision &&
            (action === 'new' || action === 'edit')
          ) {
            issue.value = 'duplicate'
          } else {
            modal.value = undefined
            apply(fresh)
            await library.refresh()
            issue.value = 'refresh'
          }
        } catch {
          issue.value = 'error'
          waiting = true
        }
      } else
        issue.value = error instanceof ApiError && error.status === 422 ? 'invalidMove' : 'error'
    } finally {
      busy.value = false
      retry()
    }
  }
  function drop(event: DragEvent, target: string | null) {
    const id = event.dataTransfer?.getData('application/x-grizzlycloud')
    if (!id || !library.indexed.has(id) || busy.value || modal.value) return
    const ids = selection.value?.has(id) ? Array.from(selection.value) : [id]
    void send(ids, target)
  }
  watch(
    () => library.state.events.find((e) => /^(library\.|media\.deleted)/.test(e.kind))?.id,
    () => void load(),
  )
  watch(
    () => library.state.media,
    () => {
      if (selection.value)
        for (const id of selection.value) if (!library.indexed.has(id)) selection.value.delete(id)
    },
  )
  watch(scope, () => {
    selection.value = undefined
    modal.value = undefined
    if (snapshot.value && !['all', 'none'].includes(scope.value) && !current.value) void load()
    else retry()
  })
  onMounted(() => {
    void load()
    window.addEventListener('focus', load)
  })
  onUnmounted(() => {
    ++sequence
    clearTimeout(timer)
    window.removeEventListener('focus', load)
  })
  return reactive({
    snapshot,
    scope,
    index,
    current,
    children,
    trail,
    unfiled,
    modal,
    selection,
    busy,
    failed,
    issue,
    notice,
    name,
    destination,
    blocked,
    visibleNodes,
    parents,
    selectedCount,
    moveCount,
    invalidName,
    load,
    go,
    close,
    open,
    toggle,
    selectAll,
    drop,
    submit: () => send(),
    label: (id: string) => index.value.nodes.get(snapshot.value?.assignments[id] ?? ''),
    contains: (id: string) => inFolder(snapshot.value, scope.value, id),
  })
}
export type Folders = ReturnType<typeof useFolders>

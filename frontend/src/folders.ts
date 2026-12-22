export type Folder = { id: string; name: string; parent_id: string | null }
export type FolderSnapshot = {
  folders: Folder[]
  assignments: Record<string, string>
  revision: string
}
export type FolderOption = Folder & { path: string; depth: number; height: number; count: number }
export const maxDepth = 12
export const maxFolders = 4096
export const maxBatch = 1000

export function cleanName(value: string) {
  if (/[\p{C}\p{Z}]/u.test(value.replaceAll(' ', ''))) return ''
  const name = value.normalize('NFC').trim()
  if (!name || [...name].length > 100 || name.endsWith('.') || /[\\/:*?"<>|\p{Cc}]/u.test(name))
    return ''
  return name
}

// The backend guarantees a tree. Keep every lookup bounded even for malformed snapshots.
export function folderIndex(snapshot: FolderSnapshot, locale: string) {
  const sorter = new Intl.Collator(locale, { numeric: true, sensitivity: 'base' })
  const children = new Map<string | null, Folder[]>()
  const counts = new Map<string, number>()
  for (const folder of snapshot.folders) {
    const list = children.get(folder.parent_id) ?? []
    list.push(folder)
    children.set(folder.parent_id, list)
  }
  for (const id of Object.values(snapshot.assignments)) counts.set(id, (counts.get(id) ?? 0) + 1)
  const nodes = new Map<string, FolderOption>()
  function walk(parent: string | null, prefix: string, level: number) {
    if (level > maxDepth) return 0
    let height = 0
    const list = children.get(parent) ?? []
    list.sort((a, b) => sorter.compare(a.name, b.name))
    for (const item of list) {
      if (nodes.has(item.id)) continue
      const node: FolderOption = {
        ...item,
        path: prefix + item.name,
        depth: level,
        height: 1,
        count: counts.get(item.id) ?? 0,
      }
      nodes.set(item.id, node)
      node.height = 1 + walk(item.id, node.path + ' / ', level + 1)
      height = Math.max(height, node.height)
    }
    return height
  }
  walk(null, '', 1)
  function trail(id: string) {
    const result: FolderOption[] = []
    let folder = nodes.get(id)
    while (folder && result.length < maxDepth) {
      result.unshift(folder)
      folder = nodes.get(folder.parent_id ?? '')
    }
    return result
  }
  function validParent(parent: FolderOption, moving?: FolderOption) {
    return (
      parent.depth + (moving?.height ?? 1) <= maxDepth &&
      (!moving || !trail(parent.id).some((f) => f.id === moving.id))
    )
  }
  return { nodes, children, trail, validParent }
}
export function inFolder(snapshot: FolderSnapshot | undefined, scope: string, id: string) {
  const folder = snapshot?.assignments[id]
  return scope === 'all' || (scope === 'none' ? !folder : folder === scope)
}
export function movedIds(snapshot: FolderSnapshot, ids: Iterable<string>, target: string | null) {
  return [...new Set(ids)].filter((id) => (snapshot.assignments[id] ?? null) !== target)
}

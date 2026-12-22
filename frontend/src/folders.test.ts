import { describe, it, expect } from 'vitest'
import {
  cleanName,
  folderIndex,
  inFolder,
  movedIds,
  maxDepth,
  type FolderSnapshot,
} from './folders'
const snapshot: FolderSnapshot = {
  folders: [
    { id: 'a', name: 'Album 10', parent_id: null },
    { id: 'b', name: 'Album 2', parent_id: null },
    { id: 'c', name: 'Music', parent_id: 'a' },
    { id: 'd', name: 'Speech', parent_id: 'a' },
    { id: 'e', name: 'Stories', parent_id: 'd' },
  ],
  assignments: { one: 'd', two: 'e', three: 'd' },
  revision: '1',
}
describe('Virtual library folders', () => {
  it('trims and normalizes names by Unicode code point and rejects unsafe path characters', () => {
    expect(cleanName('  Ho\u0308rspiele  ')).toBe('Hörspiele')
    expect(cleanName('🎧'.repeat(100))).toHaveLength(200)
    for (const name of [
      '',
      '  ',
      '.',
      '..',
      'sound.',
      'a/b',
      'a\\b',
      'y:',
      'a?',
      'a*',
      'a"b',
      '<x>',
      'x|z',
      'a\nb',
      'b\u200b',
      'a\u00a0b',
      '🎧'.repeat(101),
    ])
      expect(cleanName(name)).toBe('')
  })
  it('sorts siblings naturally and reports direct memberships separately from descendants', () => {
    const tree = folderIndex(snapshot, 'de')
    expect(tree.children.get(null)?.map((f) => f.id)).toEqual(['b', 'a'])
    expect(tree.nodes.get('a')?.count).toBe(0)
    expect(tree.nodes.get('d')?.count).toBe(2)
    expect(tree.nodes.get('e')?.path).toBe('Album 10 / Speech / Stories')
    expect(tree.trail('e').map((node) => node.id)).toEqual(['a', 'd', 'e'])
    expect(tree.trail('unknown')).toEqual([])
  })
  it('keeps global results inclusive, unfiled results separate and nested folders independent', () => {
    expect(inFolder(snapshot, 'all', 'one')).toBe(true)
    expect(inFolder(snapshot, 'all', 'missing')).toBe(true)
    expect(inFolder(snapshot, 'none', 'one')).toBe(false)
    expect(inFolder(snapshot, 'none', 'missing')).toBe(true)
    expect(inFolder(snapshot, 'a', 'one')).toBe(false)
    expect(inFolder(snapshot, 'd', 'one')).toBe(true)
    expect(inFolder(snapshot, 'd', 'two')).toBe(false)
  })
  it('filters unchanged destinations and de-duplicates batch and drag selections', () => {
    expect(movedIds(snapshot, ['one', 'one', 'two', 'three', 'four'], 'd')).toEqual(['two', 'four'])
    expect(movedIds(snapshot, ['one', 'two', 'four'], null)).toEqual(['one', 'two'])
    expect(movedIds(snapshot, new Set(['one', 'three']), 'd')).toEqual([])
  })
  it('prevents moving a folder under itself or its descendants', () => {
    const tree = folderIndex(snapshot, 'en')
    const root = tree.nodes.get('a')!
    expect(tree.validParent(root, root)).toBe(false)
    expect(tree.validParent(tree.nodes.get('e')!, root)).toBe(false)
    expect(tree.validParent(tree.nodes.get('b')!, root)).toBe(true)
    expect(root.height).toBe(3)
  })
  it('accounts for subtree height at the twelve-level boundary', () => {
    const chain = Array.from({ length: maxDepth }, (_, n) => ({
      id: String(n),
      name: String(n),
      parent_id: n === 0 ? null : String(n - 1),
    }))
    const tree = folderIndex({ ...snapshot, folders: [...snapshot.folders, ...chain] }, 'en')
    const root = tree.nodes.get('a')!
    expect(tree.validParent(tree.nodes.get('8')!, root)).toBe(true)
    expect(tree.validParent(tree.nodes.get('9')!, root)).toBe(false)
    expect(tree.validParent(tree.nodes.get('10')!)).toBe(true)
    expect(tree.validParent(tree.nodes.get('11')!)).toBe(false)
  })
})

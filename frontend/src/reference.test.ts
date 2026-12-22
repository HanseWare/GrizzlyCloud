import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { reference } from './reference'
describe('TeddyCloud settings index', () => {
  it('matches the 137 option states, destinations and descriptions in the crosswalk', () => {
    const source = readFileSync(new URL('../../docs/ui-crosswalk.md', import.meta.url), 'utf8')
    const table = source.split('## Reference option index')[1]!
    const lines = table.split(/\r?\n/).filter((line) => line.startsWith('| `'))
    const entries = reference.flatMap(([ids, state, route, en]) =>
      ids.map(
        (id) =>
          '| `' +
          id +
          '` | ' +
          state +
          ' | ' +
          (route ? '`#/' + route + '`' : '—') +
          ' | ' +
          en +
          ' |',
      ),
    )
    expect(lines.length).toBe(137)
    expect(entries.sort()).toEqual(lines.sort())
    const router = readFileSync(new URL('./main.ts', import.meta.url), 'utf8')
    for (const target of new Set(reference.map((row) => row[2]).filter(Boolean)))
      expect(router).toContain("path: '/" + target)
  })
})

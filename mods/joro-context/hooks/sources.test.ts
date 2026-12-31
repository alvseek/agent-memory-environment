import { describe, expect, test } from 'claude-code/testing'
import { cutRows, openingEnd, trimmed, type Row } from './rule'
import { argumentsOf, bounded, MOST, removedSources, type Removed } from './sources'
import { sourcesText } from './words'

let id = 0
const say = (role: 'user' | 'assistant', text: string): Row => ({ role, text, toolUses: [], handle: `h${id++}` })
/** A call with its result: two rows. */
const use = (tool: string, input: Record<string, unknown>, text = 'content', isError = false): Row[] => {
  const key = `t${id++}`
  return [
    { role: 'assistant', text: '', toolUses: [{ tool_use_id: key, tool, input, text }], handle: `h${id++}` },
    { role: 'user', text: '', toolUses: [], toolResults: [{ tool_use_id: key, text, isError }], handle: `h${id++}` },
  ]
}
const turn = (name: string, ...calls: Row[][]): Row[] => [say('user', name), ...calls.flat(), say('assistant', 'ok')]
const read = (path: string, text?: string, more = {}) => use('Read', { file_path: path, ...more }, text)
const opening = (...more: Row[][]) => turn('awaken', use('mcp__munnin__awaken', { domain: 'x' }), ...more)

/** Cuts before the message `at`; answers the list and the rows that are left. */
const cut = (rows: Row[], at: string, earlier: Removed[] = [], readers: string[] = [], stays: Row[] = []) => {
  const where = { from: openingEnd(rows)!, to: rows.findIndex(row => row.text === at), kept: stays.map(row => rows.indexOf(row)) }
  return {
    list: removedSources(rows, cutRows(rows, where), earlier, new Set(readers)),
    left: trimmed(rows, where, say('user', '[joro-context] pointer')),
  }
}
const names = (list: Removed[]) => list.map(each => each.name)

describe('what a trim removed', () => {
  test('files by path and MCP calls, each once, in the order of their last use', async () => {
    const rows = [...opening(),
      ...turn('a', read('C:/p/one.ts'), use('Write', { file_path: 'C:/p/two.ts', content: 'x' }), use('mcp__hermod__read_map', { project: 'joro' })),
      ...turn('b', use('Edit', { file_path: 'C:\\p\\one.ts', old_string: 'a', new_string: 'b' }), use('NotebookEdit', { notebook_path: 'C:/p/n.ipynb' }),
        use('mcp__hermod__read_map', { project: 'joro' }), use('mcp__hermod__read_map', { project: 'other' }), use('Bash', { command: 'ls' })),
      ...turn('now')]
    expect(names(cut(rows, 'now').list)).toEqual(['C:/p/two.ts', 'C:\\p\\one.ts', 'C:/p/n.ipynb', 'mcp__hermod__read_map', 'mcp__hermod__read_map'])
  })
  test('the order of the arguments does not make another call', async () => {
    const rows = [...opening(), ...turn('a', use('mcp__m__get', { a: 1, b: 2 }), use('mcp__m__get', { b: 2, a: 1 })), ...turn('now')]
    expect(cut(rows, 'now').list.length).toBe(1)
  })
  test('failed calls are left out', async () => {
    const rows = [...opening(), ...turn('a', use('Read', { file_path: 'C:/p/no.ts' }, 'missing', true), use('mcp__m__get', {}, 'refused', true)), ...turn('now')]
    expect(cut(rows, 'now').list).toEqual([])
  })
  test('only a call the client called read-only is marked', async () => {
    const rows = [...opening(), ...turn('a', use('mcp__m__get_list', {}), use('mcp__m__look', {})), ...turn('now')]
    expect(cut(rows, 'now', [], ['mcp__m__look']).list.map(each => each.isReader ?? false)).toEqual([false, true])
  })
})

describe('what is still there is not named', () => {
  test('read again later, or called again later', async () => {
    const rows = [...opening(), ...turn('a', read('C:/p/one.ts', 'old'), use('mcp__m__get', { a: 1 }, 'old')),
      ...turn('now', read('c:\\p\\ONE.ts', 'new'), use('mcp__m__get', { a: 1 }, 'new'))]
    expect(cut(rows, 'now').list).toEqual([])
  })
  test('a later edit, or a later read of only a part, does not hold the content', async () => {
    const rows = [...opening(), ...turn('a', read('C:/p/one.ts'), read('C:/p/two.ts')),
      ...turn('now', use('Edit', { file_path: 'C:/p/one.ts' }), read('C:/p/two.ts', 'some', { offset: 5, limit: 2 }))]
    expect(names(cut(rows, 'now').list)).toEqual(['C:/p/one.ts', 'C:/p/two.ts'])
  })
  test('inside a protected awakening turn, while that is still what was last seen', async () => {
    const rows = (later: Row[]) => [...opening(read('C:/p/one.ts', 'same')), ...turn('a', later), ...turn('now')]
    expect(cut(rows(read('C:/p/one.ts', 'same')), 'now').list).toEqual([])
    expect(names(cut(rows(read('C:/p/one.ts', 'changed')), 'now').list)).toEqual(['C:/p/one.ts'])
    expect(names(cut(rows(use('Edit', { file_path: 'C:/p/one.ts' })), 'now').list)).toEqual(['C:/p/one.ts'])
  })
  test('inside a later awakening turn that stays between removed rows', async () => {
    const coder = turn('coder', use('mcp__hermod__awaken_coder', { domain: 'x' }), read('C:/p/map.md'))
    const rows = [...opening(), ...turn('a', read('C:/p/map.md'), read('C:/p/other.md')), ...coder, ...turn('b'), ...turn('now')]
    expect(names(cut(rows, 'now', [], [], coder).list)).toEqual(['C:/p/other.md'])
  })
})

describe('over several trims', () => {
  test('entries carry over, and go once the source was read again and that read is still there', async () => {
    const first = cut([...opening(), ...turn('a', read('C:/p/one.ts'), read('C:/p/two.ts')), ...turn('b')], 'b')
    const stored: Removed[] = JSON.parse(JSON.stringify(first.list)) // as after a resume
    const second = cut([...first.left, ...turn('c', read('C:/p/three.ts')), ...turn('d', read('C:/p/one.ts'))], 'd', stored)
    expect(names(second.list)).toEqual(['C:/p/two.ts', 'C:/p/three.ts'])
    const third = cut([...second.left, ...turn('e')], 'e', second.list)
    expect(names(third.list)).toEqual(['C:/p/two.ts', 'C:/p/three.ts', 'C:/p/one.ts'])
  })
  test('an older copy in an awakening turn never clears a newer one that went', async () => {
    const first = cut([...opening(read('C:/p/one.ts', 'old')), ...turn('a', read('C:/p/one.ts', 'new')), ...turn('b')], 'b')
    expect(names(first.list)).toEqual(['C:/p/one.ts'])
    const second = cut([...first.left, ...turn('c')], 'c', JSON.parse(JSON.stringify(first.list)))
    expect(names(second.list)).toEqual(['C:/p/one.ts'])
  })
})

describe('the bound', () => {
  const many = Array.from({ length: MOST + 5 }, (_, n) => read(`C:/p/f${n}.ts`))
  test('keeps the newest, and counts the older ones once', async () => {
    const first = cut([...opening(), ...turn('a', ...many), ...turn('b')], 'b')
    const list = bounded(first.list)
    expect(names(list.filter(each => each.name !== undefined)).length).toBe(MOST)
    expect(list.at(-1)!.name).toBe(`C:/p/f${MOST + 4}.ts`)
    expect(sourcesText(list)).toContain('5 older ones are not shown')
    // One hidden file is read and trimmed again: it is shown, and counted no more.
    const second = cut([...first.left, ...turn('c', read('C:/p/f0.ts')), ...turn('d')], 'd', JSON.parse(JSON.stringify(list)))
    const next = bounded(second.list)
    expect(next.at(-1)!.name).toBe('C:/p/f0.ts')
    expect(sourcesText(next)).toContain('5 older ones are not shown')
  })
  test('a hidden entry keeps no name, path or argument', async () => {
    const list = bounded(cut([...opening(), ...turn('a', ...many), ...turn('b')], 'b').list)
    expect(JSON.stringify(list[0]).includes('f0')).toBe(false)
  })
})

describe('arguments', () => {
  test('are named; empty ones are left out, and named secrets are hidden at any depth', async () => {
    const shown = argumentsOf({ uuid: 'abc', limit: 1, project: null, body: '', api_key: 'k-1', headers: { Authorization: 'Bearer z', x: 'y' }, max_tokens: 5 })
    expect(shown).toEqual([
      ['uuid', 'abc'], ['limit', '1'], ['api_key', '[hidden]'], ['headers', '{"Authorization":"[hidden]","x":"y"}'], ['max_tokens', '5'],
    ])
  })
})

describe('the words', () => {
  const list: Removed[] = [
    { key: '1', name: 'C:/p/one.ts', isFile: true },
    { key: '2', name: 'mcp__m__look', about: 'uuid: abc', isReader: true },
    { key: '3', name: 'mcp__m__send', about: '' },
  ]
  test('name the sources, the rule, and which calls only read', async () => {
    const text = sourcesText(list)!
    expect(text).toContain('- C:/p/one.ts')
    expect(text).toContain('- mcp__m__look (uuid: abc) [only reads]')
    expect(text).toContain('- mcp__m__send\n')
    expect(text).toContain('no longer in this conversation')
    expect(text).toContain('Read a source again before you rely on it')
    expect(text).toContain('Never repeat a call that changes something only to see its answer')
    expect(/transcript|history|log\b/i.test(text)).toBe(false)
    expect(text.includes('not shown')).toBe(false)
  })
  test('say nothing when nothing was removed', async () => {
    expect(sourcesText([])).toBeUndefined()
  })
})

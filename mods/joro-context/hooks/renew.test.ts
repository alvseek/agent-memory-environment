import { describe, expect, test } from 'claude-code/testing'
import { isRenewed, renewalOf, renewed } from './renew'
import { AWAKENED_AGAIN, chooseCut, cutRows, lastWrapUp, openingEnd, trimmed, type Row } from './rule'

let id = 0
const say = (role: 'user' | 'assistant', text: string): Row => ({ role, text, toolUses: [], handle: `h${id++}` })
const use = (tool: string, input: object = {}, text = '{}'): Row[] => {
  const key = `u${id++}`
  return [{ role: 'assistant', text: '', toolUses: [{ tool_use_id: key, tool, input: input as Record<string, unknown>, text }], handle: `h${id++}` },
    { role: 'user', text: '', toolUses: [], toolResults: [{ tool_use_id: key, text, isError: false }], handle: `h${id++}` }]
}
const munnin = (domain = 'a', more = {}) => use('mcp__munnin__awaken', { domain, ...more }, 'OLD-M')
const hermod = (domain = 'a', projects = ['p']) => use('mcp__hermod__awaken_coder', { domain, projects }, 'OLD-H')
const job = (count: number, name = 'f') => Array.from({ length: count }, (_, n) => use('Read', { file_path: `C:/${name}${n}` }, 'x'.repeat(1000))).flat()
const save = (agent_id = 'a') => use('mcp__munnin__create_episode', { agent_id }, '{"uuid":"11111111-2222-4333-8444-555555555555"}')
const wrapUp = (agent = 'a') => [say('user', 'wrap up'), ...use('mcp__hermod__read_procedure', { name: 'project-wrap-up' }), ...save(agent), say('assistant', 'wrapped')]
const talk = (name: string) => [say('user', name), say('assistant', `${name} ok`)]

const plan = (rows: Row[]) => {
  const last = lastWrapUp(rows)
  return last && renewalOf(rows, last)
}
/** Renews and answers the rows; every answer names its call. */
const renew = (rows: Row[], arrived: (row: Row) => string[] = () => []) => {
  const renewal = plan(rows)
  if (!renewal) throw new Error('nothing to renew')
  return renewed(rows, renewal, renewal.calls.map(({ tool }, n) => `NEW-${n}-${tool.split('__')[2]}`), arrived, 7)
}
const told = (rows: Row[]) => rows.map(row => row.text || row.toolUses.map(each => each.tool.split('__').at(-1)).join() || (row.toolResults ?? []).map(each => each.text.slice(0, 20)).join())
/** Every call has its result right behind it, and every result its call. */
const paired = (rows: Row[]) => {
  const open = new Set<string>()
  for (const row of rows) {
    if (row.role === 'assistant' && open.size > 0 && row.toolUses.length === 0) return false
    for (const each of row.toolUses) open.add(each.tool_use_id)
    for (const each of row.toolResults ?? []) if (!open.delete(each.tool_use_id)) return false
  }
  return open.size === 0
}

describe('a fresh awakening', () => {
  test('stands where the old one stood: his message and every half stay, the first job goes', async () => {
    const rows = [say('user', 'awaken, then the job'), ...use('ToolSearch'), say('user', 'Tool loaded.'), ...munnin(), ...hermod(), ...job(3), say('assistant', 'done'), ...talk('x'), ...wrapUp(), ...talk('y')]
    const after = renew(rows)
    expect(told(after).slice(0, 7)).toEqual(['awaken, then the job', 'awaken', 'NEW-0-awaken', 'awaken_coder', 'NEW-1-awaken_coder', AWAKENED_AGAIN, 'x'])
    expect(paired(after)).toBe(true)
    expect(after.slice(6)).toEqual(rows.slice(rows.findIndex(row => row.text === 'x')))
    expect(openingEnd(after)).toBe(6)
    expect([isRenewed(rows), isRenewed(after)]).toEqual([false, true])
  })
  test('one that a command began is renewed, and the command stays', async () => {
    // The client does not show a mod the text that the command stands for.
    const command = say('user', '<command-message>mcp__hermod__awaken-coder</command-message>\n<command-name>/mcp__hermod__awaken-coder</command-name>\n<command-args>a</command-args>')
    const rows = [command, say('assistant', ''), ...munnin(), ...hermod(), ...job(3), say('assistant', 'here'), ...talk('x'), ...wrapUp(), ...talk('y')]
    const after = renew(rows)
    expect(told(after).slice(1, 7)).toEqual(['awaken', 'NEW-0-awaken', 'awaken_coder', 'NEW-1-awaken_coder', AWAKENED_AGAIN, 'x'])
    expect([after[0], paired(after), isRenewed(after)]).toEqual([command, true, true])
  })
  test('with Munnin alone there is only that half', async () => {
    expect(plan([say('user', 'go'), ...munnin(), say('assistant', 'ok'), ...wrapUp()])!.calls.map(call => call.tool)).toEqual(['mcp__munnin__awaken'])
  })
  test('makes every different call once, with the arguments of the first time', async () => {
    const rows = [say('user', 'go'), ...munnin('a', { mode: 'fresh' }), ...hermod('a', ['p', 'q']), say('assistant', 'ok'), ...talk('x'),
      say('user', 'again'), ...hermod('a', ['q']), ...munnin('a', { mode: 'fresh' }), say('assistant', 'ok'), ...wrapUp()]
    expect(plan(rows)!.calls.map(call => call.input)).toEqual([{ domain: 'a', mode: 'fresh' }, { domain: 'a', projects: ['p', 'q'] }, { domain: 'a', projects: ['q'] }])
    expect(told(renew(rows))).toEqual(['go', 'awaken', 'NEW-0-awaken', 'awaken_coder', 'NEW-1-awaken_coder', AWAKENED_AGAIN, 'x', 'x ok',
      'again', 'awaken_coder', 'NEW-2-awaken_coder', AWAKENED_AGAIN, ...told(rows.slice(-6))])
  })
  test('leaves another agent alone, and does nothing when both share a turn', async () => {
    const other = [say('user', 'awaken b too'), ...munnin('b'), say('assistant', 'b here')]
    const after = renew([say('user', 'go'), ...munnin(), say('assistant', 'ok'), ...other, ...wrapUp('a'), ...talk('y')])
    expect(after.slice(4, 8)).toEqual(other)
    const both = [say('user', 'awaken a and b'), ...munnin('a'), ...munnin('b'), say('assistant', 'ok'), ...wrapUp('a')]
    expect(plan(both)).toBeUndefined()
    // Its coding half alone was only read.
    const read = [say('user', 'go'), ...munnin('a'), ...hermod('a'), ...hermod('b'), say('assistant', 'ok'), ...wrapUp('a')]
    expect(plan(read)!.calls.map(call => call.input.domain)).toEqual(['a', 'a'])
  })
  test('what was read of another agent in those turns goes with the old one, by either half', async () => {
    const rows = [say('user', 'go'), ...munnin('a'), ...munnin('other'), ...hermod('a'), ...hermod('other'), say('assistant', 'ok'), ...wrapUp('a'), ...talk('y')]
    const after = renew(rows)
    expect(told(after).slice(0, 6)).toEqual(['go', 'awaken', 'NEW-0-awaken', 'awaken_coder', 'NEW-1-awaken_coder', AWAKENED_AGAIN])
    expect([paired(after), JSON.stringify(after).includes('"other"')]).toEqual([true, false])
  })
  test('is not needed when the agent awakened after its wrap-up', async () => {
    expect(plan([say('user', 'go'), ...munnin(), say('assistant', 'ok'), ...wrapUp(), say('user', 'again'), ...munnin(), say('assistant', 'ok')])).toBeUndefined()
  })
  test('after an interruption keeps his words of both turns together', async () => {
    const rows = [say('user', 'go'), ...munnin(), say('user', '[Request interrupted by user]'), say('user', 'go on'), ...job(2), say('assistant', 'here'), ...wrapUp()]
    const after = renew(rows)
    expect(told(after).slice(0, 5)).toEqual(['go', 'awaken', 'NEW-0-awaken', 'go on', AWAKENED_AGAIN])
    expect(openingEnd(after)).toBe(5)
  })
  test('what he wrote during the first job stays, and stays again the next time', async () => {
    const first = [say('user', 'go'), ...munnin(), ...job(2), say('assistant', 'done')]
    const once = renew([...first, ...wrapUp(), ...talk('y')], row => (row === first[4] ? ['use PLUM'] : []))
    expect(told(once).slice(0, 5)).toEqual(['go', 'awaken', 'NEW-0-awaken', 'use PLUM', AWAKENED_AGAIN])
    const cut = trimmed(once, { from: 5, to: once.length - 2, kept: [] }, say('user', '[joro-context] note'))
    // The client gives every row a name of its own afterwards.
    const twice = renew([...cut.map(row => ({ ...row, handle: `k${id++}` })), ...wrapUp()])
    expect(told(twice).slice(0, 7)).toEqual(['go', 'awaken', 'NEW-0-awaken', 'use PLUM', AWAKENED_AGAIN, 'y', 'y ok'])
    expect(told(twice).some(text => text.includes('note'))).toBe(false)
  })
  test('when all came in one turn, only what the wrap-up saved goes, and the rest can be cut', async () => {
    const rows = [say('user', 'awaken, work, wrap up, work'), ...munnin(), ...job(3), ...wrapUp().slice(1, -1), ...job(8, 'later')]
    const after = renew(rows)
    expect(told(after).slice(0, 4)).toEqual(['awaken, work, wrap up, work', 'awaken', 'NEW-0-awaken', AWAKENED_AGAIN])
    expect(after.slice(4)).toEqual(rows.slice(-16))
    const cut = chooseCut(after, { keep: 30, tokens: 800, window: 1000, fixed: 0, request: [rows[0]!.handle!] })
    if ('why' in cut) throw new Error(cut.why)
    const left = trimmed(after, cut, say('user', '[joro-context] note'))
    expect([cutRows(after, cut).length > 0, left[0], paired(left)]).toEqual([true, rows[0], true])
  })
  test('never parts a call from its result, wherever calls ran side by side', async () => {
    const [a, b, c] = [use('Read'), save(), use('Read')]
    const rows = [say('user', 'all in one'), ...munnin(), ...use('mcp__hermod__read_procedure', { name: 'wrap-up' }), a[0]!, b[0]!, c[0]!, a[1]!, b[1]!, c[1]!, ...job(2)]
    const after = renew(rows)
    expect(paired(after)).toBe(true)
    expect(after).toContain(c[1]!)
  })
})

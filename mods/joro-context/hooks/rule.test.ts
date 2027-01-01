import { describe, expect, test } from 'claude-code/testing'
import { agentsOf, awakeningTurns, awakeningsWithin, chooseCut, cutAgain, cutRows, isFromUser, isSavingMemory, isWrappedUp, landmark, lastWrapUp, maySave, notRecognised, mayWait, openingEnd, saveNumber, withoutSaves, trimmed, turnStarts, type Cut, type Facts, type Row } from './rule'

let id = 0
const say = (role: 'user' | 'assistant', text: string): Row => ({ role, text, toolUses: [], handle: `h${id++}` })
const call = (tool: string, key: string): Row =>
  ({ role: 'assistant', text: '', toolUses: [{ tool_use_id: key, tool, input: {}, text: 'x' }], handle: `h${id++}` })
const result = (key: string, size = 1000, isError = false): Row =>
  ({ role: 'user', text: '', toolUses: [], toolResults: [{ tool_use_id: key, text: 'r'.repeat(size), isError }], handle: `h${id++}` })

const opening = () => [say('user', 'awaken'), call('mcp__munnin__awaken', 'a'), result('a', 1000), say('assistant', 'I am back')]
const talk = (name: string, size = 1000) => [say('user', name + ' '.repeat(size)), say('assistant', 'ok')]
const interrupted = (): Row => say('user', '[Request interrupted by user]')
const coder = (key = 'c', isError = false) =>
  [say('user', 'awaken the coder ' + key), call('mcp__hermod__awaken_coder', key), result(key, 1000, isError), call('Read', key + 'f'), result(key + 'f'), say('assistant', 'ready to code')]
/** Tries every target size, and answers the cut that ends at a row. */
const cutAt = (rows: Row[], to: number): Cut | undefined => {
  for (let keep = 1; keep < 100; keep++) {
    const choice = chooseCut(rows, facts({ tokens: 1000, keep }))
    if (!('why' in choice) && choice.to === to) return choice
  }
  return undefined
}
/** Trims at the start of the message that begins with `at`, and answers what is left. */
const trimAt = (rows: Row[], at: string): Row[] => {
  const cut = cutAt(rows, rows.findIndex(row => row.text.startsWith(at)))
  if (cut === undefined) throw new Error('no cut')
  return trimmed(rows, cut, say('user', '[joro-context] pointer'))
}
const facts = (over: Partial<Facts> = {}): Facts =>
  ({ keep: 50, tokens: 700, window: 1000, fixed: 0, request: [], ...over })
const asCut = (choice: ReturnType<typeof chooseCut>): Cut => {
  if ('why' in choice) throw new Error(choice.why)
  return choice
}

describe('whose conversation it is', () => {
  const awaken = (domain: string, tool = 'mcp__munnin__awaken', key = `o${id++}`): Row[] =>
    [{ role: 'assistant', text: '', toolUses: [{ tool_use_id: key, tool, input: { domain }, text: 'x' }], handle: `h${id++}` }, result(key)]
  const code = (domain: string) => awaken(domain, 'mcp__hermod__awaken_coder')
  const own = () => [say('user', 'awaken as admiral'), ...awaken('admiral'), ...code('admiral'), say('assistant', 'here')]
  const turn = (words: string, ...rows: Row[]) => [say('user', words), ...rows, say('assistant', 'done')]
  const of = (rows: Row[], arrivals: { after: string; text: string }[] = [], joined?: string[]) => {
    const { mine, unsure } = agentsOf(rows, arrivals, joined)
    return [mine.join(), unsure.join()]
  }
  /** What stays of these rows in a trim that takes out all it may before the last message. */
  const left = (rows: Row[]) => {
    const cut = asCut(chooseCut(rows, facts({ keep: 1, tokens: 1000 })))
    const after = trimmed(rows, cut, say('user', '[joro-context] pointer'))
    const [calls, results] = [after.flatMap(row => row.toolUses.map(use => use.tool_use_id)), after.flatMap(row => (row.toolResults ?? []).map(each => each.tool_use_id))]
    expect([...calls].sort()).toEqual([...results].sort())
    return after.flatMap(row => row.toolUses.map(use => `${use.tool.split('__')[1]} ${use.input.domain}`))
  }

  test('a reading by the agent itself is none of it, by either half, and goes when it is old', async () => {
    for (const read of [code('aqua'), awaken('aqua'), [...awaken('aqua'), ...code('aqua')]]) {
      const rows = [...own(), ...turn('what is the state there?', ...read), ...talk('a'), ...talk('b')]
      expect(of(rows)).toEqual(['admiral', ''])
      expect(left(rows)).toEqual(['munnin admiral', 'hermod admiral'])
    }
    // He names the agent, but asks for no awakening, and only its coding half came.
    expect(of([...own(), ...turn('Where is aqua?', ...code('aqua'))])).toEqual(['admiral', ''])
    // A background task ended, and the agent read on.
    expect(of([...own(), ...turn('<task-notification>aqua, awaken</task-notification>', ...awaken('aqua'))])).toEqual(['admiral', ''])
  })
  test('between the two halves of its own awakening, in one turn or in turns of their own', async () => {
    const inOne = [say('user', 'awaken as admiral, then look around'), ...awaken('admiral'), ...code('aqua'), ...code('admiral'), call('Read', 'job'), result('job'), say('assistant', 'here')]
    expect(left([...inOne, ...talk('a'), ...talk('b')])).toEqual(['munnin admiral', 'hermod admiral', 'undefined undefined'])
    const apart = [...turn('awaken as admiral', ...awaken('admiral')), ...turn('look there', ...code('aqua')), ...turn('go on', ...code('admiral')), ...talk('a'), ...talk('b')]
    expect(left(apart)).toEqual(['munnin admiral', 'hermod admiral'])
    const later = [...turn('awaken as admiral', ...awaken('admiral')), ...talk('x'), ...turn('go on', ...code('aqua'), ...code('admiral')), ...talk('a'), ...talk('b')]
    expect(left(later)).toEqual(['munnin admiral', 'hermod admiral'])
  })
  test('calls side by side: no call is ever parted from its result, however the client puts them into rows', async () => {
    const use = (key: string, tool: string, domain: string) => ({ tool_use_id: key, tool, input: { domain }, text: 'x' })
    const [a, r, c] = [use('a', 'mcp__munnin__awaken', 'admiral'), use('r', 'mcp__hermod__awaken_coder', 'aqua'), use('c', 'mcp__hermod__awaken_coder', 'admiral')]
    const calls = (...some: Row['toolUses'][number][]): Row => ({ role: 'assistant', text: '', toolUses: some, handle: `h${id++}` })
    const results = (text: string, ...keys: string[]): Row =>
      ({ role: 'user', text, toolUses: [], toolResults: keys.map(key => ({ tool_use_id: key, text: 'r', isError: false })), handle: `h${id++}` })
    const both = ['munnin admiral', 'hermod admiral']
    const all = ['munnin admiral', 'hermod aqua', 'hermod admiral']
    const shapes: [string, Row[], string[]][] = [
      ['a row for each', [calls(a), results('', 'a'), calls(r), results('', 'r'), calls(c), results('', 'c')], both],
      ['a row for each, calls first', [calls(a), calls(r), calls(c), results('', 'a'), results('', 'r'), results('', 'c')], both],
      ['one row of calls', [calls(a, r, c), results('', 'a'), results('', 'r'), results('', 'c')], all],
      ['one row of results', [calls(a), calls(r), calls(c), results('', 'a', 'r', 'c')], all],
      ['one row of each', [calls(a, r, c), results('', 'a', 'r', 'c')], all],
      ['his words on the result', [calls(a), results('', 'a'), calls(r), results('and use PLUM', 'r'), calls(c), results('', 'c')], all],
    ]
    for (const [name, some, stays] of shapes) {
      const rows = [say('user', 'awaken as admiral'), ...some, say('assistant', 'here'), ...talk('a'), ...talk('b')]
      expect([name, left(rows)]).toEqual([name, stays])
      const cut = asCut(chooseCut(rows, facts({ keep: 1, tokens: 1000 })))
      expect(cutAgain(rows, cutRows(rows, cut).map(row => row.handle!))).toEqual(cut)
    }
    // Two readings: what holds the one back holds back the other that shares a row with it.
    const s = use('s', 'mcp__munnin__awaken', 'aqua')
    const chain = [say('user', 'awaken as admiral'), calls(a, r), results('', 'a'), results('', 'r', 's'), calls(s), say('assistant', 'here'), ...talk('a'), ...talk('b')]
    expect(left(chain).length).toBe(3)
  })
  test('with nothing else to cut it still goes, but not while it is the newest', async () => {
    const start = [say('user', 'awaken as admiral'), ...awaken('admiral'), ...awaken('aqua'), say('assistant', 'here')]
    expect(chooseCut(start, facts())).toEqual({ why: 'no safe cut' })
    expect(left([...start, say('user', 'next')])).toEqual(['munnin admiral'])
  })
  test('the same cut can be offered again', async () => {
    const rows = [say('user', 'awaken as admiral'), ...awaken('admiral'), ...awaken('aqua'), say('assistant', 'here'), ...talk('a'), ...talk('b')]
    const cut = asCut(chooseCut(rows, facts({ keep: 1, tokens: 1000 })))
    expect(cutAgain(rows, cutRows(rows, cut).map(row => row.handle!))).toEqual(cut)
  })
  test('one that he asked for belongs to it, however he said it', async () => {
    const asked = [
      turn('Awaken Aqua Zone too', ...awaken('aqua-zone')),
      [say('user', '<command-name>/munnin:awaken-agent</command-name><command-args>aqua-zone</command-args>'), ...turn('the procedure', ...awaken('aqua-zone'))],
      [say('user', 'awaken aqua-zone'), say('assistant', 'API Error: overloaded'), ...turn('continue', ...awaken('aqua-zone'))],
      [say('user', 'awaken aqua-zone'), say('assistant', 'Both halves?'), ...turn('yes', ...awaken('aqua-zone'))],
    ]
    for (const rows of asked) {
      const all = [...own(), ...rows, ...talk('a'), ...talk('b')]
      expect(of(all)).toEqual(['admiral,aqua-zone', ''])
      expect(left(all)).toEqual(['munnin admiral', 'hermod admiral', 'munnin aqua-zone'])
    }
    // During a job, where his words hang on another row.
    const job = [say('user', 'work'), call('Read', 'r'), result('r'), ...awaken('aqua-zone'), say('assistant', 'done')]
    expect(of([...own(), ...job], [{ after: job[2]!.handle!, text: 'awaken aqua-zone as well' }])).toEqual(['admiral,aqua-zone', ''])
    expect(of([...own(), ...job], [{ after: job[4]!.handle!, text: 'awaken aqua-zone as well' }])).toEqual(['admiral', ''])
    // As an earlier trim saw it, whose words are gone.
    expect(of([...own(), ...turn('continue', ...awaken('aqua-zone'))], [], ['admiral', 'aqua-zone'])).toEqual(['admiral,aqua-zone', ''])
  })
  test('when it cannot be told it stays, and is named', async () => {
    const doubtful = [
      turn('awaken the other one', ...awaken('aqua-zone')), // which?
      turn('now be the zone agent', ...awaken('aqua-zone')), // no word of awakening, but its name and all of its memory
      [say('user', '[joro-context] pointer'), ...turn('yes', ...awaken('aqua-zone'))], // to a question that is gone
    ]
    // Trimmed before the mod looked at this: what he had said may be gone, wherever the turn stands now.
    const early = [...own(), say('user', '[joro-context] pointer'), ...talk('a'), ...turn('continue', ...awaken('aqua-zone'))]
    expect([of(early), of(early, [], ['admiral'])]).toEqual([['admiral,aqua-zone', 'aqua-zone'], ['admiral', '']])
    for (const rows of doubtful) expect(of([...own(), ...rows])).toEqual(['admiral,aqua-zone', 'aqua-zone'])
  })
})

describe('turns', () => {
  test('a user row in the middle of a job starts no turn', async () => {
    const rows = [say('user', 'go'), call('ToolSearch', 's'), result('s'), say('user', 'Tool loaded.'), say('user', 'note'), say('assistant', 'done'), say('user', 'next')]
    expect(turnStarts(rows)).toEqual([0, 6])
  })
  test('the message after an interrupted job starts one', async () => {
    const rows = [say('user', 'go'), call('Read', 'r'), result('r'), say('user', '[Request interrupted by user]'), say('user', 'other')]
    expect(turnStarts(rows)).toEqual([0, 4])
  })
  test('rows of a typed command start none', async () => {
    expect(turnStarts([say('user', '<command-name>/compact</command-name>'), say('user', '<local-command-stdout>x'), say('user', 'hi')])).toEqual([2])
  })
})

describe('a command whose text the client does not show', () => {
  // Claude Code writes two rows for a command that the agent answers: its name, and the text it stands for. A mod gets
  // only the first. A command that the client answers itself begins with its name, and its output is a row of its own.
  const typed = (name: string, args = '') => say('user', `<command-message>${name}</command-message>\n<command-name>/${name}</command-name>\n<command-args>${args}</command-args>`)
  const local = (name: string) => say('user', `<command-name>/${name}</command-name>\n            <command-message>${name}</command-message>\n            <command-args></command-args>`)
  const inEditor = (row: Row): Row => ({ ...row, text: `<ide_opened_file>The user opened the file C:/plum.ts in the IDE.</ide_opened_file>\n${row.text}` })
  const thinks = () => say('assistant', '')
  const use = (tool: string, input: object, text = '{}'): Row[] => {
    const key = `v${id++}`
    return [{ role: 'assistant', text: '', toolUses: [{ tool_use_id: key, tool, input: input as Record<string, unknown>, text }], handle: `h${id++}` }, result(key)]
  }
  const awaken = (domain: string) => [...use('mcp__munnin__awaken', { domain }), ...use('mcp__hermod__awaken_coder', { domain })]
  const start = () => [typed('mcp__hermod__awaken-coder', 'plum'), thinks(), ...awaken('plum'), thinks(), say('assistant', 'Plum is here')]
  const create = (uuid = '11111111-2222-4333-8444-555555555555') => use('mcp__munnin__create_episode', { agent_id: 'plum' }, `{"uuid":"${uuid}"}`)
  const wrapUp = () => [typed('mcp__hermod__project-wrap-up'), thinks(), ...create(), say('assistant', 'Wrapped up.')]

  test('begins a turn, and a local one still begins none, also with a file open in the editor', async () => {
    for (const shape of [(row: Row) => row, inEditor]) {
      expect(turnStarts([shape(typed('review')), thinks(), say('assistant', 'fine'), shape(local('talk')), ...talk('a')])).toEqual([0, 4])
      expect(turnStarts([shape(local('compact')), say('user', '<local-command-stdout>done</local-command-stdout>'), ...talk('a')])).toEqual([2])
      expect(turnStarts([...talk('a'), shape(local('compact'))])).toEqual([0])
      expect(turnStarts([...talk('a'), shape(typed('review'))])).toEqual([0, 2]) // just sent, not answered yet
    }
  })
  test('is one turn with its text where that is shown, and not with what comes after an interruption or by itself', async () => {
    expect(turnStarts([typed('review'), say('user', '# Review'), say('assistant', 'fine')])).toEqual([1])
    expect(turnStarts([typed('review'), interrupted(), ...talk('a')])).toEqual([0, 2])
    expect(turnStarts([typed('review'), ...talk('<task-notification>')])).toEqual([0, 1])
  })
  test('the awakening that it began is bounded and stays, and the old rows go', async () => {
    const rows = [...start(), local('talk'), ...['a', 'b', 'c', 'd', 'e', 'f'].flatMap(name => talk(name))]
    expect(openingEnd(rows)).toBe(start().length + 1) // the local command belongs to what was before it
    const cut = asCut(chooseCut(rows, facts({ tokens: 900 })))
    const left = trimmed(rows, cut, say('user', '[joro-context] pointer'))
    expect(left.slice(0, start().length)).toEqual(rows.slice(0, start().length))
    expect(cutRows(rows, cut).some(row => row.text.startsWith('a'))).toBe(true)
  })
  test('the same for one that comes later, with the command', async () => {
    const half = [typed('mcp__hermod__awaken-coder', 'plum'), thinks(), ...use('mcp__hermod__awaken_coder', { domain: 'plum' }), say('assistant', 'ready')]
    const rows = [say('user', 'awaken plum'), ...awaken('plum'), say('assistant', 'here'), ...talk('a'), ...half, ...talk('b'), ...talk('last')]
    const left = trimAt(rows, 'last')
    expect(left.slice(7, 7 + half.length)).toEqual(half)
    expect(left.some(row => /^[ab] /.test(row.text))).toBe(false)
  })
  test('a command that was never answered before it stays a turn of its own', async () => {
    expect(awakeningTurns([typed('review'), ...start(), ...talk('a')])).toEqual([{ start: 1, from: 1, to: 1 + start().length }])
  })
  test('another agent that it names belongs to the conversation', async () => {
    const rows = [...start(), ...talk('a'), typed('munnin:awaken-agent', 'quince'), thinks(), ...use('mcp__munnin__awaken', { domain: 'quince' }), say('assistant', 'here')]
    expect(agentsOf(rows)).toEqual({ mine: ['plum', 'quince'], unsure: [] })
  })
  test('an awakening in a turn whose beginning is not known ends where the next turn begins', async () => {
    const rows = [thinks(), ...awaken('plum'), say('assistant', 'here'), ...['a', 'b', 'c', 'd', 'e', 'f'].flatMap(name => talk(name))]
    expect(openingEnd(rows)).toBe(6)
    expect('why' in chooseCut(rows, facts())).toBe(false)
  })
  test('a wrap-up by command is running until its turn ends', async () => {
    const begun = [...start(), ...talk('a'), typed('mcp__hermod__project-wrap-up'), thinks(), ...use('Read', {})]
    expect(isSavingMemory(begun, [])).toBe(true)
    expect(isSavingMemory(begun.map((row, n) => (n === begun.length - 4 ? inEditor(row) : row)), [])).toBe(true)
    expect(isSavingMemory([...start(), ...wrapUp(), typed('review'), thinks()], [])).toBe(false)
    expect(isSavingMemory([...start(), ...wrapUp(), local('compact')], [])).toBe(true) // the turn of the wrap-up is still the last one
  })
  test('a wrap-up by command is found at once, and a save in the turn after it is none of its own', async () => {
    const rows = [...start(), ...talk('a'), ...wrapUp()]
    expect(lastWrapUp(rows)?.agent).toBe('plum')
    expect(notRecognised(rows, ['plum'])).toBeUndefined()
    expect(isWrappedUp(rows)).toBe(true)
    expect(isWrappedUp([...rows, typed('review'), thinks()])).toBe(false)
    const empty = [...start(), typed('mcp__hermod__project-wrap-up'), thinks(), say('assistant', 'Nothing to save.')]
    expect(lastWrapUp([...empty, say('user', 'save this'), ...create(), say('assistant', 'ok')])).toBeUndefined()
    expect(lastWrapUp([...empty, typed('keep-this'), thinks(), ...create(), say('assistant', 'ok')])).toBeUndefined()
  })
})

describe('the awakening', () => {
  test('ends with the turn that awakened the agent', async () => {
    expect(openingEnd([...opening(), ...talk('a')])).toBe(4)
    expect(openingEnd([...talk('hello'), ...opening(), ...talk('a')])).toBe(6)
  })
  test('a failed awakening is none', async () => {
    const failed = [say('user', 'awaken'), call('mcp__munnin__awaken', 'a'), result('a', 10, true), say('assistant', 'no')]
    expect(openingEnd(failed)).toBeUndefined()
    expect(chooseCut([...failed, ...talk('a'), ...talk('b')], facts())).toEqual({ why: 'not awakened' })
  })
})

describe('where to cut', () => {
  test('at the message of the user nearest to the target', async () => {
    // Six equal parts of about 100 tokens after an opening of 100: 200 must go.
    const rows = [...opening(), ...['a', 'b', 'c', 'd', 'e', 'f'].flatMap(name => talk(name))]
    const cut = asCut(chooseCut(rows, facts()))
    expect(cut.from).toBe(4)
    expect(rows[cut.to]!.text.startsWith('c')).toBe(true)
  })
  test('what is not conversation counts as size that stays', async () => {
    const rows = [...opening(), ...['a', 'b', 'c', 'd', 'e', 'f'].flatMap(name => talk(name))]
    expect(rows[asCut(chooseCut(rows, facts({ fixed: 350 }))).to]!.text.startsWith('e')).toBe(true)
  })
  test('never at a message that the user did not write', async () => {
    const rows = [...opening(), ...talk('a'), ...talk('The joro-context plugin sent a message:'), ...talk('<task-notification>'), ...talk('b')]
    expect(rows[asCut(chooseCut(rows, facts())).to]!.text.startsWith('b')).toBe(true)
  })
  test('inside a finished job too, and what the user asked for in it stays', async () => {
    const steps = [1, 2, 3, 4].flatMap(n => [call('Read', `${n}`), result(`${n}`, 5000)])
    const rows = [...opening(), say('user', 'the job'), ...steps, say('assistant', 'done')]
    const cut = asCut(chooseCut(rows, facts()))
    expect(rows[cut.to]!.role).toBe('assistant')
    const left = trimmed(rows, cut, say('user', '[joro-context] pointer'))
    expect(left[5]!.text).toBe('the job')
    expect(left.at(-1)!.text).toBe('done')
  })
  test('never between a message and its answer', async () => {
    const rows = [...opening(), ...['a', 'b', 'c', 'd', 'e'].flatMap(name => talk(name))]
    for (let keep = 1; keep < 70; keep++) {
      const choice = chooseCut(rows, facts({ keep }))
      if (!('why' in choice)) expect(rows[choice.to]!.role).toBe('user')
    }
  })
  test('nothing to do below the target', async () => {
    expect(chooseCut([...opening(), ...talk('a'), ...talk('b')], facts({ tokens: 400 }))).toEqual({ why: 'small enough' })
  })
  test('but a typed /compact still trims a small conversation, and keeps its end', async () => {
    const rows = [...opening(), ...talk('a'), ...talk('b'), ...talk('c'), ...talk('d')]
    const choice = asCut(chooseCut(rows, facts({ tokens: 400, isTyped: true })))
    expect(choice.from).toBe(opening().length)
    expect(choice.to > choice.from && choice.to < rows.length).toBe(true)
  })
  test('nothing to do right after the awakening', async () => {
    expect(chooseCut(opening(), facts())).toEqual({ why: 'no safe cut' })
    expect(chooseCut([...opening(), ...talk('a')], facts())).toEqual({ why: 'no safe cut' })
  })
})

describe('in the middle of a job', () => {
  const steps = (count: number) => Array.from({ length: count }, (_, n) => [call('Read', `s${n}`), result(`s${n}`)]).flat()

  test('cuts between two steps and keeps the current request', async () => {
    const request = say('user', 'the big job')
    const rows = [...opening(), ...talk('old'), request, ...steps(8)]
    const cut = asCut(chooseCut(rows, facts({ request: [request.handle!], tokens: 850 })))
    const pointer = say('user', '[joro-context] pointer')
    const after = trimmed(rows, cut, pointer)
    expect(rows[cut.to]!.role).toBe('assistant')
    expect(after.slice(0, 4)).toEqual(rows.slice(0, 4))
    expect(after.slice(4, 6)).toEqual([pointer, request])
    expect(cutRows(rows, cut)).not.toContain(request)
    expect(cutRows(rows, cut).length + after.length - 1).toBe(rows.length)
  })
  test('never separates a call from its result, also with several calls at once', async () => {
    const request = say('user', 'job')
    const together = (n: number) => [call('Read', `x${n}`), call('Read', `y${n}`), result(`x${n}`), result(`y${n}`)]
    const rows = [...opening(), request, ...[1, 2, 3, 4, 5].flatMap(together)]
    for (let tokens = 510; tokens <= 1000; tokens += 10) {
      const choice = chooseCut(rows, facts({ request: [request.handle!], tokens }))
      if ('why' in choice) continue
      const left = trimmed(rows, choice, say('user', 'p'))
      const calls = left.flatMap(row => row.toolUses.map(use => use.tool_use_id))
      const results = left.flatMap(row => (row.toolResults ?? []).map(r => r.tool_use_id))
      expect(results).toEqual(calls)
    }
  })
  test('one unfinished step cannot be cut', async () => {
    const request = say('user', 'job')
    expect(chooseCut([...opening(), request, call('Read', 'z'), result('z', 9000)], facts({ request: [request.handle!] })))
      .toEqual({ why: 'no safe cut' })
  })
})

describe('an awakening in several turns', () => {
  test('interrupted: the message that continues it belongs to it', async () => {
    const first = [say('user', 'awaken'), call('mcp__munnin__awaken', 'a'), result('a'), interrupted()]
    const start = [...first, ...coder()]
    expect(openingEnd([...start, ...talk('a'), ...talk('b')])).toBe(start.length)
    // The continuation need not awaken anything itself: here it reads a saved result.
    const reads = [say('user', 'go on'), call('Read', 'r'), result('r'), say('assistant', 'done')]
    expect(openingEnd([...first, ...reads, ...talk('a')])).toBe(first.length + reads.length)
  })
  test('interrupted twice: until a turn ends normally, and no further', async () => {
    const start = [say('user', 'awaken'), call('mcp__munnin__awaken', 'a'), result('a'), interrupted(),
      say('user', 'go on'), call('Read', 'r'), interrupted(), say('user', 'and on'), say('assistant', 'done')]
    expect(openingEnd([...start, ...talk('a'), ...talk('b')])).toBe(start.length)
  })
  test('interrupted while a tool call is refused, with the note on the row of the result', async () => {
    const refused: Row = { ...result('r', 10, true), text: '[Request interrupted by user for tool use]' }
    const start = [say('user', 'awaken'), call('mcp__munnin__awaken', 'a'), result('a'), call('Read', 'r'), refused, ...talk('go on')]
    expect(openingEnd([...start, ...talk('a')])).toBe(start.length)
  })
  test('a failed request or a reached limit does not end it normally either', async () => {
    for (const text of ['API Error: 529 overloaded', "You've hit your session limit · resets 3pm"]) {
      const start = [say('user', 'awaken'), call('mcp__munnin__awaken', 'a'), result('a'), say('assistant', text), ...talk('go on')]
      expect(openingEnd([...start, ...talk('a')])).toBe(start.length)
    }
  })
  test('a turn that the user did not begin does not continue it', async () => {
    const first = [say('user', 'awaken'), call('mcp__munnin__awaken', 'a'), result('a'), interrupted()]
    const rows = [...first, ...talk('<task-notification>'), ...coder(), ...talk('a'), ...talk('b')]
    expect(openingEnd(rows)).toBe(first.length)
    const left = trimAt(rows, 'b')
    expect(left.map(row => row.handle).slice(5, 11)).toEqual(rows.slice(6, 12).map(row => row.handle))
  })
  test('an interruption in ordinary work protects nothing', async () => {
    const rows = [...opening(), say('user', 'work'), call('Read', 'w'), result('w'), interrupted(), ...talk('a'), ...talk('b')]
    expect(trimAt(rows, 'b').length).toBe(4 + 1 + 2)
  })

  test('in a later turn: it stays whole, and what lies before it goes', async () => {
    const half = coder()
    const rows = [...opening(), ...talk('a'), ...talk('b'), ...half, ...talk('c'), ...talk('d')]
    const cut = cutAt(rows, rows.findIndex(row => row.text.startsWith('d')))!
    expect(cutRows(rows, cut).filter(row => row.text).map(row => row.text.trim())).toEqual(['a', 'ok', 'b', 'ok', 'c', 'ok'])
    const left = trimAt(rows, 'd')
    expect(left.slice(0, 4)).toEqual(rows.slice(0, 4))
    expect(left.slice(5, 11)).toEqual(half)
    expect(awakeningsWithin(rows, cut.from, cut.to)).toEqual(['awaken the coder c'])
  })
  test('directly after the first half: both stand above the pointer', async () => {
    const start = [...opening(), ...coder()]
    const left = trimAt([...start, ...talk('a'), ...talk('b')], 'b')
    expect(left.slice(0, start.length)).toEqual(start)
    expect(left[start.length]!.text).toBe('[joro-context] pointer')
  })
  test('a second agent, and a late half that was itself interrupted', async () => {
    const second = [say('user', 'awaken two'), call('mcp__munnin__awaken', 'n'), result('n'), interrupted(), say('user', 'continue'), say('assistant', 'here')]
    const rows = [...opening(), ...talk('a'), ...second, ...talk('b'), ...talk('last')]
    expect(trimAt(rows, 'last').slice(5, 11)).toEqual(second)
  })
  test('its size stays, so the cut moves on to reach the target', async () => {
    const plain = [...opening(), ...['a', 'b', 'c', 'd', 'e', 'f'].flatMap(name => talk(name))]
    const later = [...opening(), ...talk('a'), ...coder(), ...['b', 'c', 'd', 'e', 'f'].flatMap(name => talk(name))]
    expect(plain[asCut(chooseCut(plain, facts())).to]!.text.startsWith('c')).toBe(true)
    expect(later[asCut(chooseCut(later, facts())).to]!.text.startsWith('d')).toBe(true)
  })
  test('the command that began it stays with it', async () => {
    const command = say('user', '<command-name>/awaken-coder</command-name>')
    const half = coder()
    expect(trimAt([...opening(), ...talk('a'), command, ...half, ...talk('b'), ...talk('last')], 'last').slice(5, 12)).toEqual([command, ...half])
  })

  test('a failed call protects nothing, and the coder half alone starts nothing', async () => {
    const rows = [...opening(), ...talk('a'), ...coder('x', true), ...talk('b'), ...talk('c')]
    expect(trimAt(rows, 'c').length).toBe(4 + 1 + 2)
    expect(openingEnd([...coder(), ...talk('a')])).toBeUndefined()
    expect(cutAt([...coder(), ...talk('a'), ...talk('b')], 8)).toBeUndefined()
  })
  test('when only protected turns stand before the cut, there is nothing to cut', async () => {
    const rows = [...opening(), ...coder(), ...talk('a')]
    expect(cutAt(rows, 10)).toBeUndefined()
    expect(chooseCut(rows, facts())).toEqual({ why: 'no safe cut' })
  })
  test('a cut inside a job keeps it as well, beside the current request', async () => {
    const half = coder()
    const request = say('user', 'the big job')
    const steps = Array.from({ length: 8 }, (_, n) => [call('Read', `s${n}`), result(`s${n}`)]).flat()
    const rows = [...opening(), ...talk('a'), ...half, ...talk('b'), request, ...steps]
    const cut = asCut(chooseCut(rows, facts({ request: [request.handle!], tokens: 900 })))
    const left = trimmed(rows, cut, say('user', '[joro-context] pointer'))
    expect(left.slice(5, 12)).toEqual([...half, request])
    expect(cutRows(rows, cut).some(row => half.includes(row) || row === request)).toBe(false)
  })

  test('stays through three trims, also when the client gives every row a new id', async () => {
    const first = [say('user', 'awaken'), call('mcp__munnin__awaken', 'a'), result('a'), interrupted(), ...talk('go on')]
    const half = coder()
    const text = (some: Row[]) => some.map(row => [row.text, row.toolUses, row.toolResults])
    let rows: Row[] = [...first, ...talk('a0'), ...half]
    for (let round = 1; round <= 3; round++) {
      rows = trimAt([...rows, ...['a', 'b', 'c'].flatMap(name => talk(`${name}${round}`))], `c${round}`)
      rows = rows.map(row => ({ ...row, handle: `new${id++}` }))
      expect(text(rows.slice(0, 6))).toEqual(text(first))
      expect(rows[6]!.text).toBe('[joro-context] pointer')
      expect(text(rows.slice(7, 13))).toEqual(text(half))
      expect(rows.length).toBe(6 + 1 + 6 + 2)
    }
  })
})

test('three trims in a row leave the awakening as it was and one pointer', async () => {
  const start = opening()
  let rows: Row[] = [...start]
  for (let round = 1; round <= 3; round++) {
    rows = [...rows, ...['a', 'b', 'c', 'd', 'e'].flatMap(name => talk(`${name}${round}`))]
    const cut = asCut(chooseCut(rows, facts()))
    rows = trimmed(rows, cut, say('user', `[joro-context] after trim ${round}`))
    expect(rows.slice(0, 4)).toEqual(start)
    expect(rows.filter(row => row.text.startsWith('[joro-context]')).map(row => row.text)).toEqual([`[joro-context] after trim ${round}`])
    expect(rows.at(-2)!.text.startsWith(`e${round}`)).toBe(true)
  }
})

test('the same rows go again when the client did not take the trim', async () => {
  const request = say('user', 'first request')
  const steps = Array.from({ length: 6 }, (_, n) => [call('Read', `s${n}`), result(`s${n}`)]).flat()
  const rows = [...opening(), ...talk('old'), ...coder(), request, ...steps]
  const cut = asCut(chooseCut(rows, facts({ request: [request.handle!], tokens: 850 })))
  const gone = cutRows(rows, cut)
  // The conversation has grown since, and another request is being worked on.
  const later = [...rows, say('assistant', 'done'), ...talk('second request')]
  const again = cutAgain(later, gone.map(row => row.handle!))!
  expect(cutRows(later, again)).toEqual(gone)
  const pointer = say('user', '[joro-context] pointer')
  const left = trimmed(later, again, pointer)
  expect(left.length).toBe(later.length - gone.length + 1)
  expect(left).toContain(request)
  expect(cutAgain(left, gone.map(row => row.handle!))).toBeUndefined()
})

test('what a turn that only saved had read is not saved again', async () => {
  const save = [say('user', 'The joro-context plugin sent a message:\n[joro-context] Checkpoint. Reply number (counted by joro-context): 7'), call('Read', 'p'), result('p'), say('assistant', 'saved')]
  const rows = [...opening(), ...talk('a'), ...save, ...talk('b')]
  expect(saveNumber(save[0]!.text)).toBe(7)
  expect(saveNumber('Reply number (counted by joro-context): 7')).toBeUndefined()
  expect(withoutSaves(rows, rows.slice(4), [7]).map(row => row.text.trim())).toEqual(['a', 'ok', 'b', 'ok'])
  expect(withoutSaves(rows, save, [3, 7])).toEqual([])
  // Not known to have only saved, for example because the user wrote during it.
  expect(withoutSaves(rows, save, [3])).toEqual(save)
})

test('a row is named so that an agent can find it', async () => {
  const read = (key: string): Row => ({ ...call('Read', key), toolUses: [{ tool_use_id: key, tool: 'Read', input: { file_path: 'C:/a.ts' }, text: 'x' }] })
  const rows = [say('user', 'go  on\nplease'), read('1'), result('1'), read('2'), result('2'), say('assistant', 'done'), say('user', 'go on please')]
  expect(landmark(rows, 0)).toBe('the user\'s message that begins "go on please"')
  expect(landmark(rows, 1)).toBe('your call of Read with {"file_path":"C:/a.ts"}')
  expect(landmark(rows, 3)).toBe('your call of Read with {"file_path":"C:/a.ts"} (number 2 of those that begin so)')
  expect(landmark(rows, 5)).toBe('your message that begins "done"')
  expect(landmark(rows, 6)).toContain('(number 2 of')
})

test('which workers may save', async () => {
  expect([undefined, '', 'ask'].map(maySave)).toEqual([true, true, true])
  expect(['spawn', 'shared', 'something new'].map(maySave)).toEqual([false, false, false])
})

test('whose words a message holds', async () => {
  for (const kind of ['composer', 'bridge', 'sdk', 'unclassified']) expect(isFromUser({ kind })).toBe(true)
  expect(isFromUser({ kind: 'plugin', asUser: true })).toBe(true)
  expect(isFromUser({ kind: 'plugin', asUser: false })).toBe(false)
  expect(isFromUser({ kind: 'plugin' })).toBe(false)
  expect(isFromUser({ kind: 'task-notification' })).toBe(false)
})

describe('a conversation that was just wrapped up', () => {
  const use = (tool: string, key: string, input = {}): Row =>
    ({ role: 'assistant', text: '', toolUses: [{ tool_use_id: key, tool, input, text: 'x' }], handle: `h${id++}` })
  const load = (name = 'project-wrap-up', tool = 'mcp__hermod__read_procedure') => [use(tool, 'w', { name }), result('w')]
  const save = (isError = false) => [use('mcp__munnin__prepend_episode_entry', 's', { uuid: 'u' }), result('s', 10, isError)]
  const done = say('assistant', 'Wrap-up complete')
  const wrapUp = [...opening(), say('user', 'wrap up'), ...load(), ...save(), done]

  test('is known by the procedure that was loaded and the episode saved after it', async () => {
    expect(isWrappedUp(wrapUp)).toBe(true)
    expect(isWrappedUp([...opening(), say('user', 'x'), ...load('wrap-up', 'mcp__munnin__read_procedure'), ...save(), done])).toBe(true)
    const skill = [use('Skill', 'k', { skill: 'hermod:project-wrap-up' }), result('k')]
    expect(isWrappedUp([...opening(), say('user', 'x'), ...skill, ...save(), done])).toBe(true)
    const command = say('user', '<command-message>x</command-message>\n<command-name>/mcp__hermod__project-wrap-up</command-name>')
    expect(isWrappedUp([...opening(), command, say('user', '# Project Wrap Up Session'), ...save(), done])).toBe(true)
  })
  test('stays so while only the client and plugins write', async () => {
    const more = [say('user', '<task-notification>push done'), say('assistant', 'pushed'), say('user', '[joro-context] pointer')]
    expect(isWrappedUp([...wrapUp, ...more])).toBe(true)
  })
  test('ends with the next words or command of the user', async () => {
    expect(isWrappedUp([...wrapUp, ...talk('one more thing')])).toBe(false)
    expect(isWrappedUp([...wrapUp, ...talk('[spoken] one more thing')])).toBe(false)
    expect(isWrappedUp([...wrapUp, say('user', '<command-name>/review</command-name>'), say('assistant', 'ok')])).toBe(false)
  })
  test('is not one that saved nothing, failed to save, or only saved an episode', async () => {
    expect(isWrappedUp([...opening(), say('user', 'x'), ...load(), done])).toBe(false)
    expect(isWrappedUp([...opening(), say('user', 'x'), ...load(), ...save(true), done])).toBe(false)
    expect(isWrappedUp([...opening(), say('user', 'x'), ...load('update-episodic'), ...save(), done])).toBe(false)
    expect(isWrappedUp([...opening(), say('user', 'x'), ...save(), ...load(), done])).toBe(false)
  })
  test('counts again when it is wrapped up a second time', async () => {
    const again = [use('mcp__hermod__read_procedure', 'w2', { name: 'project-wrap-up' }), result('w2'),
      use('mcp__munnin__prepend_episode_entry', 's2', { uuid: 'u' }), result('s2', 10), done]
    expect(isWrappedUp([...wrapUp, ...talk('more'), say('user', 'wrap up again'), ...again])).toBe(true)
  })
})

describe('while a procedure saves the memory', () => {
  const load = (tool: string, input: object, text = '{"served":true}'): Row[] => {
    const key = `l${id++}`
    return [{ role: 'assistant', text: '', toolUses: [{ tool_use_id: key, tool, input: input as Record<string, unknown>, text }], handle: `h${id++}` }, result(key)]
  }
  const served = (name: string, text?: string) => load('mcp__munnin__read_procedure', { name }, text)
  const save = () => load('mcp__munnin__create_episode', {}, '{}')
  const ask = say('assistant', 'Two entries fit.\n\n**Append to one of these, or start a new episode?**')
  const isSaving = (...rows: Row[][]) => isSavingMemory([...opening(), ...rows.flat()], [])

  test('it is known by the call, whichever way it was loaded', async () => {
    for (const name of ['project-wrap-up', 'wrap-up', 'update-project-memory', 'update-memory']) {
      expect(isSaving([say('user', 'go')], served(name))).toBe(true)
      expect(isSaving([say('user', 'go')], load('mcp__claude_ai_Hermod__read_procedure', { name }))).toBe(true)
      expect(isSaving([say('user', 'go')], load('mcp__my-hermod.v2__read_procedure', { name }))).toBe(true)
      expect(isSaving([say('user', 'go')], load('Skill', { skill: `hermod:${name}` }))).toBe(true)
      for (const command of [`/mcp__hermod__${name}`, `/munnin:${name} (MCP)`, `/${name}`]) {
        expect(isSaving([say('user', `<command-message>x</command-message>\n<command-name>${command}</command-name>`), say('user', '# Text')])).toBe(true)
      }
    }
  })
  test('other procedures, a file with that name, words, and a load that failed do not count', async () => {
    for (const name of ['update-episodic', 'awaken-agent', 'my-wrap-up-notes']) expect(isSaving([say('user', 'go')], served(name))).toBe(false)
    expect(isSaving([say('user', 'read it')], load('Read', { file_path: 'C:/procedures/wrap-up' }))).toBe(false)
    expect(isSaving([say('user', 'explain wrap-up, /project-wrap-up and <command-name>/wrap-up</command-name>')])).toBe(false)
    expect(isSaving([say('user', 'go')], served('wrap-up', '{"served": false, "name": "wrap-up"}'))).toBe(false)
    expect(isSaving([say('user', 'go')], [call('mcp__munnin__read_procedure', 'bad'), result('bad', 10, true)])).toBe(false)
  })
  test('one from an earlier turn does not, however that turn ended', async () => {
    const next = say('user', 'the next job')
    for (const end of [say('assistant', 'Wrap-up complete.'), interrupted(), say('assistant', 'API Error: overloaded')]) {
      expect(isSaving([say('user', 'go')], served('wrap-up'), [end, next])).toBe(false)
    }
    // Asked after it had saved: that is the end of it.
    expect(isSaving([say('user', 'go')], served('wrap-up'), save(), [say('assistant', 'Shall I push?'), next])).toBe(false)
  })
  test('but the answer to its question goes on with it, also twice', async () => {
    const asked = [say('user', 'go'), ...served('project-wrap-up'), ask]
    expect(isSaving(asked, [say('user', 'the first')])).toBe(true)
    expect(isSaving(asked, [say('user', 'the first'), ask, say('user', 'yes')])).toBe(true)
    expect(isSaving(asked, [say('user', 'the first'), ...save(), say('assistant', 'done'), say('user', 'now the job')])).toBe(false)
  })
  test('a turn that a background task or a plugin began does not stand between a question and its answer', async () => {
    const asked = [say('user', 'go'), ...served('project-wrap-up'), ask]
    const others = [...talk('<task-notification>'), ...talk('The keep-awake plugin sent a message:'), say('user', '<task-notification>'), interrupted()]
    expect(isSaving(asked, others, [say('user', 'the first')])).toBe(true)
    expect(isSaving(asked, [say('user', '<task-notification>')])).toBe(true) // while such a turn runs
    // His own words in between end it, and so does a save.
    expect(isSaving(asked, talk('something else'), others, [say('user', 'the job')])).toBe(false)
    expect(isSaving(asked, [say('user', '<task-notification>'), ...save(), say('assistant', 'done')], [say('user', 'the job')])).toBe(false)
  })
  test('the noted request tells where the turn began when the rows alone do not', async () => {
    const request = say('user', 'go')
    const hook = say('user', 'Stop hook feedback: go on')
    const rows = [...opening(), request, ...served('wrap-up'), say('assistant', 'done'), hook]
    expect(isSavingMemory(rows, [request.handle!])).toBe(true)
    // A process that died in the middle leaves a call without a result, and the next message looks like a part of it.
    const next = say('user', 'the next job')
    const died = [...opening(), request, ...served('wrap-up'), call('Read', 'never'), next]
    expect(isSavingMemory(died, [next.handle!])).toBe(false)
  })
  test('80 is counted as the client counts its own level', async () => {
    expect([mayWait(783_999, 1_000_000, 80), mayWait(784_000, 1_000_000, 80)]).toEqual([true, false])
  })
})

describe('the last wrap-up that saved', () => {
  const E1 = '11111111-2222-4333-8444-555555555555'
  const use = (tool: string, input: object, text = '{}'): Row[] => {
    const key = `u${id++}`
    return [{ role: 'assistant', text: '', toolUses: [{ tool_use_id: key, tool, input: input as Record<string, unknown>, text }], handle: `h${id++}` }, result(key)]
  }
  const awaken = (domain: string) => [say('user', `awaken ${domain}`), ...use('mcp__munnin__awaken', { domain }), ...use('mcp__hermod__awaken_coder', { domain, projects: ['p'] }), say('assistant', 'here')]
  const load = (name = 'project-wrap-up') => use('mcp__hermod__read_procedure', { name })
  const create = (agent_id: string, uuid = E1) => use('mcp__munnin__create_episode', { agent_id }, `{"uuid":"${uuid}"}`)
  const add = (uuid = E1) => use('mcp__munnin__prepend_episode_entry', { uuid }, `{"uuid":"${uuid}"}`)
  const asks = say('assistant', 'Append, or a new one?')

  test('is the last save after such a procedure was loaded, in its turn or after its question', async () => {
    const wrapUp = [say('user', 'wrap up'), ...load(), ...create('a'), ...add(), say('assistant', 'done')]
    const rows = [...awaken('a'), ...talk('x'), ...wrapUp, ...talk('later')]
    const found = lastWrapUp(rows, ['a'])!
    expect([found.episode, found.agent, found.before.length, found.row - found.call]).toEqual([E1, 'a', 2, 1])
    expect(rows[found.call]!.toolUses[0]!.tool).toContain('prepend')
    for (const name of ['wrap-up', 'update-memory', 'update-project-memory']) {
      expect(lastWrapUp([...awaken('a'), say('user', 'go'), ...load(name), ...create('a')], ['a'])?.episode).toBe(E1)
    }
    const answered = [...awaken('a'), say('user', 'go'), ...load(), asks, ...talk('<task-notification>'), say('user', 'new'), ...create('a'), say('assistant', 'ok')]
    expect(lastWrapUp(answered, ['a'])?.episode).toBe(E1)
    const command = [...awaken('a'), say('user', '<command-message>x</command-message>\n<command-name>/mcp__hermod__project-wrap-up</command-name>'), say('user', '# Text'), ...create('a')]
    expect(lastWrapUp(command, ['a'])?.episode).toBe(E1)
  })
  test('is none when nothing was saved, when only an episode was, or when the save came in another turn', async () => {
    const none = [[say('user', 'go'), ...load(), say('assistant', 'no')], [say('user', 'go'), ...create('a')],
      [say('user', 'go'), ...load(), say('assistant', 'read it'), say('user', 'save this'), ...create('a')],
      [say('user', 'go'), ...load(), asks, say('user', 'The joro-context plugin sent a message:\n[joro-context] Checkpoint.'), ...create('a'), say('assistant', 'saved')]]
    for (const rows of none) expect(lastWrapUp([...awaken('a'), ...rows], ['a'])).toBeUndefined()
  })
  test('with two agents it needs to be certain which one saved', async () => {
    const two = [...awaken('a'), ...awaken('b')]
    const go = [say('user', 'go'), ...load()]
    expect(lastWrapUp([...two, ...go, ...create('b')], ['a', 'b'])?.agent).toBe('b')
    expect(lastWrapUp([...two, ...go, ...add()], ['a', 'b'])).toBeUndefined()
    expect(lastWrapUp([...two, ...go, ...create('somebody')], ['a', 'b'])).toBeUndefined()
    // One that is known from before, although its awakening stands here no more.
    expect(lastWrapUp([...awaken('a'), ...go, ...add()], ['a', 'b'])).toBeUndefined()
  })
  test('the answer of the save names the agent, also when it is cut short or its text speaks of another one', async () => {
    const go = [say('user', 'go'), ...load()]
    const answer = `{"uuid":"${E1}","agent_id":"b","content":"he wrote {\\"agent_id\\":\\"a\\"} and more`
    const added = use('mcp__munnin__prepend_episode_entry', { uuid: E1 }, answer)
    expect(lastWrapUp([...awaken('a'), ...awaken('b'), ...go, ...added], ['a', 'b'])?.agent).toBe('b')
    const stranger = use('mcp__munnin__prepend_episode_entry', { uuid: E1 }, `{"uuid":"${E1}","agent_id":"c"}`)
    expect(lastWrapUp([...awaken('a'), ...go, ...stranger], ['a'])).toBeUndefined()
  })
  test('an answer that stands in a file is taken from there', async () => {
    const added = use('mcp__munnin__prepend_episode_entry', { uuid: E1 }, 'Output too large (90KB). Full output saved to: C:/r/save.txt')
    const rows = [...awaken('a'), ...awaken('b'), say('user', 'go'), ...load(), ...added]
    expect(lastWrapUp(rows, ['a', 'b'])).toBeUndefined()
    expect(lastWrapUp(rows, ['a', 'b'], `{"uuid":"${E1}","agent_id":"b"}`)?.agent).toBe('b')
  })
  test('reading the coding half of another agent makes no second agent', async () => {
    const reading = [say('user', 'where is b?'), ...use('mcp__hermod__awaken_coder', { domain: 'b' }), say('assistant', 'there')]
    expect(lastWrapUp([...awaken('a'), ...reading, say('user', 'go'), ...load(), ...add()], ['a'])?.agent).toBe('a')
  })
  test('one that is not recognised has a reason, and one that is has none', async () => {
    const why = (rows: Row[], id?: string) => notRecognised(rows, ['a', 'b'], id)
    const go = [say('user', 'go'), ...load()]
    const saved = create('a')
    expect(why([...awaken('a'), ...talk('x')])).toBeUndefined()
    expect(why([...awaken('a'), ...go, ...saved])).toBeUndefined()
    expect(why([...awaken('a'), ...go, ...add()])).toContain('not certain which agent')
    expect(why([...awaken('a'), ...go, say('assistant', 'no')])).toContain('no episode was saved')
    expect(why([...awaken('a'), say('user', 'save this'), ...saved])).toContain('no procedure')
    // A trim took the load of one that was recognised before.
    expect(why([...awaken('a'), say('user', 'save this'), ...saved], saved[0]!.toolUses[0]!.tool_use_id)).toBeUndefined()
    // A request of the mod's own is none of his.
    expect(why([...awaken('a'), say('user', 'The joro-context plugin sent a message:\n[joro-context] Checkpoint.'), ...saved])).toBeUndefined()
    expect(why([...awaken('a'), ...go, ...saved, say('assistant', 'ok'), say('user', 'again'), ...load(), ...add()])).toContain('not certain which agent')
  })
  test('an awakening after it is not older than it', async () => {
    expect(lastWrapUp([...awaken('a'), say('user', 'go'), ...load(), ...create('a'), say('assistant', 'ok'), ...awaken('a')], ['a'])?.before).toEqual([])
  })
})

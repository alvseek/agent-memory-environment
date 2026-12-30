import { expect, test } from 'claude-code/testing'
import type { Row } from './rule'
import { askForCheckpoint, LONG, pointerText, rawText, replyNumber, shortText, type Part, reasonOf } from './words'

const saved: Part = { from: '2026-12-24T08:00:00.000Z', to: '2026-12-25T09:30:00.000Z', episode: 'e-1' }
const raw: Part = { from: '2026-12-25T09:30:00.000Z', to: '2026-12-26T10:00:00.000Z', file: 'C:/x/part-1.md' }

test('every tenth message carries the recall instruction', async () => {
  for (let n = 1; n <= 30; n++) expect(replyNumber(n).includes('tenth reply')).toBe(n % 10 === 0)
})

test('the pointer names every checkpoint, what was removed, and a file only while it is not saved', async () => {
  const text = pointerText('s-9', [saved, raw, { ...raw, file: 'other', isForeign: true }], [{ key: 'k', name: 'C:/p/one.ts', isFile: true }], ['also write MELON'])
  expect(text).toContain('2026-12-24 08:00 to 2026-12-25 09:30 UTC: saved in Munnin episode e-1')
  expect(text).toContain('a checkpoint of session s-9')
  expect(text).toContain('- C:/p/one.ts')
  expect(text).toContain('its text is in C:/x/part-1.md')
  expect(pointerText('s-9', [saved], [], []).includes('its text is in')).toBe(false)
  expect(text).toContain('also write MELON')
  expect(text.includes('other')).toBe(false)
  expect(pointerText('s-9', [saved], [], []).includes('during the job')).toBe(false)
})

test('the request says who asks, what to save, where it goes on, and what to list', async () => {
  const fork = askForCheckpoint({ session: 's-9', episode: 'e-1', what: { before: 'Now the installer', awakenings: [] } })
  expect(fork).toContain('You are a background copy of this conversation')
  expect(fork).toContain('begins "Now the installer"')
  expect(fork).toContain('in episode e-1')
  expect(fork).toContain('get_memory("e-1", limit=1)')
  expect(fork).toContain('read_procedure("update-episodic"), read_resource("episodic-entry-template")')
  expect(fork).toContain('**Session**: s-9')
  expect(fork).toContain('**To file**:')
  expect(fork.includes('Reply number')).toBe(false)

  const here = askForCheckpoint({ reply: 7, session: 's-9', episode: undefined, what: { before: 'x', awakenings: ['awaken the coder', 'awaken two'] } })
  expect(here).toContain('Reply number (counted by joro-context): 7')
  expect(here.includes('background copy')).toBe(false)
  expect(here.includes('last checkpoint')).toBe(false)
  expect(here).toContain('leave those out')
  expect(here).toContain('They begin with: "awaken the coder"; "awaken two".')
  expect(fork.includes('later turns')).toBe(false)

  expect(fork).toContain('removed only after your save succeeds')
  const all = askForCheckpoint({ session: 's-9', episode: undefined, what: { awakenings: [] } })
  expect(all).toContain('up to now')
  expect(all).toContain('being removed there now')
  const files = askForCheckpoint({ session: 's-9', episode: undefined, what: [raw] })
  expect(files).toContain('- C:/x/part-1.md')
  expect(files).toContain('removed already')
  expect(files.includes('earlier conversation')).toBe(false)
  expect(askForCheckpoint({ session: 's-9', episode: undefined, what: [{ ...raw, isForeign: true }] })).toContain('earlier conversation of yours')
})

test('the raw file holds everything, the shortened copy cuts only tool text and says so', async () => {
  const long = 'a'.repeat(LONG * 3)
  const rows: Row[] = [
    { role: 'user', text: long, toolUses: [], handle: 'h1' },
    { role: 'assistant', text: 'reading', toolUses: [{ tool_use_id: '1', tool: 'Write', input: { content: long } }], handle: 'h2' },
    { role: 'user', text: '', toolUses: [], toolResults: [{ tool_use_id: '1', text: long, isError: true }], handle: 'h3' },
  ]
  const arrivals = [{ after: 'h3', text: 'typed meanwhile' }, { after: 'elsewhere', text: 'not here' }]
  const back = JSON.parse(rawText(rows, arrivals))
  expect(back.map((row: any) => row.text.length)).toEqual([long.length, 7, 0])
  expect(back[2].toolResults[0].text).toBe(long)
  expect(back[2].arrivedAfter).toEqual(['typed meanwhile'])
  const short = shortText(rows, arrivals)
  expect(short).toContain(long)
  expect(short.split('characters cut here').length - 1).toBe(2)
  expect(short).toContain('## Result (error)')
  expect(short).toContain('typed meanwhile')
  expect(short.includes('not here')).toBe(false)
})

test('an error stands in the log in its own words, short, and never with what a parser quotes', async () => {
  expect(reasonOf({ kind: 'throw', message: 'EBUSY:\n the file is held', budget: 5 })).toBe('EBUSY: the file is held')
  expect(reasonOf(new Error('x'.repeat(900))).length).toBe(300)
  expect(reasonOf({ kind: 'timeout', budget: 5 })).toBe('the mod ran out of time')
  expect(reasonOf({ kind: 'throw', message: 'JSON Parse error: Unexpected identifier "secret"', budget: 5 })).not.toContain('secret')
  expect(reasonOf(undefined)).toBe('undefined')
})

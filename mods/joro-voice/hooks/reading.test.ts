import { describe, expect, test } from 'claude-code/testing'
import { fromOldPage } from './old-page'
import { callOf, finished, fromRows, joined, shortened, stored, withDelivered, type Exchange } from './reading'

const at = (hour: number, minute: number) => new Date(2026, 11, 28, hour, minute).getTime()
const exchange = (n: number, reply = `Answer ${n}.`): Exchange => ({
  number: n, at: at(14, n), parts: [{ who: 'you', text: `Question ${n}`, ...(n % 2 === 0 && { isSpoken: true }) }, { who: 'claude', text: reply }],
})
const row = (role: 'user' | 'assistant', text: string, more = {}) => ({ role, text, toolUses: [], ...more })
/** What was said, one line for each part. */
const lines = (exchanges: readonly Exchange[]) => exchanges.flatMap(({ number, parts }) => parts.map(part => `${number} ${part.who === 'tools' ? part.calls.map(call => call.name).join() : part.text}`))

describe('what of a running reply can be read already', () => {
  test('is every paragraph that is finished', async () => {
    expect(finished('**Yes**, it do')).toBe('')
    expect(finished('One.\n')).toBe('')
    expect(finished('One.\n\n')).toBe('One.')
    expect(finished('One.\n\nTwo')).toBe('One.')
    expect(finished('One.\n  \nTwo\n\n| a |\n|---|\n| b')).toBe('One.\n  \nTwo')
  })
  test('is no half of a code block or a diagram', async () => {
    expect(finished('One.\n\n```mermaid\nflowchart LR\n\nA')).toBe('One.')
    expect(finished('One.\n\n````md\n```\n\nx\n```\n\ny')).toBe('One.')
    expect(finished('One.\n\n```js\na\n\nb\n```\n\nx')).toBe('One.\n\n```js\na\n\nb\n```')
    expect(finished('Use ```a``` here.\n\nx')).toBe('Use ```a``` here.')
  })
})

describe('a tool', () => {
  test('is shown with its command, or with all it was given, and never without end', async () => {
    expect(callOf('Bash', { command: 'ls', description: 'x' })).toEqual({ name: 'Bash', text: 'ls' })
    expect(callOf('Read', { file_path: 'a' }).text).toBe('{"file_path":"a"}')
    expect(callOf('x', undefined).text).toBe('{}')
    expect(shortened('x'.repeat(9000)).endsWith('characters more')).toBe(true)
    expect(callOf('x', { a: { api_key: 'K1' }, password: 'K2', user: 'me' }).text).toBe('{"a":{"api_key":"[hidden]"},"password":"[hidden]","user":"me"}')
  })
})

describe('messages delivered in the middle of a turn', () => {
  const delivery = (text: string) => `(no output)\n\n<system-reminder>\nThe user sent a new message while you were working:\n${text}\n\nThis is how Claude Code surfaces messages the user sends mid-turn. More.\n</system-reminder>`
  const rows = [row('user', 'Start.'), row('assistant', 'Working.'), row('assistant', 'All done.'), row('user', 'Thanks.'), row('assistant', 'Working.')]
  const text = (role: string, value: string) => ({ role, content: [{ type: 'text', text: value }] })
  test('are put back where they came in', async () => {
    const api = [text('user', 'Start.'), text('assistant', 'Working.'),
      { role: 'user', content: [{ type: 'tool_result', content: delivery('[spoken] Use the map.\n\nThe second one.') }] }, text('assistant', 'All done.'),
      text('user', 'Thanks.'), text('assistant', 'Working.'), { role: 'user', content: [{ type: 'tool_result', content: [{ type: 'text', text: delivery('Faster.') }] }] }]
    expect(withDelivered(rows as any, api as any).map(each => each.text)).toEqual(
      ['Start.', 'Working.', '[spoken] Use the map.\n\nThe second one.', 'All done.', 'Thanks.', 'Working.', 'Faster.'])
  })
  test('leave the rows alone when there are none, or when an older part was compacted away', async () => {
    expect(withDelivered(rows as any, [])).toEqual(rows)
    const late = [{ role: 'user', content: [{ type: 'tool_result', content: delivery('Faster.') }] }, text('assistant', 'Working.')]
    expect(withDelivered(rows as any, late as any).map(each => each.text)).toEqual(['Start.', 'Working.', 'All done.', 'Thanks.', 'Faster.', 'Working.'])
  })
})

describe('the conversation so far', () => {
  test('is taken from its rows, with the tools, without their results and what the client added', async () => {
    const rows = [
      row('user', '<system-reminder>\nx\n</system-reminder>\nHello <b>'), row('assistant', 'Let me look.'),
      row('assistant', '', { toolUses: [{ tool: 'Bash', input: { command: 'ls' } }] }),
      row('user', '', { toolResults: [{}] }), row('assistant', '', { toolUses: [{ tool: 'Read', input: {} }] }), row('assistant', ''), row('assistant', 'Done.'),
      row('user', '[spoken] Thanks.'), row('assistant', 'Welcome.'),
      row('user', '<task-notification>\nbuild\n</task-notification>'), row('assistant', 'The build is done.'),
      row('user', '[joro-context] An older part'),
    ]
    const found = fromRows(rows as any)
    expect(found).toEqual([
      { number: 1, parts: [{ who: 'you', text: 'Hello <b>' }, { who: 'claude', text: 'Let me look.' }, { who: 'tools', calls: [{ name: 'Bash', text: 'ls' }, { name: 'Read', text: '{}' }] }, { who: 'claude', text: 'Done.' }] },
      { number: 2, parts: [{ who: 'you', text: 'Thanks.', isSpoken: true }, { who: 'claude', text: 'Welcome.' }] },
      { number: 3, parts: [{ who: 'claude', text: 'The build is done.' }] },
    ])
  })
})

const asFile = (exchanges: readonly Exchange[]) => `talk(${JSON.stringify({ id: 'x', name: 'p', exchanges })})\n`
const rows = (...numbers: number[]) => fromRows(numbers.flatMap(n => [row('user', `Question ${n}`), row('assistant', n === 1 ? 'I am awake.' : `Answer ${n}.`)]) as any)
const old = [exchange(1, 'I am awake.'), exchange(2), exchange(3)]

describe('a talk that is stored', () => {
  test('is read back, and nothing in it is on its way any more', async () => {
    expect(stored(asFile(old))).toEqual(old)
    expect(stored('something else')).toEqual([])
    const open: Exchange[] = [{ number: 1, parts: [{ who: 'you', text: 'a', state: 'waiting' }, { who: 'you', text: 'b', state: 'unsent' }, { who: 'claude', text: 'c', state: 'running' }] }]
    expect(stored(asFile(open))[0]!.parts).toEqual([{ who: 'you', text: 'a' }, { who: 'you', text: 'b', state: 'unsent' }, { who: 'claude', text: 'c', state: 'cut' }])
  })
  test('keeps what a trim took from the conversation, and gets what came since', async () => {
    expect(lines(joined(old, rows(1, 3, 7, 8)))).toEqual( // 1 is the awakening; 2 was trimmed away
      ['1 Question 1', '1 I am awake.', '2 Question 2', '2 Answer 2.', '3 Question 3', '3 Answer 3.', '4 Question 7', '4 Answer 7.', '5 Question 8', '5 Answer 8.'])
  })
  test('is joined at the last of equal words', async () => {
    const same = (n: number, reply: string): Exchange => ({ number: n, at: at(14, n), parts: [{ who: 'you', text: 'Go on.' }, { who: 'claude', text: reply }] })
    const now = fromRows([row('user', 'Go on.'), row('assistant', 'B'), row('user', 'Go on.'), row('assistant', 'C')] as any)
    expect(lines(joined([same(1, 'A'), same(2, 'B'), same(3, 'C')], now)).filter(each => !each.includes('Go'))).toEqual(['1 A', '2 B', '3 C'])
  })
  test('gets the rest of a reply that was written while voice was off, and keeps its time', async () => {
    const now = fromRows([row('user', 'Question 3'), row('assistant', 'Answer 3.'), row('assistant', 'And more.')] as any)
    const both = joined(old, now)
    expect(lines(both).slice(-3)).toEqual(['3 Question 3', '3 Answer 3.', '3 And more.'])
    expect(both.at(-1)!.at).toBe(at(14, 3))
  })
  test('takes equal words with another answer for new ones', async () => {
    expect(joined(old, fromRows([row('user', 'Question 3'), row('assistant', 'Another answer.')] as any)).length).toBe(4)
  })
  test('loses nothing when both have nothing in common, or one is empty', async () => {
    expect(joined(old, rows(8, 9)).at(-1)!.number).toBe(5)
    expect(joined([], rows(8))).toEqual(rows(8))
    expect(joined(old, [])).toEqual(old)
  })
  test('an exchange with tools only is found again after a restart', async () => {
    const used = (...texts: string[]) => ({ number: 1, parts: [{ who: 'tools' as const, calls: texts.map(text => ({ name: 'Bash', text })) }] })
    const said = { number: 2, parts: [{ who: 'you' as const, text: 'Hi' }] }
    expect(joined([used('ls')], [used('ls')]).length).toBe(1)
    expect(joined([used('ls')], [used('ls'), said]).map(each => each.number)).toEqual([1, 2])
    expect(joined([used('ls')], [used('ls', 'pwd')])).toEqual([used('ls', 'pwd')])      // it went on while voice was off
    expect(joined([used('ls')], [used('git status')]).length).toBe(2)
  })
  test('a later exchange with the same words does not take the place of an older one', async () => {
    const go = (number: number, ...texts: string[]) => ({ number, parts: [{ who: 'you' as const, text: 'Go on.' }, ...texts.map(text => ({ who: 'claude' as const, text }))] })
    const replies = (each: { parts: any[] }[]) => each.map(({ parts }) => parts.slice(1).map(part => part.text).join('|'))
    expect(replies(joined([go(1, 'Done.')], [go(1, 'Done.'), go(2, 'Done.', 'And more.')]))).toEqual(['Done.', 'Done.|And more.'])
    expect(replies(joined([go(1, 'Done.')], [go(1, 'Done. And more.')]))).toEqual(['Done.', 'Done. And more.'])       // the older one was trimmed away
    expect(replies(joined([go(1, 'Done. And more.')], [go(1, 'Done.')]))).toEqual(['Done. And more.', 'Done.'])
    expect(replies(joined([go(1, 'Done.')], [go(1, 'Done.', 'And more.')]))).toEqual(['Done.|And more.'])            // the same one, answered further
  })
})

describe('a page from before, in Markdown', () => {
  const block = (n: number, rest: string, words = `Question ${n}`, line = '**You typed**') => `<div id="exchange-${n}">\n\n## ${n} · 14:0${n}\n\n${line}\n\n> ${words.replace(/\n/g, '\n> ')}\n\n${rest}\n\n</div>`
  const page = (...blocks: string[]) => `<style>x</style>\n<div id="talk" tabindex="0"><div id="exchanges">\n\n# p\n\n${blocks.join('')}</div></div>\n`
  test('is taken over whole, with its times', async () => {
    const text = page(block(1, 'I am awake.'), block(2, 'Second.\n\n```js\nopen\n```', 'Two\n\nlines &lt;div> <b>', '**You said**'), '<div id="exchange-3">\n\n## 3\n\nThe build is done.\n\n</div>')
    expect(fromOldPage(text)).toEqual([
      { number: 1, time: '14:01', parts: [{ who: 'you', text: 'Question 1' }, { who: 'claude', text: 'I am awake.' }] },
      { number: 2, time: '14:02', parts: [{ who: 'you', text: 'Two\n\nlines <div> <b>', isSpoken: true }, { who: 'claude', text: 'Second.\n\n```js\nopen\n```' }] },
      { number: 3, parts: [{ who: 'claude', text: 'The build is done.' }] },
    ])
    expect(fromOldPage('something else')).toEqual([])
  })
  test('is turned round when it was written with the newest at the top', async () => {
    for (const end of ['', '\nOlder exchanges are in the chat.\n']) {
      const before = `# p\n\n<div id="exchange-20"></div><div id="exchange-4"></div>${block(3, 'C')}${block(2, 'B')}${block(1, 'A')}\n${end}`
      expect(fromOldPage(before).map(each => each.number)).toEqual([1, 2, 3])
    }
  })
  test('is repaired where old replies had been put into its newest exchange, and only there', async () => {
    const damaged = page(block(1, 'I am awake.'), block(2, 'Answer 2.'), block(3, 'Answer 3.\n\nI am awake.\n\nAnswer 2.\n\nAnswer 3.'))
    expect(lines(fromOldPage(damaged)).at(-1)).toBe('3 Answer 3.')
    expect(lines(fromOldPage(page(block(1, 'Done.'), block(2, 'Done.\n\nDone.'), block(3, 'A\n\nB\n\nA')))).filter(each => !each.includes('Question'))).toEqual(['1 Done.', '2 Done.\n\nDone.', '3 A\n\nB\n\nA'])
  })
  test('goes on with what the client still has', async () => {
    const both = joined(fromOldPage(page(block(1, 'I am awake.'), block(2, 'Answer 2.'), block(3, 'Answer 3.'))), rows(1, 3, 7))
    expect(lines(both).slice(-3)).toEqual(['3 Answer 3.', '4 Question 7', '4 Answer 7.'])
    expect(both.map(each => each.time)).toEqual(['14:01', '14:02', '14:03', undefined])
  })
})

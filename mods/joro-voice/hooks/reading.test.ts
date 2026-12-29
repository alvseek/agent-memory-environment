import { describe, expect, test } from 'claude-code/testing'
import { MOST, closed, fromRows, joined, onPage, page, withDelivered, type Exchange } from './reading'

const at = (hour: number, minute: number) => new Date(2026, 11, 28, hour, minute).getTime()
const exchange = (n: number, reply = `Answer ${n}.`): Exchange => ({
  number: n, at: at(14, n), parts: [{ who: 'you', text: `Question ${n}`, isSpoken: n % 2 === 0 }, { who: 'claude', text: reply }],
})
const row = (role: 'user' | 'assistant', text: string, more = {}) => ({ role, text, toolUses: [], ...more })

describe('the page', () => {
  test('has the newest exchange at the bottom: his words, then the whole reply', async () => {
    const text = page('my-project', [exchange(1), exchange(2, 'Short.\n\n```mermaid\nflowchart TD\n  A --> B\n```\n\nLong.')])
    expect(text.indexOf('Question 2') < text.indexOf('Short.')).toBe(true)
    expect(text.indexOf('Answer 1.') < text.indexOf('Question 2')).toBe(true)
    expect(text).toContain('> Question 2')
    expect(text).toContain('\n```mermaid\nflowchart TD\n  A --> B\n```\n')
    expect(text).toContain('14:02')
    expect(text).toContain('You said')
    expect(text).toContain('You typed')
  })
  const upTo = (count: number) => page('p', Array.from({ length: count }, (_, n) => exchange(n + 1)))
  test('a new exchange changes nothing above it', async () => {
    const above = (text: string) => text.slice(0, text.lastIndexOf('</div></div>'))
    expect(upTo(4).startsWith(above(upTo(3)))).toBe(true)
  })
  test('scrolls in a box that begins at the bottom', async () => {
    expect(upTo(2)).toMatch(/^<style>.*#talk\{[^}]*column-reverse.*<\/style>\n<div id="talk" tabindex="0"><div id="exchanges">\n\n# p\n/)
    expect(upTo(2).endsWith('\n\n</div></div></div>\n')).toBe(true)
  })
  test('the oldest exchanges leave at the top, and the page says so', async () => {
    expect(upTo(MOST).includes('Older exchanges')).toBe(false)
    const long = upTo(250)
    expect(long).toContain('Question 151\n')
    expect(long.includes('Question 150\n')).toBe(false)
    expect(long.indexOf('Older exchanges are in the chat') < long.indexOf('Question 151')).toBe(true)
  })
  test('no blank stands between the blocks, or the preview would take them all apart', async () => {
    expect(/<\/div>\s+<div/.test(page('p', [exchange(1), exchange(2)]))).toBe(false)
  })
  test('what Claude did without being asked is named so', async () => {
    const text = page('p', [{ number: 1, at: at(9, 5), parts: [{ who: 'claude', text: 'The build is done.' }] }])
    expect(text).toContain('09:05')
    expect(text.includes('You ')).toBe(false)
  })
})

describe('words on their way', () => {
  const said = (state?: 'waiting' | 'unsent'): Exchange => ({ number: 2, at: at(14, 2), parts: [{ who: 'you', text: 'And this.', isSpoken: true, ...(state && { state }) }] })
  test('are marked while Claude has not got them, and when they never went', async () => {
    expect(page('p', [exchange(1), said('waiting')])).toContain('**You said** · waiting, not yet with Claude\n\n> And this.')
    expect(page('p', [exchange(1), said('unsent')])).toContain('**You said** · not sent\n')
    expect(page('p', [exchange(1), said()])).toContain('**You said**\n')
  })
  test('change nothing above them when they arrive', async () => {
    const above = (text: string) => text.slice(0, text.indexOf('<div id="exchange-2">'))
    expect(above(page('p', [exchange(1), said('waiting')]))).toBe(above(page('p', [exchange(1), said()])))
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

describe('a reply cannot spill into the next exchange', () => {
  test('an open code block or comment is closed', async () => {
    expect(closed('text\n```js\ncode')).toBe('text\n```js\ncode\n```')
    expect(closed('~~~~\n```\ncode')).toBe('~~~~\n```\ncode\n~~~~')
    expect(closed('- a\n  ```\n  code')).toBe('- a\n  ```\n  code\n  ```')
    expect(closed('```\na\n```\nb')).toBe('```\na\n```\nb')
    expect(closed('a <!-- b')).toBe('a <!-- b -->')
  })
  test('a block tag outside code is shown as text', async () => {
    expect(closed('</div> and `</div>`\n```\n</div>\n```')).toBe('&lt;/div> and `</div>`\n```\n</div>\n```')
  })
})

describe('the conversation so far', () => {
  test('is taken from its rows, without tool results and what the client added', async () => {
    const rows = [
      row('user', '<system-reminder>\nx\n</system-reminder>\nHello <b>'), row('assistant', 'Let me look.'),
      row('user', '', { toolResults: [{}] }), row('assistant', ''), row('assistant', 'Done.'),
      row('user', '[spoken] Thanks.'), row('assistant', 'Welcome.'),
      row('user', '<task-notification>\nbuild\n</task-notification>'), row('assistant', 'The build is done.'),
      row('user', '[joro-context] An older part'),
    ]
    const found = fromRows(rows as any)
    expect(found.map(each => each.parts.map(part => [part.who, part.text, part.isSpoken ?? false]))).toEqual([
      [['you', 'Hello <b>', false], ['claude', 'Let me look.', false], ['claude', 'Done.', false]],
      [['you', 'Thanks.', true], ['claude', 'Welcome.', false]],
      [['claude', 'The build is done.', false]],
    ])
    expect(found.map(each => each.number)).toEqual([1, 2, 3])
  })
})

describe('a page that is there already', () => {
  const old = [exchange(1, 'I am awake.'), exchange(2), exchange(3), exchange(4, 'Fourth.\n\n```js\nopen')]
  const rows = (...numbers: number[]) => fromRows(numbers.flatMap(n => [row('user', `Question ${n}`), row('assistant', n === 1 ? 'I am awake.' : `Answer ${n}.`)]) as any)
  const heads = (exchanges: readonly Exchange[]) => [...page('p', exchanges).matchAll(/^## (.*)$/gm)].map(found => found[1])

  test('is read back exactly as it was written', async () => {
    const text = page('p', old)
    expect(onPage(text).map(each => each.number)).toEqual([1, 2, 3, 4])
    expect(page('p', onPage(text))).toBe(text)
    expect(onPage('something else')).toEqual([])
    const long = page('p', Array.from({ length: 250 }, (_, n) => exchange(n + 1)))
    expect(onPage(long).map(each => each.number)).toEqual(Array.from({ length: MOST }, (_, n) => n + 151))
  })
  test('is turned round when it was written with the newest at the top', async () => {
    const block = (n: number) => /<div id="exchange-\d+">[\s\S]*?\n\n<\/div>/.exec(page('p', [exchange(n)]))![0]
    for (const end of ['', '\nOlder exchanges are in the chat.\n']) {
      const before = `# p\n\n<div id="exchange-20"></div><div id="exchange-4"></div>${block(3)}${block(2)}${block(1)}\n${end}`
      expect(page('p', onPage(before))).toBe(page('p', [exchange(1), exchange(2), exchange(3)]))
    }
  })
  test('keeps what a trim took from the conversation, and gets what came since', async () => {
    const both = joined(onPage(page('p', old.slice(0, 3))), rows(1, 3, 7, 8)) // 1 is the awakening; 2 was trimmed away
    expect(heads(both)).toEqual(['1 · 14:01', '2 · 14:02', '3 · 14:03', '4', '5'])
    const text = page('p', both)
    for (const each of ['Answer 2.', 'Answer 3.', 'Answer 7.', 'Answer 8.', 'I am awake.']) expect(text.split(each).length).toBe(2)
  })
  test('is repaired where old replies had been put into its newest exchange', async () => {
    const damaged = [...old.slice(0, 2), exchange(3, 'Answer 3.\n\nI am awake.\n\nAnswer 2.\n\nAnswer 3.')]
    const text = page('p', joined(onPage(page('p', damaged)), rows(1, 2, 3)))
    expect(text.split('I am awake.').length).toBe(2)
    expect(text.split('Answer 3.').length).toBe(2)
    expect(text).toContain('## 3 · 14:03')
  })
  test('is joined at the last of equal words', async () => {
    const same = (n: number, reply: string): Exchange => ({ number: n, at: at(14, n), parts: [{ who: 'you', text: 'Go on.' }, { who: 'claude', text: reply }] })
    const now = fromRows([row('user', 'Go on.'), row('assistant', 'B'), row('user', 'Go on.'), row('assistant', 'C')] as any)
    expect(page('p', joined(onPage(page('p', [same(1, 'A'), same(2, 'B'), same(3, 'C')])), now)).match(/^[ABC]$/gm)).toEqual(['A', 'B', 'C'])
  })
  test('is not taken for damaged when a reply only repeats itself', async () => {
    const text = page('p', [exchange(1, 'Done.'), exchange(2, 'Done.\n\nDone.'), exchange(3, 'A\n\nB\n\nA')])
    expect(page('p', onPage(text))).toBe(text)
  })
  test('gets the rest of a reply that was written while voice was off', async () => {
    const now = fromRows([row('user', 'Question 3'), row('assistant', 'Answer 3.'), row('assistant', 'And more.')] as any)
    const text = page('p', joined(onPage(page('p', old.slice(0, 3))), now))
    expect(text).toContain('## 3 · 14:03')
    expect(text.split('And more.').length).toBe(2)
    expect(text.split('Answer 3.').length).toBe(2)
  })
  test('takes equal words with another answer for new ones', async () => {
    const now = fromRows([row('user', 'Question 3'), row('assistant', 'Another answer.')] as any)
    expect(heads(joined(onPage(page('p', old.slice(0, 3))), now)).length).toBe(4)
  })
  test('loses nothing when both have nothing in common, or one is empty', async () => {
    expect(heads(joined(onPage(page('p', old)), rows(8, 9))).at(-1)).toBe('6')
    expect(joined([], rows(8))).toEqual(rows(8))
    expect(heads(joined(onPage(page('p', old)), [])).length).toBe(4)
  })
})

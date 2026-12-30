// The conversation as one Markdown page, newest exchange at the bottom. No side effects.
//
// The page is read in VS Code's Markdown preview while it changes. The preview
// opens a file at its top and never scrolls when the file changes, and scripts
// are not allowed in it, but styles are. So the page scrolls in a box of its
// own that is laid out from the bottom: it begins there, stays there while text
// is added, and keeps what is on the screen in place when one has scrolled up.
// The preview changes only what is different, and finds each exchange again by
// its id, if no blank stands between two blocks.

export type Part = {
  who: 'you' | 'claude'
  text: string
  isSpoken?: boolean
  /** His words on their way: they wait for a running step, or came back. Absent once they are in the conversation. */
  state?: 'waiting' | 'unsent'
}
/** What he said, and everything until he says something else, also in the middle of a turn. */
export type Exchange = {
  number: number
  at?: number
  parts: Part[]
  /** The time as it stands on an earlier page. */
  time?: string
  /** The whole exchange as it stands on an earlier page; `parts` is empty then. */
  written?: string
}

type Row = { role: 'user' | 'assistant'; text: string; toolResults?: readonly unknown[] }

/** How many exchanges the page holds. */
export const MOST = 100

const SPOKEN = /^\[spoken\]\s*/
const REMINDER = /<system-reminder>[\s\S]*?<\/system-reminder>\s*/g
/** Rows in his name that he did not write. */
const NOT_HIS = /^(<(task-notification|command-|local-command|bash-|user-)|\[joro-context\]|The \S+ plugin sent a message:|\[Request interrupted|This session is being continued)/

/** His words without what the client and this mod put around them, or undefined when they are not his. */
export function his(text: string): Part | undefined {
  const own = text.replace(REMINDER, '').trim()
  if (own === '' || NOT_HIS.test(own)) return undefined
  return { who: 'you', text: own.replace(SPOKEN, ''), ...(SPOKEN.test(own) && { isSpoken: true }) }
}

type ApiBlock = { type: string; text?: string; content?: string | readonly ApiBlock[] }
type ApiRow = { role: 'user' | 'assistant'; content: string | readonly ApiBlock[] }

/** How the client hands the model a message that came in the middle of a turn (Claude Code 2.1.357). */
const DELIVERED = /The user sent a new message while you were working:\n([\s\S]*?)\n\nThis is how Claude Code/g

const textOf = (content: ApiRow['content']): string =>
  typeof content === 'string' ? content : content.map(block => block.text ?? (block.content === undefined ? '' : textOf(block.content))).join('\n')

/**
 * The rows with the messages that came in the middle of a turn. The rows leave
 * them out; the API form has them, but only since the last compaction. Each
 * goes before the text that Claude wrote next.
 */
export function withDelivered(rows: readonly Row[], api: readonly ApiRow[]): Row[] {
  const result = [...rows]
  let end = result.length
  let next: string | undefined
  // From the end, because an equal text may stand in an older part as well.
  for (const { role, content } of [...api].reverse()) {
    const text = textOf(content)
    if (role === 'assistant') {
      if (text.trim() === '') continue
      const place = result.slice(0, end).findLastIndex(row => row.role === 'assistant' && row.text.trim() === text.trim())
      if (place >= 0) end = place
      next = text
      continue
    }
    const found = [...text.matchAll(DELIVERED)].map(([, words]): Row => ({ role: 'user', text: words! }))
    result.splice(next === undefined ? result.length : end, 0, ...found)
  }
  return result
}

/** The exchanges of a conversation from its rows. The rows carry no time. */
export function fromRows(rows: readonly Row[]): Exchange[] {
  const found: Part[][] = []
  for (const row of rows) {
    if (row.role === 'user') {
      if (row.toolResults && row.toolResults.length > 0) continue
      const part = his(row.text)
      found.push(part ? [part] : [])
    } else if (row.text.trim() !== '') {
      if (found.length === 0) found.push([])
      found.at(-1)!.push({ who: 'claude', text: row.text.trim() })
    }
  }
  return found.filter(parts => parts.length > 0).map((parts, index) => ({ number: index + 1, parts }))
}

/** The text with everything closed that would run on into the next block. */
export function closed(text: string): string {
  let fence: { indent: string; mark: string } | undefined
  let isComment = false
  const lines = text.split('\n').map(line => {
    const found = /^(\s*)(`{3,}|~{3,})(.*)$/.exec(line)
    if (fence) {
      if (found && found[2]![0] === fence.mark[0] && found[2]!.length >= fence.mark.length && found[3]!.trim() === '') fence = undefined
      return line
    }
    if (found && !(found[2]![0] === '`' && found[3]!.includes('`'))) {
      fence = { indent: found[1]!, mark: found[2]! }
      return line
    }
    // Every second piece between backticks is code.
    return line.split(/(`+[^`]*`+)/).map((piece, index) => {
      if (index % 2 === 1) return piece
      if (piece.lastIndexOf('<!--') > piece.lastIndexOf('-->')) isComment = true
      else if (piece.includes('-->')) isComment = false
      return piece.replace(/<(?=\/?(div|script|style|textarea|pre|title)\b)/gi, '&lt;')
    }).join('')
  })
  if (fence) lines.push(fence.indent + fence.mark)
  return lines.join('\n') + (isComment ? ' -->' : '')
}

const two = (value: number) => String(value).padStart(2, '0')

function time(at: number | undefined): string {
  if (at === undefined) return ''
  const when = new Date(at)
  return `${two(when.getHours())}:${two(when.getMinutes())}`
}

const quoted = (text: string) => text.split('\n').map(line => `> ${line}`.trimEnd()).join('\n')

const STATE = { waiting: ' · waiting, not yet with Claude', unsent: ' · not sent', in: '' }

function exchangeText({ number, at, parts, time: known, written }: Exchange): string {
  if (written !== undefined) return written
  const head = [`${number}`, known ?? time(at)].filter(each => each !== '').join(' · ')
  const body = parts.map(part =>
    part.who === 'you' ? `**You ${part.isSpoken ? 'said' : 'typed'}**${STATE[part.state ?? 'in']}\n\n${quoted(closed(part.text))}` : closed(part.text))
  return [`## ${head}`, ...body].join('\n\n')
}

// ---- a page from before ---------------------------------------------------------------
//
// A new process of the client can read back only what lies after the last trim.
// The page on disk has more, so it is gone on with, not written over.

// Until 2026-12-29 the newest stood at the top; such a page is read as well.

const BLOCK = /<div id="exchange-(\d+)">\n\n([\s\S]*?)\n\n<\/div>(?=<div id="exchange-\d+">|<\/div><\/div>\n$|\n(?:\nOlder exchanges are in the chat\.\n)?$)/g

/** An exchange as text, taken apart: its heading, his words with the line above them, and the rest. */
function taken(text: string): { head: string; his: string; rest: string } {
  const [, head, his, rest] = /^(## .*)\n\n(?:(\*\*You .*\n\n>.*(?:\n>.*)*)(?:\n\n|$))?([\s\S]*)$/.exec(text) ?? []
  return { head: head ?? '', his: his ?? '', rest: rest ?? '' }
}

/**
 * Takes out what version 0.1.0 put into the newest exchange at a trim: the
 * replies that were kept, once more. They end with the exchange's own reply, and
 * before it stand whole earlier replies in their order; nothing else is touched.
 */
function repaired(text: string, earlier: readonly string[]): string {
  const { rest } = taken(text)
  for (let cut = rest.indexOf('\n\n'); cut >= 0 && 2 * cut < rest.length; cut = rest.indexOf('\n\n', cut + 1)) {
    const own = rest.slice(0, cut)
    if (!rest.endsWith(`\n\n${own}`)) continue
    let kept = rest.slice(cut + 2, rest.length - own.length)
    if (kept === '') continue
    for (const each of earlier) if (each !== '' && kept.startsWith(`${each}\n\n`)) kept = kept.slice(each.length + 2)
    if (kept === '') return text.slice(0, text.length - rest.length) + own
  }
  return text
}

/** The exchanges of a page that this module wrote, oldest first. */
export function onPage(text: string): Exchange[] {
  const earlier: string[] = []
  const blocks = [...text.matchAll(BLOCK)].map(([, number, block]) => ({ number: Number(number), block: block! }))
  return blocks.sort((one, other) => one.number - other.number).map(({ number, block }) => {
    const written = repaired(block, earlier)
    earlier.push(taken(written).rest)
    return { number, parts: [], written }
  })
}

/** Goes on with the exchanges of an earlier page: what is newer in the conversation comes after them. */
export function joined(earlier: readonly Exchange[], now: readonly Exchange[]): Exchange[] {
  if (earlier.length === 0) return [...now]
  const texts = now.map(each => taken(exchangeText(each)))
  const quote = (his: string) => his.slice(his.indexOf('\n>'))
  const isSame = (old: ReturnType<typeof taken>, one: ReturnType<typeof taken>) =>
    quote(old.his) === quote(one.his) && (old.his !== '' || old.rest !== '') && (old.rest.startsWith(one.rest) || one.rest.startsWith(old.rest))
  const result = [...earlier]
  let from = 0
  for (let index = earlier.length - 1; index >= 0; index--) {
    const old = taken(exchangeText(earlier[index]!))
    const place = texts.findLastIndex(one => isSame(old, one))
    if (place < 0) continue
    from = place + 1
    // It may have been answered further while voice was off.
    if (texts[place]!.rest.length > old.rest.length) {
      result[index] = { ...now[place]!, number: earlier[index]!.number, time: old.head.split(' · ')[1] ?? '' }
    }
    break
  }
  const last = earlier.at(-1)!.number
  return [...result, ...now.slice(from).map((each, index) => ({ ...each, number: last + 1 + index }))]
}

/**
 * `column-reverse` is what begins at the bottom; its only child keeps the usual order inside.
 * At the end nothing may be held in place, or the page would stop following: with a display scaled
 * to 175%, the end can lie half a pixel lower than where the box begins.
 */
const STYLE = '<style>html,body,.markdown-body{height:100%;overflow:hidden}body{padding:0!important}'
  + '#talk{height:100vh;box-sizing:border-box;padding:0 26px;overflow-y:auto;display:flex;flex-direction:column-reverse;outline:none;container-type:scroll-state}'
  + '#exchanges{flex:none;width:100%;margin-bottom:auto}'
  + '@container not scroll-state(scrollable:bottom){#exchanges{overflow-anchor:none}}</style>'

/** The whole page. The exchanges come oldest first, with numbers that rise by one. */
export function page(title: string, exchanges: readonly Exchange[]): string {
  const shown = exchanges.slice(-MOST)
  const blocks = shown.map(each => `<div id="exchange-${each.number}">\n\n${exchangeText(each)}\n\n</div>`)
  const older = exchanges.length > shown.length ? 'Older exchanges are in the chat.\n\n' : ''
  // With `tabindex`, the arrow and page keys scroll it after a click.
  return `${STYLE}\n<div id="talk" tabindex="0"><div id="exchanges">\n\n# ${title}\n\n${older}${blocks.join('')}</div></div>\n`
}

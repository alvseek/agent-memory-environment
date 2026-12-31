// The conversation as he reads it: exchanges, oldest first. No side effects.
//
// speech/pages.py keeps them in a file and tells the open page what is new; page/talk.js draws them.

/** A tool that Claude used, with the command or whatever else it was given. */
export type Call = { name: string; text: string }
export type Part =
  | {
    who: 'you' | 'claude'
    text: string
    isSpoken?: boolean
    /**
     * His words on their way: they wait for a running step, or came back. Claude's, while it still writes, or when it was
     * stopped before the end. Absent once they are in the conversation as they stand.
     */
    state?: 'waiting' | 'unsent' | 'running' | 'cut'
  }
  | { who: 'tools'; calls: Call[] }
export type Words = Extract<Part, { text: string }>
/** What he said, and everything until he says something else, also in the middle of a turn. */
export type Exchange = {
  /** Rises by one from the first of the conversation. */
  number: number
  at?: number
  /** The time as it stood on a page from before, instead of `at`. */
  time?: string
  parts: Part[]
}

type Row = { role: 'user' | 'assistant'; text: string; toolResults?: readonly unknown[]; toolUses?: readonly { tool: string; input: unknown }[] }

/** How many exchanges are kept. */
export const MOST = 200
const CALL_MOST = 2000

const SPOKEN = /^\[spoken\]\s*/
const REMINDER = /<system-reminder>[\s\S]*?<\/system-reminder>\s*/g
/** Rows in his name that he did not write. */
const NOT_HIS = /^(<(task-notification|command-|local-command|bash-|user-)|\[joro-context\]|The \S+ plugin sent a message:|\[Request interrupted|This session is being continued)/

/** His words without what the client and this mod put around them, or undefined when they are not his. */
export function his(text: string): Words | undefined {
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

/** As in joro-context: values with such a name are never shown. */
const SECRET = /passw|passphrase|secret|token|api[-_ ]?key|private[-_ ]?key|credential|authorization|cookie/i

/** What a tool was given: the command if there is one, or all of it. */
export function callOf(name: string, input: unknown): Call {
  const { command } = (input ?? {}) as { command?: unknown }
  const hide = (key: string, value: unknown) => (typeof value === 'string' && SECRET.test(key) ? '[hidden]' : value)
  return { name, text: typeof command === 'string' ? command : JSON.stringify(input ?? {}, hide) }
}

/** Only after credentials are masked, because half of one is not recognized. */
export const shortened = (masked: string, length = masked.length) =>
  masked.length > CALL_MOST ? `${masked.slice(0, CALL_MOST)} … and ${length - CALL_MOST} characters more` : masked

/** The exchanges of a conversation from its rows. The rows carry no time. */
export function fromRows(rows: readonly Row[]): Exchange[] {
  const found: Part[][] = []
  for (const row of rows) {
    if (row.role === 'user') {
      if (row.toolResults && row.toolResults.length > 0) continue
      const part = his(row.text)
      found.push(part ? [part] : [])
      continue
    }
    if (found.length === 0) found.push([])
    const parts = found.at(-1)!
    if (row.text.trim() !== '') parts.push({ who: 'claude', text: row.text.trim() })
    const calls = (row.toolUses ?? []).map(({ tool, input }) => callOf(tool, input))
    const last = parts.at(-1)
    if (calls.length > 0 && last?.who === 'tools') last.calls.push(...calls)
    else if (calls.length > 0) parts.push({ who: 'tools', calls })
  }
  return found.filter(parts => parts.length > 0).map((parts, index) => ({ number: index + 1, parts }))
}

/**
 * What of a reply that is still being written can be read already: everything
 * before the last empty line that does not stand in a code block.
 */
export function finished(text: string): string {
  let fence: string | undefined
  let end = 0
  let at = 0
  for (const line of text.split('\n').slice(0, -1)) { // the last one may go on
    const mark = /^\s*(`{3,}|~{3,})(.*)$/.exec(line)
    if (fence === undefined) {
      if (mark && !(mark[1]![0] === '`' && mark[2]!.includes('`'))) fence = mark[1]
      else if (line.trim() === '') end = at
    } else if (mark && mark[1]![0] === fence[0] && mark[1]!.length >= fence.length && mark[2]!.trim() === '') {
      fence = undefined
    }
    at += line.length + 1
  }
  return text.slice(0, end).trim()
}

// ---- a talk that is stored ----------------------------------------------------------------
//
// A new process of the client can read back only what lies after the last trim.
// The file has more, so it is gone on with, not written over.

/** The exchanges of a file that speech/pages.py wrote, or none when it is something else. */
export function stored(text: string): Exchange[] {
  const found = /^talk\(([\s\S]*)\)\s*$/.exec(text)?.[1]
  if (found === undefined) return []
  const { exchanges } = JSON.parse(found) as { exchanges: Exchange[] }
  // Voice ended meanwhile, so nothing is on its way any more.
  for (const { parts } of exchanges) for (const part of parts) {
    if (part.who === 'tools') continue
    if (part.state === 'running') part.state = 'cut'
    if (part.state === 'waiting') delete part.state
  }
  return exchanges
}

/** Goes on with the exchanges that are stored: what is newer in the conversation comes after them. */
export function joined(earlier: readonly Exchange[], now: readonly Exchange[]): Exchange[] {
  if (earlier.length === 0) return [...now]
  const texts = ({ parts }: Exchange) => {
    const of = (who: string) => parts.flatMap(part => (part.who === who && part.who !== 'tools' ? [part.text] : [])).join('\n\n').replace(/[ \t]+$/gm, '').trim()
    const used = parts.flatMap(part => (part.who === 'tools' ? part.calls.map(({ name, text }) => `${name}: ${text}`) : [])).join('\n\n')
    return { his: of('you'), rest: of('claude') || used }
  }
  const newer = now.map(texts)
  type Texts = ReturnType<typeof texts>
  // One of them can have more, but only whole parts more: "Done. And that." is another answer than "Done."
  const goesOn = (one: string, other: string) => one === '' || other.startsWith(`${one}\n\n`)
  const isEqual = (old: Texts, one: Texts) => old.his === one.his && old.rest === one.rest
  const isSame = (old: Texts, one: Texts) => old.his === one.his && old.his + old.rest !== '' && old.his + one.rest !== '' && (goesOn(old.rest, one.rest) || goesOn(one.rest, old.rest))
  const result = [...earlier]
  let from = 0
  for (let index = earlier.length - 1; index >= 0; index--) {
    const old = texts(earlier[index]!)
    const exact = newer.findLastIndex(one => isEqual(old, one))
    const place = exact < 0 ? newer.findLastIndex(one => isSame(old, one)) : exact
    if (place < 0) continue
    from = place + 1
    // It may have been answered further while voice was off.
    if (newer[place]!.rest.length > old.rest.length) result[index] = { ...earlier[index]!, parts: now[place]!.parts }
    break
  }
  const last = earlier.at(-1)!.number
  return [...result, ...now.slice(from).map((each, index) => ({ ...each, number: last + 1 + index }))]
}

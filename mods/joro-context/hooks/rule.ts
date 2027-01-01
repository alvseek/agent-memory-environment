import type { SessionMessage } from 'claude-code'

// When may a conversation be trimmed, and where?
//
// Measured on Claude Code 2.1.357: a conversation is a list of rows. A tool call
// is an assistant row and its result a later user row; if only one of them is
// kept, the client silently drops the other. A message typed while a job runs is
// not a row at all, so it cannot be found here (register.ts records it).

export type Row = Pick<SessionMessage, 'role' | 'text' | 'toolUses' | 'toolResults' | 'handle'>

/** Percentage of the window that a trim leaves, unless config.json says otherwise. When to trim is Claude's own setting; see the README. */
export const KEEP = 30
/**
 * How far a conversation may grow while a procedure saves its memory, which needs to see all of it.
 * Counted as Claude Code counts its own level: from the window without a reserve.
 */
export const WAIT_UNTIL = 80
const RESERVE = 20_000
/** Why such a trim is refused. */
export const WAITING = 'waits, because a procedure is saving the memory of this conversation'
export const MARK = '[joro-context]'
/** How a request to save begins. */
export const CHECKPOINT = `${MARK} Checkpoint`
/** Ends an awakening that a trim wrote anew; see renew.ts. What follows in the same turn is not protected. */
export const AWAKENED_AGAIN = `${MARK} Awakened again.`
const MUNNIN = 'mcp__munnin__awaken'
// An agent can awaken in several calls: Munnin gives it its memories, Hermod the coding half.
const AWAKENINGS = [MUNNIN, 'mcp__hermod__awaken_coder']

// Rows that the client writes for a typed command. In an editor it puts a note of the open file before them.
const COMMAND_ROW = /^\s*(?:<(ide_\w+)>[\s\S]*?<\/\1>\s*)*<(?:command-|local-command-)/
// A command that the agent answers names its message first, one that the client answers itself its name. The text that
// the agent got for it is a row that a mod is not given. (So for 385 commands in transcripts up to 2.1.357.)
const ANSWERED_COMMAND = /^\s*(?:<(ide_\w+)>[\s\S]*?<\/\1>\s*)*<command-message>/
const INTERRUPTED = /^\s*\[Request interrupted/
// What the client writes as the assistant when a request failed for good.
const FAILED = /^\s*(([^\n]{1,100} · )?API Error|You've hit your [^\n]*limit)/
// Turns that something other than the user began.
const NOT_USER = /^\s*(<task-notification|The \S+ plugin sent a message:)/

// How a procedure is loaded: from a server, as a skill, or as a command that the client writes down.
const LOADER = /^(mcp__.+__read_procedure|Skill)$/
const LOADED_COMMAND = /<command-name>\/?([^<\s]+)( \(MCP\))?<\/command-name>/
const NOT_SERVED = /^\s*\{\s*"served"\s*:\s*false/
const WRAP_UP = /(^|[:_])(project-)?wrap-up$/
/** The procedures that save the memory of a conversation. */
const SAVES_MEMORY = /(^|[:_])((project-)?wrap-up|update-(project-)?memory)$/
const COMMAND = /<command-name>/
const EPISODE_SAVES = ['mcp__munnin__create_episode', 'mcp__munnin__prepend_episode_entry']

// Where the client says a message of the user's came from.
const FROM_USER = new Set(['composer', 'bridge', 'sdk', 'unclassified'])

/**
 * Whether this session may save memories. Einherjar tells its workers what kind
 * they are: only one that was asked as an agent saves. Others may awaken an
 * agent to know its rules, and would write into a memory that is not theirs.
 */
export const maySave = (worker: string | undefined): boolean => !worker || worker === 'ask'

/** Whether the user wrote or said this message. A plugin such as joro-voice passes on spoken words as the user's. */
export const isFromUser = (origin: { kind: string; asUser?: boolean }): boolean =>
  FROM_USER.has(origin.kind) || origin.asUser === true

export const isResult = (row: Row) => (row.toolResults?.length ?? 0) > 0
export const isPointer = (row: Row | undefined) => row?.role === 'user' && row.text.startsWith(MARK)

export const isByUser = (row: Row) => !NOT_USER.test(row.text) && !isPointer(row)

/** Whether a command begins a turn by itself, because its text is not there to do it. */
const beginsTurn = (row: Row, next: Row | undefined) =>
  ANSWERED_COMMAND.test(row.text) &&
  !(next?.role === 'user' && !isResult(next) && !INTERRUPTED.test(next.text) && !COMMAND_ROW.test(next.text) && isByUser(next))

/** Where each turn begins: a plain user row that arrives while no tool call is being worked on, or a command. */
export function turnStarts(rows: readonly Row[]): number[] {
  const starts: number[] = []
  let working = false
  rows.forEach((row, index) => {
    if (row.role === 'assistant') working = row.toolUses.length > 0
    else if (INTERRUPTED.test(row.text) || COMMAND_ROW.test(row.text)) {
      working = false
      if (beginsTurn(row, rows[index + 1])) starts.push(index)
    }
    else if (isResult(row)) working = true
    else if (!working) starts.push(index)
  })
  return starts
}

/** The first row of the turn that begins at `start`: commands right before it count with it, unless they began one. */
function headOf(rows: readonly Row[], starts: readonly number[], start: number): number {
  let head = start
  while (COMMAND_ROW.test(rows[head - 1]?.text ?? '') && !starts.includes(head - 1)) head--
  return head
}

/** Every call of one of these tools that succeeded, and the row it stands on. */
function succeeded(rows: readonly Row[], tools: readonly string[] | RegExp) {
  const failed = new Set(rows.flatMap(row => (row.toolResults ?? []).filter(r => r.isError).map(r => r.tool_use_id)))
  return rows.flatMap((row, index) =>
    row.toolUses
      .filter(use => (tools instanceof RegExp ? tools.test(use.tool) : tools.includes(use.tool)) && !use.isError && use.text !== undefined && !failed.has(use.tool_use_id))
      .map(use => ({ index, use })))
}

/** Munnin's awakenings that succeeded; without one there is nowhere to save. */
export const awakenings = (rows: readonly Row[]) => succeeded(rows, [MUNNIN])

const domainOf = (use: Row['toolUses'][number]) => String(use.input.domain)

/** What the user wrote while a job ran, and the row that it hangs on. */
type Arrival = { after: string; text: string }

const letters = (text: string) => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')

/**
 * Whose conversation this is. Its own agent is the one that Munnin awakened first; others belong to it when the
 * user's own words brought them. Any other awakening is a reading of another agent's memory: ordinary text.
 * `unsure` are those that stay because that cannot be told; `joined` the ones that belonged to it at an earlier trim.
 * Without it, an earlier trim may have taken the words that asked for one.
 */
export function agentsOf(rows: readonly Row[], arrivals: readonly Arrival[] = [], joined?: readonly string[]): { mine: string[]; unsure: string[] } {
  const first = awakenings(rows)[0]
  if (!first) return { mine: [], unsure: [] }
  const own = domainOf(first.use)
  const [mine, unsure] = [new Set([own, ...(joined ?? [])]), new Set<string>()]
  const withMunnin = new Set(awakenings(rows).map(({ use }) => domainOf(use)))
  const calls = succeeded(rows, AWAKENINGS)
  const starts = turnStarts(rows)
  const places = new Map(rows.map((row, index) => [row.handle, index]))

  /** What he had said when this call was made, and whether a trim took something that belonged to it. */
  const saidBefore = (index: number) => {
    const words: string[] = []
    let isCut = joined === undefined && rows.slice(0, index).some(isPointer)
    for (let n = starts.findLastIndex(start => start <= index); n >= 0; n--) {
      const start = starts[n]!
      if (isPointer(rows[start])) { isCut = true; break }
      const isHis = isByUser(rows[start]!)
      if (isHis) words.push(rows[start]!.text)
      words.push(...rows.slice(headOf(rows, starts, start), start).map(row => row.text))
      const end = Math.min(starts[n + 1] ?? rows.length, index)
      words.push(...arrivals.filter(({ after, text }) => {
        const at = places.get(after) ?? -1
        return at >= start && at < end && isByUser({ role: 'user', text, toolUses: [] })
      }).map(each => each.text))
      // "Continue", or the answer to a question, goes on with what he said before; so does a turn that he did not begin.
      const before = rows.slice(starts[n - 1] ?? 0, start).findLast(row => !COMMAND_ROW.test(row.text))
      const isDone = before?.role === 'assistant' && before.toolUses.length === 0 && !FAILED.test(before.text) && !/\?[\s*_`"')\]]*$/.test(before.text)
      if (isHis && isDone) break
    }
    return { text: words.join('\n'), isCut }
  }

  for (const { index, use } of calls) {
    const domain = domainOf(use)
    if (mine.has(domain)) continue
    const { text, isCut } = saidBefore(index)
    const [said, isAwaken] = [letters(text), /awak|wake up/i.test(text)]
    const isNamed = said.includes(letters(domain))
    // "the architect" for software-architect, unless the own agent has that word in its name too.
    const isHinted = isNamed || domain.split(/[^\p{L}\p{N}]+/u).some(part => part.length > 3 && !letters(own).includes(letters(part)) && said.includes(letters(part)))
    const isForOwn = said.includes(letters(own))
    if (isAwaken && isNamed) mine.add(domain)
    else if (isAwaken ? isHinted || !isForOwn : (withMunnin.has(domain) && isHinted) || (isCut && !isNamed)) unsure.add(domain)
  }
  for (const domain of mine) unsure.delete(domain)
  return { mine: [...mine, ...unsure], unsure: [...unsure] }
}

/**
 * The rows that hold nothing but such readings of other agents, calls and results. Claude Code 2.1.357 gives every
 * call and every result a row of its own. Should several share one, a reading that shares it with anything else stays.
 */
function readings(rows: readonly Row[], mine: readonly string[]): Set<number> {
  const ids = new Set(succeeded(rows, AWAKENINGS).filter(({ use }) => !mine.includes(domainOf(use))).map(({ use }) => use.tool_use_id))
  const held = rows.flatMap((row, index) => {
    const own = [...row.toolUses, ...(row.toolResults ?? [])].map(each => each.tool_use_id)
    return own.some(id => ids.has(id)) ? [{ index, own, hasText: row.text.trim() !== '' }] : []
  })
  // What stays on one row keeps its other half, and all that shares a row with that.
  for (let before = -1; before !== ids.size;) {
    before = ids.size
    for (const { own, hasText } of held) if (hasText || own.some(id => !ids.has(id))) own.forEach(id => ids.delete(id))
  }
  return new Set(held.filter(({ own }) => own.every(id => ids.has(id))).map(({ index }) => index))
}

type Turn = { start: number; from: number; to: number }

/**
 * The turns that awakened an agent, wherever they stand. When one did not end
 * normally, the user's next turn continues it and counts as well, until one does.
 */
export function awakeningTurns(rows: readonly Row[], mine: readonly string[] = agentsOf(rows).mine): Turn[] {
  const calls = succeeded(rows, AWAKENINGS).filter(({ use }) => mine.includes(domainOf(use))).map(call => call.index)
  const starts = turnStarts(rows)
  const found: Turn[] = []
  let isUnfinished = false
  starts.forEach((start, n) => {
    const next = starts[n + 1] ?? rows.length
    const marked = rows.findIndex((row, index) => index > start && index < next && row.role === 'assistant' && row.text === AWAKENED_AGAIN)
    const to = marked < 0 ? next : marked + 1
    const awakens = calls.some(index => index >= start && index < to)
    if (!awakens && !(isUnfinished && isByUser(rows[start]!))) return
    found.push({ start, from: headOf(rows, starts, start), to })
    const last = rows.slice(start, to).findLast(row => !COMMAND_ROW.test(row.text))
    isUnfinished = last?.role !== 'assistant' || last.toolUses.length > 0 || FAILED.test(last.text)
  })
  return found
}

/** The rows of those turns: they are never trimmed. */
function protectedRows(rows: readonly Row[], mine: readonly string[]): Set<number> {
  const stay = new Set<number>()
  const others = readings(rows, mine)
  for (const { from, to } of awakeningTurns(rows, mine)) {
    for (let index = from; index < to; index++) if (!isPointer(rows[index]) && !others.has(index)) stay.add(index)
  }
  return stay
}

/**
 * Where the first part that may go begins: after the turn of Munnin's first
 * awakening and what follows it directly and is protected too. Undefined when
 * no awakening succeeded.
 */
export function openingEnd(rows: readonly Row[], mine: readonly string[] = agentsOf(rows).mine): number | undefined {
  const [first] = awakenings(rows)
  if (!first) return undefined
  const stay = protectedRows(rows, mine)
  // When it is not known where its turn began, it ends where the next one begins.
  let end = awakeningTurns(rows, mine).find(turn => first.index < turn.to)?.to ?? turnStarts(rows).find(start => start > first.index) ?? rows.length
  while (stay.has(end)) end++
  return end
}

/** How the awakening turns between two rows begin, for telling the agent which ones stay. */
export const awakeningsWithin = (rows: readonly Row[], from: number, to: number, mine: readonly string[] = agentsOf(rows).mine): string[] =>
  awakeningTurns(rows, mine)
    .filter(turn => turn.start >= from && turn.start < to)
    .map(turn => beginning(rows[turn.start]!))

/** The first words of a message, on one line. */
const beginning = (row: Row): string => row.text.trim().replace(/\s+/g, ' ').slice(0, 120)

/** Names a row so that an agent that sees the conversation finds it. */
export function landmark(rows: readonly Row[], index: number): string {
  const name = (row: Row) => {
    if (row.text.trim()) return `${row.role === 'user' ? "the user's message" : 'your message'} that begins "${beginning(row)}"`
    return `your call of ${row.toolUses.map(use => `${use.tool} with ${JSON.stringify(use.input ?? {}).slice(0, 160)}`).join(' and ')}`
  }
  const own = name(rows[index]!)
  const earlier = rows.slice(0, index).filter(row => name(row) === own).length
  return earlier === 0 ? own : `${own} (number ${earlier + 1} of those that begin so)`
}

/** How long a row is, in characters. */
export const length = (row: Row) =>
  row.text.length +
  row.toolUses.reduce((sum, use) => sum + JSON.stringify(use.input ?? {}).length, 0) +
  (row.toolResults ?? []).reduce((sum, result) => sum + result.text.length, 0)

/** A guess at the size of these rows in tokens, for when the client has not measured it: about three characters each. */
export const guessed = (rows: readonly Row[]): number => Math.round(rows.reduce((sum, row) => sum + length(row), 0) / 3)

/** Cuts that would separate a tool call from its result. */
export function splitting(rows: readonly Row[]): Set<number> {
  const calls = new Map<string, number>()
  const bad = new Set<number>()
  rows.forEach((row, index) => {
    for (const use of row.toolUses) calls.set(use.tool_use_id, index)
    for (const result of row.toolResults ?? []) {
      const call = calls.get(result.tool_use_id)
      if (call !== undefined) for (let cut = call + 1; cut <= index; cut++) bad.add(cut)
    }
  })
  return bad
}

/** The rows on which a procedure of such a name was loaded. */
function loadedAt(rows: readonly Row[], names: RegExp): number[] {
  const calls = succeeded(rows, LOADER)
    .filter(({ use }) => names.test(String(use.input?.name ?? use.input?.skill ?? '')) && !NOT_SERVED.test(use.text ?? ''))
    .map(call => call.index)
  const commands = rows.flatMap((row, index) =>
    row.role === 'user' && COMMAND_ROW.test(row.text) && names.test(LOADED_COMMAND.exec(row.text)?.[1] ?? '') ? [index] : [])
  return [...calls, ...commands]
}

/** Whether a turn ended with a question to the user before it had saved anything. */
function asksFirst(turn: readonly Row[]): boolean {
  const last = turn.findLast(row => !COMMAND_ROW.test(row.text))
  return last?.role === 'assistant' && last.toolUses.length === 0 &&
    /\?[\s*_`"')\]]*$/.test(last.text) && succeeded(turn, EPISODE_SAVES).length === 0
}

/**
 * Whether the running turn saves the memory of the conversation: such a procedure was loaded in it, or in the
 * user's turn before, which then asked the user something, and so on back. `request` are the rows that began the turn.
 * That a procedure was loaded only to read it cannot be told.
 */
export function isSavingMemory(rows: readonly Row[], request: readonly string[]): boolean {
  const loaded = loadedAt(rows, SAVES_MEMORY)
  if (loaded.length === 0) return false
  const starts = turnStarts(rows)
  const noted = rows.findIndex(row => row.handle !== undefined && request.includes(row.handle))
  let start = noted >= 0 ? noted : starts.at(-1) ?? 0
  for (let end = rows.length; ; ) {
    const from = headOf(rows, starts, start)
    if (loaded.some(index => index >= from && index < end)) return true
    const before = starts.findLast(index => index < from)
    if (before === undefined) return false
    const turn = rows.slice(before, from)
    // A turn that a background task or a plugin began is no answer of the user's, so the question still stands.
    if (isByUser(rows[before]!) ? !asksFirst(turn) : succeeded(turn, EPISODE_SAVES).length > 0) return false
    end = from
    start = before
  }
}

export type WrapUp = {
  /** The call of its last save. */
  id: string
  episode: string
  /** Who saved. */
  agent: string
  /** The calls that awakened this agent before that; none when it awakened again since. */
  before: string[]
  /** The row of that call, and the row of its result. */
  call: number
  row: number
}

/** The episodes that the conversation saved, those of them that belong to a wrap-up, and where procedures were loaded that save the memory. */
function savesIn(rows: readonly Row[]) {
  const starts = turnStarts(rows)
  // A turn in which the mod itself asked the conversation to save is no part of a wrap-up.
  const isAsked = (index: number) => rows[starts.findLast(start => start <= index) ?? 0]!.text.includes(CHECKPOINT)
  const all = succeeded(rows, EPISODE_SAVES).filter(save => !isAsked(save.index))
  const loads = loadedAt(rows, SAVES_MEMORY)
  // Saved in the turn that loaded it, or in one that went on with it after a question.
  const ofWrapUps = loads.flatMap(loaded => {
    const isCommand = rows[loaded]!.role === 'user'
    let turn = isCommand ? starts.findIndex(start => start >= loaded) : starts.findLastIndex(start => start <= loaded)
    if (turn < 0) return []
    for (; turn + 1 < starts.length; turn++) {
      const text = rows.slice(starts[turn], starts[turn + 1])
      if (isByUser(rows[starts[turn]!]!) ? !asksFirst(text) : !text[0]!.text.includes(CHECKPOINT) && succeeded(text, EPISODE_SAVES).length > 0) break
    }
    const end = starts[turn + 1] ?? rows.length
    return all.filter(save => save.index > loaded && save.index < end)
  }).sort((a, b) => a.index - b.index)
  return { all, ofWrapUps, loads }
}

/** The last save of a wrap-up. Its answer may stand in a file. */
export const lastSave = (rows: readonly Row[]) => savesIn(rows).ofWrapUps.at(-1)?.use

/**
 * The last time that a procedure saved the memory of the conversation. Undefined
 * as well when it is not certain which of the conversation's agents saved.
 * `whole` is the answer to that save, when the client put it into a file.
 */
export function lastWrapUp(rows: readonly Row[], agents: readonly string[] = agentsOf(rows).mine, whole?: string): WrapUp | undefined {
  const last = savesIn(rows).ofWrapUps.at(-1)
  if (!last) return undefined
  const { use, index } = last
  const answer = whole ?? use.text ?? ''
  // Munnin's answer names the episode and its agent at the start. A quote in the text of the episode has a backslash.
  const named = use.input.agent_id ?? /(?<!\\)"agent_id"\s*:\s*"([^"\\]+)"/.exec(answer)?.[1]
  const agent = named === undefined && agents.length === 1 ? agents[0] : agents.find(each => each === named)
  const row = placeOf(rows, use.tool_use_id)?.row
  const episode = /"uuid"\s*:\s*"([0-9a-f-]{32,36})"/i.exec(answer)?.[1] ?? use.input.uuid
  if (agent === undefined || row === undefined || typeof episode !== 'string') return undefined
  const calls = awakeningsOf(rows, agent)
  const before = calls.some(call => call.index > index) ? [] : calls.map(({ use }) => use.tool_use_id)
  return { id: use.tool_use_id, episode, agent, before, call: index, row }
}

/** Why what looks like a wrap-up is not taken for one, for the log. `known` is the save of the last one that was. */
export function notRecognised(rows: readonly Row[], agents: readonly string[], known?: string, whole?: string): string | undefined {
  const { all, ofWrapUps, loads } = savesIn(rows)
  const last = all.at(-1)
  if (last?.use.tool_use_id === known && last) return undefined
  if (!last) return loads.length > 0 ? 'a procedure that saves the memory was loaded, but no episode was saved' : undefined
  if (ofWrapUps.at(-1) !== last) return 'an episode was saved, but no procedure that saves the memory was loaded for it'
  return lastWrapUp(rows, agents, whole) ? undefined : 'it is not certain which agent saved the episode'
}

/** Where a call and its result stand; undefined when one of them is gone. */
export function placeOf(rows: readonly Row[], id: string): Pick<WrapUp, 'call' | 'row'> | undefined {
  const call = rows.findIndex(each => each.toolUses.some(use => use.tool_use_id === id))
  const row = rows.findIndex(each => (each.toolResults ?? []).some(result => result.tool_use_id === id))
  return call < 0 || row < 0 ? undefined : { call, row }
}

export const isAwakening = (use: Row['toolUses'][number]) => AWAKENINGS.includes(use.tool)

/** The calls that awakened this agent, both halves. */
export const awakeningsOf = (rows: readonly Row[], agent: string) =>
  succeeded(rows, AWAKENINGS).filter(({ use }) => String(use.input.domain) === agent)

/** Whether the agent has only the awakening from before its wrap-up. */
export const isOutdated = (rows: readonly Row[], wrapUp: Pick<WrapUp, 'agent' | 'before'>): boolean => {
  const calls = awakeningsOf(rows, wrapUp.agent)
  return calls.length > 0 && calls.every(({ use }) => wrapUp.before.includes(use.tool_use_id))
}

/** Whether a conversation of this size may still wait with its trim. */
export const mayWait = (tokens: number, window: number, until: number): boolean => tokens < ((window - RESERVE) * until) / 100

/**
 * Whether the conversation has just been wrapped up: the wrap-up was loaded, an
 * episode was saved after that, and nothing has come from the user since.
 */
export function isWrappedUp(rows: readonly Row[]): boolean {
  const began = Math.max(-1, ...loadedAt(rows, WRAP_UP))
  if (began < 0) return false
  const saved = succeeded(rows, EPISODE_SAVES).find(call => call.index > began)?.index
  if (saved === undefined) return false
  return !turnStarts(rows).some(index => index > saved && isByUser(rows[index]!)) &&
    !rows.some((row, index) => index > saved && row.role === 'user' && COMMAND_ROW.test(row.text) && COMMAND.test(row.text))
}

export type Facts = {
  /** Percentage of the window that a trim aims to leave. */
  keep: number
  /** Measured by the client for the last request, or guessed. */
  tokens: number
  window: number
  /** The part of `tokens` that is not conversation: system prompt, tools, memory files. */
  fixed: number
  /** Handles of the rows that hold the request being worked on now. */
  request: readonly string[]
  /** The user typed /compact. Below the size to keep, that still trims half of the conversation. */
  isTyped?: boolean
  /** The agents whose awakenings stay; without it, told from the rows. */
  mine?: readonly string[]
}

export type Cut = {
  /** First row of the part that goes. */
  from: number
  /** First row that stays after it. */
  to: number
  /** Rows between the two that stay anyway: later awakenings and the request being worked on now. */
  kept: number[]
  /** Rows before `from` that go too: readings of other agents in the turn of the awakening. */
  early?: number[]
}

/** Rows that stay wherever a cut falls: the awakenings, the request being worked on, and the user's last message. */
function staying(rows: readonly Row[], request: readonly string[], mine: readonly string[]): Set<number> {
  const stay = protectedRows(rows, mine)
  rows.forEach((row, index) => {
    if (row.handle !== undefined && request.includes(row.handle)) stay.add(index)
  })
  const last = turnStarts(rows).findLast(index => isByUser(rows[index]!))
  if (last !== undefined) stay.add(last)
  return stay
}

/** The cut that takes out the same rows as an earlier one; undefined when none of them is there any more. */
export function cutAgain(rows: readonly Row[], gone: readonly string[], mine: readonly string[] = agentsOf(rows).mine): Cut | undefined {
  const goes = new Set(gone)
  const isGone = (row: Row) => row.handle !== undefined && goes.has(row.handle)
  const from = openingEnd(rows, mine)
  if (from === undefined) return undefined
  const to = Math.max(rows.findLastIndex(isGone) + 1, from)
  // Of the awakening itself nothing goes here, also when that trim had renewed it.
  const early = [...readings(rows, mine)].filter(index => index < from && isGone(rows[index]!))
  if (to === from && early.length === 0) return undefined
  const kept = rows.flatMap((row, index) => (index >= from && index < to && !isGone(row) && !isPointer(row) ? [index] : []))
  return { from, to, kept, ...(early.length > 0 && { early }) }
}

/**
 * The least share of what a trim aims for that it has to take out. Less is no help: every trim has all that stays
 * written to the prompt cache again, Claude asks for the next one a few steps later, and after the third such trim in a
 * row it ends the turn. A refused one costs no tokens, and more can go with every step of the job. Where the window is
 * nearly full there is no time to wait for that, so less will do.
 */
export const leastShare = (tokens: number, window: number): number => (mayWait(tokens, window, 95) ? 0.25 : 0.05)
export const TOO_LITTLE = 'too little could go'

export type Choice = Cut | { why: 'not awakened' | 'small enough' | 'no safe cut' | typeof TOO_LITTLE }

/** How many tokens a trim aims to take out. Undefined when the conversation is small enough. */
export function excessOf({ tokens, window, keep, fixed, isTyped }: Facts): number | undefined {
  const excess = tokens - (window * keep) / 100
  if (excess > 0) return excess
  return isTyped ? Math.max(tokens - fixed, 0) / 2 : undefined
}

/** Chooses the cut that leaves the conversation nearest to the target size. */
export function chooseCut(rows: readonly Row[], facts: Facts): Choice {
  const mine = facts.mine ?? agentsOf(rows).mine
  const from = openingEnd(rows, mine)
  if (from === undefined) return { why: 'not awakened' }
  const excess = excessOf(facts)
  if (excess === undefined) return { why: 'small enough' }

  const first = isPointer(rows[from]) ? from + 1 : from
  const bad = splitting(rows)
  // Where a turn of the user's begins, and between two steps of a job; never between a message and its answer.
  const starts = new Set(turnStarts(rows))
  const allowed = new Set([...starts].filter(index => isByUser(rows[index]!)))
  rows.forEach((row, index) => {
    if (row.role === 'assistant' && rows[index - 1]?.role === 'user' && !starts.has(index - 1)) allowed.add(index)
  })

  // The client measures the whole; each row's share of it follows its length.
  const total = rows.reduce((sum, row) => sum + length(row), 0)
  const perCharacter = Math.max(facts.tokens - facts.fixed, 0) / Math.max(total, 1)
  const stay = staying(rows, facts.request, mine)
  const others = [...readings(rows, mine)].filter(index => index < from)
  const early = others.length > 0 && { early: others }
  const kept: number[] = []
  let removed = others.reduce((sum, index) => sum + length(rows[index]!), 0)
  let best: { cut: Cut; distance: number } | undefined
  for (let index = first; index < rows.length; index++) {
    const goes = index - first - kept.length
    if (goes > 0 && allowed.has(index) && !bad.has(index)) {
      const distance = Math.abs(removed * perCharacter - excess)
      if (best === undefined || distance < best.distance) best = { cut: { from, to: index, kept: [...kept], ...early }, distance }
    }
    if (stay.has(index)) kept.push(index)
    else removed += length(rows[index]!)
  }
  // With nothing after the awakening, such a reading is not old yet.
  return best?.cut ?? (early && from < rows.length ? { from, to: from, kept: [], ...early } : { why: 'no safe cut' })
}

/** The rows that go, without an older pointer: it holds nothing of its own. */
export const cutRows = <R extends Row>(rows: readonly R[], cut: Cut): R[] =>
  rows.filter((row, index) => (index >= cut.from && index < cut.to ? !cut.kept.includes(index) && !isPointer(row) : cut.early?.includes(index)))

/** Which request to the conversation itself to save this is: the number of its reply. Undefined when it is none. */
export const saveNumber = (text: string): number | undefined => {
  const number = text.includes(CHECKPOINT) ? /\(counted by joro-context\): (\d+)/.exec(text)?.[1] : undefined
  return number === undefined ? undefined : Number(number)
}

/**
 * These rows without the turns in which the conversation itself did nothing but
 * save. Such a turn reads a part back from its file, and that part is saved then.
 * `onlySaved` are their numbers; any other such turn may hold more, and stays.
 */
export function withoutSaves<R extends Row>(rows: readonly Row[], some: readonly R[], onlySaved: readonly number[]): R[] {
  const starts = turnStarts(rows)
  const saving = new Set(starts.flatMap((start, n) =>
    (onlySaved.includes(saveNumber(rows[start]!.text) ?? -1) ? rows.slice(start, starts[n + 1] ?? rows.length) : [])))
  return some.filter(row => !saving.has(row))
}

export const trimmed = <R extends Row>(rows: readonly R[], cut: Cut, pointer: R): R[] =>
  [...rows.slice(0, cut.from).filter((_, index) => !cut.early?.includes(index)), pointer, ...cut.kept.map(index => rows[index]!), ...rows.slice(cut.to)]

import type { SessionMessage } from 'claude-code'

// When may a conversation be trimmed, and where?
//
// Measured on Claude Code 2.1.357: a conversation is a list of rows. A tool call
// is an assistant row and its result a later user row; if only one of them is
// kept, the client silently drops the other. A message typed while a job runs is
// not a row at all, so it cannot be found here (register.ts records it).

export type Row = Pick<SessionMessage, 'role' | 'text' | 'toolUses' | 'toolResults' | 'handle'>

export type Limits = {
  /** Percentage of the window at which a finished reply leads to a checkpoint. */
  trimAt: number
  /** Percentage of the window that a trim aims to leave. */
  keep: number
}

export const LIMITS: Limits = { trimAt: 70, keep: 50 }
export const MARK = '[joro-context]'
const MUNNIN = 'mcp__munnin__awaken'
// An agent can awaken in several calls: Munnin gives it its memories, Hermod the coding half.
const AWAKENINGS = [MUNNIN, 'mcp__hermod__awaken_coder']

// Rows the client writes as the user, which begin no turn of their own.
const COMMAND_ROW = /^\s*(<command-|<local-command-)/
const INTERRUPTED = /^\s*\[Request interrupted/
// What the client writes as the assistant when a request failed for good.
const FAILED = /^\s*(([^\n]{1,100} · )?API Error|You've hit your [^\n]*limit)/
// Turns that something other than the user began.
const NOT_USER = /^\s*(<task-notification|The \S+ plugin sent a message:)/

// How a wrap-up is loaded: from a server, as a skill, or as a command that the client writes down.
const LOADERS = ['mcp__hermod__read_procedure', 'mcp__munnin__read_procedure', 'Skill']
const WRAP_UP = /(^|[:_])(project-)?wrap-up$/
const WRAP_UP_COMMAND = /<command-name>\/?(\S*[:_])?(project-)?wrap-up<\/command-name>/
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

const isResult = (row: Row) => (row.toolResults?.length ?? 0) > 0
export const isPointer = (row: Row | undefined) => row?.role === 'user' && row.text.startsWith(MARK)

const isByUser = (row: Row) => !NOT_USER.test(row.text) && !isPointer(row)

/** Where each turn begins: a plain user row that arrives while no tool call is being worked on. */
export function turnStarts(rows: readonly Row[]): number[] {
  const starts: number[] = []
  let working = false
  rows.forEach((row, index) => {
    if (row.role === 'assistant') working = row.toolUses.length > 0
    else if (INTERRUPTED.test(row.text) || COMMAND_ROW.test(row.text)) working = false
    else if (isResult(row)) working = true
    else if (!working) starts.push(index)
  })
  return starts
}

/** Every call of one of these tools that succeeded, and the row it stands on. */
function succeeded(rows: readonly Row[], tools: readonly string[]) {
  const failed = new Set(rows.flatMap(row => (row.toolResults ?? []).filter(r => r.isError).map(r => r.tool_use_id)))
  return rows.flatMap((row, index) =>
    row.toolUses
      .filter(use => tools.includes(use.tool) && !use.isError && use.text !== undefined && !failed.has(use.tool_use_id))
      .map(use => ({ index, use })))
}

/** Munnin's awakenings that succeeded; without one there is nowhere to save. */
export const awakenings = (rows: readonly Row[]) => succeeded(rows, [MUNNIN])

type Turn = { start: number; from: number; to: number }

/**
 * The turns that awakened an agent, wherever they stand. When one did not end
 * normally, the user's next turn continues it and counts as well, until one does.
 */
function awakeningTurns(rows: readonly Row[]): Turn[] {
  const calls = succeeded(rows, AWAKENINGS).map(call => call.index)
  const starts = turnStarts(rows)
  const found: Turn[] = []
  let isUnfinished = false
  starts.forEach((start, n) => {
    const to = starts[n + 1] ?? rows.length
    const awakens = calls.some(index => index >= start && index < to)
    if (!awakens && !(isUnfinished && isByUser(rows[start]!))) return
    let from = start
    while (COMMAND_ROW.test(rows[from - 1]?.text ?? '')) from--
    found.push({ start, from, to })
    const last = rows.slice(start, to).findLast(row => !COMMAND_ROW.test(row.text))
    isUnfinished = last?.role !== 'assistant' || last.toolUses.length > 0 || FAILED.test(last.text)
  })
  return found
}

/** The rows of those turns: they are never trimmed. */
function protectedRows(rows: readonly Row[]): Set<number> {
  const stay = new Set<number>()
  for (const { from, to } of awakeningTurns(rows)) {
    for (let index = from; index < to; index++) if (!isPointer(rows[index])) stay.add(index)
  }
  return stay
}

/**
 * Where the first part that may go begins: after the turn of Munnin's first
 * awakening and what follows it directly and is protected too. Undefined when
 * no awakening succeeded.
 */
export function openingEnd(rows: readonly Row[]): number | undefined {
  const [first] = awakenings(rows)
  if (!first) return undefined
  const stay = protectedRows(rows)
  let end = turnStarts(rows).find(index => index > first.index) ?? rows.length
  while (stay.has(end)) end++
  return end
}

/** How the awakening turns between two rows begin, for telling the agent which ones stay. */
export const awakeningsWithin = (rows: readonly Row[], from: number, to: number): string[] =>
  awakeningTurns(rows)
    .filter(turn => turn.start >= from && turn.start < to)
    .map(turn => beginning(rows[turn.start]!))

/** The first words of a message, on one line. */
export const beginning = (row: Row): string => row.text.trim().replace(/\s+/g, ' ').slice(0, 120)

const length = (row: Row) =>
  row.text.length +
  row.toolUses.reduce((sum, use) => sum + JSON.stringify(use.input ?? {}).length, 0) +
  (row.toolResults ?? []).reduce((sum, result) => sum + result.text.length, 0)

/** Cuts that would separate a tool call from its result. */
function splitting(rows: readonly Row[]): Set<number> {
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

/**
 * Whether the conversation has just been wrapped up: the wrap-up was loaded, an
 * episode was saved after that, and nothing has come from the user since.
 */
export function isWrappedUp(rows: readonly Row[]): boolean {
  const loaded = succeeded(rows, LOADERS)
    .filter(({ use }) => WRAP_UP.test(String(use.input?.name ?? use.input?.skill ?? '')))
    .map(call => call.index)
  const command = rows.findLastIndex(row => row.role === 'user' && COMMAND_ROW.test(row.text) && WRAP_UP_COMMAND.test(row.text))
  const began = Math.max(command, ...loaded)
  if (began < 0) return false
  const saved = succeeded(rows, EPISODE_SAVES).find(call => call.index > began)?.index
  if (saved === undefined) return false
  return !turnStarts(rows).some(index => index > saved && isByUser(rows[index]!)) &&
    !rows.some((row, index) => index > saved && row.role === 'user' && COMMAND_ROW.test(row.text) && COMMAND.test(row.text))
}

export type Facts = {
  limits: Limits
  /** Measured by the client for the last request. */
  tokens: number
  window: number
  /** The part of `tokens` that is not conversation: system prompt, tools, memory files. */
  fixed: number
  /** True when a job is running, which also allows a cut between two of its steps. */
  midJob: boolean
  /** Handles of the rows that hold the request being worked on now. */
  request: readonly string[]
  /** The user typed /compact. Below the size to keep, that still trims half of the conversation. */
  isTyped?: boolean
}

export type Cut = {
  /** First row of the part that goes. */
  from: number
  /** First row that stays after it. */
  to: number
  /** Rows between the two that stay anyway: later awakenings and the request being worked on now. */
  kept: number[]
}

/** Rows that stay wherever a cut falls. */
function staying(rows: readonly Row[], request: readonly string[]): Set<number> {
  const stay = protectedRows(rows)
  rows.forEach((row, index) => {
    if (row.handle !== undefined && request.includes(row.handle)) stay.add(index)
  })
  return stay
}

/** The cut that ends before a given row; undefined when nothing would go. */
export function cutAt(rows: readonly Row[], to: number): Cut | undefined {
  const from = openingEnd(rows)
  if (from === undefined || to <= from) return undefined
  const cut = { from, to, kept: [...staying(rows, [])].filter(index => index >= from && index < to).sort((a, b) => a - b) }
  return cutRows(rows, cut).length > 0 ? cut : undefined
}

export type Choice = Cut | { why: 'not awakened' | 'small enough' | 'no safe cut' }

/** Chooses the cut that leaves the conversation nearest to the target size. */
export function chooseCut(rows: readonly Row[], facts: Facts): Choice {
  const from = openingEnd(rows)
  if (from === undefined) return { why: 'not awakened' }
  let excess = facts.tokens - (facts.window * facts.limits.keep) / 100
  if (excess <= 0) {
    if (!facts.isTyped) return { why: 'small enough' }
    excess = Math.max(facts.tokens - facts.fixed, 0) / 2
  }

  const first = isPointer(rows[from]) ? from + 1 : from
  const bad = splitting(rows)
  const allowed = new Set(turnStarts(rows).filter(index => isByUser(rows[index]!)))
  if (facts.midJob) {
    rows.forEach((row, index) => {
      if (row.role === 'assistant' && rows[index - 1]?.role === 'user') allowed.add(index)
    })
  }

  // The client measures the whole; each row's share of it follows its length.
  const total = rows.reduce((sum, row) => sum + length(row), 0)
  const perCharacter = Math.max(facts.tokens - facts.fixed, 0) / Math.max(total, 1)
  const stay = staying(rows, facts.midJob ? facts.request : [])
  const kept: number[] = []
  let removed = 0
  let best: { cut: Cut; distance: number } | undefined
  for (let index = first; index < rows.length; index++) {
    const goes = index - first - kept.length
    if (goes > 0 && allowed.has(index) && !bad.has(index)) {
      const distance = Math.abs(removed * perCharacter - excess)
      if (best === undefined || distance < best.distance) best = { cut: { from, to: index, kept: [...kept] }, distance }
    }
    if (stay.has(index)) kept.push(index)
    else removed += length(rows[index]!)
  }
  return best?.cut ?? { why: 'no safe cut' }
}

/** The rows that go, without an older pointer: it holds nothing of its own. */
export const cutRows = <R extends Row>(rows: readonly R[], cut: Cut): R[] =>
  rows.slice(cut.from, cut.to).filter((row, index) => !cut.kept.includes(cut.from + index) && !isPointer(row))

export const trimmed = <R extends Row>(rows: readonly R[], cut: Cut, pointer: R): R[] =>
  [...rows.slice(0, cut.from), pointer, ...cut.kept.map(index => rows[index]!), ...rows.slice(cut.to)]

export type Moment = {
  limits: Limits
  tokens: number
  window: number
  /** `turn.complete`'s reason. */
  reason: string
  /** A part was cut in the middle of a job and is not in Munnin yet. */
  hasRawPart: boolean
  /** A checkpoint was already asked for and the user has not written since. */
  hasAsked: boolean
}

/** Whether a finished reply should be followed by a checkpoint. */
export const shouldSave = (m: Moment): boolean =>
  m.reason === 'answer' && !m.hasAsked && (m.hasRawPart || m.tokens >= (m.window * m.limits.trimAt) / 100)

import { savedAnswer } from './allow'
import { AWAKENED_AGAIN, agentsOf, awakeningsOf, awakeningTurns, isAwakening, isByUser, isPointer, isResult, placeOf, splitting, type Row, type WrapUp } from './rule'
import { sameInput } from './sources'

// After a wrap-up the awakening is out of date: which rows of it go, and what
// takes their place? register.ts asks the servers; nothing here has side effects.

export type Call = { tool: string; input: Record<string, unknown> }

type Group = {
  /** The rows that go, and those that the user wrote, which stay. */
  gone: number[]
  first: number[]
  later: number[]
  calls: Call[]
}

export type Renewal = {
  groups: Group[]
  /** Every different call that awakened the agent, in order. */
  calls: Call[]
  /** Files that the client had put an answer of the old awakening into. */
  files: string[]
}

const MADE = 'toolu_joro'
/** Whether a trim wrote an awakening of these rows. */
export const isRenewed = (rows: readonly Row[]) => rows.some(row => row.toolUses.some(use => use.tool_use_id.startsWith(MADE)))

/**
 * What a fresh awakening of the agent that wrapped up replaces. Undefined when
 * there is nothing old, or when another agent awakened in the same turn.
 */
export function renewalOf(rows: readonly Row[], wrapUp: Pick<WrapUp, 'id' | 'agent' | 'before'>, mine: readonly string[] = agentsOf(rows).mine): Renewal | undefined {
  const old = awakeningsOf(rows, wrapUp.agent)
  if (old.length === 0 || old.some(({ use }) => !wrapUp.before.includes(use.tool_use_id))) return undefined
  // Only what the wrap-up saved may go, and no call without its result.
  const bad = splitting(rows)
  let end = (placeOf(rows, wrapUp.id)?.row ?? rows.length - 1) + 1
  while (bad.has(end)) end--

  const groups: Group[] = []
  const seen = new Set<string>()
  let isMine = false
  for (const turn of awakeningTurns(rows, mine)) {
    const awakens = rows.slice(turn.start, turn.to).flatMap(row => row.toolUses.filter(use => isAwakening(use) && mine.includes(String(use.input.domain))))
    const own = old.filter(({ index }) => index >= turn.start && index < turn.to)
    // A turn that awakens nobody continues the one before it.
    if (awakens.length > 0) isMine = own.length > 0
    if (!isMine || turn.start >= end) continue
    if (awakens.some(use => String(use.input.domain) !== wrapUp.agent)) return undefined
    const all = Array.from({ length: Math.min(turn.to, end) - turn.from }, (_, n) => turn.from + n)
    const isMade = isRenewed(rows.slice(turn.start, turn.to))
    const isHis = (index: number) => index <= turn.start || (isMade && rows[index]!.role === 'user' && !isResult(rows[index]!))
    const gone = all.filter(index => !isHis(index))
    if (own.length === 0) {
      const group = groups.at(-1)!
      group.gone.push(...gone)
      group.later.push(turn.start)
      if (turn.from < turn.start) group.gone.push(...all.filter(index => index < turn.start))
      continue
    }
    const calls = own.map(({ use }) => ({ tool: use.tool, input: use.input })).filter(call => {
      const key = `${call.tool} ${sameInput(call.input)}`
      return !seen.has(key) && seen.add(key)
    })
    groups.push({ gone, first: all.filter(index => index <= turn.start), later: all.filter(index => index > turn.start && isHis(index)), calls })
  }
  const files = old.flatMap(({ use }) => savedAnswer(use.text ?? '') ?? [])
  return { groups, calls: groups.flatMap(group => group.calls), files }
}

/** The rows with fresh answers where the old awakening stood, and without the note of an earlier trim. `arrived` tells what the user wrote during a row. */
export function renewed<R extends Row>(rows: readonly R[], renewal: Renewal, answers: readonly string[], arrived: (row: R) => readonly string[], stamp: number): R[] {
  const make = (row: Row) => row as R // the client builds a row without a handle from its text and tool blocks
  const say = (role: Row['role'], text: string) => make({ role, text, toolUses: [] })
  const moved = new Set(renewal.groups.flatMap(({ gone, first, later }) => [...gone, ...first, ...later]))
  const at = new Map<number, R[]>()
  let count = 0
  for (const { gone, first, later, calls } of renewal.groups) {
    const ids = calls.map(() => count++)
    at.set(first[0]!, [
      ...first.map(index => rows[index]!),
      ...calls.flatMap(({ tool, input }, n) => {
        const [id, text] = [`${MADE}${stamp}n${ids[n]}`, answers[ids[n]!]!]
        return [make({ role: 'assistant', text: '', toolUses: [{ tool_use_id: id, tool, input, text }] }),
          make({ role: 'user', text: '', toolUses: [], toolResults: [{ tool_use_id: id, text, isError: false }] })]
      }),
      ...later.map(index => rows[index]!),
      ...gone.flatMap(index => arrived(rows[index]!)).map(text => say('user', text)),
      ...(calls.length > 0 ? [say('assistant', AWAKENED_AGAIN)] : []),
    ])
  }
  return rows.flatMap((row, index) => at.get(index) ?? (moved.has(index) || isPointer(row) ? [] : [row]))
}

/** Whether what arrived during a job came from the user, and not from a background task or a plugin. */
export const isHisText = (text: string) => isByUser({ role: 'user', text, toolUses: [] })

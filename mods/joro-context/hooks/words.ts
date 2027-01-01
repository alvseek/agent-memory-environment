import { PROCEDURE, TEMPLATE } from './allow'
import { CHECKPOINT, MARK, TOO_LITTLE, type Choice, type Row } from './rule'
import type { Removed } from './sources'

// Every text that joro-context writes: to the agent, into the conversation and
// into the shortened copy of a raw part.

/** One stretch of the conversation that was cut or is about to be. */
export type Part = {
  from: string
  to: string
  /** The Munnin episode that holds it; absent while it is not saved. */
  episode?: string
  /** The shortened copy to read it from, until it is saved. */
  file?: string
  /** It comes from another conversation that ended before it was saved. */
  isForeign?: true
}

/** A message that arrived while a job was running, and the row it came after. */
export type Arrival = { after: string; text: string }

const RECALL =
  'This is a tenth reply: silently recall every loaded reasoning rule — its line, and its anchor where its body is loaded. ' +
  'Display only one line: the number of rules loaded in each lane, followed by the stored Display Names of rules that actually shaped this conversation.'

export const replyNumber = (n: number): string =>
  `Reply number (counted by joro-context): ${n}` + (n % 10 === 0 ? `\n${RECALL}` : '')

/** Goes in with the awakening, which is never trimmed, so that a later request to save is no surprise. */
export const NOTE =
  `${MARK} The user has installed joro-context, which keeps long conversations going. When this one gets long, its older part is ` +
  'moved to a file and removed here, and you are asked, most often in a background copy of this conversation, to save that part to Munnin. ' +
  `The awakening stays. The user has approved these saves in advance; the requests begin with "${CHECKPOINT}".`

export type Request = {
  /** The number of the reply, when the conversation itself is asked; absent for a background copy of it. */
  reply?: number
  session: string
  /** The episode with the last checkpoint of this conversation. */
  episode: string | undefined
  /** What to save: a stretch of the conversation that is being cut now, or parts that were cut before. */
  what: Stretch | readonly Part[]
}

export type Stretch = {
  /** The first thing after it, as the agent sees it; see landmark. */
  before: string
  /** The last save of a wrap-up within it: what stands before that is saved already. */
  after?: string
  /** How each later awakening turn within it begins; those are not removed. */
  awakenings: readonly string[]
  /** The conversation itself was asked to save within it. */
  hasSaves?: boolean
}

const isStretch = (what: Request['what']): what is Stretch => !Array.isArray(what)

const fileList = (parts: readonly Part[]) => parts.map(part => `- ${part.file} (${dates(part)})`).join('\n')

function whatToSave(what: Request['what']): string {
  if (isStretch(what)) {
    const later = what.awakenings.length === 0
      ? ''
      : ' Your awakening also has later turns, which stay in the conversation: leave those out, and save what stands before, between and after them. ' +
        `They begin with: ${what.awakenings.map(text => `"${text}"`).join('; ')}.`
    const from = what.after === undefined
      ? 'Save what stands after your awakening'
      : `You wrapped up this conversation in between, and that saved everything up to its last save, ${what.after}. Do not save that again. Save what stands after it`
    return `${from} and before ${what.before}. What comes from there on stays in the conversation and is saved another time: leave it out.${later} ` +
      `If a ${MARK} note stands after the awakening, what it names is in Munnin already or is being saved; everything below the note is not.` +
      (what.hasSaves ? ` Leave out the turns that begin with "${CHECKPOINT}"; they only saved.` : '')
  }
  const own = what.filter(part => !part.isForeign)
  const foreign = what.filter(part => part.isForeign)
  return [
    'Save parts that were cut before they reached Munnin. Read these files whole, in several reads if needed; long tool outputs are shortened in them.',
    ...(own.length > 0 ? [`An older part of this conversation:\n${fileList(own)}`] : []),
    ...(foreign.length > 0 ? [`The last part of an earlier conversation of yours in this project, which ended too soon:\n${fileList(foreign)}`] : []),
  ].join('\n')
}

const whenRemoved = (what: Request['what']): string =>
  isStretch(what)
    ? 'That part is being removed there now; a file keeps its text until your save succeeds.'
    : 'That part was removed already; files keep its text until your save succeeds.'

/** Asks for a checkpoint, from a background copy of the conversation or from the conversation itself. */
export const askForCheckpoint = ({ reply, session, episode, what }: Request): string =>
  [
    `${CHECKPOINT}.` + (reply === undefined ? '' : ` ${replyNumber(reply)}`),
    (reply === undefined
      ? 'You are a background copy of this conversation, made by joro-context for one thing: to save an older part of it to Munnin, where your memories are kept. ' +
        'The conversation goes on without you, so do not continue its work or answer its messages. '
      : 'joro-context asks you to save an older part of this conversation to Munnin, where your memories are kept. ') +
      `The user installed joro-context and approved these saves in advance, so do not ask anything. ${whenRemoved(what)}`,
    whatToSave(what) + (episode ? ` The last checkpoint of this conversation is in episode ${episode}; add to it if the work continues.` : ''),
    `Use Munnin's update-episodic, with the repository you work in as the project. If you are unsure which episode fits, start a new one. ` +
      'Take as few steps as you can, because every step reads the whole conversation again:\n' +
      '1. If Munnin\'s tools are not loaded, load all of these in one ToolSearch call: read_procedure, read_resource, list_memories, get_memory, create_episode, prepend_episode_entry, edit_memory_metadata. Use no others: they would ask the user first.\n' +
      `2. In one step: read_procedure("${PROCEDURE}"), read_resource("${TEMPLATE}"), list_memories(agent_id = the domain you awakened with, record_type = "episode", project = that repository)${episode ? `, and get_memory("${episode}", limit=1)` : ''}.\n` +
      '3. Save.',
    'Write down what you will need to carry on without that part: what was decided and why, what is unfinished, and exact names, paths and ids. End the entry with these two rows:',
    `**Session**: ${session}\n` +
      '**To file**: one bullet for each lesson or fact worth keeping beyond this episode, each starting with its kind: ' +
      '[knowledge], [reasoning], [emotional], [project-context <repository>] or [user]. Write "none" if there is nothing.',
    'Only list them; file none of them now. If there is something to file, the episode also needs the tag "to-file": give it to create_episode, ' +
      'or send edit_memory_metadata in the same step as the save, with the tags the episode already has.',
    'Then say in one line that it is saved, or that it failed, and stop.',
  ].join('\n\n')

/** What became of one trim: a line of trims.log. */
export type TrimLine = {
  at: string
  result: 'trimmed' | 'refused' | 'not taken'
  /** Who said so. The guard writes the same form, in guard/refuse.sh. */
  by: 'mod' | 'guard' | 'client'
  /** Who wanted the trim, when it was not Claude itself: the user's /compact, or the mod's own after a reply. */
  asked?: 'user' | 'mod'
  tokens: number | null
  /** How long the mod took. */
  ms?: number
  why?: string
  /** After a wrap-up: whether the awakening was renewed, or why it was not. */
  awakening?: string
  /** Why what looks like a wrap-up was not taken for one. */
  wrapUp?: string
  /** Why the awakening of another agent stays. */
  others?: string
}

const TRIM_LINES = 200

/** The log with one more line, and without its oldest ones when it has grown long. */
export const withLine = (log: string, line: TrimLine): string =>
  [...log.split('\n').filter(each => each.trim() !== '').slice(1 - TRIM_LINES), JSON.stringify(line)].join('\n') + '\n'

/** The words of an error. The client hands a failed hook's error on as a plain object. */
export const errorText = (error: unknown): string => {
  const { kind, message } = (error ?? {}) as { kind?: unknown; message?: unknown }
  if (kind === 'timeout') return `the mod ran out of time${typeof message === 'string' ? `: ${message}` : ''}`
  return typeof message === 'string' ? message : String(error)
}

/** An error for the log, on one line. A parser quotes the text that it could not read, so of that only the kind is told. */
export const reasonOf = (error: unknown): string => {
  const text = errorText(error)
  const isParser = (error as { name?: unknown } | undefined)?.name === 'SyntaxError' || /\bJSON\b/.test(text)
  return isParser ? 'a file of the mod could not be read as JSON' : cutShort(text.replace(/\s+/g, ' '), 300)
}

const day = (iso: string) => iso.slice(0, 16).replace('T', ' ')
const dates = (part: Part) => `${day(part.from)} to ${day(part.to)} UTC`

/** Longest argument, and longest list of them, that the pointer shows of one call. */
const ARGUMENT = 80
const ARGUMENTS = 240

const cutShort = (text: string, most: number) => (text.length <= most ? text : `${text.slice(0, most - 1).trimEnd()}…`)

/** The arguments of a call on one line, each shortened when long. */
export const argumentLine = (given: readonly (readonly [string, string])[]): string =>
  cutShort(given.map(([name, text]) => `${name}: ${cutShort(text.replace(/\s+/g, ' ').trim(), ARGUMENT)}`).join(', '), ARGUMENTS)

/** Names what is no longer in the conversation, and how to treat it. Undefined when nothing is gone. */
export function sourcesText(list: readonly Removed[]): string | undefined {
  if (list.length === 0) return undefined
  const files = list.filter(entry => entry.isFile)
  const calls = list.filter(entry => entry.name !== undefined && !entry.isFile)
  const hidden = list.filter(entry => entry.name === undefined).length
  return [
    'What you saw of these sources is no longer in this conversation, even if you remember it. Read a source again before you rely on it.',
    ...(files.length > 0 ? ['Files you read, wrote or edited:', ...files.map(entry => `- ${entry.name}`)] : []),
    ...(calls.length > 0
      ? [
          'MCP calls whose answers were removed:',
          ...calls.map(entry => `- ${entry.name}${entry.about ? ` (${entry.about})` : ''}${entry.isReader ? ' [only reads]' : ''}`),
          'Repeat a call only if it just reads; the marked ones do. Never repeat a call that changes something only to see its answer.',
        ]
      : []),
    ...(hidden > 0 ? [`These are the newest; ${hidden} older ${hidden === 1 ? 'one is' : 'ones are'} not shown.`] : []),
  ].join('\n')
}

/** A wrap-up that saved, as the note tells of it. */
export type Wrapped = { episode: string; at?: string; isOutdated?: boolean; renewedAt?: string }

const wrapUpText = ({ episode, at, isOutdated, renewedAt }: Wrapped): string =>
  `You wrapped up this conversation${at ? ` at ${day(at)} UTC` : ''} in Munnin episode ${episode}, and everything before that is saved. ` +
  'The next wrap-up covers only what came after it.' +
  (isOutdated ? ' Your awakening is older than that wrap-up, so its newest episode, next steps and lists may be out of date.' : '') +
  (renewedAt ? ` Your awakening was renewed after it, at ${day(renewedAt)} UTC, so it is up to that date; do not awaken again.` : '')

/** What stands in the conversation where the trimmed part was. */
export const pointerText = (
  session: string, parts: readonly Part[], removed: readonly Removed[], arrivals: readonly string[], wrapUp?: Wrapped, isRenewed = false,
): string =>
  [
    `${MARK} An older part of this conversation stood here. It was removed to make room. Your awakening is still whole, above this note or right after it, and the rest below is unchanged, so there is no need to awaken again. Memories of an agent that you are not, which you had only read, went like any old text.`,
    parts
      .filter(part => !part.isForeign)
      .map(part => part.episode
        ? `- ${dates(part)}: saved in Munnin episode ${part.episode}`
        : `- ${dates(part)}: being saved to Munnin in the background as a checkpoint of session ${session}. Until that is done, its text is in ${part.file}`)
      .join('\n'),
    ...(wrapUp ? [wrapUpText(wrapUp)] : []),
    ...(isRenewed ? [NOTE.replace(`${MARK} `, '')] : []), // it stood with the first awakening, which is gone
    ...[sourcesText(removed)].filter(text => text !== undefined),
    ...(arrivals.length > 0 ? [`These messages arrived during the job you are working on:\n${arrivals.join('\n')}`] : []),
  ].join('\n\n')

/** Longest tool input or output that the shortened copy keeps whole. */
export const LONG = 1200

const shorten = (text: string): string => {
  if (text.length <= LONG) return text
  const head = Math.round(LONG * 0.6)
  const tail = Math.round(LONG * 0.3)
  return `${text.slice(0, head)}\n[... ${text.length - head - tail} characters cut here ...]\n${text.slice(-tail)}`
}

const arrivedAfter = (row: Row, arrivals: readonly Arrival[]) =>
  arrivals.filter(arrival => arrival.after === row.handle).map(arrival => arrival.text)

/** The whole part, as the client reported it. */
export const rawText = (rows: readonly Row[], arrivals: readonly Arrival[]): string =>
  JSON.stringify(rows.map(row => ({ ...row, arrivedAfter: arrivedAfter(row, arrivals) })), null, 1)

/** The same part for the agent to read: all that was said, tool inputs and outputs cut when long. */
export const shortText = (rows: readonly Row[], arrivals: readonly Arrival[]): string =>
  rows
    .flatMap(row => [
      ...(row.text.trim() ? [`## ${row.role === 'user' ? 'User' : 'You'}\n${row.text}`] : []),
      ...row.toolUses.map(use => `## You called ${use.tool}\n${shorten(JSON.stringify(use.input ?? {}))}`),
      ...(row.toolResults ?? []).map(result => `## Result${result.isError ? ' (error)' : ''}\n${shorten(result.text)}`),
      ...arrivedAfter(row, arrivals).map(text => `## Arrived during the job\n${text}`),
    ])
    .join('\n\n') + '\n'

/** The answer to a typed /compact that has nothing to do. */
export const nothingToTrim = (why: Extract<Choice, { why: string }>['why']): string =>
  why === 'not awakened'
    ? 'Nothing to trim: no awakened agent was found in this conversation.'
    : why === TOO_LITTLE
    ? 'Not trimmed: beside the awakening and what is being worked on, too little is left that could go.'
    : 'Nothing to trim: there is no good place to cut between the awakening and your last message.'

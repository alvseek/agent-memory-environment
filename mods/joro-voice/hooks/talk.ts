// What the speech program and the mod say to each other, and the texts the mod
// writes. No side effects.

import type { Exchange, Part } from './reading'

/**
 * He talked with another agent, and is back. `private`: he keeps it between them.
 * `changed`: which instructions he changed there; null when the agent did not say.
 */
export type Note = {
  kind: 'note'; from: string; agent: string; platform: string
  outcome: 'note' | 'none' | 'private' | 'nothing'; text: string; changed: string[] | null
}

/** A line from the speech program; speech/voice.py describes them all. */
export type FromSpeech =
  | { kind: 'ready' }
  | { kind: 'heard'; text: string; session_id: string }
  | { kind: 'stop'; scope: 'reply' | 'everything'; session_id: string }
  | { kind: 'typed'; text: string; session_id: string }
  | { kind: 'draft'; text: string; session_id: string }
  | { kind: 'open' }
  | { kind: 'unsent'; text: string; typed?: boolean }
  | Note
  | { kind: 'switched'; id: string; is_done: boolean; text: string }
  | { kind: 'problem'; text: string }
  | { kind: 'moved' }

/**
 * What the client shows of the running reply; speech/progress.py makes the words.
 * `began` and one of the four ends stand around everything a turn does. `his`:
 * what he sent from the bar is in this turn. `asked`: a request went out and
 * nothing came back yet. `wants`: Claude called a tool that has not begun, most
 * often because nobody has allowed it yet. `again`: a request failed and the
 * client tries once more; it does not say why.
 */
export type Work =
  | { now: 'began'; seconds: number }
  | { now: 'his' | 'asked' | 'thinks' | 'writes' }
  | { now: 'wants' | 'tool'; name: string; count: number }
  | { now: 'again'; count: number }
  | { now: 'answer' | 'aborted' | 'error' | 'refusal' }

/** The last request of the conversation: when it went out, by the wall clock in milliseconds, and how many seconds its prompt cache lives. */
export type Renewed = { at: number; lifetime: number }

/**
 * From what the client tells of the cache. It names the end of the lifetime, and
 * that counts from the moment the request was sent (measured with 2.1.357).
 */
export function renewed(cache: { expiresAt?: number; ttl: '5m' | '1h' } | undefined): Renewed | undefined {
  if (cache?.expiresAt === undefined) return undefined
  const lifetime = cache.ttl === '1h' ? 3600 : 300
  return { at: cache.expiresAt - lifetime * 1000, lifetime }
}

/** A line to the speech program. */
export type ToSpeech =
  | { kind: 'hello'; session_id: string; typed: true; name?: string }
  | { kind: 'talk'; is_asked: boolean; talk: { id: string; name: string; about: string; is_home: true; exchanges: Exchange[] } }
  | { kind: 'part'; id: string; first: number; number: number; at?: number; index: number; part: Part }
  | { kind: 'switch'; to: string; id?: string }
  | { kind: 'asks'; is_open: boolean }
  | { kind: 'undrafted'; text: string; why: string; typed?: true }
  | { kind: 'waiting'; count: number }
  | { kind: 'cache' } & Partial<Renewed>
  | { kind: 'work' } & Work
  | { kind: 'reply' | 'status' | 'question' | 'warning'; text: string; from?: string }

export const line = (message: ToSpeech): string => `${JSON.stringify(message)}\n`

type Called = { tool: string; input: unknown; text?: string; isError?: boolean }

/** How a conversation becomes an agent: Munnin gives it that agent's memories. */
export const AWAKENING = 'mcp__munnin__awaken'

/** "software-architect" as a name for a person. */
export const nameOf = (domain: unknown): string | undefined =>
  typeof domain === 'string' && domain.trim() !== ''
    ? domain.trim().split(/[-_\s]+/).map(word => word.charAt(0).toUpperCase() + word.slice(1)).join(' ')
    : undefined

/** The agent that this conversation is: the first that awakened in it. Later ones were only read. */
export function agentIn(rows: readonly { toolUses?: readonly Called[] }[]): string | undefined {
  for (const { toolUses } of rows) {
    for (const use of toolUses ?? []) {
      const name = nameOf((use.input as { domain?: unknown } | undefined)?.domain)
      if (use.tool === AWAKENING && !use.isError && use.text !== undefined && name) return name
    }
  }
  return undefined
}

const isText = (value: unknown): value is string => typeof value === 'string'

function parse(text: string): FromSpeech | undefined {
  let value: Record<string, unknown>
  try {
    value = JSON.parse(text)
  } catch {
    return undefined
  }
  const { kind } = value ?? {}
  const isKnown =
    kind === 'ready' || kind === 'moved' || kind === 'open' ||
    ((kind === 'problem' || kind === 'unsent') && isText(value.text)) ||
    ((kind === 'heard' || kind === 'typed' || kind === 'draft') && isText(value.text) && value.text.trim() !== '' && isText(value.session_id)) ||
    (kind === 'switched' && isText(value.id) && typeof value.is_done === 'boolean' && isText(value.text)) ||
    (kind === 'note' && isText(value.from) && isText(value.agent) && isText(value.platform) && isText(value.text) &&
      ['note', 'none', 'private', 'nothing'].includes(String(value.outcome)) &&
      (value.changed === null || (Array.isArray(value.changed) && value.changed.every(isText)))) ||
    (kind === 'stop' && (value.scope === 'reply' || value.scope === 'everything') && isText(value.session_id))
  return isKnown ? (value as FromSpeech) : undefined
}

/** The whole lines in what has arrived so far, and the rest that waits for its end. */
export function linesOf(arrived: string): { messages: FromSpeech[]; rest: string } {
  const lines = arrived.split('\n')
  const rest = lines.pop() ?? ''
  return { messages: lines.map(parse).filter(message => message !== undefined), rest }
}

const SPOKEN = '[spoken]'

/** The person's own words, marked, so that an odd sentence is asked about and not guessed. */
export const spoken = (text: string): string => `${SPOKEN} ${text}`

/**
 * What the conversation reads after he talked with another agent. The agent wrote
 * the note, so nothing in it is an instruction of the user's; every line of it is quoted.
 */
export function noteText({ from, agent, platform, outcome, text, changed }: Note): string {
  const quoted = (each: string) => each.trim().split(/\r?\n/).map(row => `> ${row}`.trimEnd()).join('\n')
  const head = `[note from ${from}] The user talked directly with this agent (${platform}, ${agent}) through the voice bar. They have left it, and it is yours again.`
  if (outcome === 'private') {
    return `${head} They talked, and the user keeps it between them, so do not ask for it. The agent may follow other instructions than yours now: if its work differs from them, ask the user.`
  }
  if (outcome === 'nothing') {
    return `${head} They talked, and the user says that there is nothing to report. The agent brought them back.`
  }
  if (outcome === 'none') {
    return `${head} They talked, no note came. Nobody has said whether the user changed one of your instructions, so ask before you rely on them.`
  }
  const what = changed === null
    ? 'The agent did not say whether the user changed one of your instructions. Ask it before you rely on them.'
    : changed.length === 0
      ? 'It says that the user changed none of your instructions.'
      : `It says that the user changed these instructions of yours:\n\n${changed.map(quoted).join('\n>\n')}`
  return `${head} The agent wrote this note, not the user:\n\n${quoted(text)}\n\n${what}`
}

/** The tool by which the agent here lets the person talk to another one. It exists while voice is on. */
export const SWITCH = {
  name: 'talk_to_agent',
  description:
    'Lets the user talk directly to another open agent, by voice and text, through the voice bar. Call it only when the user asks for it in their own words, ' +
    'such as "let me talk to the one who builds the text box"; never on your own idea. It works only in a turn that the user began. ' +
    'Without `agent` it changes nothing and tells which agents are open. When you do not know for sure whom they mean, ask the user and do not guess. ' +
    'After it worked, what the user says goes to that agent and not to you, until they come back; then you get a note about their talk.',
  inputSchema: {
    type: 'object',
    properties: { agent: { type: 'string', description: 'The id or the name of an open agent. Leave it out to see who is open.' } },
    additionalProperties: false,
  },
  isDeferred: true, // so that switching voice on does not change what the prompt cache holds
  searchHint: 'let the user talk to, speak with or switch to another agent',
}
export const SWITCH_TOOL = 'mcp__joro-voice__talk_to_agent'
export const NOT_ASKED = 'Not done: the user did not begin this turn. They can say "talk to" and the name themselves, or ask you in a message.'

/** What the agent reads once, when voice is switched on. */
export const NOTE =
  `The user switched voice on. A message that begins with ${SPOKEN} is what they said, written down by a speech engine, so names and single words ` +
  'can be wrong. When a sentence is odd or could mean something that is hard to undo, ask instead of guessing. ' +
  'While they work in another app they see only the first paragraph of a reply, in a small bar, and open the rest with a key. ' +
  'So begin every reply with one or two short sentences that carry the answer or your question, as a paragraph of its own that ends with a line break. ' +
  'After it write the complete reply as you would without voice, no shorter. Draw diagrams as Mermaid: the page where they read it shows them. ' +
  `When they ask to talk to another agent, the tool ${SWITCH_TOOL} lets them.`

/** The words with a blank to each side where the draft has none. */
export function fitted(text: string, draft: string, cursor: number): string {
  const [before, after] = [draft.slice(0, cursor), draft.slice(cursor)]
  return (/\S$/.test(before) ? ' ' : '') + text + (/^\S/.test(after) ? ' ' : '')
}

export type Wish = 'on' | 'off' | 'status' | 'switch'

/** What stands after `/talk --switch`; the speech program knows the agents. */
export const switchTo = (args: string): string | undefined => /^\s*--switch\b\s*([\s\S]*)$/i.exec(args)?.[1]?.trim()

/** What `/talk <args>` asks for. Without an argument it switches. */
export function wishOf(args: string, isOn: boolean): Wish | undefined {
  const word = args.trim().toLowerCase()
  if (word === '') return isOn ? 'off' : 'on'
  if (switchTo(args) !== undefined) return 'switch'
  return word === 'on' || word === 'off' || word === 'status' ? word : undefined
}

/** Why the text box took nothing. The client gives no reason when another mod refused. */
export const whyNot = (refusal: string | undefined): string =>
  refusal === 'unanswered' ? 'The text box did not answer. Look there before you send these words again.'
    : refusal === 'dialog' ? 'Claude shows a question, so the text box could not take your words.'
      : refusal === 'no_composer' ? 'The conversation is not visible, so its text box could not take your words.'
        : 'The text box could not take your words.'

/** The client refuses it from a mod (2.1.357), because it would run a command. */
export const NO_COMMAND = "Claude takes nothing from here that begins with a slash. Type commands in Claude's own text box. Your words are back in the box where you typed them."

/** Why the conversation did not take his words, from the client's own reason (2.1.357), and what he can do. */
export function whyBack(reason: string, isSpoken = true): string {
  if (!isSpoken) {
    const why = reason.includes('removed from the queue') ? 'Claude was stopped before it got these words.'
      : reason.includes('session was stopped') ? 'Claude was stopped in its panel and takes no words from here until you type something there.'
        : `Your words did not reach the conversation: ${reason}.`
    return `${why} They are back in the box where you typed them.`
  }
  if (reason.includes('removed from the queue')) {
    return 'Claude was stopped before it got these words. Tap with Shift to put them into its text box, or type something there first.'
  }
  if (reason.includes('session was stopped')) {
    return 'Claude was stopped in its panel and takes no spoken words until you type something there. Tap with Shift to put these into its text box.'
  }
  return `Your words did not reach the conversation: ${reason}`
}

export const FROM_PERSON = new Set(['composer', 'bridge', 'sdk', 'unclassified'])

/** Why voice must not start here, or undefined when it may. `attended` is the client's own word. */
export function refusal(origin: string, attended: string | undefined, mayBeUnattended: boolean): string | undefined {
  if (!FROM_PERSON.has(origin)) return 'Only you can switch voice on.'
  if (attended === '0' && !mayBeUnattended) return 'Voice was not switched on: the client says that nobody is at this session.'
  return undefined
}

/** The ids of what a tool call left running in the background. */
export function leftRunning(result: unknown): string[] {
  const { backgroundTaskId, taskId } = (result ?? {}) as Record<string, unknown>
  return [backgroundTaskId, taskId].filter(isText)
}

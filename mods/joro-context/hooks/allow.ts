// Which calls of a running save need no question to the user?
//
// The user approved the saves in advance, not everything a fork might do. So
// each tool is allowed only for what the request asks of it.

/** What is known of one running save. */
export type Scope = {
  /** The agents that awakened in this conversation. */
  agents: readonly string[]
  /** The episodes it may read and add to: the last checkpoint's, and those it listed or created itself. */
  episodes: readonly string[]
}

export const PROCEDURE = 'update-episodic'
export const TEMPLATE = 'episodic-entry-template'

const plain = (uuid: string) => uuid.replace(/-/g, '').toLowerCase()

/** Munnin takes a whole id or a prefix of at least six characters, and refuses one that fits two records. */
const isKnown = (uuid: unknown, episodes: readonly string[]) =>
  typeof uuid === 'string' && plain(uuid).length >= 6 && episodes.some(each => plain(each).startsWith(plain(uuid)))

const isOwn = (agent: unknown, agents: readonly string[]) => typeof agent === 'string' && agents.includes(agent)
const isAbsent = (value: unknown) => value === undefined || value === null

type Input = Record<string, unknown>

const NEEDED: Record<string, (input: Input, save: Scope) => boolean> = {
  mcp__munnin__read_procedure: input => input.name === PROCEDURE,
  mcp__munnin__read_resource: input => input.name === TEMPLATE,
  mcp__munnin__list_memories: (input, save) => isAbsent(input.agent_id) || isOwn(input.agent_id, save.agents),
  mcp__munnin__get_memory: (input, save) => isKnown(input.uuid, save.episodes),
  mcp__munnin__create_episode: (input, save) => isOwn(input.agent_id, save.agents),
  mcp__munnin__prepend_episode_entry: (input, save) => isKnown(input.uuid, save.episodes),
  mcp__munnin__edit_memory_metadata: (input, save) =>
    isKnown(input.uuid, save.episodes) &&
    Object.entries(input).every(([name, value]) => name === 'uuid' || name === 'tags' || isAbsent(value)),
}

/** Whether a checkpoint needs this very call. */
export const isNeeded = (tool: string, input: Input, save: Scope): boolean =>
  Object.hasOwn(NEEDED, tool) && NEEDED[tool]!(input, save)

// The files that the mod keeps for one session.
const OWN_FILE = /^(state\.json|memory\.json|part-[1-9]\d*\.(json|md))$/

/** One spelling for a path. Only a Windows path may be written with either slash and in any case. */
export const place = (path: string): string => (/^[a-z]:[\\/]/i.test(path) ? path.replace(/\\/g, '/').toLowerCase() : path)

/**
 * The name of one of the mod's own files directly in this session's folder.
 * Undefined for every other path, also for one that takes a detour. Whether a
 * link stands there is for the caller to find out.
 */
export function ownFile(path: unknown, folder: string): string | undefined {
  if (typeof path !== 'string') return undefined
  const start = `${place(folder)}/`
  const name = place(path).startsWith(start) ? place(path).slice(start.length) : ''
  return OWN_FILE.test(name) ? name : undefined
}

const FILE_TOOLS = ['Read', 'Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'Glob', 'Grep']
const toolOf = (rule: string) => rule.split('(')[0]!.trim()
const isOnFiles = (rule: string) => FILE_TOOLS.includes(toolOf(rule)) || toolOf(rule).includes('*')

/** The ask rules in one source of settings. */
export const askRules = (permissions: unknown): string[] => {
  const rules = (permissions as { ask?: unknown } | null | undefined)?.ask
  return Array.isArray(rules) ? rules.filter(rule => typeof rule === 'string') : []
}

/**
 * Whether a question comes from Einherjar's rule and from nobody else's. It
 * starts a worker with ask rules for the bare names of the file tools, to hear
 * of every use. The client names one rule only, so any rule on files that the
 * user, the project or an administrator has keeps the question.
 */
export const isEinherjarsRule = (
  rule: string | undefined, tool: string, worker: string | undefined, started: readonly string[], others: readonly string[],
): boolean =>
  worker === 'ask' && rule === tool && started.includes(tool) &&
  started.filter(isOnFiles).every(each => FILE_TOOLS.includes(each)) && !others.some(isOnFiles)

/** Every complete JSON object in a text, also when the text around it is cut short. */
function objectsIn(text: string): unknown[] {
  const found: unknown[] = []
  let at = text.indexOf('{')
  while (at >= 0) {
    const end = endOfObject(text, at)
    let next = at + 1
    if (end !== undefined) {
      try {
        found.push(JSON.parse(text.slice(at, end)))
        next = end
      } catch {
        // not JSON; look further inside
      }
    }
    at = text.indexOf('{', next)
  }
  return found
}

function endOfObject(text: string, start: number): number | undefined {
  let depth = 0
  let isText = false
  for (let at = start; at < text.length; at++) {
    const character = text[at]
    if (isText) {
      if (character === '\\') at++
      else if (character === '"') isText = false
    } else if (character === '"') isText = true
    else if (character === '{') depth++
    else if (character === '}' && --depth === 0) return at + 1
  }
  return undefined
}

const within = (value: unknown): unknown[] =>
  value !== null && typeof value === 'object' ? [value, ...Object.values(value).flatMap(within)] : []

/** The episodes of these agents in what Munnin answered to a list. */
export const episodesIn = (answer: string, agents: readonly string[]): string[] =>
  objectsIn(answer).flatMap(within).flatMap(each => {
    const row = each as Input
    return typeof row.uuid === 'string' && row.record_type === 'episode' && isOwn(row.agent_id, agents) ? [row.uuid] : []
  })

/** The file that the client put a too long answer into, as it says in the answer's place. */
export const savedAnswer = (answer: string): string | undefined =>
  /(?:output|result)\b[^\n]*\bsaved to:? ([^\n]+?\.(?:txt|json))\b/i.exec(answer.slice(0, 2000))?.[1]

type Verdict = { decision: 'allow' | 'ask' | 'deny'; reason?: string; rule?: string; hook?: string; setting?: string; plugin?: string }

/**
 * The verdict on a call. A plain question is answered with yes when the save
 * needs the call. A refusal stands, and so does a question that a rule, a hook
 * or a setting of the user's own wants asked.
 */
export const settled = <V extends Verdict>(verdict: V, needed: boolean): V | { decision: 'allow' } =>
  needed && verdict.decision === 'ask' && !verdict.rule && !verdict.hook && !verdict.setting && !verdict.plugin
    ? { decision: 'allow' }
    : verdict

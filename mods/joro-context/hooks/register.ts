import type { EngineInterface, Register, SessionCompactInput, SessionCompactResult, SessionMessage } from 'claude-code'
import {
  agentsOf, awakenings, awakeningsWithin, CHECKPOINT, chooseCut, cutAgain, cutRows, excessOf, guessed, isFromUser, isOutdated, isSavingMemory, isWrappedUp, KEEP, landmark, lastSave, leastShare, lastWrapUp, length, openingEnd, maySave, mayWait, notRecognised, placeOf, saveNumber, TOO_LITTLE, trimmed, turnStarts, WAIT_UNTIL, WAITING, withoutSaves, type Choice, type Cut, type WrapUp,
} from './rule'
import { askRules, episodesIn, isEinherjarsRule, isNeeded, ownFile, place, savedAnswer, settled } from './allow'
import { isHisText, isRenewed, renewalOf, renewed, type Call } from './renew'
import { argumentsOf, bounded, isMcp, removedSources, sameInput, samePath, type Removed } from './sources'
import { argumentLine, askForCheckpoint, errorText, NOTE, nothingToTrim, pointerText, rawText, reasonOf, replyNumber, shortText, withLine, type Arrival, type Part, type Request, type TrimLine } from './words'

// joro-context keeps one Claude Code conversation going for days. There is one
// trigger and one way: Claude asks to compact, at the level in its own settings
// (a typed /compact does the same), the oldest part goes to a file and out of the
// conversation, and a fork saves it to Munnin meanwhile. If that save fails, the
// part is saved from its file. The awakening is never cut.
//
// A fork is a background copy of the conversation with its whole context. It is
// started before the trim, so it still holds the part, and it reads that from the
// prompt cache. Where none can be started, the conversation itself is asked to
// save from the file, in a turn of its own.
//
// Everything is stored per session under ~/.joro/context/<session id>/:
//   state.json    size and reply number for other tools (contract C-4), no text
//   memory.json   what this mod must remember across a resume
//   part-*.json   a part that was cut, whole, until it is in Munnin
//   part-*.md     the same part, shortened for the agent to read
//   trims.log     what became of each trim; guard/refuse.sh writes there too

type Engine = EngineInterface
type Config = { keep: number; waitUntil: number; renews: boolean; folder: string }

type Memory = {
  agent: string
  /** Every agent that awakened here; the first is `agent`. */
  agents: string[]
  /** Its own agent and those that the user asked for, as the last trim saw them. */
  joined?: string[]
  cwd: string
  replies: number
  parts: Part[]
  /** Row ids as they stood before the last trim, in the order it left them; see carryOver. */
  before?: (string | null)[]
  /** Row ids that the last trim took out, until it is known that the client took that trim. */
  offered?: string[]
  /** How many raw parts were ever written; names the next one. */
  rawCount: number
  /** When each message that began a turn was sent, by row id. */
  sent: Record<string, string>
  arrivals: Arrival[]
  /** What trims took out of the conversation and was not seen again since. */
  removed: Removed[]
  /** MCP tools of which the client said that a call only read. */
  readers: string[]
  /** Turns in which the conversation itself saved and nobody wrote meanwhile; see withoutSaves. */
  onlySaved?: number[]
  /** When each episode was saved in the conversation itself, by the id of the call. */
  savedAt?: Record<string, string>
  /** The last wrap-up that saved: the note tells of it until the next one. */
  wrapUp?: Pick<WrapUp, 'id' | 'episode' | 'agent' | 'before'> & { at?: string; renewedAt?: string }
  savedThrough?: string
  episode?: string
  /** Last sign of life of a session that still holds an unsaved raw part. */
  aliveAt: string
}

/** A save that is running. */
type Save = {
  /** The parts that it covers. */
  parts: readonly Part[]
  /** It reads them from their files, because the save that began with the trim failed. */
  isFromFile?: true
  /** Episodes that it may add to without a question: see allow.ts. */
  episodes: string[]
  /** The fork that saves; absent until it has started, and when the conversation itself is asked. */
  fork?: string
  isMainTurn?: true
}

type Session = {
  id: string
  memory: Memory | undefined
  replies: number
  /** Rows that hold the request being worked on now. */
  request: string[]
  /** Messages that arrived during the running job and whose row was cut since. */
  repeated: string[]
  /** The last trim came in the middle of a job, so its note tells of those messages, also when it is offered again later. */
  isMidJob: boolean
  /** What the user's rows say that the last trim kept: the client appends those once more. */
  keptTexts: Set<string>
  /** The next message begins a new request. */
  isRequestOver: boolean
  isTurnRunning: boolean
  saves: Save[]
  /** What Munnin took from each fork, and which forks have ended. */
  savedBy: Map<string, string>
  ended: Set<string>
  /** A save from the files was started and the user has not written since. */
  hasAsked: boolean
  /** One look at the unsaved files at a time, so that two saves never start. */
  isLooking: boolean
  isCheckpointTurn: boolean
  savedInTurn: string | undefined
  /** The number of the running checkpoint turn, until someone writes during it. */
  onlySaving: number | undefined
  /** A trim was refused and none has worked since. */
  isTrimDue: boolean
  /** Set during the mod's own /compact; a person's looks the same otherwise. */
  isRetrying: boolean
  /** What the trim that runs now did about an awakening from before a wrap-up, for the log. */
  awakening: string | undefined
  /** Why what looks like a wrap-up is not taken for one, for the log. */
  unrecognised: string | undefined
  /** Why the awakening of another agent stays, for the log. */
  others: string | undefined
  /** The calls of a fresh awakening that run now: the user approved the same ones the first time. */
  renewing: readonly Call[]
  /** What the servers answered for the wrap-up with this id, or why not, until a trim has used it; see ASK_AGAIN_MS. */
  fetched: { id: string; at: number; answers?: readonly string[]; why?: string } | undefined
  hasJustAwakened: boolean
}

const MUNNIN = ['mcp__munnin__awaken', 'mcp__munnin__list_memories', 'mcp__munnin__create_episode', 'mcp__munnin__prepend_episode_entry'] as const
const BEAT_MS = 60_000
const DEAD_MS = 5 * BEAT_MS
/** How long a trim waits for a fresh awakening. */
const RENEW_MS = 10_000
/** While trims are refused, Claude asks before every step; the servers are asked again only after this time. */
const ASK_AGAIN_MS = 5 * 60_000
/** The largest answer that one read of a file gives whole. */
const MOST_BYTES = 4 * 1024 * 1024
/** Characters in a token, for answers of the memory servers; measured. */
const PER_TOKEN = 2.5

let config: Promise<Config> | undefined
let saves: Promise<boolean> | undefined
let session: Session | undefined
let opening: Promise<Session> | undefined
let privacy: Promise<void> | undefined
let writing: Promise<unknown> = Promise.resolve()
/** When the trim that runs now was asked for. */
let askedAt: number | undefined

const now = async ($: Engine) => new Date(await $.clock.now()).toISOString()
const debug = ($: Engine, text: string) => $.ui.log(text, { to: 'debug' })
const normal = (path: string) => path.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase()

const usualFolder = async ($: Engine) => `${(await $.env.get('USERPROFILE')) ?? (await $.env.get('HOME'))}/.joro/context`

async function loadConfig($: Engine): Promise<Config> {
  const given = JSON.parse(await $.fs.read(`${$.plugin.root}/config.json`).catch(() => '{}'))
  const percent = (value: unknown, usual: number) => (typeof value === 'number' && value > 0 && value < 100 ? value : usual)
  return {
    keep: percent(given.keep_percent, KEEP),
    waitUntil: percent(given.wait_until_percent, WAIT_UNTIL),
    renews: given.renew_awakening !== false,
    folder: typeof given.data_folder === 'string' ? given.data_folder : await usualFolder($),
  }
}

/** False in a worker of Einherjar's that has no memory of its own: there the mod does nothing. */
const isAllowedToSave = ($: Engine) => (saves ??= $.env.get('EINHERJAR_WORKER').then(maySave))
const settings = ($: Engine) => (config ??= loadConfig($))
const folderOf = async ($: Engine, id: string) => `${(await settings($)).folder}/${id}`

/** Makes the data folder readable by this account alone. Throws when that cannot be done. */
async function makePrivate($: Engine) {
  const { folder } = await settings($)
  await $.fs.write(`${folder}/README.txt`, 'Private working files of joro-context. Raw conversation parts stay here only until they are saved to Munnin.\n')
  if ((await $.session.info()).platform !== 'windows') return // there, a file the client writes is its owner's alone
  const [root, domain, user] = [await $.env.get('SystemRoot'), await $.env.get('USERDOMAIN'), await $.env.get('USERNAME')]
  const argv = [`${root}\\System32\\icacls.exe`, folder.replace(/\//g, '\\'), '/inheritance:r', '/grant:r', `${domain}\\${user}:(OI)(CI)F`]
  const done = await $.process.run(argv)
  if (done.exitCode !== 0) throw new Error(`could not make ${folder} private (icacls ended with ${done.exitCode})`)
}

function ensurePrivate($: Engine) {
  privacy ??= makePrivate($).catch(error => {
    privacy = undefined // try again next time
    throw error
  })
  return privacy
}

/** Replaces a file in one step, so that no reader sees half of it. */
async function replace($: Engine, path: string, text: string) {
  await ensurePrivate($)
  await $.fs.write(`${path}.tmp`, text)
  for (let attempt = 1; ; attempt++) {
    try {
      return await $.fs.rename(`${path}.tmp`, path)
    } catch (error) {
      // Windows refuses the replacement while a reader holds the file.
      if (attempt === 5) throw error
      await $.clock.sleep(50 * attempt)
    }
  }
}

/** One write at a time, so that two of them never share the temporary file. */
function put($: Engine, path: string, text: string): Promise<void> {
  const done = writing.then(() => replace($, path, text))
  writing = done.catch(() => {})
  return done
}

async function remember($: Engine, s: Session) {
  if (!s.memory) return
  s.memory.replies = s.replies
  s.memory.aliveAt = await now($)
  await put($, `${await folderOf($, s.id)}/memory.json`, JSON.stringify(s.memory))
}

const newMemory = async ($: Engine, agent: string, replies: number): Promise<Memory> => ({
  agent, agents: [agent], replies, cwd: await $.session.cwd(), parts: [], rawCount: 0, sent: {}, arrivals: [], removed: [], readers: [], aliveAt: await now($),
})

/** Whether the client left the conversation as it was, although the mod had answered the last trim. */
const wasNotTaken = ({ offered }: Memory, rows: readonly SessionMessage[]) =>
  offered !== undefined && rows.some(row => row.handle !== undefined && offered.includes(row.handle))

/** Adds a line to this session's log. Never throws, and never holds up a trim for long: a trim matters more than its log. */
async function note($: Engine, line: Pick<TrimLine, 'result' | 'by' | 'asked' | 'why' | 'awakening' | 'wrapUp' | 'others'>) {
  const write = async () => {
    const now = Date.now()
    const { context } = await $.session.usage()
    const folder = await settings($).then(({ folder }) => folder, () => usualFolder($))
    const path = `${folder}/${await $.session.id()}/trims.log`
    const log = (await $.fs.exists(path)) ? await $.fs.read(path) : ''
    const { result, by, asked, why, awakening, wrapUp, others } = line
    await $.fs.write(path, withLine(log, {
      at: new Date(now).toISOString(), result, by, ...(asked && { asked }), tokens: context.tokens ?? null,
      ...(by === 'mod' && askedAt !== undefined && { ms: now - askedAt }), ...(why !== undefined && { why }), ...(awakening && { awakening }), ...(wrapUp && { wrapUp: `not recognised: ${wrapUp}` }), ...(others && { others }),
    }))
  }
  await Promise.race([write(), $.clock.sleep(1000)]).catch(error => debug($, `joro-context: trims.log, ${errorText(error)}`))
}

/** The conversation as it stands, each row with its handle. Other reads also answer rows that a trim removed. */
async function allRows($: Engine, id: string): Promise<SessionMessage[]> {
  const rows = await $.session.messages({ id })
  if ('deny' in rows) throw new Error(`the conversation cannot be read: ${rows.deny}`)
  return rows
}

/** The client gives every row a new id when it trims, in the same order. Moves what is noted by id along. */
function carryOver(s: Session, rows: readonly SessionMessage[]) {
  const memory = s.memory!
  if (memory.offered && !wasNotTaken(memory, rows)) delete memory.offered
  if (!memory.before) return
  const old = new Set(memory.before)
  if (rows.some(row => row.handle !== undefined && old.has(row.handle))) {
    delete memory.before // the client did not take that trim, so nothing was renamed
    return
  }
  const renamed = new Map(memory.before.flatMap((id, index) => {
    const row = rows[index]
    return id && row?.handle ? [[id, row.handle] as const] : []
  }))
  const move = (id: string) => renamed.get(id) ?? id
  memory.sent = Object.fromEntries(Object.entries(memory.sent).map(([id, at]) => [move(id), at]))
  memory.arrivals = memory.arrivals.map(arrival => ({ ...arrival, after: move(arrival.after) }))
  s.request = s.request.map(move)
  delete memory.before
}

/** The arguments of a call in words, with the credentials that the client finds in them masked. */
async function inWords($: Engine, input: Record<string, unknown>): Promise<string> {
  try {
    const given = argumentsOf(input).map(async ([name, text]) => [name, await $.session.redact(text.slice(0, 20_000))] as const)
    return argumentLine(await Promise.all(given))
  } catch {
    return 'arguments not shown' // better than to show what could not be checked
  }
}

/** What this cut takes out of the conversation, for the pointer. */
async function nowRemoved($: Engine, memory: Memory, rows: readonly SessionMessage[], gone: readonly SessionMessage[]): Promise<Removed[]> {
  const list = bounded(removedSources(rows, gone, memory.removed, new Set(memory.readers)))
  return Promise.all(list.map(async ({ input, ...entry }) => (input ? { ...entry, about: await inWords($, input) } : entry)))
}

async function openSession($: Engine, id: string): Promise<Session> {
  let memory: Memory | undefined
  const path = `${await folderOf($, id)}/memory.json`
  if (!(await isAllowedToSave($))) {
    // No memory: nothing is counted, saved or trimmed.
  } else if (await $.fs.exists(path)) {
    const stored: Memory = JSON.parse(await $.fs.read(path))
    memory = { ...stored, agents: stored.agents ?? [stored.agent] } // files of the first version have no list
  } else {
    // A conversation that was awakened before this mod was installed.
    const rows = await allRows($, id)
    const agents = awakenings(rows).map(each => String(each.use.input.domain))
    if (agents.length > 0) memory = { ...(await newMemory($, agents[0]!, turnStarts(rows).length)), agents }
  }
  return {
    id, memory, replies: memory?.replies ?? 0, request: [], repeated: [], isMidJob: false, keptTexts: new Set(), isRequestOver: true, isTurnRunning: false,
    saves: [], savedBy: new Map(), ended: new Set(), hasAsked: false, isLooking: false, isCheckpointTurn: false,
    savedInTurn: undefined, onlySaving: undefined, isTrimDue: false, isRetrying: false, awakening: undefined, unrecognised: undefined, others: undefined, renewing: [], fetched: undefined, hasJustAwakened: false,
  }
}

/** This conversation's own state. /clear goes on in the same process under another id. */
async function current($: Engine): Promise<Session> {
  const id = await $.session.id()
  if (session?.id === id) return session
  opening ??= openSession($, id).finally(() => { opening = undefined })
  session = await opening
  return session
}

/** The save that this call comes from: a fork of the mod's that still runs, or its own checkpoint turn. */
const savingIn = (s: Session, agentId: string | undefined): Save | undefined =>
  agentId === undefined
    ? s.isCheckpointTurn ? s.saves.find(save => save.isMainTurn) : undefined
    : s.ended.has(agentId) ? undefined : s.saves.find(save => save.fork === agentId)

/** Whether a path is one of the mod's files of this session, and no link leads from it to somewhere else. */
async function isOwnFile($: Engine, s: Session, path: unknown): Promise<boolean> {
  const { folder } = await settings($)
  const name = ownFile(path, `${folder}/${s.id}`)
  if (name === undefined) return false
  const real = async (each: string) => (await $.fs.stat(each, { resolve: true })).realPath
  const [root, own] = [await real(folder), await real(`${folder}/${s.id}`)]
  if (root === undefined || own === undefined || place(own) !== place(`${root}/${s.id}`)) return false
  // A file that is not there yet is written into the folder that was just looked at.
  const file = await real(path as string).catch(error => {
    if (/ENOENT$/.test(errorText(error))) return `${own}/${name}`
    throw error
  })
  return file !== undefined && place(file) === `${place(own)}/${name}`
}

/** Whether only Einherjar's own rule asks about this use of a file tool. */
async function isAskedByEinherjar($: Engine, tool: string, rule: string | undefined): Promise<boolean> {
  if (rule === undefined) return false
  const rules = async (source: 'user' | 'project' | 'local' | 'policy' | 'flag') => askRules(await $.settings.read({ source, key: 'permissions' }))
  const others = [...(await rules('user')), ...(await rules('project')), ...(await rules('local')), ...(await rules('policy'))]
  return isEinherjarsRule(rule, tool, await $.env.get('EINHERJAR_WORKER'), await rules('flag'), others)
}

const unsaved = (memory: Memory) => memory.parts.filter(part => part.episode === undefined)

/** The client has no measure right after a trim or a resume, until Claude has answered. */
async function sizes($: Engine, rows: readonly SessionMessage[]) {
  const { context } = await $.session.usage({ breakdown: 'summary' })
  const conversation = new Set(['messages', 'free_space', 'autocompact_buffer', 'compact_buffer'])
  const fixed = (context.breakdown?.categories ?? [])
    .filter(row => !row.isDeferred && row.id !== undefined && !conversation.has(row.id))
    .reduce((sum, row) => sum + row.tokens, 0)
  return { tokens: context.tokens ?? fixed + guessed(rows), window: context.window, fixed }
}

const newSave = (memory: Memory, parts: readonly Part[]): Save => ({ parts, episodes: memory.episode ? [memory.episode] : [] })

/** Starts a fork that saves. False when none can be started here. */
async function startFork($: Engine, s: Session, save: Save, what: Request['what']): Promise<boolean> {
  const prompt = askForCheckpoint({ session: s.id, episode: s.memory!.episode, what })
  s.saves.push(save)
  try {
    const started = await $.agent.spawn({ subagentType: 'fork', description: 'Save a checkpoint to Munnin', prompt })
    if (started.deny !== undefined || !started.agentId) throw new Error(started.deny ?? 'no fork was started')
    save.fork = started.agentId
    if (s.ended.has(save.fork)) later($, () => settle($, s, save))
    return true
  } catch (error) {
    s.saves = s.saves.filter(each => each !== save)
    debug($, `joro-context: no fork, ${errorText(error)}`)
    return false
  }
}

/** Asks the conversation itself to save, in a turn of its own. */
async function askHere($: Engine, s: Session, save: Save, what: Request['what']) {
  save.isMainTurn = true
  s.saves.push(save)
  s.replies += 1
  const text = askForCheckpoint({ reply: s.replies, session: s.id, episode: s.memory!.episode, what })
  try {
    const sent = await $.prompt.submit({ text })
    if (sent.drop !== undefined) throw new Error(sent.drop)
    await remember($, s)
  } catch (error) {
    s.saves = s.saves.filter(each => each !== save)
    s.replies -= 1
    $.ui.log(`The save to Munnin could not be started, so the part that was cut stays in its file: ${errorText(error)}`)
  }
}

/**
 * Saves the parts that still wait in files, once after each message of the user, and never two saves at a time.
 * Without `mayAsk` only a fork may do it, since the conversation itself was just stopped.
 */
async function saveLeft($: Engine, s: Session, mayAsk = true) {
  if (s.isLooking || s.hasAsked || s.isTurnRunning || s.saves.length > 0) return
  s.isLooking = true
  try {
    const memory = s.memory!
    const parts: Part[] = []
    for (const part of unsaved(memory)) {
      if (await $.fs.exists(part.file!)) parts.push(part)
      else memory.parts = memory.parts.filter(each => each !== part) // another conversation took it over
    }
    if (parts.length === 0) return
    s.hasAsked = true
    const save: Save = { ...newSave(memory, parts), isFromFile: true }
    if (await startFork($, s, save, parts)) return
    if (mayAsk) await askHere($, s, save, parts)
    else s.hasAsked = false
  } finally {
    s.isLooking = false
  }
}

/** Runs after the reply has ended; a timer, because a hook would hold the turn open. */
function later($: Engine, work: () => Promise<void>) {
  $.clock.after(300, () => {
    void work().catch(error => debug($, `joro-context: ${errorText(error)}`))
  })
}

/** After a save has ended: forget the files if Munnin took it, else keep them for another try. */
async function settle($: Engine, s: Session, save: Save) {
  if (!s.saves.includes(save)) return
  s.saves = s.saves.filter(each => each !== save)
  const episode = save.fork === undefined ? s.savedInTurn : s.savedBy.get(save.fork)
  if (episode === undefined) {
    if (!save.isFromFile) return saveLeft($, s)
    $.ui.log('The part that was cut earlier could not be saved to Munnin. Its text stays in a file, and the save is tried again after your next message.')
    return
  }
  const memory = s.memory!
  s.hasAsked = false
  memory.episode = episode
  const files = new Set(save.parts.map(part => part.file))
  for (const part of memory.parts.filter(each => files.has(each.file))) {
    part.episode = episode
    delete part.file
  }
  memory.parts = memory.parts.filter(part => !(part.isForeign && part.episode))
  for (const file of files) {
    await $.fs.remove(file!).catch(() => {})
    await $.fs.remove(file!.replace(/\.md$/, '.json')).catch(() => {})
  }
  await remember($, s)
  $.ui.log('The part that was cut earlier is now saved in Munnin.')
  await saveLeft($, s) // another part may have waited for this save to end
}

/** Settles forks that ended without a word. */
async function findLost($: Engine, s: Session) {
  if (!s.saves.some(save => save.fork)) return
  const running = new Set((await $.agent.list()).filter(each => ['pending', 'running', 'paused'].includes(each.taskStatus)).map(each => each.id))
  for (const save of s.saves) if (save.fork && !running.has(save.fork)) await settle($, s, save)
}

/** The time that a part ends: when its first remaining message was sent, or now. */
async function partDates($: Engine, memory: Memory, next: string | undefined) {
  const startedAt = new Date((await $.session.usage()).startedAt).toISOString()
  const last = memory.parts.filter(part => !part.isForeign).at(-1)
  const from = [last?.to ?? startedAt, memory.wrapUp?.at ?? ''].sort().at(-1)!
  return { from, to: (next && memory.sent[next]) || (await now($)) }
}

function forget(memory: Memory, rows: readonly SessionMessage[]) {
  const gone = new Set(rows.map(row => row.handle))
  memory.arrivals = memory.arrivals.filter(arrival => !gone.has(arrival.after))
  for (const row of gone) if (row) delete memory.sent[row]
  memory.savedThrough = rows.at(-1)?.handle ?? memory.savedThrough
}

/** Runs a trim; when it fails, forgets everything it had noted, since nothing was trimmed. */
async function orAsBefore<T>(s: Session, work: () => Promise<T>): Promise<T> {
  const memory = JSON.stringify(s.memory)
  const repeated = [...s.repeated]
  try {
    return await work()
  } catch (error) {
    s.memory = JSON.parse(memory)
    s.repeated = repeated
    throw error
  }
}

async function writeWhole($: Engine, path: string, text: string) {
  await ensurePrivate($)
  const bytes = new TextEncoder().encode(text)
  await $.fs.write(path, text)
  const { size } = await $.fs.stat(path)
  if (size !== bytes.length) throw new Error(`${path} holds ${size} bytes of ${bytes.length}`)
  // One read answers 4 MiB at most, and must not end inside a character.
  for (let offset = 0, end = 0; offset < size; offset = end) {
    end = Math.min(offset + 3 * 1024 * 1024, size)
    while (end < size && (bytes[end]! & 0xc0) === 0x80) end -= 1
    const back = await $.fs.read(path, { offset, length: end - offset })
    if (back !== new TextDecoder().decode(bytes.subarray(offset, end))) throw new Error(`${path} reads back differently`)
  }
}

/** Hands the client the conversation without the cut, and notes what it needs to see later whether the client took it. */
async function without($: Engine, s: Session, rows: readonly SessionMessage[], cut: Cut, removed: Removed[], offered = cutRows(rows, cut)): Promise<SessionCompactResult> {
  const memory = s.memory!
  memory.removed = removed
  const hasRenewed = isRenewed(rows)
  const wrapUp = memory.wrapUp && {
    ...memory.wrapUp, isOutdated: isOutdated(rows, memory.wrapUp), renewedAt: hasRenewed ? memory.wrapUp.renewedAt : undefined,
  }
  const pointer: SessionMessage = { role: 'user', toolUses: [], text: pointerText(s.id, memory.parts, memory.removed, s.isMidJob ? s.repeated : [], wrapUp, hasRenewed) }
  const messages = trimmed(rows, cut, pointer)
  s.keptTexts = new Set(messages.filter(row => row.role === 'user' && row.text !== '').map(row => row.text))
  memory.before = messages.map(row => row.handle ?? null)
  memory.offered = offered.flatMap(row => row.handle ?? [])
  await remember($, s)
  return { messages }
}

/** One answer of a server, whole. The client puts a long one into a file and names that instead. */
async function wholeAnswer($: Engine, { tool, input }: Call, signal: AbortSignal): Promise<string> {
  const name = tool.split('__').at(-1)!
  // Not $.mcp.call: that cannot be stopped, and while one hangs the client holds every turn's end for a minute.
  const { deny, isError, text: given = '' } = await $.agent.call({ tool, input }, { signal })
  if (deny !== undefined) throw new Error(`${name} was refused: ${deny}`)
  if (isError) throw new Error(`${name} answered with an error`)
  const file = savedAnswer(given)
  const text = file ? await $.fs.read(file) : given
  if (file) {
    const { size } = await $.fs.stat(file)
    if (size > MOST_BYTES || new TextEncoder().encode(text).length !== size) throw new Error(`the answer of ${name}, ${size} bytes, could not be read whole`)
  }
  if (text.trim() === '') throw new Error(`${name} answered with nothing`)
  JSON.parse(text) // both servers answer in JSON; this throws when it was cut short, or is a notice in its place
  return text
}

/**
 * The conversation with a fresh awakening where the one from before the last
 * wrap-up stood: every half of it, or undefined and everything as it was.
 */
async function awakenAgain($: Engine, s: Session, rows: readonly SessionMessage[], room: number, mine: readonly string[]) {
  const { wrapUp, arrivals } = s.memory!
  if (!wrapUp || !isOutdated(rows, wrapUp)) return undefined
  if (!(await settings($)).renews) return void (s.awakening = 'kept: renewing is switched off')
  const renewal = renewalOf(rows, wrapUp, mine)
  if (!renewal) return void (s.awakening = 'kept: another agent awakened in the same turn')
  if (renewal.calls.length === 0) return void (s.awakening = 'kept: the turn of the old one was not found')
  const asked = await $.clock.now()
  const known = s.fetched?.id === wrapUp.id && asked - s.fetched.at < ASK_AGAIN_MS ? s.fetched : undefined
  if (known?.why) return void (s.awakening = known.why)
  const stop = new AbortController()
  s.renewing = renewal.calls
  try {
    const late = () => $.clock.sleep(RENEW_MS).then(() => { throw new Error(`no whole answer within ${RENEW_MS / 1000} seconds`) })
    const answers = known?.answers ?? await Promise.race([Promise.all(renewal.calls.map(call => wholeAnswer($, call, stop.signal))), late()])
    s.fetched = known ?? { id: wrapUp.id, at: asked, answers }
    const gone = renewal.groups.flatMap(group => group.gone).sort((a, b) => a - b).map(index => rows[index]!)
    const size = (some: readonly { length: number }[]) => some.reduce((sum, each) => sum + each.length, 0)
    const old = gone.reduce((sum, row) => sum + length(row), 0)
    if (size(answers) > Math.max(room * PER_TOKEN, old)) throw new Error(`the fresh one, ${size(answers)} characters, is larger than what a trim leaves`)
    const arrived = (row: SessionMessage) => arrivals.filter(each => each.after === row.handle && isHisText(each.text)).map(each => each.text)
    return { rows: renewed(rows, renewal, answers, arrived, asked), at: new Date(s.fetched.at).toISOString(), gone, files: new Set(renewal.files.map(samePath)), arrived }
  } catch (error) {
    s.awakening = `kept: ${reasonOf(error)}`
    s.fetched = { id: wrapUp.id, at: asked, why: s.awakening }
    return undefined
  } finally {
    s.renewing = []
    stop.abort()
  }
}

/** The one way to trim, for Claude's own request, a typed /compact and the mod's: a file, a fork that saves, and the cut. */
async function trim($: Engine, s: Session, all: readonly SessionMessage[], asked: 'user' | 'mod' | undefined): Promise<SessionCompactResult | Extract<Choice, { why: string }> | { why: typeof WAITING }> {
  const memory = s.memory!
  carryOver(s, all)
  const isMidJob = s.isTurnRunning // now, because Esc can end the turn while this waits
  const [{ keep, waitUntil }, size] = [await settings($), await sizes($, all)]
  if (asked === undefined && mayWait(size.tokens, size.window, waitUntil) && isSavingMemory(all, s.isRequestOver ? [] : s.request)) return { why: WAITING }
  const { mine, unsure } = agentsOf(all, memory.arrivals, memory.joined)
  memory.joined = mine.filter(agent => !unsure.includes(agent)) // his words may go with this trim
  s.others = unsure.length > 0 ? `kept: it is not certain whether the user asked for the awakening of ${unsure.join(', ')}` : undefined
  const save = lastSave(all)
  const file = savedAnswer(save?.text ?? '')
  const answer = file ? await $.fs.read(file).catch(() => undefined) : undefined
  const found = lastWrapUp(all, mine, answer)
  if (found && found.id !== memory.wrapUp?.id) {
    const { id, episode, agent, before } = found
    const at = memory.savedAt?.[id]
    memory.wrapUp = { id, episode, agent, before, ...(at && { at }) }
    delete memory.savedAt
    memory.episode = episode
  }
  s.unrecognised = notRecognised(all, mine, memory.wrapUp?.id, answer)
  // An earlier trim may have taken the call that loaded the procedure, and left the save.
  const wrapUp = memory.wrapUp && placeOf(all, memory.wrapUp.id)

  // The client did not take the last trim. Its part has its file and its save, so the same cut is offered again.
  const again = memory.offered && cutAgain(all, memory.offered, mine)
  if (again) return without($, s, all, again, await nowRemoved($, memory, all, cutRows(all, again)))

  s.isMidJob = isMidJob
  const facts = { keep, ...size, request: s.request, isTyped: asked === 'user', mine }
  const plain = chooseCut(all, facts)
  if ('why' in plain && plain.why !== 'no safe cut') return plain
  const inTokens = (some: readonly SessionMessage[]) =>
    (Math.max(size.tokens - size.fixed, 0) * some.reduce((sum, row) => sum + length(row), 0)) / Math.max(all.reduce((sum, row) => sum + length(row), 0), 1)
  /** Whether enough goes when these rows are cut so, a fresh awakening counted in. */
  const isHelp = (some: readonly SessionMessage[], cut: Cut) =>
    inTokens(all) - inTokens(trimmed(some, cut, { role: 'user', text: '', toolUses: [] })) >= excessOf(facts)! * leastShare(size.tokens, size.window)
  let fresh = await awakenAgain($, s, all, (size.window * keep) / 100, mine)
  let choice = plain
  if (fresh) {
    choice = chooseCut(fresh.rows, { ...facts, tokens: size.fixed + inTokens(fresh.rows) })
    const end = openingEnd(fresh.rows, mine)!
    if ('why' in choice) choice = { from: end, to: end, kept: [] } // the old awakening was enough
    if (isHelp(fresh.rows, choice)) {
      memory.wrapUp!.renewedAt = fresh.at
      s.awakening = 'renewed'
    } else {
      fresh = undefined
      choice = plain
      s.awakening = 'kept: with a fresh one too little could go'
    }
  }
  if ('why' in choice) return choice
  const whole = fresh?.rows ?? all
  const cut = choice
  if (!fresh && !isHelp(all, cut)) return { why: TOO_LITTLE }
  const going = new Set([...(fresh?.gone ?? []), ...cutRows(whole, cut)])
  const gone = all.filter(row => going.has(row))
  const seen = await nowRemoved($, memory, fresh ? [...all, ...whole.filter(row => row.handle === undefined)] : all, gone)
  // A file with an answer of the old awakening is out of date, so the note does not send the agent there.
  const removed = seen.filter(entry => !(entry.isFile && entry.name && fresh?.files.has(samePath(entry.name))))
  // What the wrap-up saved is not saved again. It had not seen what came while its save ran: messages, and results of calls beside it.
  const isSaved = (row: SessionMessage) => {
    if (!wrapUp) return false
    const index = all.indexOf(row)
    const isOwnResult = index === wrapUp.row && row.toolResults?.length === 1
    return index < wrapUp.call || ((index === wrapUp.call || isOwnResult) && !memory.arrivals.some(arrival => arrival.after === row.handle))
  }
  const said = withoutSaves(all, gone, [...(memory.onlySaved ?? []), ...(s.onlySaving === undefined ? [] : [s.onlySaving])])
  const rows = said.filter(row => !isSaved(row))
  // The first row that stays behind the cut; the user's last message always does.
  const next = all.indexOf(whole.slice(cut.to).find(row => row.handle !== undefined) ?? all.at(-1)!)

  // Messages typed during this job hang on tool results; repeat those that go and do not stand with the fresh awakening.
  if (isMidJob) {
    const start = all.findIndex(row => row.handle !== undefined && s.request.includes(row.handle)) // the first may be a row that the client hides
    const goneNow = gone.filter(row => all.indexOf(row) >= start)
    const placed = new Set(fresh?.gone.flatMap(fresh.arrived))
    s.repeated.push(...memory.arrivals.filter(({ after, text }) => goneNow.some(row => row.handle === after) && !placed.has(text)).map(arrival => arrival.text))
  }
  const told = fresh ? ' The agent was awakened again, because it had wrapped up.' : ''
  if (rows.length === 0) { // nothing that is not saved, or in a file already
    forget(memory, gone)
    const result = await without($, s, whole, cut, removed, gone)
    $.ui.log('The older part of this conversation was trimmed. It was saved in Munnin already.' + told)
    return result
  }
  const number = memory.rawCount + 1
  const base = `${await folderOf($, s.id)}/part-${number}`
  for (const [kind, text] of [['json', rawText(rows, memory.arrivals)], ['md', shortText(rows, memory.arrivals)]] as const) {
    await writeWhole($, `${base}.${kind}`, text).catch(error => {
      throw new Error(`part-${number}.${kind} could not be written whole: ${errorText(error)}`)
    })
  }
  const part: Part = { ...(await partDates($, memory, all[next]?.handle)), file: `${base}.md` }

  memory.rawCount = number
  memory.parts.push(part)
  forget(memory, gone)
  const result = await without($, s, whole, cut, removed, gone)

  // Last, so that a trim that fails before has no save running, and the next one does not save the same part again.
  // The client has trimmed nothing yet, so the fork still holds what is about to go.
  const from = Math.min(openingEnd(all, mine)!, all.indexOf(gone[0]!))
  const after = wrapUp && wrapUp.row >= from ? landmark(all, wrapUp.call) : undefined
  const what = {
    before: landmark(all, next), ...(after && { after }), awakenings: awakeningsWithin(all, after ? wrapUp!.row : from, next, mine),
    hasSaves: said.length < gone.length,
  }
  const isSaving = await startFork($, s, newSave(memory, [part]), what)
  if (!isSaving && !s.isTurnRunning) later($, () => saveLeft($, s))
  $.ui.log('The older part of this conversation was moved to a file and trimmed. ' +
    (isSaving ? 'It is being saved to Munnin in the background.' : 'It is saved to Munnin when no reply is running.') + told)
  return result
}

/** After a reply: when a trim was refused, or the client did not take it, the mod asks for it once more itself. */
async function retryTrim($: Engine, s: Session, reason: string) {
  const memory = s.memory!
  if (!s.isTrimDue && !memory.offered) return
  const rows = await allRows($, s.id)
  carryOver(s, rows)
  if (!s.isTrimDue && !memory.offered) return
  // The memory was saved, and the user may be done here, or the procedure waits for an answer. If not, Claude asks at the next message.
  if (isWrappedUp(rows) || (reason === 'answer' && isSavingMemory(rows, s.request))) return debug($, 'joro-context: no trim, the memory was just saved')
  if (s.isTurnRunning) return
  s.isTrimDue = true
  s.isRetrying = true
  // $.session.compact() is refused outside the terminal; the command is not.
  const { text } = await $.command.run({ command: 'compact' }).finally(() => { s.isRetrying = false })
  if (s.isTrimDue) $.ui.log(`This conversation is nearly full, and its older part could not be trimmed: ${text ?? 'the client gave no reason'}. It is tried again with your next message.`)
}

/** Takes over raw parts of conversations in this project that ended before their checkpoint. */
async function adopt($: Engine, s: Session) {
  const memory = s.memory!
  const { folder } = await settings($)
  for (const entry of await $.fs.list(folder)) {
    if (entry.kind !== 'dir' || entry.name === s.id) continue
    const path = `${folder}/${entry.name}/memory.json`
    const other: Memory | undefined = await $.fs.read(path).then(text => JSON.parse(text)).catch(() => undefined)
    if (!other || normal(other.cwd) !== normal(memory.cwd) || unsaved(other).length === 0) continue
    if ((await $.clock.now()) - Date.parse(other.aliveAt) < DEAD_MS) continue
    const left: Part[] = []
    for (const part of unsaved(other)) if (await $.fs.exists(part.file!)) left.push(part)
    if (left.length === 0) continue
    if (other.agent !== memory.agent) {
      $.ui.log(`A conversation of the agent "${other.agent}" in this project ended before its last part was saved to Munnin. Awaken that agent here to save it.`)
      continue
    }
    for (const part of left) {
      const base = `${await folderOf($, s.id)}/part-${memory.rawCount + 1}`
      try {
        // Only one conversation can win this move.
        await $.fs.rename(part.file!, `${base}.md`)
        await $.fs.rename(part.file!.replace(/\.md$/, '.json'), `${base}.json`)
      } catch {
        continue
      }
      memory.rawCount += 1
      memory.parts.push({ from: part.from, to: part.to, file: `${base}.md`, isForeign: true })
    }
    await remember($, s)
  }
}

async function publishState($: Engine, s: Session, tokens: number) {
  const { savedThrough, episode } = s.memory!
  const state = {
    session_id: s.id, reply_number: s.replies, context_tokens: tokens, measured_at: await now($),
    ...(savedThrough && { saved_through: savedThrough }), ...(episode && { episode_uuid: episode }),
  }
  await put($, `${await folderOf($, s.id)}/state.json`, JSON.stringify(state))
}

/** After a reply: publish the size, then do what waited for the turn to end. */
async function afterReply($: Engine, s: Session, reason: string) {
  const memory = s.memory
  const checkpoint = s.isCheckpointTurn ? s.saves.find(save => save.isMainTurn) : undefined
  s.isCheckpointTurn = false
  if (memory && s.onlySaving !== undefined) memory.onlySaved = [...(memory.onlySaved ?? []), s.onlySaving]
  s.onlySaving = undefined
  s.isRequestOver = true
  s.isTurnRunning = false
  if (!memory) return
  const { context } = await $.session.usage()
  if (context.tokens !== undefined && s.replies > 0) await publishState($, s, context.tokens)
  await remember($, s)
  later($, async () => {
    if (checkpoint) await settle($, s, checkpoint)
    if (s.isTurnRunning) return
    if (s.hasJustAwakened) {
      s.hasJustAwakened = false
      await adopt($, s)
    }
    await retryTrim($, s, reason)
    await saveLeft($, s, reason === 'answer')
  })
}

/** Notes the episodes that a save got in its own list. The client puts a long answer into a file and shows its start. */
async function noteListed($: Engine, s: Session, save: Save, answer: string) {
  const file = savedAnswer(answer)
  const whole = file ? await $.fs.read(file).catch(() => answer) : answer
  save.episodes.push(...episodesIn(whole, s.memory!.agents))
}

const episodeOf = (text: string | undefined, fallback: unknown) =>
  /"uuid"\s*:\s*"([0-9a-f-]{32,36})"/i.exec(text ?? '')?.[1] ?? (typeof fallback === 'string' ? fallback : undefined)

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    $.clock.every(BEAT_MS, () => {
      const s = session
      if (!s?.memory) return
      // A session that still holds an unsaved part shows that it is alive.
      if (unsaved(s.memory).length > 0) void remember($, s).catch(() => {})
      void findLost($, s).catch(() => {})
    })
    return next(e)
  }).catch(($, e, next) => next(e))

  on('prompt.submit', async ($, e, next) => {
    const s = await current($)
    if (isFromUser(e.origin)) s.hasAsked = false
    if (e.turnId !== undefined) { // joins the running job; no reply of its own
      s.onlySaving = undefined
      return next(e)
    }
    s.keptTexts.clear() // the client has appended the old rows by now
    s.replies += 1
    if (!s.memory) return next(e)
    await remember($, s)
    return next({ ...e, context: [...(e.context ?? []), replyNumber(s.replies)] })
  }).catch(($, e, next) => next(e))

  on('session.append', { door: ['prompt', 'command', 'delivery'] }, async ($, e, next) => {
    const stored = await next(e)
    if (e.agentId !== undefined) return stored
    const s = await current($)
    const text = e.message.content.map(block => (block.type === 'text' ? block.text : '')).join('\n')
    if (e.door !== 'delivery') {
      if (s.keptTexts.has(text)) return stored // most likely an old row again, after a trim
      if (s.isRequestOver) {
        s.request = []
        s.repeated = []
        s.isRequestOver = false
      }
      s.request.push(e.uuid)
      if (s.memory) s.memory.sent[e.uuid] = await now($)
    } else if (s.memory) {
      s.onlySaving = undefined
      const last = await $.session.messages({ last: 1 })
      const after = 'deny' in last ? undefined : last.at(-1)?.uuid
      if (after) s.memory.arrivals.push({ after, text })
      await remember($, s)
    }
    return stored
  }).catch(($, e, next) => next(e))

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      const s = await current($)
      s.isTurnRunning = true
      s.isCheckpointTurn = s.saves.some(save => save.isMainTurn) && e.text.includes(CHECKPOINT)
      if (s.isCheckpointTurn) s.savedInTurn = undefined
      s.onlySaving = s.isCheckpointTurn ? saveNumber(e.text) : undefined
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  on('tool.call', { tool: MUNNIN }, async ($, e, next) => {
    const answer = await next(e)
    if (answer.deny !== undefined || answer.isError) return answer
    const s = await current($)
    if (e.tool === 'mcp__munnin__awaken') {
      if (e.agentId !== undefined || !(await isAllowedToSave($))) return answer
      if (s.memory) {
        s.memory.agents = [...new Set([...s.memory.agents, String(e.domain)])]
        return answer
      }
      s.memory = await newMemory($, String(e.domain), s.replies)
      s.hasJustAwakened = true
      return { ...answer, context: [...(answer.context ?? []), NOTE] }
    }
    const save = savingIn(s, e.agentId)
    if (e.tool === 'mcp__munnin__list_memories') {
      if (save) await noteListed($, s, save, answer.text ?? '')
      return answer
    }
    const episode = episodeOf(answer.text, (e as { uuid?: unknown }).uuid)
    if (episode) save?.episodes.push(episode)
    const { tool_use_id: call } = e as { tool_use_id?: string }
    if (episode && call && s.memory && e.agentId === undefined && !s.isCheckpointTurn) {
      s.memory.savedAt = { ...s.memory.savedAt, [call]: await now($) }
    }
    if (episode && e.agentId !== undefined) s.savedBy.set(e.agentId, episode)
    else if (episode && s.isCheckpointTurn) s.savedInTurn = episode
    return answer
  }).catch(($, e, next) => next(e))

  // The client says of each call whether it only read; its server said so of the tool.
  on('tool.call', { tool: /^(mcp__|ReadMcpResourceTool$)/ }, async ($, e, next) => {
    const answer = await next(e)
    const memory = (await current($)).memory
    if (memory && isMcp(e.tool) && answer.deny === undefined && !answer.isError) {
      const others = memory.readers.filter(tool => tool !== e.tool)
      memory.readers = answer.isReadOnly ? [...others, e.tool] : others
    }
    return answer
  }).catch(($, e, next) => next(e))

  // A running save may read and write the mod's own files of this session without a question
  // to the user. The agent itself may read the shortened copies that are not in Munnin yet.
  on('tool.check', { tool: /^(Read|Write|Edit)$/ }, async ($, e, next) => {
    const verdict = await next(e)
    if (verdict.decision !== 'ask') return verdict
    const s = await current($)
    if (!s.memory) return verdict
    const path = (e.input as { file_path?: unknown }).file_path
    const isUnsavedPart = e.tool === 'Read' && unsaved(s.memory).some(part => normal(part.file!) === normal(String(path)))
    if (!isUnsavedPart && !savingIn(s, e.agentId)) return verdict
    if (!(await isOwnFile($, s, path))) return verdict
    const question = (await isAskedByEinherjar($, e.tool, verdict.rule)) ? { ...verdict, rule: undefined } : verdict
    return settled(question, true).decision === 'allow' ? { decision: 'allow' } : verdict
  }).catch(($, e, next) => next(e))

  on('tool.check', { tool: /^mcp__(munnin__awaken|hermod__awaken_coder)$/ }, async ($, e, next) => {
    const verdict = await next(e)
    const { renewing } = await current($)
    return settled(verdict, e.agentId === undefined && renewing.some(call => call.tool === e.tool && sameInput(call.input) === sameInput(e.input as Record<string, unknown>)))
  }).catch(($, e, next) => next(e))

  // The user approved the saves in advance, so what a running save needs of Munnin is not asked about.
  on('tool.check', { tool: /^mcp__munnin__/ }, async ($, e, next) => {
    const verdict = await next(e)
    if (e.tool_use_id === undefined) return verdict // a question about a call, not a call
    const s = await current($)
    const save = savingIn(s, e.agentId)
    const scope = { agents: s.memory?.agents ?? [], episodes: save?.episodes ?? [] }
    return settled(verdict, save !== undefined && isNeeded(e.tool, e.input as Record<string, unknown>, scope))
  }).catch(($, e, next) => next(e))

  on('turn.complete', async ($, e, next) => {
    const done = await next(e)
    try {
      const s = await current($)
      if (e.agentId === undefined) await afterReply($, s, e.reason)
      else {
        s.ended.add(e.agentId)
        const save = s.saves.find(each => each.fork === e.agentId)
        if (save) later($, () => settle($, s, save))
      }
    } catch (error) {
      debug($, `joro-context: ${errorText(error)}`)
    }
    return done
  })

  on('session.compact', async ($, e, next) => {
    if (!(await isAllowedToSave($))) return next(e)
    if (e.trigger === 'precompute') {
      if (e.agentId === undefined) await note($, { result: 'refused', by: 'mod', why: 'asked for ahead of time, which this mod does not do' })
      return { skip: 'joro-context: not needed' }
    }
    const isAuto = e.trigger === 'auto'
    // An agent in the background is left alone, and its many questions are not noted.
    if (e.agentId !== undefined) return isAuto ? { skip: 'joro-context: automatic compaction is off here' } : next(e)
    askedAt = Date.now() // no call to the client: the log must not be able to stop a trim
    const s = await current($)
    if (!s.memory) {
      if (!isAuto) return next(e)
      // Without an awakened agent there is nowhere to save, so nothing is compacted.
      const why = 'automatic compaction is off here, because no agent awakened'
      await note($, { result: 'refused', by: 'mod', why })
      return { skip: `joro-context: ${why}` }
    }
    const asked = isAuto ? undefined : s.isRetrying ? 'mod' : 'user'
    if (wasNotTaken(s.memory, e.messages)) await note($, { result: 'not taken', by: 'client', why: 'the client left the conversation as it was after the last trim' })
    s.awakening = s.unrecognised = s.others = undefined
    const done = await orAsBefore(s, () => trim($, s, e.messages, asked))
    if ('why' in done) {
      if (done.why !== 'small enough' && done.why !== WAITING) s.isTrimDue ||= asked !== 'user'
      await note($, { result: 'refused', by: 'mod', asked, why: done.why, awakening: s.awakening, wrapUp: s.unrecognised, others: s.others })
      return { skip: asked === 'user' ? nothingToTrim(done.why as Exclude<typeof done.why, typeof WAITING>) : `joro-context: ${done.why}` }
    }
    s.isTrimDue = false
    s.fetched = undefined
    await note($, { result: 'trimmed', by: 'mod', asked, awakening: s.awakening, wrapUp: s.unrecognised, others: s.others })
    return done
  }).catch(async ($, e, next) => {
    debug($, `joro-context: ${errorText(next.error)}`)
    if (e.trigger === 'precompute' || e.agentId !== undefined) return { skip: 'joro-context: not needed' }
    const isRetrying = session?.isRetrying === true
    if (session) session.isTrimDue ||= e.trigger === 'auto'
    const asked = e.trigger === 'auto' ? undefined : isRetrying ? 'mod' : 'user'
    await note($, { result: 'refused', by: 'mod', asked, why: reasonOf(next.error) })
    return { skip: 'joro-context could not move the older part to a file, so this conversation was left as it is' }
  })
}

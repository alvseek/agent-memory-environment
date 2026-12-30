import type { EngineInterface, Register, SessionCompactInput, SessionCompactResult, SessionMessage } from 'claude-code'
import {
  awakenings, awakeningsWithin, beginning, chooseCut, cutAt, cutRows, isFromUser, isWrappedUp, LIMITS, maySave, shouldSave, trimmed, turnStarts, type Choice, type Cut, type Limits,
} from './rule'
import { askRules, episodesIn, isEinherjarsRule, isNeeded, ownFile, place, savedAnswer, settled } from './allow'
import { argumentsOf, bounded, isMcp, removedSources, type Removed } from './sources'
import { argumentLine, askForCheckpoint, CHECKPOINT, errorText, NOTE, nothingToTrim, pointerText, rawText, reasonOf, replyNumber, shortText, withLine, type Arrival, type Part, type Request, type TrimLine } from './words'

// joro-context keeps one Claude Code conversation going for days: at a limit it
// has a fork of the conversation save the oldest part to Munnin, and only then
// trims it. Nothing is cut that is not saved, and the awakening is never cut.
//
// A fork is a background copy of the conversation with its whole context. It
// reads that from the prompt cache, and the conversation goes on meanwhile. Where
// none can be started, the conversation itself is asked, in a turn of its own.
//
// Everything is stored per session under ~/.joro/context/<session id>/:
//   state.json    size and reply number for other tools (contract C-4), no text
//   memory.json   what this mod must remember across a resume
//   part-*.json   a raw part cut in the middle of a job, until it is in Munnin
//   part-*.md     the same part, shortened for the agent to read
//   trims.log     what became of each emergency trim; guard/refuse.sh writes there too

type Engine = EngineInterface
type Config = Limits & { folder: string }

type Memory = {
  agent: string
  /** Every agent that awakened here; the first is `agent`. */
  agents: string[]
  cwd: string
  replies: number
  parts: Part[]
  /** Row ids as they stood before the last trim, in the order it left them; see carryOver. */
  before?: (string | null)[]
  /** How many raw parts were ever written; names the next one. */
  rawCount: number
  /** When each message that began a turn was sent, by row id. */
  sent: Record<string, string>
  arrivals: Arrival[]
  /** What trims took out of the conversation and was not seen again since. */
  removed: Removed[]
  /** MCP tools of which the client said that a call only read. */
  readers: string[]
  savedThrough?: string
  episode?: string
  /** Last sign of life of a session that still holds an unsaved raw part. */
  aliveAt: string
}

/** A checkpoint that is being saved. */
type Save = {
  what: Request['what']
  /** The first message that stays, by row id; absent when the part was cut already. */
  cut?: string
  /** Raw parts that this checkpoint covers. */
  parts: readonly Part[]
  /** Episodes that it may add to without a question: see allow.ts. */
  episodes?: string[]
  /** The fork that saves; absent until it has started, and when the conversation itself is asked. */
  fork?: string
  isMainTurn?: true
  /** Started by the backstop. If it fails, the raw part is saved from its file later. */
  isBackstop?: true
}

type Session = {
  id: string
  memory: Memory | undefined
  replies: number
  /** Rows that hold the request being worked on now. */
  request: string[]
  /** Messages that arrived during the running job and whose row was cut since. */
  repeated: string[]
  /** The next message begins a new request. */
  isRequestOver: boolean
  isTurnRunning: boolean
  saves: Save[]
  /** What Munnin took from each fork, and which forks have ended. */
  savedBy: Map<string, string>
  ended: Set<string>
  /** A checkpoint was started and the user has not written since. */
  hasAsked: boolean
  /** One look at whether a checkpoint is due at a time, so that two never start. */
  isConsidering: boolean
  isCheckpointTurn: boolean
  savedInTurn: string | undefined
  /** Saved, and waiting for the running turn to end before the trim. */
  ready: Save | undefined
  /** Set just before the mod's own /compact; a person's /compact looks the same otherwise. */
  approved: Save | undefined
  hasTrimmed: boolean
  hasJustAwakened: boolean
}

const MUNNIN = ['mcp__munnin__awaken', 'mcp__munnin__list_memories', 'mcp__munnin__create_episode', 'mcp__munnin__prepend_episode_entry'] as const
const BEAT_MS = 60_000
const DEAD_MS = 5 * BEAT_MS

let config: Promise<Config> | undefined
let saves: Promise<boolean> | undefined
let session: Session | undefined
let opening: Promise<Session> | undefined
let privacy: Promise<void> | undefined
let writing: Promise<unknown> = Promise.resolve()
/** When the client asked for the emergency trim that runs now. */
let askedAt: number | undefined

const now = async ($: Engine) => new Date(await $.clock.now()).toISOString()
const debug = ($: Engine, text: string) => $.ui.log(text, { to: 'debug' })
const normal = (path: string) => path.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase()

const usualFolder = async ($: Engine) => `${(await $.env.get('USERPROFILE')) ?? (await $.env.get('HOME'))}/.joro/context`

async function loadConfig($: Engine): Promise<Config> {
  const given = JSON.parse(await $.fs.read(`${$.plugin.root}/config.json`).catch(() => '{}'))
  const percent = (value: unknown, usual: number) => (typeof value === 'number' && value > 0 && value < 100 ? value : usual)
  return {
    trimAt: percent(given.trim_at_percent, LIMITS.trimAt),
    keep: percent(given.keep_percent, LIMITS.keep),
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
const wasNotTaken = ({ before }: Memory, rows: readonly SessionMessage[]) =>
  before !== undefined && rows.some(row => row.handle !== undefined && before.includes(row.handle))

/** Adds a line to this session's log. Never throws, and never holds up a trim for long: a trim matters more than its log. */
async function note($: Engine, line: Pick<TrimLine, 'result' | 'by' | 'why'>) {
  const write = async () => {
    const now = Date.now()
    const { context } = await $.session.usage()
    const folder = await settings($).then(({ folder }) => folder, () => usualFolder($))
    const path = `${folder}/${await $.session.id()}/trims.log`
    const log = (await $.fs.exists(path)) ? await $.fs.read(path) : ''
    const { result, by, why } = line
    await $.fs.write(path, withLine(log, {
      at: new Date(now).toISOString(), result, by, tokens: context.tokens ?? null,
      ...(by === 'mod' && askedAt !== undefined && { ms: now - askedAt }), ...(why !== undefined && { why }),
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
  for (const save of [...s.saves, s.ready, s.approved]) if (save?.cut) save.cut = move(save.cut)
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

/** Notes what this cut takes out of the conversation, for the pointer. */
async function noteRemoved($: Engine, memory: Memory, rows: readonly SessionMessage[], cut: Cut) {
  const list = bounded(removedSources(rows, cut, memory.removed, new Set(memory.readers)))
  memory.removed = await Promise.all(list.map(async ({ input, ...entry }) => (input ? { ...entry, about: await inWords($, input) } : entry)))
}

/** Trims, and notes the row ids that the client is about to replace. */
async function trim($: Engine, s: Session, rows: readonly SessionMessage[], cut: Cut, repeated: readonly string[]): Promise<SessionCompactResult> {
  const memory = s.memory!
  await noteRemoved($, memory, rows, cut)
  const pointer: SessionMessage = { role: 'user', toolUses: [], text: pointerText(s.id, memory.parts, memory.removed, repeated) }
  const messages = trimmed(rows, cut, pointer)
  memory.before = messages.map(row => row.handle ?? null)
  return { messages }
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
    id, memory, replies: memory?.replies ?? 0, request: [], repeated: [], isRequestOver: true, isTurnRunning: false,
    saves: [], savedBy: new Map(), ended: new Set(), hasAsked: false, isConsidering: false, isCheckpointTurn: false,
    savedInTurn: undefined, ready: undefined, approved: undefined, hasTrimmed: false, hasJustAwakened: false,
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

async function sizes($: Engine) {
  const { context } = await $.session.usage({ breakdown: 'summary' })
  const conversation = new Set(['messages', 'free_space', 'autocompact_buffer', 'compact_buffer'])
  const fixed = (context.breakdown?.categories ?? [])
    .filter(row => !row.isDeferred && row.id !== undefined && !conversation.has(row.id))
    .reduce((sum, row) => sum + row.tokens, 0)
  return { tokens: context.tokens ?? 0, window: context.window, fixed }
}

/** Starts a fork that saves. False when none can be started here. */
async function startFork($: Engine, s: Session, save: Save): Promise<boolean> {
  save.episodes = s.memory!.episode ? [s.memory!.episode] : []
  const prompt = askForCheckpoint({ session: s.id, episode: s.memory!.episode, what: save.what })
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

/** Asks the conversation itself for the checkpoint, in a turn of its own. */
async function askHere($: Engine, s: Session, save: Save) {
  save.isMainTurn = true
  save.episodes = s.memory!.episode ? [s.memory!.episode] : []
  s.saves.push(save)
  s.replies += 1
  const text = askForCheckpoint({ reply: s.replies, session: s.id, episode: s.memory!.episode, what: save.what })
  try {
    const sent = await $.prompt.submit({ text })
    if (sent.drop !== undefined) throw new Error(sent.drop)
    await remember($, s)
  } catch (error) {
    s.saves = s.saves.filter(each => each !== save)
    s.replies -= 1
    $.ui.log(`The checkpoint could not be started, so nothing was trimmed: ${errorText(error)}`)
  }
}

async function start($: Engine, s: Session, save: Save) {
  s.hasAsked = true
  if (!(await startFork($, s, save))) await askHere($, s, save)
}

/** What to save now: raw parts first, else the older part of the conversation. */
async function plan($: Engine, s: Session, isTyped = false): Promise<Save | Extract<Choice, { why: string }>> {
  const waiting: Part[] = []
  for (const part of unsaved(s.memory!)) {
    if (await $.fs.exists(part.file!)) waiting.push(part)
    else s.memory!.parts = s.memory!.parts.filter(each => each !== part) // another conversation took it over
  }
  if (waiting.length > 0) return { what: waiting, parts: waiting }
  const rows = await allRows($, s.id)
  carryOver(s, rows)
  const choice = chooseCut(rows, { limits: await settings($), ...(await sizes($)), midJob: false, request: [], isTyped })
  if ('why' in choice) return choice
  const row = rows[choice.to]!
  return { what: { before: beginning(row), awakenings: awakeningsWithin(rows, choice.from, choice.to) }, cut: row.handle!, parts: [] }
}

/** Runs after the reply has ended; a timer, because a hook would hold the turn open. */
function later($: Engine, work: () => Promise<void>) {
  $.clock.after(300, () => {
    void work().catch(error => debug($, `joro-context: ${errorText(error)}`))
  })
}

/** After a checkpoint has ended: trim if Munnin took it, else leave everything as it is. */
async function settle($: Engine, s: Session, save: Save) {
  if (!s.saves.includes(save)) return
  s.saves = s.saves.filter(each => each !== save)
  const episode = save.fork === undefined ? s.savedInTurn : s.savedBy.get(save.fork)
  if (episode === undefined) {
    if (save.isBackstop) return s.isTurnRunning ? undefined : consider($, s, 'answer')
    $.ui.log('The checkpoint was not saved to Munnin, so nothing was removed. It will be tried again after your next message.')
    return
  }
  const memory = s.memory!
  s.hasAsked = false
  memory.episode = episode
  if (save.cut !== undefined) {
    await remember($, s)
    if (s.isTurnRunning) s.ready = save
    else await trimNow($, s, save)
    return
  }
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
}

async function trimNow($: Engine, s: Session, save: Save) {
  s.approved = save
  s.hasTrimmed = false
  // $.session.compact() is refused outside the terminal; the command is not.
  const { text } = await $.command.run({ command: 'compact' }).finally(() => { s.approved = undefined })
  $.ui.log(s.hasTrimmed
    ? 'The older part of this conversation was saved to Munnin and trimmed.'
    : `The checkpoint was saved to Munnin, but nothing was trimmed: ${text ?? 'the client gave no reason'}`)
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
  return { from: last?.to ?? startedAt, to: (next && memory.sent[next]) || (await now($)) }
}

function forget(memory: Memory, rows: readonly SessionMessage[]) {
  const gone = new Set(rows.map(row => row.handle))
  memory.arrivals = memory.arrivals.filter(arrival => !gone.has(arrival.after))
  for (const row of gone) if (row) delete memory.sent[row]
  memory.savedThrough = rows.at(-1)?.handle ?? memory.savedThrough
}

/** Runs a trim; when it fails, forgets everything it had noted, since nothing was trimmed. */
async function orAsBefore(s: Session, work: () => Promise<SessionCompactResult>): Promise<SessionCompactResult> {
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

/** The trim after a checkpoint that Munnin has taken. */
async function trimSaved($: Engine, s: Session, e: SessionCompactInput, approved: Save): Promise<SessionCompactResult> {
  const memory = s.memory!
  carryOver(s, e.messages)
  const cut = cutAt(e.messages, e.messages.findIndex(row => row.handle === approved.cut))
  if (!cut) return { skip: 'joro-context: the saved part is no longer in the conversation' }
  memory.parts.push({ ...(await partDates($, memory, approved.cut)), episode: memory.episode! })
  forget(memory, cutRows(e.messages, cut))
  const result = await trim($, s, e.messages, cut, [])
  await remember($, s)
  s.hasTrimmed = true
  return result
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

/** The backstop: Claude is about to compact by itself, most often in the middle of a job. */
async function trimRaw($: Engine, s: Session, e: SessionCompactInput): Promise<SessionCompactResult> {
  const memory = s.memory!
  carryOver(s, e.messages)
  const choice = chooseCut(e.messages, { limits: await settings($), ...(await sizes($)), midJob: true, request: s.request })
  if ('why' in choice) return { skip: `joro-context: ${choice.why}` }
  const rows = cutRows(e.messages, choice)
  const number = memory.rawCount + 1
  const base = `${await folderOf($, s.id)}/part-${number}`
  for (const [kind, text] of [['json', rawText(rows, memory.arrivals)], ['md', shortText(rows, memory.arrivals)]] as const) {
    await writeWhole($, `${base}.${kind}`, text).catch(error => {
      throw new Error(`part-${number}.${kind} could not be written whole: ${errorText(error)}`)
    })
  }

  // Messages typed during this job hang on tool results; repeat those that go.
  const start = e.messages.findIndex(row => row.handle !== undefined && row.handle === s.request[0])
  const goneNow = new Set(rows.filter(row => e.messages.indexOf(row) >= start).map(row => row.handle))
  s.repeated.push(...memory.arrivals.filter(arrival => goneNow.has(arrival.after)).map(arrival => arrival.text))

  // Nothing is trimmed yet, so a fork started here still holds what is about to go.
  const part: Part = { ...(await partDates($, memory, e.messages[choice.to]?.handle)), file: `${base}.md` }
  const awakenings = awakeningsWithin(e.messages, choice.from, e.messages.length)
  const isSaving = await startFork($, s, { what: { awakenings }, parts: [part], isBackstop: true })

  memory.rawCount = number
  memory.parts.push(part)
  forget(memory, rows)
  const result = await trim($, s, e.messages, choice, s.repeated)
  await remember($, s)
  $.ui.log('This conversation is nearly full, so its older part was moved to a file and trimmed. ' +
    (isSaving ? 'It is being saved to Munnin in the background.' : 'It is saved to Munnin when this job ends.'))
  return result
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
  s.isRequestOver = true
  s.isTurnRunning = false
  if (!memory) return
  const { context } = await $.session.usage()
  if (context.tokens !== undefined && s.replies > 0) await publishState($, s, context.tokens)
  await remember($, s)
  if (checkpoint) return later($, () => settle($, s, checkpoint))
  later($, async () => {
    const { ready } = s
    if (ready && !s.isTurnRunning) {
      s.ready = undefined
      return trimNow($, s, ready)
    }
    if (s.hasJustAwakened) {
      s.hasJustAwakened = false
      await adopt($, s)
    }
    await consider($, s, reason)
  })
}

/** Starts a checkpoint when one is due. */
async function consider($: Engine, s: Session, reason: string) {
  if (s.isConsidering || s.saves.length > 0 || s.ready || s.approved) return
  s.isConsidering = true
  try {
    await startIfDue($, s, reason)
  } finally {
    s.isConsidering = false
  }
}

async function startIfDue($: Engine, s: Session, reason: string) {
  const { context } = await $.session.usage()
  const moment = {
    limits: await settings($), tokens: context.tokens ?? 0, window: context.window, reason,
    hasRawPart: unsaved(s.memory!).length > 0, hasAsked: s.hasAsked,
  }
  if (!shouldSave(moment)) return
  // The wrap-up saved it all, and the user may be done here. A part that waits in a file is saved all the same.
  if (!moment.hasRawPart && isWrappedUp(await allRows($, s.id))) return debug($, 'joro-context: no checkpoint, just wrapped up')
  const next = await plan($, s)
  if ('why' in next) return debug($, `joro-context: no checkpoint, ${next.why}`)
  await start($, s, next)
}

/** Notes the episodes that a save got in its own list. The client puts a long answer into a file and shows its start. */
async function noteListed($: Engine, s: Session, save: Save, answer: string) {
  const file = savedAnswer(answer)
  const whole = file ? await $.fs.read(file).catch(() => answer) : answer
  save.episodes?.push(...episodesIn(whole, s.memory!.agents))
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
    if (isFromUser(e.origin)) s.hasAsked = s.saves.some(save => !save.isBackstop)
    if (e.turnId !== undefined) return next(e) // joins the running job; no reply of its own
    s.replies += 1
    if (!s.memory) return next(e)
    await remember($, s)
    return next({ ...e, context: [...(e.context ?? []), replyNumber(s.replies)] })
  }).catch(($, e, next) => next(e))

  on('session.append', { door: ['prompt', 'command', 'delivery'] }, async ($, e, next) => {
    const stored = await next(e)
    if (e.agentId !== undefined) return stored
    const s = await current($)
    if (e.door !== 'delivery') {
      if (s.isRequestOver) {
        s.request = []
        s.repeated = []
        s.isRequestOver = false
      }
      s.request.push(e.uuid)
      if (s.memory) s.memory.sent[e.uuid] = await now($)
    } else if (s.memory) {
      const last = await $.session.messages({ last: 1 })
      const after = 'deny' in last ? undefined : last.at(-1)?.uuid
      const text = e.message.content.map(block => (block.type === 'text' ? block.text : '')).join('\n')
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
    if (episode) save?.episodes?.push(episode)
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
    const s = e.agentId === undefined ? await current($) : undefined
    if (e.trigger === 'auto') {
      // An agent in the background is left alone, and its many questions are not noted.
      if (!s) return { skip: 'joro-context: automatic compaction is off here' }
      askedAt = Date.now() // no call to the client: the log must not be able to stop a trim
      if (s.memory && wasNotTaken(s.memory, e.messages)) await note($, { result: 'not taken', by: 'client', why: 'the client left the conversation as it was after the last trim' })
      // Without an awakened agent there is nowhere to save, so nothing is compacted.
      const done = s.memory
        ? await orAsBefore(s, () => trimRaw($, s, e))
        : { skip: 'joro-context: automatic compaction is off here, because no agent awakened' }
      await note($, done.skip === undefined ? { result: 'trimmed', by: 'mod' } : { result: 'refused', by: 'mod', why: done.skip.replace('joro-context: ', '') })
      return done
    }
    if (!s?.memory) return next(e)
    const { approved } = s
    if (approved) return orAsBefore(s, () => trimSaved($, s, e, approved))
    if (s.saves.length > 0 || s.ready) return { skip: 'A checkpoint is already being saved to Munnin; the trim follows it.' }
    const choice = await plan($, s, true)
    if ('why' in choice) return { skip: nothingToTrim(choice.why, (await settings($)).keep) }
    later($, () => start($, s, choice))
    return { skip: 'Saving to Munnin first. You can go on; this conversation is trimmed as soon as that has succeeded.' }
  }).catch(async ($, e, next) => {
    debug($, `joro-context: ${errorText(next.error)}`)
    if (e.trigger === 'auto' && e.agentId === undefined) await note($, { result: 'refused', by: 'mod', why: reasonOf(next.error) })
    return { skip: 'joro-context could not save this conversation, so it was left as it is' }
  })
}

import type { EngineInterface, Register } from 'claude-code'
import { fromOldPage } from './old-page'
import { callOf, finished, fromRows, his, joined, MOST, shortened, stored, withDelivered, type Call, type Exchange, type Part, type Words } from './reading'
import { agentIn, AWAKENING, fitted, FROM_PERSON, leftRunning, line, linesOf, nameOf, NO_COMMAND, NOTE, NOT_ASKED, noteText, refusal, renewed, spoken, SWITCH, SWITCH_TOOL, switchTo, whyBack, whyNot, wishOf, type FromSpeech, type Note, type Renewed, type ToSpeech, type Work } from './talk'

// joro-voice connects one Claude Code conversation to the speech program, which
// it starts as its own child process. Nothing listens for other programs.
//
// Nothing starts by itself: only `/talk`, typed by the person, starts the speech
// program. So the idle second process of the VS Code extension, a headless run or
// a subagent never opens a microphone.

type Engine = EngineInterface
type Child = Awaited<ReturnType<Engine['process']['open']>>['token']
type Voice = { child: Child; session: string; isReady: boolean; isLeaving: boolean; dropTool?: () => Promise<void> }

/**
 * The conversation for reading, in memory from its first message in this
 * process on, because a trim takes older ones out of the client's reach. The
 * speech program gets it, and writes it down, only while voice is on and once
 * he has asked for it: `isFollowed`.
 */
type Reading = { session: string; exchanges: Exchange[]; isFollowed?: boolean; agent?: string }

const PREFIX = 'joro-talk-'
/** The speech program keeps the talks as long. */
const KEEP_DAYS = 14
/** So much of a call is looked through for credentials. */
const LOOKED_THROUGH = 20_000
const STOPPED = 'Stopped by the user.'
/** Lets the answer of a stopped tool settle before its turn ends; proven with this value. */
const SETTLE_MS = 100
/** An agent has 5 seconds to answer that he may come. */
const SWITCH_MS = 8000
/** Words that are not in the conversation after this time are shown as waiting. */
const WAITING_MS = 400

let voice: Voice | undefined
let reading: Reading | undefined
let gathering: Promise<unknown> | undefined
/**
 * The client puts the rows that a trim or a compaction kept into the
 * conversation again, through the doors they first came in by, most often with
 * new ids: first the boundary, then these, before anything new. No model request
 * runs meanwhile, and a real reply comes only from one. So until the next
 * request begins, a "response" is an old one.
 */
let isKeptAgain = false
let turn: string | undefined
/** The newest message came from him, and he began the running turn with it. The text alone cannot prove that. */
let isNextHis = false
let isHisTurn = false
/** Wishes to switch him that the speech program has not answered yet, by a number. */
const wishes = new Map<string, (answer: { is_done: boolean; text: string }) => void>()
let lastWish = 0
/** The running turn was not begun by the person, and has said nothing yet. */
let isUnasked = false
/** His words are in the running turn, and Claude has written and called nothing since. */
let isUnanswered = false
/** Words that the client has taken and that are not in the conversation yet. */
const waiting = new Set<Words>()
/** One for each tool call of the main conversation that runs now: what ends it, and its name. */
const running = new Map<() => void, string>()
/** Tools that Claude called in this step and that have not begun, by the id of the call. */
const wanted = new Map<string, string>()
/** What the bar was told last of the running turn, and when. The turn's beginning is known also while voice is off. */
let told: { work: string; at: number } | undefined
let began = 0
/** Requests of this step that failed, and what came since the last one. */
let failed = { count: 0, since: 0 }
/** Shells and monitors that went to the background. */
const background = new Set<string>()
/** What the speech program said is done in order, so that a stop comes before the words after it. */
let work: Promise<unknown> = Promise.resolve()
/** What stands on the page of the reply that Claude writes now: one for each block of text, and what came of it so far. */
let drafts: { index: number; part: Words; came: string }[] = []
/** What was said is noted one after the other. */
let noting: Promise<unknown> = Promise.resolve()
/** The last request that the bar and the store know of. */
let lastRequest: { session: string } & Renewed | undefined

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error))
const debug = ($: Engine, text: string) => $.ui.log(`joro-voice: ${text}`, { to: 'debug' })

async function tell($: Engine, message: ToSpeech) {
  const { child } = voice ?? {}
  if (child === undefined) return
  await $.process.send({ token: child, text: line(message) }).catch(error => debug($, errorText(error)))
}

/** Stops the reply and the tool that runs now; with `everything` also what runs in the background. */
async function stop($: Engine, scope: 'reply' | 'everything') {
  if (running.size > 0) {
    for (const end of running.keys()) end()
    running.clear()
    await $.clock.sleep(SETTLE_MS)
  }
  if (turn !== undefined) {
    const turnId = turn
    turn = undefined
    await $.turn.abort({ turnId }).catch(error => debug($, errorText(error))) // it may have ended by itself
  }
  if (scope === 'reply') return
  const agents = (await $.agent.list()).filter(agent => ['pending', 'running', 'paused'].includes(agent.taskStatus)).map(agent => agent.id)
  const ids = [...agents, ...background]
  background.clear()
  const failed: string[] = []
  await Promise.all(ids.map(id => $.tool.call({ tool: 'TaskStop', task_id: id }).catch(error => failed.push(errorText(error)))))
  for (const why of failed) debug($, why) // most often it had ended already
  if (failed.some(why => why.includes('no tool named'))) {
    await tell($, { kind: 'warning', text: 'Background work goes on: this session has no tool to stop it.' })
  }
}

// ---- how the reply goes on ----------------------------------------------------------

const SIGN_MS = 1000

/** The same again only as a sign of life, once a second. */
function progress($: Engine, now: Work) {
  if (!voice) return
  const text = JSON.stringify(now)
  if (text === told?.work && Date.now() - told.at < SIGN_MS) return
  told = { work: text, at: Date.now() }
  void tell($, { kind: 'work', ...now })
}

/** Tools that run, or else those that have not begun. */
function tools($: Engine) {
  const [now, names] = running.size > 0 ? ['tool' as const, [...running.values()]] : ['wants' as const, [...wanted.values()]]
  if (names.length > 0) progress($, { now, name: names[0]!, count: names.length })
}

/** Every failed request leaves one opaque piece and a notice; an answer begins with two pieces and has no notice. */
function came($: Engine, kind: string) {
  failed.since++
  if (kind === 'thinking') progress($, { now: 'thinks' })
  else if (kind === 'text' || kind === 'tool' || kind === 'input') progress($, { now: 'writes' })
  else if (failed.count > 0 && failed.since === 2) progress($, { now: 'asked' })
}

/** Whose voice this is. */
const hello = ($: Engine, session: string) =>
  tell($, { kind: 'hello', session_id: session, typed: true, ...(reading?.agent && { name: reading.agent }) })

// ---- the age of the prompt cache -----------------------------------------------------

const CACHE = 'cache-'

/**
 * Whatever began it, each request of this conversation makes its cache new. After
 * a restart the client tells nothing until the next request, so the last one is
 * kept in the mod's own store: a time and a lifetime. Also while voice is off,
 * or an old time would stand there for the newest.
 */
async function noteRequest($: Engine) {
  const session = await $.session.id()
  const now = renewed((await $.session.usage()).promptCache)
  if (!now) {
    if (lastRequest) await tell($, { kind: 'cache' }) // the client had one and has none any more, as after /clear
    lastRequest = undefined
    return
  }
  if (lastRequest?.session === session && lastRequest.at === now.at && lastRequest.lifetime === now.lifetime) return
  lastRequest = { session, ...now }
  await tell($, { kind: 'cache', ...now })
  await $.store.set(CACHE + session, now)
}

/** What is known when voice is switched on. */
async function showCache($: Engine, session: string) {
  const now = renewed((await $.session.usage()).promptCache) ?? (await $.store.get(CACHE + session)) as Renewed | undefined
  if (now) await tell($, { kind: 'cache', ...now })
}

async function forgetOldRequests($: Engine) {
  const oldest = (await $.clock.now()) - KEEP_DAYS * 86_400_000
  for (const key of await $.store.keys()) {
    if (key.startsWith(CACHE) && ((await $.store.get(key)) as Renewed).at < oldest) await $.store.delete(key)
  }
}

// ---- the talk to read --------------------------------------------------------------

/** Beside the mod: in the person's own profile, which other accounts of this PC cannot read. */
const folderOf = ($: Engine) => `${$.plugin.root.replace(/\\/g, '/').replace(/\/[^/]*$/, '')}/reading`

/** Masks the credentials that the client finds. What could not be looked through is not shown. */
async function mask($: Engine, calls: readonly Call[]) {
  await Promise.all(calls.map(async call => {
    const { text } = call
    call.text = 'not shown'
    try {
      call.text = shortened(String(await $.session.redact(text.slice(0, LOOKED_THROUGH))), text.length)
    } catch (error) {
      debug($, errorText(error))
    }
  }))
}

/** Notes what was said. A new exchange begins with the person, or with a turn that nobody asked for. */
function note($: Engine, made: Part, isNew: boolean): Promise<void> {
  const done = noting.then(async () => {
    if (made.who === 'tools') await mask($, made.calls)
    await gather($)
    if (!reading) return
    const { exchanges } = reading
    const last = exchanges.at(-1)?.parts.at(-1)
    let part = made
    if (!isNew && made.who === 'tools' && last?.who === 'tools') { // tools one after the other are one part
      last.calls.push(...made.calls)
      part = last
    } else {
      if (isNew || exchanges.length === 0) exchanges.push({ number: (exchanges.at(-1)?.number ?? 0) + 1, at: await $.clock.now(), parts: [] })
      exchanges.at(-1)!.parts.push(part)
      exchanges.splice(0, exchanges.length - MOST)
    }
    show($, part)
  })
  noting = done.catch(error => debug($, errorText(error)))
  return done
}

/** Tells the page that this part is new or has changed. */
function show($: Engine, part: Part) {
  if (!voice || !reading?.isFollowed) return
  const { exchanges } = reading
  const exchange = exchanges.findLast(each => each.parts.includes(part))
  if (!exchange) return
  const { number, at, parts } = exchange
  void tell($, { kind: 'part', id: talkOf(reading.session), first: exchanges[0]!.number, number, ...(at !== undefined && { at }), index: parts.indexOf(part), part })
}

/** Each paragraph of a running reply as soon as it is finished. */
function grow($: Engine, index: number, piece: string) {
  if (!voice || !reading?.isFollowed) return
  let block = drafts.find(each => each.index === index)
  if (!block) drafts.push(block = { index, came: '', part: { who: 'claude', text: '', state: 'running' } })
  block.came += piece
  if (!piece.includes('\n')) return
  const text = finished(block.came)
  if (text === block.part.text) return
  const isFirst = block.part.text === ''
  block.part.text = text
  if (isFirst) void note($, block.part, isUnasked)
  else show($, block.part)
  isUnasked = false
}

/** The request failed, and Claude begins this reply anew. */
function startAnew($: Engine) {
  for (const { part } of drafts) {
    part.text = ''
    show($, part)
  }
  drafts = []
}

/** No more of it comes, unless the whole reply still does. What he has read already stays. */
function cut($: Engine) {
  for (const { part } of drafts) {
    part.state = 'cut'
    show($, part)
  }
}

/** The reply as it went into the conversation takes the place of what was shown of it. */
function noteReply($: Engine, text: string) {
  const shown = drafts.filter(({ part }) => part.text !== '' && text.includes(part.text))
  drafts = drafts.filter(each => !shown.includes(each))
  const [first, ...others] = shown.map(({ part }) => part)
  if (!first) return void note($, { who: 'claude', text }, isUnasked)
  first.text = text
  for (const part of others) part.text = ''
  for (const part of [first, ...others]) {
    delete part.state
    show($, part)
  }
}

/** Sees to it that `reading` is this conversation's. Must have ended before a new message goes in, or that is noted twice. */
async function gather($: Engine) {
  const session = await $.session.id() // /clear goes on under another id
  if (reading?.session === session) return
  gathering ??= readBack($, session)
    .then(found => { reading = { session, ...found } })
    .finally(() => { gathering = undefined })
  await gathering
}

/**
 * What was said before. Read by id, the rows begin at the last compaction and
 * come once each; other reads hold the kept rows a second time. What is older
 * stands on the page, if he ever asked for one. Messages that came in the middle
 * of a turn are only in the API form.
 */
async function readBack($: Engine, session: string): Promise<{ exchanges: Exchange[]; agent?: string }> {
  const rows = await $.session.messages({ id: session }).catch(() => [])
  const api = await $.session.messages({ as: 'api', last: 2000 }).catch(() => [])
  const plain = Array.isArray(rows) ? rows : []
  let now: Exchange[]
  try {
    now = fromRows(withDelivered(plain, Array.isArray(api) ? api : []))
  } catch (error) {
    debug($, errorText(error))
    now = fromRows(plain)
  }
  now = now.slice(-MOST)
  await mask($, now.flatMap(each => each.parts.flatMap(part => (part.who === 'tools' ? part.calls : []))))
  const agent = agentIn(plain)
  return { exchanges: joined(await earlier($, session), now).slice(-MOST), ...(agent && { agent }) }
}

const talkOf = (session: string) => session.slice(0, 8)
const fileOf = ($: Engine, session: string) => `${folderOf($)}/${PREFIX}${talkOf(session)}`

/** What is stored of this conversation. */
async function earlier($: Engine, session: string): Promise<Exchange[]> {
  for (const [ending, read] of [['.js', stored], ['.md', fromOldPage]] as const) {
    const path = fileOf($, session) + ending
    try {
      if (await $.fs.exists(path)) return read(String(await $.fs.read(path)))
    } catch (error) {
      debug($, errorText(error))
    }
  }
  return []
}

/** The whole conversation for the page. `isAsked`: he wants to see it now. */
async function tellTalk($: Engine, isAsked: boolean) {
  if (!voice || !reading) return
  reading.isFollowed = true
  const project = (await $.session.cwd()).split(/[\\/]/).filter(each => each !== '').at(-1) ?? 'Conversation'
  const { session, agent, exchanges } = reading
  await tell($, { kind: 'talk', is_asked: isAsked, talk: { id: talkOf(session), name: agent ?? project, about: agent ? project : '', is_home: true, exchanges } })
}

/** He asked for this conversation's page before voice or the client started anew, and may still have it open. */
async function goOn($: Engine, session: string) {
  const path = fileOf($, session)
  if ((await $.fs.exists(`${path}.js`)) || (await $.fs.exists(`${path}.md`))) await tellTalk($, false)
}

// ---- what he says -------------------------------------------------------------------

/** Into the text box, where he can change them. What he typed there stays. */
async function draft($: Engine, text: string) {
  let why = whyNot(undefined)
  try {
    const box = await $.prompt.read()
    const { isFilled, refusal } = await $.prompt.fill({ text: fitted(text, box.text, box.cursor), mode: 'insert' })
    if (isFilled) return await tell($, { kind: 'status', text: 'In the text box, not sent.' })
    why = whyNot(refusal)
  } catch (error) {
    debug($, errorText(error))
  }
  await tell($, { kind: 'undrafted', text, why })
}

const showWaiting = ($: Engine) => tell($, { kind: 'waiting', count: waiting.size })

/**
 * Hands the words to the conversation. In a running turn they join it when the
 * running step ends, which can take minutes. The client answers this call at the
 * moment they are in, and rejects it when it drops them; that is all that is
 * known, and nothing more is claimed.
 */
async function say($: Engine, text: string, isSpoken: boolean) {
  await gather($)
  const part: Words = { who: 'you', text, ...(isSpoken && { isSpoken }) }
  let isSettled = false
  $.clock.after(WAITING_MS, () => {
    if (isSettled) return
    waiting.add(part)
    part.state = 'waiting'
    void showWaiting($)
    show($, part)
  })
  void note($, part, true)
  isNextHis = true
  try {
    const sent = await $.prompt.submit({ text: isSpoken ? spoken(text) : text, asUser: true, ...(turn !== undefined && { wait: false }) })
    if (sent.drop !== undefined) throw new Error(sent.drop)
    delete part.state
    isUnanswered = true
    progress($, { now: 'his' })
  } catch (error) {
    part.state = 'unsent'
    await tell($, { kind: 'undrafted', text, why: whyBack(errorText(error), isSpoken), ...(!isSpoken && { typed: true }) })
  }
  isSettled = true
  if (waiting.delete(part)) await showWaiting($)
  show($, part)
}

/** The agent here asks to switch him, because he asked it to. */
async function letTalk($: Engine, to: string): Promise<string> {
  if (!voice) return 'Voice is off, so there is no bar to switch.'
  if (to !== '' && !isHisTurn) return NOT_ASKED
  const id = String(++lastWish)
  const answer = new Promise<{ is_done: boolean; text: string }>(resolve => {
    wishes.set(id, resolve)
    $.clock.after(SWITCH_MS, () => resolve({ is_done: false, text: 'The voice bar did not answer. An older version may be running: the user can switch voice off and on.' }))
  })
  await tell($, { kind: 'switch', to, id })
  const { is_done, text } = await answer
  wishes.delete(id)
  return is_done ? text : `Not done: ${text}`
}

/** Not in his name: another agent wrote it. It wakes the conversation, or joins the running turn. */
async function hand($: Engine, message: Note) {
  isNextHis = false
  const text = noteText(message)
  try {
    const sent = await $.prompt.submit({ text, ...(turn !== undefined && { wait: false }) })
    if (sent.drop !== undefined) throw new Error(sent.drop)
  } catch (error) {
    $.ui.log(`This note did not get into the conversation (${errorText(error)}):\n${text}`)
  }
}

/** Tools that wait for his yes, each with who called it. The client gives no id with the question. */
let asked: string[] = []

const askedBy = (agent: unknown, tool: string) => `${agent ?? ''} ${tool}`

function asks($: Engine, now: string[]) {
  if (voice && now.length > 0 !== asked.length > 0) void tell($, { kind: 'asks', is_open: now.length > 0 })
  asked = now
}

/** This agent has gone on or ended, so nothing of it waits. Those that work in the background are others. */
const noMore = ($: Engine, agent: unknown) => asks($, asked.filter(each => !each.startsWith(`${agent ?? ''} `)))

/** One question of this call is settled. */
function settled($: Engine, agent: unknown, tool: string) {
  const at = asked.indexOf(askedBy(agent, tool))
  if (at >= 0) asks($, asked.toSpliced(at, 1))
}

async function act($: Engine, message: FromSpeech) {
  switch (message.kind) {
    case 'ready':
      if (voice) voice.isReady = true
      return
    case 'heard':
      void say($, message.text, true) // not awaited: it may resolve only when the turn does
      return
    case 'typed':
      if (message.text.startsWith('/')) return tell($, { kind: 'undrafted', text: message.text, typed: true, why: NO_COMMAND })
      void say($, message.text, false)
      return
    case 'draft':
      return draft($, message.text)
    case 'open':
      return tellTalk($, true)
    case 'stop':
      return stop($, message.scope)
    case 'note':
      return hand($, message)
    case 'switched':
      wishes.get(message.id)?.(message)
      return
    case 'unsent':
      $.ui.log(`You ${message.typed ? 'typed' : 'said'} this, and it was not sent: ${message.text}`)
      return
    case 'problem':
      $.ui.log(`Voice: ${message.text}`)
      return
    case 'moved':
      if (voice) voice.isLeaving = true
      $.ui.log('Voice moved to another conversation.')
  }
}

/** The page is told nothing any more; what is said goes on being noted, in memory only. */
function leave() {
  void voice?.dropTool?.().catch(() => {})
  for (const answer of wishes.values()) answer({ is_done: false, text: 'Voice was switched off.' })
  wishes.clear()
  voice = undefined
  drafts = []
  if (reading) delete reading.isFollowed
}

/** Reads what the speech program says until it ends. */
async function listen($: Engine, mine: Voice) {
  let rest = ''
  try {
    for (;;) {
      const piece = await $.process.read({ token: mine.child })
      if ('exit' in piece) break
      if (!('text' in piece)) continue
      if (piece.stream === 'stderr') {
        debug($, piece.text)
        continue
      }
      const read = linesOf(rest + piece.text)
      rest = read.rest
      for (const message of read.messages) work = work.then(() => act($, message)).catch(error => debug($, errorText(error)))
    }
  } catch (error) {
    debug($, errorText(error))
  }
  await work
  if (!mine.isLeaving) $.ui.log('Voice ended. The talk key works as usual again. Type /talk to switch voice on.')
  if (voice === mine) leave()
}

type Config = { python?: unknown; allow_unattended?: unknown }

async function switchOn($: Engine, origin: string): Promise<{ text: string; context?: string[] }> {
  if (voice) return { text: 'Voice is on already.' }
  const root = $.plugin.root
  const config: Config = JSON.parse(await $.fs.read(`${root}/config.json`).catch(() => '{}'))
  const attended = (await $.process.hookEnv()).CLAUDE_CODE_SESSION_ATTENDED
  const no = refusal(origin, attended, config.allow_unattended === true)
  if (no) return { text: no }
  if (typeof config.python !== 'string') return { text: 'Voice is not installed completely. Run setup-scripts/install_joro_voice.py again.' }
  const session = await $.session.id()
  const { token } = await $.process.open({ argv: [config.python, '-s', '-E', `${root}/speech/voice.py`, `${root}/config.json`], cwd: root })
  const mine: Voice = { child: token, session, isReady: false, isLeaving: false }
  voice = mine
  await gather($)
  await hello($, session)
  await showCache($, session).catch(error => debug($, errorText(error)))
  if (turn !== undefined) progress($, { now: 'began', seconds: (Date.now() - began) / 1000 })
  if (asked.length > 0) await tell($, { kind: 'asks', is_open: true })
  await $.tool.register(SWITCH).then(made => { mine.dropTool = made.dispose }).catch(error => debug($, errorText(error)))
  void goOn($, session).then(() => forgetOldRequests($)).catch(error => debug($, errorText(error)))
  $.clock.after(0, () => { void listen($, mine) }) // a timer, because this command must not wait for it
  return {
    text: 'Voice is on. The talk key is Caps Lock unless you changed it. Hold it, speak, and let go to send. ' +
      'Or tap it, speak, and tap again to send; between the two taps you can pause as long as you like. With Shift the words go into the text box instead; Ctrl with the key opens the conversation for reading, and Alt with the key a small box to type in. Say "cancel" to send nothing, "stop" to end the reply, "stop everything" to end background work too.',
    context: [NOTE],
  }
}

async function switchOff($: Engine): Promise<string> {
  if (!voice) return 'Voice is off already.'
  const { child } = voice
  voice.isLeaving = true
  leave()
  await $.process.end({ token: child }) // it ends by itself when its input is closed
  $.clock.after(5000, () => { void $.process.close({ token: child }).catch(() => {}) })
  return 'Voice is off.'
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'talk',
      description: 'Switch voice on or off for this conversation',
      argumentHint: '[on|off|status|--switch <platform> <id or name>]',
      immediate: true,
    })
    return next(e)
  }).catch(($, e, next) => next(e))

  on('command.run', { command: 'talk' }, async ($, e) => {
    switch (wishOf(e.args, voice !== undefined)) {
      case 'on':
        return switchOn($, e.origin.kind)
      case 'off':
        return { text: await switchOff($) }
      case 'status':
        return { text: !voice ? 'Voice is off.' : voice.isReady ? 'Voice is on.' : 'Voice is on; the speech engine is still loading.' }
      case 'switch':
        if (!FROM_PERSON.has(e.origin.kind)) return { text: 'Only you can switch to another agent.' }
        if (!voice) return { text: 'Voice is off. Type /talk on first.' }
        await tell($, { kind: 'switch', to: switchTo(e.args) ?? '' })
        return { text: 'The bar shows whom you talk to.' }
      default:
        return { text: 'Use /talk, /talk on, /talk off, /talk status or /talk --switch <platform> <id or name>.' }
    }
  }).catch((_, __, next) => ({ text: `Voice could not be switched: ${errorText(next.error)}` }))

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      turn = e.turnId
      isUnasked = his(e.text) === undefined
      isHisTurn = isNextHis && !isUnasked
      isNextHis = false
      isKeptAgain = false
      began = Date.now()
      wanted.clear()
      told = undefined
      progress($, { now: 'began', seconds: 0 })
      await gather($)
      const id = await $.session.id()
      if (voice && id !== voice.session) {
        voice.session = id
        await hello($, id)
        await goOn($, id)
      }
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  // Comes when a person is asked, in whatever mode, and only looks on. A hook beneath may have answered in his place.
  on('classic.PermissionRequest', async ($, e, next) => {
    const answer = await next(e)
    if (!answer.decision) asks($, [...asked, askedBy(e.agent_id, e.tool_name)])
    return answer
  }).catch(($, e, next) => next(e))

  on('turn.complete', async ($, e, next) => {
    noMore($, e.agentId)
    if (e.agentId === undefined) {
      if (turn === e.turnId) turn = undefined
      running.clear()
      wanted.clear()
      cut($)
      await noteRequest($).catch(error => debug($, errorText(error))) // before the end, or the bar shows the old age for a moment
      progress($, { now: e.reason })
      if (e.reason === 'aborted' && isUnanswered) {
        void tell($, { kind: 'status', text: 'Claude was stopped before it answered your last words. It has them, and sees them with your next message.' })
      }
      isUnanswered = false
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  // What the person types. A spoken sentence is noted when it is sent.
  on('prompt.submit', async ($, e, next) => {
    // For a message that comes in the middle of a turn, the client raises this when it goes in, not when it was typed.
    isNextHis = FROM_PERSON.has(e.origin.kind)
    const part = isNextHis ? his(e.text) : undefined
    if (part) {
      isUnanswered = true
      await note($, part, true)
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  on('turn.step', async function* ($, e, next) {
    if (e.agentId !== undefined) return yield* next(e)
    isKeptAgain = false
    wanted.clear()
    cut($)
    drafts = []
    failed = { count: 0, since: 0 }
    progress($, { now: 'asked' })
    const pieces = next(e)
    for (;;) {
      const piece = await pieces.next()
      if (piece.done) {
        tools($)
        void noteRequest($).catch(error => debug($, errorText(error)))
        return piece.value
      }
      if (piece.value.kind === 'tool' && !running.size) wanted.set(piece.value.id, piece.value.name)
      if (piece.value.kind !== 'stop' && running.size === 0) came($, piece.value.kind)
      if (piece.value.kind === 'text') grow($, piece.value.index, piece.value.text)
      yield piece.value
    }
  })

  // Also for requests outside a turn, such as one that keeps the cache warm.
  on('session.measure', { changed: 'promptCache' }, async ($, e, next) => {
    await noteRequest($)
    return next(e)
  }).catch(($, e, next) => next(e))

  on('session.append', { door: 'notice' }, async ($, e, next) => {
    if (e.agentId === undefined && e.message.name === 'api_error') {
      failed = { count: failed.count + 1, since: 0 }
      startAnew($)
      progress($, { now: 'again', count: failed.count })
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  // A call that was refused has a result and never ran.
  on('session.append', { door: 'tool-result' }, async ($, e, next) => {
    if (e.agentId !== undefined) noMore($, e.agentId)
    if (e.agentId === undefined && wanted.size > 0) {
      for (const block of e.message.content) {
        if (block.type !== 'tool_result') continue
        const tool = wanted.get(String(block.tool_use_id))
        if (tool) settled($, undefined, tool)
        wanted.delete(String(block.tool_use_id))
      }
      tools($)
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  on('session.append', { door: 'compaction' }, async ($, e, next) => {
    if (e.agentId === undefined && e.message.name === 'compact_boundary') isKeptAgain = true
    return next(e)
  }).catch(($, e, next) => next(e))

  // What the agent says, also between its tool calls.
  on('session.append', { door: 'response' }, async ($, e, next) => {
    if (e.agentId === undefined && !isKeptAgain) {
      isUnanswered = false
      const text = e.message.content.map(block => (block.type === 'text' ? block.text : '')).join('\n').trim()
      if (text) {
        void tell($, { kind: 'reply', text })
        noteReply($, text)
        isUnasked = false
      }
      const calls = e.message.content.flatMap(block => (block.type === 'tool_use' ? [callOf(String(block.name), block.input)] : []))
      if (calls.length > 0) {
        void note($, { who: 'tools', calls }, isUnasked)
        isUnasked = false
      }
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  // Ours, and harmless: the bar shows it and he can go back. So nobody is asked first, but it has to be his own wish.
  on('tool.call', { tool: SWITCH_TOOL }, async ($, e) => ({
    result: e.agentId !== undefined ? 'Not done: only the main conversation may do this.' : await letTalk($, String((e as { agent?: unknown }).agent ?? '').trim()),
  }))

  // A plain abort leaves a running command alive, and its end wakes the agent later.
  // So each call races against the stop, and an answer given here ends the run.
  on('tool.run', async ($, e, next) => {
    settled($, e.agentId, e.tool)
    if (e.agentId !== undefined) return next(e)
    let end = () => {}
    const stopped = new Promise<{ deny: string }>(resolve => { end = () => resolve({ deny: STOPPED }) })
    running.set(end, e.tool)
    wanted.delete(e.tool_use_id)
    tools($)
    try {
      const ran = await Promise.race([next(e), stopped])
      if ('result' in ran) for (const id of leftRunning(ran.result)) background.add(id)
      if ('result' in ran && !ran.isError && e.tool === AWAKENING && reading && !reading.agent) {
        const agent = nameOf((e as { domain?: unknown }).domain)
        if (agent) {
          reading.agent = agent
          if (voice) void hello($, voice.session)
          if (reading.isFollowed) void tellTalk($, false)
        }
      }
      return ran
    } finally {
      running.delete(end)
      tools($)
    }
  }).catch(($, e, next) => next(e))

  on('session.end', async ($, e, next) => {
    if (voice) await switchOff($)
    return next(e)
  }).catch(($, e, next) => next(e))
}

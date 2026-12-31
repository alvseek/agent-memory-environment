import { describe, expect, mock, test } from 'claude-code/testing'

// The mod with a made-up client and a made-up speech program beneath it.

type Said = { sent: any[]; submitted: any[]; aborted: string[]; opened: string[][]; logs: string[]; filled: any[]; tools: string[] }

const plain = (path: string) => path.replace(/\\/g, '/')

function world($: any, on: any, { attended = '1', agents = [] as any[], rows = [] as any[], api = [] as any[], old = [] as string[], box = { text: '', cursor: 0 },
  fill = { isFilled: true, text: '', cursor: 0 } as any, page = '', pageText = '', store = new Map<string, any>() } = {}) {
  const seen: Said = { sent: [], submitted: [], aborted: [], opened: [], logs: [], filled: [], tools: [] }
  const waiting: ((piece: any) => void)[] = []
  const pieces: any[] = []
  const clock = mock.clock(on)
  const held = { isOn: false, waiting: [] as ((drop?: string) => void)[] }
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('command.register', () => ({ value: { command: 'talk' } }))
  const client = { session: 's1', promptCache: undefined as any, slow: undefined as Promise<void> | undefined }
  on('session.id', () => ({ value: client.session }))
  on('session.usage', async () => (await client.slow, { value: { startedAt: 0, context: {}, rateLimits: [], ...(client.promptCache && { promptCache: client.promptCache }) } }) as any)
  on('session.redact', (_: any, e: any) => { if (e.text.includes('BROKEN')) throw new Error('no'); return { value: e.text.replace(/sk-\w+/g, '***') } })
  on('session.measure', (_: any, e: any) => ({ changed: e.changed }))
  on('store.get', (_: any, e: any) => ({ value: store.get(e.key) }))
  on('store.set', (_: any, e: any) => { store.set(e.key, e.value); return { value: undefined } })
  on('store.delete', (_: any, e: any) => { store.delete(e.key); return { value: undefined } })
  on('store.keys', () => ({ value: [...store.keys()] }))
  on('fs.read', (_: any, e: any) => ({ value: e.path.endsWith('config.json') ? '{"python":"C:/py/pythonw.exe"}' : pageText }))
  on('process.hookEnv', () => ({ value: { CLAUDE_CODE_SESSION_ATTENDED: attended } }))
  on('process.open', (_: any, e: any) => { seen.opened.push([...e.argv]); return { value: { token: 'c1', pid: 1 } } })
  on('process.send', (_: any, e: any) => { seen.sent.push(JSON.parse(e.text)); return { value: undefined } })
  on('process.end', () => ({ value: undefined }))
  on('tool.register', (_: any, e: any) => { seen.tools.push(e.name); return { value: { tool: `mcp__joro-voice__${e.name}` } } })
  on('process.close', () => ({ value: undefined }))
  on('process.read', async () => ({ value: pieces.shift() ?? (await new Promise(resolve => waiting.push(resolve))) }))
  // As the client does: the answer comes when the words are in the conversation, not when they were sent.
  on('prompt.submit', async (_: any, e: any) => {
    seen.submitted.push(e)
    const settle = held.isOn ? await new Promise<string | undefined>(resolve => held.waiting.push(resolve)) : undefined
    if (settle !== undefined) return { drop: settle }
    return { text: e.text }
  })
  on('turn.start', (_: any, e: any) => ({ turnId: e.turnId }))
  on('turn.complete', (_: any, e: any) => ({ text: e.answer }))
  on('turn.abort', (_: any, e: any) => { seen.aborted.push(e.turnId); return { value: undefined } })
  on('agent.list', () => ({ value: agents }))
  on('ui.log', (_: any, e: any) => { seen.logs.push(e.text); return { value: undefined } })
  const speech = async (message: object | { exit: object }) => {
    const piece = 'exit' in message ? message : { stream: 'stdout', text: `${JSON.stringify(message)}\n` }
    const next = waiting.shift()
    if (next) next(piece)
    else pieces.push(piece)
    for (let step = 0; step < 5; step++) await clock.settle() // read, take apart, act: each is a step of its own
    await clock.settle()
  }
  on('session.cwd', () => ({ value: 'C:/work/my-project' }))
  on('session.messages', (_: any, e: any) => ({ value: e.as === 'api' ? api : rows }))
  on('fs.exists', (_: any, e: any) => ({ value: page !== '' && plain(e.path).endsWith(`/reading/${page}`) }))
  /** The page as the speech program has it from these messages, as text; empty as long as it was told no talk. */
  const text = () => {
    let exchanges: any[] | undefined
    for (const message of seen.sent) {
      if (message.kind === 'talk') exchanges = structuredClone(message.talk.exchanges)
      if (message.kind !== 'part') continue
      exchanges = exchanges!.filter(each => each.number >= message.first)
      let found = exchanges.find(each => each.number === message.number)
      if (!found) exchanges.push(found = { number: message.number, at: message.at, parts: [] })
      found.parts[message.index] = message.part
    }
    return (exchanges ?? []).map(({ number, time, parts }) => [`## ${number}${time ? ` · ${time}` : ''}`, ...parts.map((part: any) =>
      part.who === 'tools' ? `used ${part.calls.map((call: any) => `${call.name}(${call.text})`).join(' ')}`
        : `${part.who === 'you' ? `You ${part.isSpoken ? 'said' : 'typed'}: ` : ''}${part.text}${part.state ? ` [${part.state}]` : ''}`)].join('\n')).join('\n')
  }
  on('prompt.read', () => ({ value: box }))
  on('prompt.fill', (_: any, e: any) => { seen.filled.push(e); return fill })
  const talk = (args = '', kind = 'composer') => $.command.run({ command: 'talk', args, origin: { kind } })
  const settle = async () => { for (let step = 0; step < 5; step++) await clock.settle() }
  return { seen, clock, speech, talk, text, held, settle, client, store }
}

describe('switching', () => {
  test('nothing starts before the person asks', async ($, on) => {
    const { seen } = world($, on)
    await $.session.start({ cwd: '/', surface: null, isInteractive: false })
    expect(seen.opened).toEqual([])
  })
  test('/talk starts the speech program and tells it the session', async ($, on) => {
    const { seen, talk, clock } = world($, on)
    const answer = await talk()
    await clock.settle()
    expect(answer.text).toContain('Voice is on')
    expect(answer.context?.[0]).toContain('[spoken]')
    expect(seen.opened[0]![0]).toBe('C:/py/pythonw.exe')
    expect(seen.sent).toEqual([{ kind: 'hello', session_id: 's1', typed: true }])
    expect((await talk('on')).text).toContain('already')
    expect(seen.opened.length).toBe(1)
    expect((await talk()).text).toBe('Voice is off.')
  })
  test('the speech program hears which agent this conversation is, at once or when it awakens', async ($, on) => {
    const awakened = { role: 'assistant', text: '', toolUses: [{ tool: 'mcp__munnin__awaken', input: { domain: 'admiral' }, text: 'ok' }] }
    const { seen, talk, settle } = world($, on, { rows: [awakened] })
    await talk('on')
    await settle()
    expect(seen.sent).toEqual([{ kind: 'hello', session_id: 's1', typed: true, name: 'Admiral' }])
  })
  test('an awakening while voice is on names the agent, a second one and a worker\'s do not', async ($, on) => {
    const { seen, talk, settle } = world($, on)
    on('tool.run', () => ({ result: {} }))
    await talk('on')
    await settle()
    const awaken = (domain: string, more = {}) => $.tool.run({ tool: 'mcp__munnin__awaken', tool_use_id: domain, domain, ...more } as any)
    await awaken('python', { agentId: 'a1' })
    await awaken('admiral')
    await awaken('mentor')
    await settle()
    expect(seen.sent.filter(each => each.kind === 'hello').map(each => each.name)).toEqual([undefined, 'Admiral'])
  })
  test('/talk --switch goes to the speech program, only from the person and only while voice is on', async ($, on) => {
    const { seen, talk, settle } = world($, on)
    expect((await talk('--switch claude aa75')).text).toContain('/talk on')
    await talk('on')
    await settle()
    expect((await talk('--switch claude aa75', 'plugin')).text).toContain('Only you')
    expect((await talk('--switch claude aa75')).text).toContain('The bar shows')
    await settle()
    expect(seen.sent.filter(each => each.kind !== 'hello')).toEqual([{ kind: 'switch', to: 'claude aa75' }])
  })
  test('not in a session without a person', async ($, on) => {
    const { seen, talk } = world($, on, { attended: '0' })
    expect((await talk('on')).text).toContain('nobody')
    expect(seen.opened).toEqual([])
  })
  test('the person hears when the speech program ends by itself', async ($, on) => {
    const { seen, talk, speech, clock } = world($, on)
    await talk('on')
    await clock.settle()
    await speech({ kind: 'unsent', text: 'Open the map.' })
    await speech({ kind: 'unsent', text: 'Close it.', typed: true })
    await speech({ kind: 'problem', text: 'no microphone' })
    await speech({ exit: { code: 1, signal: null } })
    expect(seen.submitted).toEqual([])
    expect(seen.logs).toEqual(['You said this, and it was not sent: Open the map.', 'You typed this, and it was not sent: Close it.', 'Voice: no microphone', 'Voice ended. The talk key works as usual again. Type /talk to switch voice on.'])
    expect((await talk('status')).text).toBe('Voice is off.')
  })
})

describe('speaking', () => {
  test('words go in as the person\'s own, marked, and join a running turn', async ($, on) => {
    const { seen, talk, speech, clock } = world($, on)
    await talk('on')
    await clock.settle()
    await speech({ kind: 'heard', text: 'Hello.', session_id: 's1' })
    await $.turn.start({ text: 'x', turnId: 't1' })
    await speech({ kind: 'heard', text: 'And this.', session_id: 's1' })
    expect(seen.submitted.map(each => each.text)).toEqual(['[spoken] Hello.', '[spoken] And this.'])
    expect(seen.submitted[0].origin.asUser).toBe(true)
  })
  test('a note goes in, but never as the person\'s own words, and is kept when the client refuses it', async ($, on) => {
    const { seen, talk, speech, held, settle } = world($, on)
    await talk('on')
    const note = { kind: 'note', from: 'Unreal', agent: 'aa75', platform: 'claude', outcome: 'note', text: 'He decided.', changed: [] }
    await speech(note)
    expect(seen.submitted.length).toBe(1)
    expect(seen.submitted[0].text).toContain('[note from Unreal]')
    expect(seen.submitted[0].asUser).not.toBe(true)
    await $.turn.start({ text: 'x', turnId: 't1' } as any)
    held.isOn = true
    await speech(note)
    expect(seen.submitted[1].wait).toBe(false)
    held.waiting.shift()!('not now')
    await settle()
    expect(seen.logs.at(-1)).toContain('He decided.')
  })
  test('the agent here can switch him only in a turn that he began himself', async ($, on) => {
    const { seen, talk, speech, settle } = world($, on)
    await talk('on')
    await settle()
    const wish = async (agent?: string, more = {}) => {
      const call = $.tool.call({ tool: 'mcp__joro-voice__talk_to_agent', tool_use_id: 'x', ...(agent !== undefined && { agent }), ...more } as any)
      await settle()
      const asked = seen.sent.filter(each => each.kind === 'switch').at(-1)
      if (asked) await speech({ kind: 'switched', id: asked.id, is_done: agent !== 'nobody', text: `about ${agent}` })
      return String(((await call) as any).result)
    }
    const turn = async (text: string) => { await $.turn.start({ text, turnId: text } as any) }
    await $.prompt.submit({ text: 'Let me talk to Unreal.', origin: { kind: 'composer' } } as any)
    await turn('Let me talk to Unreal.')
    expect(await wish('unreal')).toBe('about unreal')
    expect(await wish('nobody')).toBe('Not done: about nobody')
    expect(await wish('unreal', { agentId: 'a1' })).toContain('only the main conversation')
    await speech({ kind: 'heard', text: 'Let me talk to Unreal.', session_id: 's1' })
    await turn('[spoken] Let me talk to Unreal.')
    expect(await wish('unreal')).toBe('about unreal')
    const before = seen.sent.length
    await speech({ kind: 'note', from: 'Unreal', agent: 'a', platform: 'claude', outcome: 'none', text: '', changed: null })
    await turn('The joro-voice plugin sent a message:\n[note from Unreal] The user')
    expect(await wish('unreal')).toContain('did not begin this turn')
    await turn('Let me talk to Unreal.')                      // no message of his came before it, whatever the text says
    expect(await wish('unreal')).toContain('did not begin this turn')
    expect(seen.sent.slice(before).filter(each => each.kind === 'switch')).toEqual([])
    expect(await wish()).toBe('about undefined')              // who is open may be asked at any time
  })
  test('the tool comes with voice', async ($, on) => {
    const { seen, talk, settle } = world($, on)
    expect(seen.tools).toEqual([])
    await talk('on')
    await settle()
    expect(seen.tools).toEqual(['talk_to_agent'])
  })
  test('typed words go in as they are, without the mark, and stand on the page as typed', async ($, on) => {
    const { seen, talk, speech, clock, text } = world($, on)
    await talk('on')
    await clock.settle()
    await speech({ kind: 'open' })
    await speech({ kind: 'typed', text: 'Look at a_b.py\nand c.', session_id: 's1' })
    await $.turn.start({ text: 'x', turnId: 't1' })
    await speech({ kind: 'typed', text: 'And this.', session_id: 's1' })
    expect(seen.submitted.map(each => each.text)).toEqual(['Look at a_b.py\nand c.', 'And this.'])
    expect(seen.submitted[0].origin.asUser).toBe(true)
    expect(text()).toContain('You typed: Look at a_b.py\nand c.')
    expect(text().includes('You said')).toBe(false)
    expect(text().split('And this.').length).toBe(2)
  })
  test('a typed command is not sent and comes back with the reason', async ($, on) => {
    const { seen, talk, speech, clock } = world($, on)
    await talk('on')
    await clock.settle()
    await speech({ kind: 'typed', text: '/compact', session_id: 's1' })
    expect(seen.submitted).toEqual([])
    expect(seen.sent.at(-1).kind).toBe('undrafted')
    expect(seen.sent.at(-1).typed).toBe(true)
    expect(seen.sent.at(-1).why).toContain('slash')
  })
  test('typed words that the client drops go back to the box, and are not taken for spoken ones', async ($, on) => {
    const { seen, talk, speech, clock, held, settle } = world($, on)
    await talk('on')
    await clock.settle()
    held.isOn = true
    await speech({ kind: 'typed', text: 'Open the map.', session_id: 's1' })
    held.waiting.shift()!('the prompt was removed from the queue before it ran')
    await settle()
    expect(seen.sent.find(each => each.kind === 'undrafted')).toEqual({ kind: 'undrafted', text: 'Open the map.', typed: true,
      why: 'Claude was stopped before it got these words. They are back in the box where you typed them.' })
  })
  test('a stop ends the running tool, whatever it is, and then the turn', async ($, on) => {
    const { seen, talk, speech, clock } = world($, on)
    on('tool.run', () => new Promise(() => {}))
    await talk('on')
    await clock.settle()
    await $.turn.start({ text: 'x', turnId: 't1' })
    const call = $.tool.run({ tool: 'mcp__lab__slow', tool_use_id: 'u1' } as any)
    await clock.settle()
    await speech({ kind: 'stop', scope: 'reply', session_id: 's1' })
    expect((await call as any).deny).toBe('Stopped by the user.')
    expect(seen.aborted).toEqual([])
    await clock.advance(100)
    expect(seen.aborted).toEqual(['t1'])
  })
  test('a stop with nothing running does nothing', async ($, on) => {
    const { seen, talk, speech, clock } = world($, on)
    await talk('on')
    await clock.settle()
    await speech({ kind: 'stop', scope: 'reply', session_id: 's1' })
    expect(seen.aborted).toEqual([])
  })
  test('stop everything also ends background agents and shells', async ($, on) => {
    const { talk, speech, clock } = world($, on, { agents: [{ id: 'a1', taskStatus: 'running' }, { id: 'a2', taskStatus: 'completed' }] })
    const stopped: string[] = []
    on('tool.run', (_: any, e: any) => {
      if (e.tool !== 'TaskStop') return { result: { backgroundTaskId: 'b1' } }
      stopped.push(e.task_id)
      return { result: {} }
    })
    await talk('on')
    await clock.settle()
    await $.tool.run({ tool: 'Bash', tool_use_id: 'u1', command: 'x', run_in_background: true } as any)
    await speech({ kind: 'stop', scope: 'reply', session_id: 's1' })
    expect(stopped).toEqual([])
    await speech({ kind: 'stop', scope: 'everything', session_id: 's1' })
    expect(stopped).toEqual(['a1', 'b1'])
  })
  test('replies of the main conversation go to the bar, and only while voice is on', async ($, on) => {
    const { seen, talk, clock } = world($, on)
    const say = (text: string, agentId?: string) => $.session.append({
      door: 'response', origin: { kind: 'model' }, uuid: `r${text}`, ...(agentId && { agentId }),
      message: { type: 'assistant', role: 'assistant', content: [{ type: 'text', text }] },
    } as any)
    await say('before')
    await talk('on')
    await say('Done.')
    await say('from a worker', 'a1')
    await clock.settle()
    expect(seen.sent.slice(1)).toEqual([{ kind: 'reply', text: 'Done.' }])
  })
})

const said = (text: string, agentId?: string) => ({
  door: 'response', origin: { kind: 'model' }, uuid: `r${text}`, ...(agentId && { agentId }),
  message: { type: 'assistant', role: 'assistant', content: [{ type: 'text', text }] },
}) as any

describe('how the reply goes on', () => {
  const worked = (seen: Said) => seen.sent.filter(each => each.kind === 'work').map(({ kind, seconds, ...rest }) => Object.values(rest).join(' '))
  const step = async ($: any, e: object) => { for await (const _ of $.turn.step({ turnId: 't1', index: 0, model: 'x', messageCount: 1, ...e })) { /* read to the end */ } }
  const pieces = (on: any, make: () => AsyncGenerator<any, any>) => on('turn.step', async function* () { return yield* make() })
  const done = { turnId: 't1', index: 0, answer: '', toolUses: [], stopReason: 'end_turn', usage: null }
  const failure = { door: 'notice', origin: { kind: 'engine' }, uuid: 'n', message: { type: 'system', name: 'api_error', content: [] } } as any
  test('from his words to the end, and signs of life not more than once a second', async ($, on) => {
    const { seen, talk, speech, settle } = world($, on)
    pieces(on, async function* () {
      for (let n = 0; n < 20; n++) yield { kind: 'thinking', index: 0, text: '' }
      for (let n = 0; n < 20; n++) yield { kind: 'text', index: 1, text: 'x' }
      return done
    })
    await talk('on')
    await settle()
    await $.turn.start({ text: 'x', turnId: 't1' })
    await speech({ kind: 'typed', text: 'Hello.', session_id: 's1' })
    await step($, {})
    await $.turn.complete({ turnId: 't1', answer: 'x', durationMs: 1, isAborted: false, reason: 'answer' } as any)
    await settle()
    expect(worked(seen)).toEqual(['began', 'his', 'asked', 'thinks', 'writes', 'answer'])
  })
  test('a request that failed is told, with how often', async ($, on) => {
    const { seen, talk, settle } = world($, on)
    let go = () => {}
    const held = new Promise<void>(resolve => { go = resolve })
    pieces(on, async function* () {
      await held
      yield { kind: 'text', index: 0, text: 'x' }
      return done
    })
    await talk('on')
    await settle()
    await $.turn.start({ text: 'x', turnId: 't1' })
    const running = step($, {})
    await settle()
    await $.session.append(failure)
    await $.session.append(failure)
    await $.session.append({ ...failure, agentId: 'a1' })
    go()
    await running
    await settle()
    expect(worked(seen)).toEqual(['began', 'asked', 'again 1', 'again 2', 'writes'])
  })
  test('a tool that has not begun is told apart from one that runs, and a worker\'s tools do not count', async ($, on) => {
    const { seen, talk, settle } = world($, on)
    pieces(on, async function* () {
      yield { kind: 'tool', index: 0, id: 'u1', name: 'Bash' }
      yield { kind: 'tool', index: 1, id: 'u2', name: 'Edit' }
      return done
    })
    const ends = new Map<string, (_: any) => void>()
    on('tool.run', (_: any, e: any) => new Promise(resolve => { ends.set(e.tool_use_id, resolve) }))
    await talk('on')
    await settle()
    await $.turn.start({ text: 'x', turnId: 't1' })
    await step($, {})
    const run = $.tool.run({ tool: 'Bash', tool_use_id: 'u1' } as any)
    await settle()
    const other = $.tool.run({ tool: 'Read', tool_use_id: 'u9', agentId: 'a1' } as any)
    await settle()
    expect(worked(seen)).toEqual(['began', 'asked', 'writes', 'wants Bash 2', 'tool Bash 1'])
    ends.get('u1')!({ result: {} })
    await run
    await settle()
    expect(worked(seen).at(-1)).toBe('wants Edit 1')
    await $.session.append({ door: 'tool-result', origin: { kind: 'tool' }, uuid: 'r', message: { type: 'user', role: 'user', content: [{ type: 'tool_result', tool_use_id: 'u2', content: 'no' }] } } as any)
    await $.turn.complete({ turnId: 't1', answer: '', durationMs: 1, isAborted: true, reason: 'aborted' } as any)
    await settle()
    expect(worked(seen).slice(-2)).toEqual(['wants Edit 1', 'aborted'])
    ends.get('u9')!({ result: {} })
    await other
  })
  test('voice that is switched on during a turn knows of it', async ($, on) => {
    const { seen, talk, settle } = world($, on)
    await $.turn.start({ text: 'x', turnId: 't1' })
    await talk('on')
    await settle()
    expect(worked(seen)).toEqual(['began'])
  })
})

describe('the age of the prompt cache', () => {
  const HOUR = 3_600_000
  const caches = (seen: Said) => seen.sent.filter(each => each.kind === 'cache').map(({ kind, ...rest }) => rest)
  const until = (expiresAt: number, ttl = '1h') => ({ isWarm: true, expiresAt, ttl })
  const measured = ($: any, changed = ['promptCache']) => $.session.measure({ context: {}, rateLimits: [], changed })
  const step = async ($: any, on: any, more = {}) => {
    for await (const _ of $.turn.step({ turnId: 't1', index: 0, model: 'x', messageCount: 1, ...more })) { /* read to the end */ }
  }
  const answers = (on: any) => on('turn.step', async function* () { return { turnId: 't1', index: 0, answer: '', toolUses: [], stopReason: 'end_turn', usage: null } })

  test('counts from the request, with the lifetime that the client tells', async ($, on) => {
    const { seen, talk, settle, client } = world($, on)
    client.promptCache = until(5 * HOUR)
    await talk('on')
    await settle()
    client.promptCache = until(6 * HOUR, '5m')
    await measured($)
    await settle()
    expect(caches(seen)).toEqual([{ at: 4 * HOUR, lifetime: 3600 }, { at: 6 * HOUR - 300_000, lifetime: 300 }])
  })
  test('is new with each step of a turn, whoever began it, is told once, and a worker changes nothing', async ($, on) => {
    const { seen, talk, settle, client } = world($, on)
    answers(on)
    await talk('on')
    await settle()
    await $.turn.start({ text: '<task-notification>build</task-notification>', turnId: 't1' } as any)
    client.promptCache = until(5 * HOUR)
    await step($, on)
    await settle()
    await measured($)
    await settle()
    client.promptCache = until(6 * HOUR)
    await step($, on, { agentId: 'a1' })
    await settle()
    expect(caches(seen)).toEqual([{ at: 4 * HOUR, lifetime: 3600 }])
  })
  test('is told before the end of the reply, or the bar would show the old one for a moment', async ($, on) => {
    const { seen, talk, settle, client } = world($, on)
    answers(on)
    client.promptCache = until(2 * HOUR)
    await talk('on')
    await settle()
    await $.turn.start({ text: 'x', turnId: 't1' } as any)
    let go = () => {}
    client.slow = new Promise(resolve => { go = resolve })
    client.promptCache = until(5 * HOUR)
    await step($, on)
    const end = $.turn.complete({ turnId: 't1', reason: 'answer', answer: '' } as any)
    await settle()
    go()
    await end
    await settle()
    expect(seen.sent.map(each => each.at ?? each.now).filter(each => [HOUR, 4 * HOUR, 'answer'].includes(each))).toEqual([HOUR, 4 * HOUR, 'answer'])
  })
  test('is right again after a restart, also when the last request came while voice was off', async ($, on) => {
    const store = new Map<string, any>([['cache-s1', { at: 1, lifetime: 300 }]])
    const { seen, talk, settle, client } = world($, on, { store })
    client.promptCache = until(5 * HOUR)
    await measured($)
    await settle()
    expect(store.get('cache-s1')).toEqual({ at: 4 * HOUR, lifetime: 3600 })
    client.promptCache = undefined      // as the client does in a new process
    await talk('on')
    await settle()
    expect(caches(seen)).toEqual([{ at: 4 * HOUR, lifetime: 3600 }])
  })
  test('of another conversation is not shown, and without any nothing is claimed', async ($, on) => {
    const { seen, talk, settle, client, store } = world($, on, { store: new Map([['cache-other', { at: 4 * HOUR, lifetime: 3600 }]]) })
    await talk('on')
    await settle()
    expect(caches(seen)).toEqual([])
    client.promptCache = until(5 * HOUR)
    await measured($)
    client.promptCache = undefined
    client.session = 's2'
    await measured($)
    await settle()
    expect(caches(seen)).toEqual([{ at: 4 * HOUR, lifetime: 3600 }, {}])
    expect(store.has('cache-s2')).toBe(false)
  })
  test('old ones are forgotten when voice starts', async ($, on) => {
    const { talk, settle, store } = world($, on, { store: new Map<string, any>([['cache-old', { at: -30 * 24 * HOUR, lifetime: 3600 }], ['cache-new', { at: 0, lifetime: 3600 }], ['mine', 1]]) })
    await talk('on')
    for (let n = 0; n < 5; n++) await settle()
    expect([...store.keys()]).toEqual(['cache-new', 'mine'])
  })
})

describe('reading', () => {
  const rows = [{ role: 'user', text: 'Before.', toolUses: [] }, { role: 'assistant', text: 'Earlier answer.', toolUses: [] }]
  test('a form of the conversation that nobody expected does not keep voice from starting', async ($, on) => {
    const { talk, text, speech, clock } = world($, on, { rows, api: [{ role: 'user' }] })
    expect((await talk('on')).text).toContain('Voice is on')
    await clock.settle()
    await speech({ kind: 'open' })
    expect(text()).toContain('Earlier answer.')
  })
  test('nothing is told before he asks for it', async ($, on) => {
    const { seen, talk, settle } = world($, on, { rows })
    await talk('on')
    await $.prompt.submit({ text: 'Hi', origin: { kind: 'composer' } } as any)
    await $.session.append(said('Hello.'))
    await settle()
    expect(seen.sent.filter(each => each.kind === 'talk' || each.kind === 'part')).toEqual([])
  })
  test('the key gives the whole conversation, and every reply after it', async ($, on) => {
    const { seen, talk, text, speech, settle } = world($, on, { rows })
    await talk('on')
    await settle()
    await speech({ kind: 'open' })
    expect(seen.sent.at(-1)).toEqual({ kind: 'talk', is_asked: true, talk: { id: 's1', name: 'my-project', about: '', is_home: true,
      exchanges: [{ number: 1, parts: [{ who: 'you', text: 'Before.' }, { who: 'claude', text: 'Earlier answer.' }] }] } })
    await $.prompt.submit({ text: 'And now?', origin: { kind: 'composer' } } as any)
    await $.session.append(said('First step.'))
    await $.session.append(said('from a worker', 'a1'))
    await $.session.append(said('All done.'))
    await speech({ kind: 'heard', text: 'Thanks.', session_id: 's1' })
    await $.session.append(said('Welcome.'))
    await settle()
    const order = ['Before.', 'Earlier answer.', 'And now?', 'First step.', 'All done.', 'You said: Thanks.', 'Welcome.'].map(each => text().indexOf(each))
    expect(order.every((place, n) => place > 0 && (n === 0 || place > order[n - 1]!))).toBe(true)
    expect(text().includes('from a worker')).toBe(false)
    expect(text().includes('[spoken]')).toBe(false)
    expect(seen.sent.filter(each => each.kind === 'talk').length).toBe(1)
  })
  test('credentials in commands are masked before they leave the mod, those from before too, and what cannot be checked is not shown', async ($, on) => {
    const used = (command: string) => ({ role: 'assistant', text: '', toolUses: [{ tool: 'Bash', input: { command } }] })
    const { talk, speech, settle, seen, text } = world($, on, { rows: [{ role: 'user', text: 'Old.', toolUses: [] }, used('login sk-OLD')] })
    await talk('on')
    await speech({ kind: 'open' })
    for (const command of ['curl -H "x: sk-NEW"', 'BROKEN sk-LOST', `${'x'.repeat(1998)}sk-HALF`]) {
      await $.session.append({ door: 'response', origin: { kind: 'model' }, uuid: command, message: { type: 'assistant', role: 'assistant', content: [{ type: 'tool_use', id: '1', name: 'Bash', input: { command } }] } } as any)
    }
    await settle()
    expect(text()).toContain('used Bash(login ***)')
    expect(text()).toContain('Bash(curl -H "x: ***")')
    expect(text()).toContain('Bash(not shown)')
    expect(JSON.stringify(seen.sent)).not.toContain('sk-')
  })
  test('tools that Claude called one after the other are one part', async ($, on) => {
    const { talk, text, speech, settle } = world($, on)
    const used = (...content: any[]) => $.session.append({ door: 'response', origin: { kind: 'model' }, uuid: `u${content.length}`, message: { type: 'assistant', role: 'assistant', content } } as any)
    await talk('on')
    await settle()
    await speech({ kind: 'open' })
    await $.prompt.submit({ text: 'Look.', origin: { kind: 'composer' } } as any)
    await used({ type: 'text', text: 'I look.' }, { type: 'tool_use', id: '1', name: 'Bash', input: { command: 'git status', description: 'x' } })
    await used({ type: 'tool_use', id: '2', name: 'Read', input: { file_path: 'a.ts' } })
    await used({ type: 'text', text: 'Clean.' })
    await settle()
    expect(text()).toBe('## 1\nYou typed: Look.\nI look.\nused Bash(git status) Read({"file_path":"a.ts"})\nClean.')
  })
  test('a talk that is stored is followed again at once, without a window', async ($, on) => {
    const { seen, talk, text, settle } = world($, on, { page: 'joro-talk-s1.js', pageText: 'talk({"exchanges": [{"number": 7, "parts": [{"who": "you", "text": "Hi"}, {"who": "claude", "text": "Hello."}]}]})\n',
      rows: [{ role: 'user', text: 'Hi' }, { role: 'assistant', text: 'Hello.' }] })
    await talk()
    await settle()
    expect(seen.sent.filter(each => each.kind === 'talk').map(each => each.is_asked)).toEqual([false])
    await $.prompt.submit({ text: 'And now?', origin: { kind: 'composer' } } as any)
    await settle()
    expect(text()).toBe('## 7\nYou typed: Hi\nHello.\n## 8\nYou typed: And now?')
  })
})

describe('a reply that is still being written', () => {
  const start = async ($: any, on: any, pieces: () => AsyncGenerator<any, any>) => {
    const made = world($, on)
    on('turn.step', async function* () {
      yield* pieces()
      return { turnId: 't1', index: 0, answer: '', toolUses: [], stopReason: 'end_turn', usage: null }
    })
    await made.talk('on')
    await made.settle()
    await made.speech({ kind: 'open' })
    await $.prompt.submit({ text: 'Tell me.', origin: { kind: 'composer' } } as any)
    await $.turn.start({ text: 'Tell me.', turnId: 't1' })
    const step = async () => { for await (const _ of $.turn.step({ turnId: 't1', index: 0, model: 'x', messageCount: 1 })) { /* to the end */ } await made.settle() }
    return { ...made, step }
  }
  const words = (text: string, index = 0) => ({ kind: 'text', index, text })
  test('comes paragraph by paragraph, and then as it is in the conversation', async ($, on) => {
    let go = () => {}
    const held = new Promise<void>(resolve => { go = resolve })
    const { text, step, settle, seen } = await start($, on, async function* () {
      yield words('**Yes**, it')
      yield words(' does.\n\nThe rea')
      await held
      yield words('son:\n\n```js\na\n\n')
      yield words('b\n```\n\nEnd.')
    })
    const running = step()
    await settle()
    expect(text()).toBe('## 1\nYou typed: Tell me.\n**Yes**, it does. [running]')
    go()
    await running
    expect(text()).toBe('## 1\nYou typed: Tell me.\n**Yes**, it does.\n\nThe reason:\n\n```js\na\n\nb\n``` [running]')
    const whole = '**Yes**, it does.\n\nThe reason:\n\n```js\na\n\nb\n```\n\nEnd.'
    await $.session.append(said(whole))
    await settle()
    expect(text()).toBe(`## 1\nYou typed: Tell me.\n${whole}`)
    expect(seen.sent.filter(each => each.kind === 'reply').map(each => each.text)).toEqual([whole]) // the bar gets it whole
  })
  test('says where it was stopped, and is one reply also when the whole one comes late', async ($, on) => {
    const { text, step, settle } = await start($, on, async function* () { yield words('First.\n\nSec') })
    await step()
    await $.turn.complete({ turnId: 't1', reason: 'aborted', answer: '' } as any)
    await settle()
    expect(text()).toBe('## 1\nYou typed: Tell me.\nFirst. [cut]')
    await $.session.append(said('First.\n\nSec'))
    await settle()
    expect(text()).toBe('## 1\nYou typed: Tell me.\nFirst.\n\nSec')
  })
  test('begins anew when the request failed', async ($, on) => {
    let go = () => {}
    const held = new Promise<void>(resolve => { go = resolve })
    const { text, step, settle } = await start($, on, async function* () {
      yield words('Wrong.\n\nx')
      await held
      yield words('Right.\n\nx')
    })
    const running = step()
    await settle()
    await $.session.append({ door: 'notice', origin: { kind: 'engine' }, uuid: 'n', message: { type: 'system', name: 'api_error', content: [] } } as any)
    go()
    await running
    await $.session.append(said('Right.\n\nx'))
    await settle()
    expect(text().includes('Wrong.')).toBe(false)
    expect(text().split('Right.').length).toBe(2)
  })
})

describe('the text box', () => {
  test('takes the words where the cursor is, and what he typed stays', async ($, on) => {
    const { seen, talk, speech, clock } = world($, on, { box: { text: 'Look atand go on', cursor: 7 } })
    await talk('on')
    await clock.settle()
    await speech({ kind: 'draft', text: 'the map', session_id: 's1' })
    expect(seen.filled.map(each => [each.text, each.mode])).toEqual([[' the map ', 'insert']])
    expect(seen.submitted).toEqual([])
    expect(seen.sent.at(-1).kind).toBe('status')
  })
  test('when it takes nothing, the words go back to the bar', async ($, on) => {
    const { seen, talk, speech, clock } = world($, on, { fill: { isFilled: false, text: '', cursor: 0 } })
    await talk('on')
    await clock.settle()
    await speech({ kind: 'draft', text: 'the map', session_id: 's1' })
    expect(seen.sent.at(-1).kind).toBe('undrafted')
    expect(seen.sent.at(-1).text).toBe('the map')
    expect(seen.sent.at(-1).why).toContain('could not take')
  })
})

describe('words said while a step runs', () => {
  const start = async ($: any, on: any) => {
    const made = world($, on)
    await made.talk('on')
    await made.clock.settle()
    await $.prompt.submit({ text: 'Build it.', origin: { kind: 'composer' } } as any)
    await $.turn.start({ text: 'Build it.', turnId: 't1' })
    await $.session.append(said('I am building.'))
    await made.speech({ kind: 'open' })
    made.held.isOn = true
    return made
  }
  const kinds = (sent: any[], kind: string) => sent.filter(each => each.kind === kind)

  test('are shown as waiting until they are in the conversation', async ($, on) => {
    const { seen, speech, clock, held, settle } = await start($, on)
    await speech({ kind: 'heard', text: 'Use the map.', session_id: 's1' })
    expect(kinds(seen.sent, 'waiting')).toEqual([])
    await clock.advance(400)
    await speech({ kind: 'heard', text: 'And the log.', session_id: 's1' })
    await clock.advance(400)
    expect(kinds(seen.sent, 'waiting').map(each => each.count)).toEqual([1, 2])
    await clock.advance(90_000)
    expect(kinds(seen.sent, 'waiting').length).toBe(2)
    held.waiting.shift()!()
    await settle()
    held.waiting.shift()!()
    await settle()
    expect(kinds(seen.sent, 'waiting').map(each => each.count)).toEqual([1, 2, 1, 0])
    expect(kinds(seen.sent, 'undrafted')).toEqual([])
  })
  test('are at the bottom of the page at once, and so is what Claude writes after them', async ($, on) => {
    const { text, speech, clock, held, settle } = await start($, on)
    await speech({ kind: 'heard', text: 'Use the map.', session_id: 's1' })
    await clock.advance(400)
    await settle()
    expect(text().indexOf('Use the map.') > text().indexOf('Build it.')).toBe(true)
    expect(text()).toContain('Use the map. [waiting]')
    held.waiting.shift()!()
    await settle()
    await $.session.append(said('With the map, then.'))
    await settle()
    expect(text().includes('[waiting]')).toBe(false)
    expect(text().indexOf('With the map, then.') > text().indexOf('Use the map.')).toBe(true)
  })
  test('go back to the bar when the client drops them', async ($, on) => {
    const { seen, text, speech, clock, held, settle } = await start($, on)
    await speech({ kind: 'heard', text: 'Use the map.', session_id: 's1' })
    await clock.advance(400)
    held.waiting.shift()!('the prompt was removed from the queue before it ran')
    await settle()
    expect(kinds(seen.sent, 'waiting').map(each => each.count)).toEqual([1, 0])
    expect(kinds(seen.sent, 'undrafted').map(each => each.text)).toEqual(['Use the map.'])
    expect(text()).toContain('You said: Use the map. [unsent]')
  })
  test('that he types begin a new exchange as well', async ($, on) => {
    const { text, held, settle } = await start($, on)
    held.isOn = false
    await $.prompt.submit({ text: 'Typed meanwhile.', origin: { kind: 'composer' }, turnId: 't1' } as any)
    await settle()
    expect(text().indexOf('Typed meanwhile.') > text().indexOf('Build it.')).toBe(true)
  })
  test('and that no step answered before a stop are named, because Claude has them', async ($, on) => {
    const { seen, speech, held, settle } = await start($, on)
    await speech({ kind: 'heard', text: 'Use the map.', session_id: 's1' })
    held.waiting.shift()!()
    await settle()
    await $.turn.complete({ turnId: 't1', reason: 'aborted', answer: '' } as any)
    await settle()
    expect(kinds(seen.sent, 'status').at(-1)?.text).toContain('before it answered your last words')
  })
  test('nothing is named when a stop only ends work that had begun', async ($, on) => {
    const { seen, settle } = await start($, on)
    await $.turn.complete({ turnId: 't1', reason: 'aborted', answer: '' } as any)
    await settle()
    expect(kinds(seen.sent, 'status')).toEqual([])
  })
})

describe('switching off and on again', () => {
  test('keeps the page as it was, with what was said meanwhile', async ($, on) => {
    const { talk, text, speech, clock, settle } = world($, on)
    await talk('on')
    await clock.settle()
    await speech({ kind: 'open' })
    await $.prompt.submit({ text: 'First.', origin: { kind: 'composer' } } as any)
    await talk('off')
    await settle()
    await $.prompt.submit({ text: 'Meanwhile.', origin: { kind: 'composer' } } as any)
    await settle()
    expect(text().includes('Meanwhile.')).toBe(false)
    await talk('on')
    await clock.settle()
    await speech({ kind: 'open' })
    expect(text()).toBe('## 1\nYou typed: First.\n## 2\nYou typed: Meanwhile.')
  })
})

describe('a trim', () => {
  const boundary = { door: 'compaction', origin: { kind: 'engine' }, uuid: 'b', message: { type: 'system', name: 'compact_boundary', content: [{ type: 'text', text: 'Conversation compacted' }] } } as any
  const step = async ($: any, turnId = 't1') => { for await (const _ of $.turn.step({ turnId, index: 0, model: 'm', messageCount: 1 })) { /* its text comes as rows */ } }
  const replies = (sent: any[]) => sent.filter(each => each.kind === 'reply').map(each => each.text)
  const start = async ($: any, on: any) => {
    const made = world($, on)
    on('turn.step', async function* (_: any, e: any) { return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: null, usage: null } })
    await made.talk('on')
    await made.clock.settle()
    for (const n of [1, 2]) {
      await $.prompt.submit({ text: `Question ${n}`, origin: { kind: 'composer' } } as any)
      await $.turn.start({ text: `Question ${n}`, turnId: `t${n}` })
      await step($, `t${n}`)
      await $.session.append(said(n === 1 ? 'Done.' : 'Second.'))
      if (n === 1) await $.turn.complete({ turnId: 't1', reason: 'answer', answer: '' } as any)
    }
    await made.speech({ kind: 'open' })
    return { ...made, count: (words: string) => made.text().split(words).length - 1 }
  }
  const trim = async ($: any) => {
    await $.session.append(boundary)
    await $.session.append(said('Done.'))
    await $.session.append(said('Second.'))
  }

  test('between two turns puts no old reply on the page or into the bar', async ($, on) => {
    const { seen, count, text, settle } = await start($, on)
    await $.turn.complete({ turnId: 't2', reason: 'answer', answer: '' } as any)
    await trim($)
    await settle()
    expect(replies(seen.sent)).toEqual(['Done.', 'Second.'])
    expect([count('Done.'), count('Second.'), count('Question')]).toEqual([1, 1, 2])
    expect(text().indexOf('Done.') < text().indexOf('Second.')).toBe(true)
  })
  test('does not hide a new reply that equals an old one', async ($, on) => {
    const { seen, count, settle } = await start($, on)
    await $.turn.complete({ turnId: 't2', reason: 'answer', answer: '' } as any)
    await trim($)
    await $.prompt.submit({ text: 'Question 3', origin: { kind: 'composer' } } as any)
    await $.turn.start({ text: 'Question 3', turnId: 't3' })
    await step($, 't3')
    await $.session.append(said('Done.'))
    await settle()
    expect(replies(seen.sent)).toEqual(['Done.', 'Second.', 'Done.'])
    expect(count('Done.')).toBe(2)
  })
  test('in the middle of a turn does the same', async ($, on) => {
    const { seen, count, settle } = await start($, on)
    await trim($)
    await step($, 't2')
    await $.session.append(said('Second.'))
    await trim($)
    await step($, 't2')
    await $.session.append(said('Finished.'))
    await settle()
    expect(replies(seen.sent)).toEqual(['Done.', 'Second.', 'Second.', 'Finished.'])
    expect([count('Done.'), count('Second.'), count('Finished.')]).toEqual([1, 2, 1])
  })
  test('of a subagent changes nothing for the conversation', async ($, on) => {
    const { count, settle } = await start($, on)
    await $.session.append({ ...boundary, agentId: 'a1' })
    await $.session.append(said('Third.'))
    await settle()
    expect(count('Third.')).toBe(1)
  })
  test('is no answer to words that Claude has just got', async ($, on) => {
    const { seen, speech, settle } = await start($, on)
    await speech({ kind: 'heard', text: 'And this.', session_id: 's1' })
    await trim($)
    await $.turn.complete({ turnId: 't2', reason: 'aborted', answer: '' } as any)
    await settle()
    expect(seen.sent.filter(each => each.kind === 'status').at(-1)?.text).toContain('before it answered your last words')
  })
  test('does not begin the exchange of a turn that nobody asked for', async ($, on) => {
    const { text, settle } = await start($, on)
    await $.turn.complete({ turnId: 't2', reason: 'answer', answer: '' } as any)
    await $.turn.start({ text: '<task-notification>build</task-notification>', turnId: 't3' })
    await trim($)
    await step($, 't3')
    await $.session.append(said('The build is done.'))
    await settle()
    expect(text().match(/^## \d+/gm)).toEqual(['## 1', '## 2', '## 3'])
    const newest = text().slice(text().indexOf('## 3'))
    expect(['The build is done.', 'Done.', 'Second.'].map(each => newest.includes(each))).toEqual([true, false, false])
  })
  test('before voice is switched on for the first time takes nothing from the page', async ($, on) => {
    const { talk, text, speech, clock } = world($, on, { rows: [{ role: 'user', text: 'Question 2', toolUses: [] }, { role: 'assistant', text: 'Second.', toolUses: [] }] })
    {
      await $.prompt.submit({ text: 'Question 3', origin: { kind: 'composer' } } as any)
      await $.session.append(said('Third.'))
      await trim($)
    }
    await talk('on')
    await clock.settle()
    await speech({ kind: 'open' })
    expect(['Question 3', 'Third.', 'Question 2', 'Second.'].map(each => text().split(each).length - 1)).toEqual([1, 1, 1, 1])
    expect(text().includes('Done.')).toBe(false)
  })
})

describe('a new process', () => {
  const rows = [
    { role: 'user', text: 'Question 2', toolUses: [] }, { role: 'assistant', text: 'Second.', toolUses: [] },
    { role: 'user', text: 'Question 3', toolUses: [] }, { role: 'assistant', text: 'Third.', toolUses: [] }]
  const block = (n: number, you: string, reply: string) => `<div id="exchange-${n}">\n\n## ${n} · 14:0${n}\n\n**You typed**\n\n> ${you}\n\n${reply}\n\n</div>`
  const pageText = `# p\n\n<div id="exchange-20"></div>${block(2, 'Question 2', 'Second.\n\nFirst.\n\nSecond.')}${block(1, 'Question 1', 'First.')}\n`
  test('goes on with the page on disk, which had the newest at the top, although the client no longer has its beginning', async ($, on) => {
    const { talk, text, settle } = world($, on, { rows, page: 'joro-talk-s1.md', pageText })
    await talk('on')
    await settle()
    expect(['First.', 'Second.', 'Third.'].map(each => text().split(each).length - 1)).toEqual([1, 1, 1])
    expect(text().match(/^## .*$/gm)).toEqual(['## 1 · 14:01', '## 2 · 14:02', '## 3'])
  })
  test('starts voice also when what is stored cannot be read', async ($, on) => {
    const { talk, text, settle } = world($, on, { rows, page: 'joro-talk-s1.js', pageText: 'talk({"exchanges": 3' })
    expect((await talk('on')).text).toContain('Voice is on')
    await settle()
    expect(text()).toContain('Third.')
  })
})

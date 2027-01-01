import { describe, expect, mock, test } from 'claude-code/testing'

// The whole mod, for what needs all of its parts: the permission checks of a
// save, the log of the trims, and a long conversation that is trimmed again and
// again. For the checks a long job is trimmed, the job ends, and the part is
// saved while that save and others use files. A test cannot start a fork, so the
// conversation itself saves, in a turn of its own; the live tests cover the fork.
// The hooks here stand for the client, and nothing touches a disk.

const DATA = 'C:/Users/x/.joro/context'
const PART = `${DATA}/S1/part-1.md`
/** Where the mod itself lies, as its hooks see it. */
const ROOT = decodeURIComponent(new URL('..', import.meta.url).pathname).replace(/^\/(?=[A-Z]:)/i, '').replace(/\/$/, '')
const STARTED = ['Bash(git push *)', 'Read', 'Edit', 'Write', 'NotebookEdit', 'Glob', 'Grep']

type Client = {
  worker?: string
  /** The verdict of the client itself on every call. */
  verdict?: object
  ask?: Record<string, string[]>
  /** Where a path really leads. */
  links?: Record<string, string>
  /** What happens to a write instead of the write. */
  onWrite?: (path: string) => unknown
  /** What stands on the disk already. */
  files?: Record<string, string>
  tokens?: number | (() => number | undefined)
  rows?: unknown[] | (() => unknown[])
  /** Answers the mod's own slash command. */
  onCommand?: () => Promise<string | undefined>
  /** Answers a tool call. */
  onCall?: (e: any) => any
  /** Answers what the mod itself asks a memory server. */
  onServer?: (e: any) => any
  /** What the client says of the size of every file. */
  size?: number
}

const call = (tool: string, id: string, text: string, input = {}) => [
  { role: 'assistant', text: '', toolUses: [{ tool, tool_use_id: id, input, text }], handle: `${id}-call` },
  { role: 'user', text: '', toolUses: [], toolResults: [{ tool_use_id: id, text, isError: false }], handle: `${id}-result` },
]
const say = (role: string, text: string, handle: string) => ({ role, text, toolUses: [], handle })
const ROWS = [
  say('user', 'awaken', 'r1'), ...call('mcp__munnin__awaken', 'a', '{}', { domain: 'architect' }), say('assistant', 'OK', 'r2'),
  say('user', 'the job', 'r3'), ...[1, 2, 3, 4, 5, 6].flatMap(n => call('Read', `t${n}`, 'x'.repeat(4000))),
]

/** Stands for the client. Answers its files, its clock, and what the conversation was asked last. */
function stand(on: any, told: Client) {
  const files = new Map(Object.entries(told.files ?? {}))
  const slashes = (path: string) => path.replace(/\\/g, '/')
  const value = (each: unknown) => ({ value: each })
  const env: Record<string, string | undefined> = {
    USERPROFILE: 'C:\\Users\\x', EINHERJAR_WORKER: told.worker, SystemRoot: 'C:\\Windows', USERDOMAIN: 'D', USERNAME: 'x',
  }
  on('env.get', (_: any, e: any) => value(env[e.name]))
  on('session.id', () => value('S1'))
  on('session.cwd', () => value('C:/work'))
  on('session.info', () => value({ platform: 'windows' }))
  on('session.redact', (_: any, e: any) => value(e.text))
  on('session.messages', () => value((typeof told.rows === 'function' ? told.rows() : told.rows ?? ROWS).map((row: any) => ({ ...row, uuid: row.handle }))))
  on('session.usage', () => value({ startedAt: 0, context: { tokens: typeof told.tokens === 'function' ? told.tokens() : told.tokens ?? 900_000, window: 1_000_000 } }))
  const clock = mock.clock(on)
  const last = { asked: '', submitted: 0, cut: 0, forks: [] as string[], logs: [] as string[] }
  on('prompt.submit', (_: any, e: any) => { last.asked = e.text; last.submitted += 1; return { text: e.text } })
  on('turn.start', (_: any, e: any) => ({ turnId: e.turnId }))
  on('session.append', (_: any, e: any, next: any) => next(e))
  on('turn.complete', () => ({ text: '' }))
  on('process.run', () => value({ exitCode: 0, stdout: '', stderr: '' }))
  on('ui.log', (_: any, e: any) => { last.logs.push(e.text); return value(undefined) })
  on('command.run', async () => ({ text: await told.onCommand?.() }))
  on('fs.remove', (_: any, e: any) => { files.delete(slashes(e.path)); return value(undefined) })
  on('tool.call', (_: any, e: any) => told.onCall?.(e) ?? { deny: 'no such tool' })
  on('agent.call', async (_: any, e: any, next: any) => {
    const cut = new Promise(done => next.signal?.addEventListener('abort', () => { last.cut += 1; done({ deny: 'cut' }) }))
    return value(await Promise.race([told.onServer?.(e) ?? { deny: 'no such tool' }, cut]))
  })
  on('agent.spawn', (_: any, e: any) => { last.forks.push(e.prompt); return { deny: 'no forks in a test' } })
  on('settings.read', (_: any, e: any) => value({ permissions: { ask: told.ask?.[e.source] ?? [] } }))
  on('fs.exists', (_: any, e: any) => value(files.has(slashes(e.path))))
  on('fs.write', async (_: any, e: any) => { await told.onWrite?.(slashes(e.path)); files.set(slashes(e.path), e.data ?? e.text ?? e.content); return value(undefined) })
  on('fs.read', (_: any, e: any) => value(files.get(slashes(e.path)) ?? '{}'))
  on('fs.rename', (_: any, e: any) => { files.set(slashes(e.to), files.get(slashes(e.from))!); return value(undefined) })
  on('fs.stat', (_: any, e: any) => {
    const path = slashes(e.path)
    return value({ kind: 'file', size: told.size ?? (files.get(path) ?? '').length, mtimeMs: 0, isLink: false, version: 1, realPath: (told.links?.[path] ?? path).replace(/\//g, '\\') })
  })
  on('tool.check', () => told.verdict ?? { decision: 'ask' })
  on('session.compact', () => ({ skip: 'the client itself' }))
  return { files, clock, last }
}

/** Lets Claude ask for a trim and answers a function that asks for the verdict on a call; unless told otherwise, a save runs then. */
async function client($: any, on: any, told: Client = {}, isSaving = true) {
  const { clock, last } = stand(on, told)
  const cut = await $.session.compact({ trigger: 'auto', messages: ROWS })
  expect(cut.skip).toBeUndefined()
  if (isSaving) {
    await $.turn.complete({ turnId: 't1', reason: 'answer', answer: 'done' })
    await clock.advance(1000)
    expect(last.asked).toContain('[joro-context] Checkpoint')
    await $.turn.start({ turnId: 't2', text: last.asked })
  }
  return async (tool: string, path: string, agentId?: string) =>
    (await $.tool.check({ tool, input: { file_path: path }, tool_use_id: 'u1', ...(agentId && { agentId }) })).decision
}

test('a running save reads and writes its own files, and nothing else', async ($, on) => {
  const verdict = await client($, on)
  for (const tool of ['Read', 'Write', 'Edit']) {
    expect(await verdict(tool, PART)).toBe('allow')
    expect(await verdict(tool, PART.replace(/\//g, '\\'))).toBe('allow')
    expect(await verdict(tool, `${DATA}/S2/part-1.md`)).toBe('ask')
    expect(await verdict(tool, `${DATA}/S1/../S2/part-1.md`)).toBe('ask')
    expect(await verdict(tool, 'C:/work/a.txt')).toBe('ask')
  }
  expect(await verdict('NotebookEdit', PART)).toBe('ask')
  expect(await verdict('Grep', PART)).toBe('ask')
})

test('another agent in the background is not the save', async ($, on) => {
  const verdict = await client($, on)
  expect(await verdict('Read', `${DATA}/S1/memory.json`)).toBe('allow')
  expect(await verdict('Read', `${DATA}/S1/memory.json`, 'another-agent')).toBe('ask')
  expect(await verdict('Write', PART, 'another-agent')).toBe('ask')
})

test('while no save runs only an unsaved part may be read', async ($, on) => {
  const verdict = await client($, on, {}, false)
  expect(await verdict('Read', PART)).toBe('allow')
  expect(await verdict('Write', PART)).toBe('ask')
  expect(await verdict('Read', `${DATA}/S1/memory.json`)).toBe('ask')
})

test('a link that leads elsewhere still asks', async ($, on) => {
  const verdict = await client($, on, { links: { [PART]: 'C:/secret.txt' } })
  expect(await verdict('Read', PART)).toBe('ask')
  expect(await verdict('Read', `${DATA}/S1/part-1.json`)).toBe('allow')
})

test('a session folder that is a link to another one still asks', async ($, on) => {
  const verdict = await client($, on, { links: { [`${DATA}/S1`]: `${DATA}/S2`, [PART]: `${DATA}/S2/part-1.md` } })
  expect(await verdict('Read', PART)).toBe('ask')
})

test("Einherjar's own rule does not stop a save in its worker", async ($, on) => {
  const verdict = await client($, on, { worker: 'ask', verdict: { decision: 'ask', rule: 'Read' }, ask: { flag: STARTED } })
  expect(await verdict('Read', PART)).toBe('allow')
  expect(await verdict('Read', `${DATA}/S2/part-1.md`)).toBe('ask')
})

test("the user's own ask rule wins, also when the client names Einherjar's", async ($, on) => {
  const verdict = await client($, on, { worker: 'ask', verdict: { decision: 'ask', rule: 'Read' }, ask: { flag: STARTED, user: ['Read(~/.joro/**)'] } })
  expect(await verdict('Read', PART)).toBe('ask')
})

test("the same rule in a normal conversation is the user's", async ($, on) => {
  const verdict = await client($, on, { verdict: { decision: 'ask', rule: 'Read' }, ask: { flag: STARTED } })
  expect(await verdict('Read', PART)).toBe('ask')
})

test('a refusal and the question of a hook stand', async ($, on) => {
  const told: Client = { worker: 'ask', verdict: { decision: 'deny', rule: 'Read' }, ask: { flag: STARTED } }
  const verdict = await client($, on, told)
  expect(await verdict('Read', PART)).toBe('deny')
  told.verdict = { decision: 'ask', rule: 'Read', hook: 'PreToolUse' }
  expect(await verdict('Read', PART)).toBe('ask')
})

describe('trims.log', () => {
  const LOG = `${DATA}/S1/trims.log`
  const trim = ($: any, messages: unknown = ROWS, more = {}) => $.session.compact({ trigger: 'auto', messages, ...more })
  const lines = (files: Map<string, string>) => (files.get(LOG) ?? '').split('\n').filter(Boolean).map(line => JSON.parse(line))

  test('a trim that worked', async ($, on) => {
    const { files } = stand(on, {})
    expect((await trim($)).skip).toBeUndefined()
    const [line, ...rest] = lines(files)
    expect(rest).toEqual([])
    expect(line).toEqual({ at: expect.any(String), result: 'trimmed', by: 'mod', tokens: 900_000, ms: expect.any(Number) })
    expect(Math.abs(Date.parse(line.at) - Date.now()) < 60_000).toBe(true)
  })

  test('nothing to cut: the conversation is small, or has no good place', async ($, on) => {
    const told: Client = { tokens: 100_000 }
    const { files } = stand(on, told)
    await trim($)
    told.tokens = 900_000
    await trim($, ROWS.slice(0, 5)) // the awakening and the request
    expect(lines(files).map(line => [line.result, line.by, line.tokens, line.why])).toEqual([
      ['refused', 'mod', 100_000, 'small enough'], ['refused', 'mod', 900_000, 'no safe cut']])
  })

  test('no agent awakened', async ($, on) => {
    const { files } = stand(on, { rows: ROWS.slice(4) })
    await trim($, ROWS.slice(4))
    expect(lines(files).map(line => line.why)).toEqual(['automatic compaction is off here, because no agent awakened'])
  })

  test('the part cannot be written: ten times in a row, and then it works', async ($, on) => {
    let isBroken = true
    const { files } = stand(on, { onWrite: path => { if (isBroken && path.endsWith('part-1.json')) throw new Error('EBUSY: the file is held') } })
    for (let step = 0; step < 10; step++) expect((await trim($)).skip).toContain('could not move the older part')
    isBroken = false
    expect((await trim($)).skip).toBeUndefined()
    const found = lines(files)
    expect(found.map(line => line.result)).toEqual([...Array(10).fill('refused'), 'trimmed'])
    expect(found[0].by).toBe('mod')
    expect(found[0].why).toContain('part-1.json could not be written whole')
  })

  test('the part reads back shorter than it was written', async ($, on) => {
    const { files } = stand(on, { size: 3 })
    await trim($)
    expect(lines(files)[0].why).toMatch(/part-1\.json could not be written whole: .* holds 3 bytes of \d+/)
  })

  test('an error in the mod itself, and nothing of the file that caused it', async ($, on) => {
    const { files } = stand(on, { files: { [`${DATA}/S1/memory.json`]: 'my secret plan' } })
    expect((await trim($)).skip).toContain('could not move the older part')
    expect(lines(files).map(line => [line.result, line.by])).toEqual([['refused', 'mod']])
    expect(lines(files)[0].why).toContain('JSON')
    expect(files.get(LOG)).not.toContain('secret')
  })

  test('the client did not take the trim before', async ($, on) => {
    const { files } = stand(on, {})
    await trim($)
    await trim($) // the same rows under the same ids
    expect(lines(files).map(line => [line.result, line.by])).toEqual([['trimmed', 'mod'], ['not taken', 'client'], ['trimmed', 'mod']])
  })

  test('a log that cannot be written stops no trim', async ($, on) => {
    const { files } = stand(on, { onWrite: path => { if (path === LOG) throw new Error('EACCES') } })
    expect((await trim($)).skip).toBeUndefined()
    expect(files.has(LOG)).toBe(false)
  })

  test('a log that hangs holds up a trim for a second only', async ($, on) => {
    const { clock } = stand(on, { onWrite: path => (path === LOG ? new Promise(() => {}) : undefined) })
    const done = trim($)
    await clock.settle()
    await clock.advance(1000)
    expect((await done).skip).toBeUndefined()
  })

  test('one that is asked for ahead of time', async ($, on) => {
    const { files } = stand(on, {})
    await $.session.compact({ trigger: 'precompute', messages: ROWS } as any)
    expect(lines(files).map(line => [line.result, line.by, line.why])).toEqual([['refused', 'mod', 'asked for ahead of time, which this mod does not do']])
  })

  test('an agent in the background is not noted, and a typed /compact is, as the user\'s', async ($, on) => {
    const { files } = stand(on, {})
    await trim($, ROWS, { agentId: 'fork-1' })
    expect(files.has(LOG)).toBe(false)
    await $.session.compact({ trigger: 'manual', messages: ROWS } as any)
    expect(lines(files).map(line => [line.result, line.by, line.asked])).toEqual([['trimmed', 'mod', 'user']])
  })

  test('it stays short, and keeps what the guard wrote', async ($, on) => {
    const old = Array.from({ length: 500 }, (_, n) => `{"at":"x","result":"refused","by":"guard","n":${n}}`).join('\n') + '\n'
    const { files } = stand(on, { files: { [LOG]: old } })
    await trim($)
    expect(lines(files).length).toBe(200)
    expect(lines(files).at(-2)).toEqual({ at: 'x', result: 'refused', by: 'guard', n: 499 })
  })
})

/** A client with a conversation that grows, asks for a trim before a step at its level, which is 80% unless told otherwise, and does what the mod answers. */
function talk($: any, on: any, told: Client = {}) {
  let count = 0
  /** Everything that was ever said, to look for what got lost. */
  const said: string[] = []
  const at = { rows: ROWS.slice(0, 4) as any[], isTaking: true, level: 800_000, commands: 0, turn: 0, episodes: 0, canSave: true }
  const size = () => 100_000 + Math.round(at.rows.reduce((sum, row) => sum + JSON.stringify([row.text, row.toolResults ?? '']).length, 0) * 10)
  const saved = () => {
    const text = `{"uuid":"00000000-0000-4000-8000-${String(++at.episodes).padStart(12, '0')}"}`
    return { result: text, text }
  }
  const compact = async (trigger: string) => {
    const done = await $.session.compact({ trigger, messages: at.rows } as any)
    // The client gives every row that it keeps a new id.
    if (done.messages && at.isTaking) at.rows = done.messages.map((row: any) => ({ ...row, handle: `n${count++}` }))
    return done
  }
  const client = stand(on, {
    rows: () => at.rows, tokens: size,
    onCommand: async () => { at.commands += 1; return (await compact('manual')).skip },
    onCall: e => (at.canSave && e.tool === 'mcp__munnin__create_episode' ? saved() : { result: 'down', text: 'down', isError: true }),
    ...told,
  })
  const add = (role: string, text: string) => { said.push(text); at.rows.push(say(role, text, `n${count++}`)) }
  const append = (door: string, text: string, uuid: string) =>
    $.session.append({ door, uuid, origin: { kind: 'composer' }, message: { type: 'user', role: 'user', content: [{ type: 'text', text }] } } as any)
  return {
    ...client, at, said, compact, size, append,
    lines: () => (client.files.get(`${DATA}/S1/trims.log`) ?? '').split('\n').filter(Boolean).map(line => JSON.parse(line)),
    parts: () => [...client.files].filter(([path]) => /part-\d+\.md$/.test(path)).map(([, text]) => text),
    async begin(text: string) {
      at.turn += 1
      await $.prompt.submit({ text, origin: { kind: 'composer' } } as any)
      add('user', text)
      await append('prompt', text, at.rows.at(-1).handle)
      await $.turn.start({ turnId: `u${at.turn}`, text })
    },
    /** One step of a job: Claude's request, before which the client may ask for a trim. */
    async step() {
      if (size() >= at.level) await compact('auto')
      const name = `step-${count}`
      said.push(name)
      at.rows.push(...call('Read', `t${count++}`, `${name} ${'x'.repeat(4000)}`, { file_path: `C:/${name}` }).map(row => ({ ...row, handle: `n${count++}` })))
    },
    async end(text = 'done', reason = 'answer') {
      if (reason === 'aborted') add('user', '[Request interrupted by user]')
      else add('assistant', text)
      await $.turn.complete({ turnId: `u${at.turn}`, reason, answer: text })
      await client.clock.advance(2000)
    },
    /** Plays the turn in which the conversation itself was asked to save. */
    async save() {
      const text = client.last.asked
      await $.turn.start({ turnId: 'save', text })
      await $.tool.call({ tool: 'mcp__munnin__create_episode', tool_use_id: 's', agent_id: 'architect', body: 'x' })
      await $.turn.complete({ turnId: 'save', reason: 'answer', answer: 'saved' })
      await client.clock.advance(2000)
    },
  }
}
const isAsked = (text: string) => text.includes('[joro-context] Checkpoint')

describe('one trigger, one way', () => {
  test('a long job that passes the level three times: nothing is lost and no part is saved twice', async ($, on) => {
    const c = talk($, on)
    const trims: string[][] = []
    await c.begin('the big job')
    for (let n = 0; trims.length < 3; n++) {
      if (n > 200) throw new Error('the level was never reached')
      await c.step()
      if (c.parts().length > trims.length) trims.push(c.parts())
    }
    await c.end()
    const parts = c.parts()
    expect(parts.length).toBe(3)
    const left = JSON.stringify(c.at.rows)
    for (const name of c.said) {
      const places = parts.filter(text => text.includes(`${name} `) || text.includes(`"C:/${name}"`)).length + (left.includes(`${name} `) || left.includes(`"C:/${name}"`) ? 1 : 0)
      if (name.startsWith('step-')) expect([name, places]).toEqual([name, 1])
    }
    expect(c.at.rows.filter(row => row.text === 'the big job').length).toBe(1)
    expect(c.at.rows.slice(0, 4).map(row => row.text)).toEqual(ROWS.slice(0, 4).map((row: any) => row.text))
    // Each fork was asked for its own part, up to where the conversation goes on; then one save for all three files.
    expect(c.last.forks.length).toBe(4)
    for (const text of c.last.forks.slice(0, 3)) expect(text).toMatch(/before your call of Read with \{"file_path":"C:\/step-\d+"\}/)
    expect(new Set(c.last.forks.map(text => /before your call[^.]*/.exec(text)?.[0])).size).toBe(4)
    for (const number of [1, 2, 3]) expect(c.last.asked).toContain(`part-${number}.md`)
    await c.save()
    expect([c.at.episodes, c.parts().length, c.last.submitted]).toEqual([1, 0, 2])
  })

  test('nothing starts because a reply ended, however large the conversation is', async ($, on) => {
    const c = talk($, on)
    await c.begin('grow')
    while (c.size() < 790_000) await c.step()
    await c.step()
    await c.end()
    expect(c.size() > 800_000).toBe(true)
    expect([c.last.forks.length, c.at.commands, c.lines().length, c.last.submitted]).toEqual([0, 0, 0, 1])
    await c.begin('next')
    await c.step()
    expect(c.lines().map(line => line.result)).toEqual(['trimmed'])
  })

  for (const [name, asks] of [['refused', 'an error'], ['not taken', 'the client']] as const) {
    test(`${name} several times by ${asks}, and then it works at the end of the reply`, async ($, on) => {
      let isBroken = false
      const c = talk($, on, { onWrite: path => { if (isBroken && path.endsWith('part-1.json')) throw new Error('EBUSY') } })
      await c.begin('the big job')
      while (c.size() < 800_000) await c.step()
      if (name === 'refused') isBroken = true
      else c.at.isTaking = false
      for (let n = 0; n < 5; n++) await c.step()
      expect(c.lines().filter(line => line.result === name).length).toBe(name === 'refused' ? 5 : 4)
      isBroken = false
      c.at.isTaking = true
      await c.end('Prompt is too long', 'error')
      expect(c.at.commands).toBe(1)
      expect([c.lines().at(-1).result, c.lines().at(-1).asked]).toEqual(['trimmed', 'mod'])
      expect(c.size() < 800_000).toBe(true)
      expect([c.parts().length, c.last.forks.filter(text => text.includes('being removed there now')).length]).toEqual([1, 1])
      expect(c.at.rows.filter(row => row.text === 'the big job').length).toBe(1)
      if (isAsked(c.last.asked)) await c.save()
      await c.begin('go on')
      await c.end()
      expect(c.at.commands).toBe(1)
      if (isAsked(c.last.asked)) await c.save()
      expect([c.at.episodes, c.parts().length]).toEqual([1, 0])
    })
  }

  test('refused to the end: one more try after each reply, and the user is told', async ($, on) => {
    const c = talk($, on, { onWrite: path => { if (path.endsWith('part-1.json')) throw new Error('EBUSY') } })
    await c.begin('the big job')
    while (c.size() < 800_000) await c.step()
    await c.step()
    await c.end()
    expect(c.at.commands).toBe(1)
    expect(c.last.logs.filter(text => text.includes('could not be trimmed')).length).toBe(1)
    expect(c.last.forks.length).toBe(0)
    await c.begin('next')
    await c.end()
    expect(c.at.commands).toBe(2)
  })

  test('after a wrap-up a refused trim waits for the next message', async ($, on) => {
    let isBroken = true
    const c = talk($, on, { onWrite: path => { if (isBroken && path.endsWith('part-1.json')) throw new Error('EBUSY') } })
    await c.begin('wrap up')
    while (c.size() < 800_000) await c.step()
    await c.step()
    c.at.rows.push(...call('mcp__hermod__read_procedure', 'w', 'x', { name: 'project-wrap-up' }), ...call('mcp__munnin__create_episode', 'x', 'x'))
    isBroken = false
    await c.end()
    expect([c.at.commands, c.parts().length]).toEqual([0, 0])
    await c.begin('one more thing')
    await c.step()
    expect(c.parts().length).toBe(1)
  })

  test('a save that fails is made up for from the file after the next message, once', async ($, on) => {
    const c = talk($, on)
    c.at.canSave = false
    await c.begin('the big job')
    while (c.size() < 800_000) await c.step()
    await c.step()
    await c.end()
    expect(isAsked(c.last.asked)).toBe(true)
    await c.save()
    expect([c.at.episodes, c.parts().length, c.last.submitted]).toEqual([0, 1, 2])
    expect(c.last.logs.filter(text => text.includes('could not be saved')).length).toBe(1)
    c.at.canSave = true
    await c.begin('next')
    await c.end()
    expect(isAsked(c.last.asked)).toBe(true)
    await c.save()
    await c.begin('and on')
    await c.end()
    expect([c.at.episodes, c.parts().length, c.last.asked]).toEqual([1, 0, 'and on'])
  })

  test('a save in the conversation itself is not saved again, also when it is trimmed', async ($, on) => {
    const c = talk($, on)
    await c.begin('the big job')
    while (c.parts().length === 0) await c.step()
    await c.end()
    const file = c.parts()[0]!
    // The conversation reads the part back, which fills it to the level once more.
    await $.turn.start({ turnId: 'save', text: c.last.asked })
    c.at.rows.push(say('user', c.last.asked, 'ask'), ...call('Read', 'back', file.repeat(3), { file_path: PART }))
    await c.compact('auto')
    await c.step()
    while (c.size() < 800_000) await c.step()
    await c.compact('auto')
    expect(c.lines().filter(line => line.result === 'trimmed').length).toBe(3)
    const later = c.parts().slice(1).join('\n')
    expect(later.includes('You called Read\n{"file_path":"C:/Users')).toBe(false)
    for (const name of c.said.filter(each => each.startsWith('step-') && file.includes(`${each} `))) expect(later.includes(`${name} `)).toBe(false)
  })

  test('what the user writes while the conversation itself saves is not lost', async ($, on) => {
    const c = talk($, on)
    await c.begin('the big job')
    while (c.parts().length === 0) await c.step()
    await c.end()
    await $.turn.start({ turnId: 'save', text: c.last.asked })
    c.at.rows.push(say('user', c.last.asked, 'ask'), ...call('Read', 'back', 'x'.repeat(4000), { file_path: PART }))
    await $.prompt.submit({ text: 'use MELON for the box', turnId: 'save', origin: { kind: 'composer' } } as any)
    await c.append('delivery', 'use MELON for the box', 'd1')
    c.at.rows.push(...call('Bash', 'work', 'box painted'), say('assistant', 'I used it', 'yes'))
    await $.turn.complete({ turnId: 'save', reason: 'answer', answer: 'x' } as any)
    await c.clock.advance(2000)
    await c.begin('next')
    while (c.size() < 800_000) await c.step()
    await c.step()
    const all = c.parts().join('\n')
    for (const text of ['use MELON for the box', 'box painted', 'I used it']) expect([text, all.includes(text)]).toEqual([text, true])
  })

  test('the same short words again after a trim are a new request', async ($, on) => {
    const c = talk($, on)
    await c.begin('the job')
    while (c.size() < 700_000) await c.step()
    await c.end()
    await c.begin('continue')
    while (c.parts().length === 0) await c.step()
    await c.append('delivery', 'also PLUM', 'd1')
    await c.step()
    await c.end()
    await c.begin('continue')
    while (c.parts().length === 1) await c.step()
    const pointer = c.at.rows.find(row => row.text.startsWith('[joro-context]')).text
    // It belonged to the job before, which is over, so the note must not hand it to this one.
    expect(c.parts()[1]).toContain('also PLUM')
    expect(pointer.includes('also PLUM')).toBe(false)
  })

  for (const reason of ['error', 'aborted']) {
    test(`a reply that ends with "${reason}" does not keep a part from being saved`, async ($, on) => {
      const c = talk($, on)
      await c.begin('the big job')
      while (c.parts().length === 0) await c.step()
      await c.end('stopped', reason)
      expect(c.last.forks.length).toBe(2)
      // No turn that nobody asked for, right after the user stopped one.
      expect(isAsked(c.last.asked)).toBe(false)
      await c.begin('next')
      await c.end()
      expect(isAsked(c.last.asked)).toBe(true)
    })
  }

  test('a typed /compact goes the same way, also below the size to keep', async ($, on) => {
    const c = talk($, on)
    for (const text of ['one', 'two', 'three', 'four']) {
      await c.begin(`${text} ${'y'.repeat(4000)}`)
      await c.end()
    }
    const before = c.at.rows.length
    expect((await c.compact('manual')).skip).toBeUndefined()
    expect([c.at.rows.length < before, c.parts().length]).toEqual([true, 1])
    await c.clock.advance(2000)
    await c.save()
    expect([c.at.episodes, c.parts().length]).toEqual([1, 0])
  })

  test('a size that the client has not measured is guessed', async ($, on) => {
    const c = talk($, on, { tokens: () => undefined })
    await c.begin('the big job')
    for (let n = 0; n < 30; n++) await c.step()
    await c.end()
    c.at.rows = c.at.rows.map(row => (row.toolResults ? { ...row, toolResults: row.toolResults.map((each: any) => ({ ...each, text: each.text.repeat(20) })) } : row))
    const before = c.at.rows.length
    expect((await c.compact('auto')).skip).toBeUndefined()
    expect(c.at.rows.length < before * 0.6).toBe(true)
    expect(c.lines().at(-1).tokens).toBe(null)
  })

  test('a typed /compact right after the awakening says that there is nothing to trim', async ($, on) => {
    const c = talk($, on)
    expect((await c.compact('manual')).skip).toContain('Nothing to trim')
    expect(c.at.commands).toBe(0)
  })
})

describe('a trim that would take out too little', () => {
  /** Much in the turn of the awakening, which stays, and a job that goes on after it. */
  const heavy = async ($: any, on: any, size: number) => {
    const c = talk($, on)
    c.at.rows.splice(3, 0, ...call('Read', 'heavy', 'h'.repeat(size)))
    await c.begin('the job')
    return c
  }

  test('is refused at each step without a change, until enough can go, and then it helps', async ($, on) => {
    const c = await heavy($, on, 60_000)
    while (c.parts().length === 0) {
      const [ids, size] = [c.at.rows.map(row => row.handle), c.size()]
      await c.step()
      if (c.parts().length === 0) expect(c.at.rows.slice(0, ids.length).map(row => row.handle)).toEqual(ids) // no new ids: the client wrote nothing again
      else expect(size - c.size() > 50_000).toBe(true)
    }
    const found = c.lines()
    expect(found.slice(0, -1).every(line => line.result === 'refused')).toBe(true)
    expect(found.filter(line => line.why === 'too little could go').length > 1).toBe(true)
    expect(found.at(-1).result).toBe('trimmed')
  })

  test('no three trims follow each other closely, which would end the turn', async ($, on) => {
    const c = await heavy($, on, 50_000)
    const trims: number[] = []
    for (let step = 0; step < 40; step++) {
      const before = c.parts().length
      await c.step()
      if (c.parts().length > before) trims.push(step)
    }
    expect(trims.length > 1).toBe(true)
    expect(trims.slice(1).every((step, n) => step - trims[n]! > 3)).toBe(true)
  })

  test('is done all the same when the window is nearly full', async ($, on) => {
    const c = await heavy($, on, 70_000)
    while (c.parts().length === 0) await c.step()
    const { tokens } = c.lines().at(-1)
    expect([tokens > 930_000, tokens < 1_000_000, c.lines().some(line => line.why === 'too little could go')]).toEqual([true, true, true])
  })

  test('is told to the one who typed /compact', async ($, on) => {
    const c = await heavy($, on, 60_000)
    await c.step(); await c.step()
    await c.end()
    expect((await c.compact('manual')).skip).toContain('too little is left that could go')
  })
})

test('what arrived during an earlier job is not repeated, also when the request began with a row that the client hides', async ($, on) => {
  const c = talk($, on)
  await c.begin('the first job')
  await c.step()
  await c.append('delivery', 'use PLUM there', 'd1')
  await c.step()
  await c.end()
  await c.append('command', '<local-command-caveat>x</local-command-caveat>', 'hidden')
  await c.begin('the second job')
  await c.step()
  await c.append('delivery', 'use QUINCE here', 'd2')
  while (c.parts().length === 0) await c.step()
  const note = c.at.rows.find(row => row.text.startsWith('[joro-context]')).text
  expect([note.includes('QUINCE'), note.includes('PLUM')]).toEqual([true, false])
})

describe('while a procedure saves the memory, the trim waits', () => {
  const WAITS = 'waits, because a procedure is saving the memory of this conversation'
  /** A conversation at 55% with a level of 60%, in the first step of a turn. */
  const at55 = async ($: any, on: any, words: string, told: Client = {}) => {
    const c = talk($, on, told)
    c.at.level = 588_000
    await c.begin('work')
    while (c.size() < 510_000) await c.step()
    await c.end()
    await c.begin(words)
    return {
      ...c,
      load: (name: string) => c.at.rows.push(...call('mcp__hermod__read_procedure', `p-${name}`, '{"served":true}', { name })),
      save: () => c.at.rows.push(...call('mcp__munnin__create_episode', 'saved', '{}')),
      /** Steps until the conversation has a size. */
      grow: async (to: number) => { while (c.size() < to && c.parts().length === 0) await c.step() },
      results: () => c.lines().map(line => [line.result, line.why]),
    }
  }

  test('a wrap-up from 55% to 65% is not cut, and the next message brings the trim', async ($, on) => {
    const c = await at55($, on, 'wrap up')
    c.load('project-wrap-up')
    await c.grow(640_000)
    c.save()
    await c.end('Wrap-up complete.')
    expect(c.results().length > 0 && c.results().every(([result, why]) => result === 'refused' && why === WAITS)).toBe(true)
    expect([c.parts().length, c.at.commands, c.last.forks.length]).toEqual([0, 0, 0])
    await c.begin('one more thing')
    await c.step()
    expect([c.parts().length, c.results().at(-1)![0]]).toEqual([1, 'trimmed'])
  })

  test('one that reaches 80% is cut there', async ($, on) => {
    const c = await at55($, on, 'wrap up')
    c.load('wrap-up')
    let last = 0
    while (c.parts().length === 0) {
      last = c.size()
      await c.step()
    }
    expect(last >= 784_000 && last < 840_000).toBe(true)
    expect(c.results().slice(0, -1).every(([, why]) => why === WAITS)).toBe(true)
  })

  test('an ordinary job of the same size is cut at the level', async ($, on) => {
    const c = await at55($, on, 'the job, and explain project-wrap-up')
    c.at.rows.push(...call('Read', 'file', 'text', { file_path: 'C:/procedures/project-wrap-up.md' }))
    await c.grow(640_000)
    expect([c.parts().length, c.results()]).toEqual([1, [['trimmed', undefined]]])
  })

  for (const reason of ['aborted', 'error']) {
    test(`after one that ended with "${reason}" the next message brings the trim`, async ($, on) => {
      const c = await at55($, on, 'wrap up')
      c.load('update-memory')
      await c.grow(620_000)
      await c.end('API Error: overloaded', reason)
      expect([c.parts().length, c.at.commands]).toEqual([0, 0])
      await c.begin('the next job')
      await c.step()
      expect(c.parts().length).toBe(1)
    })
  }

  for (const [reason, size] of [['aborted', 800_000], ['error', 800_000], ['error', 600_000]] as const) {
    test(`a trim that failed at ${size} is asked for again after "${reason}", also when such a procedure was loaded`, async ($, on) => {
      let isBroken = true
      const c = await at55($, on, 'save it', { onWrite: path => { if (isBroken && path.endsWith('part-1.json')) throw new Error('EBUSY') } })
      if (size < 784_000) while (c.lines().length === 0) await c.step() // refused before it was loaded
      c.load('update-memory')
      await c.grow(size)
      await c.step()
      expect(c.results().some(([, why]) => why!.includes('could not be written'))).toBe(true)
      isBroken = false
      await c.end('API Error: overloaded', reason)
      expect([c.at.commands, c.parts().length, c.lines().at(-1).asked]).toEqual([1, 1, 'mod'])
    })
  }

  test('one that failed is not asked for again when the procedure came to its end', async ($, on) => {
    let isBroken = true
    const c = await at55($, on, 'save it', { onWrite: path => { if (isBroken && path.endsWith('part-1.json')) throw new Error('EBUSY') } })
    c.load('update-memory')
    await c.grow(800_000)
    await c.step()
    isBroken = false
    c.save()
    await c.end('Saved.')
    expect([c.at.commands, c.parts().length]).toEqual([0, 0])
  })

  test('the answer to its question still waits, and a typed /compact never does', async ($, on) => {
    const c = await at55($, on, 'wrap up')
    c.load('update-project-memory')
    await c.grow(600_000)
    await c.end('Append to that one, or start a new episode?')
    await c.begin('a new one')
    await c.step()
    expect([c.parts().length, c.results().at(-1)![1]]).toEqual([0, WAITS])
    await c.end('Which title?')
    expect((await c.compact('manual')).skip).toBeUndefined()
    expect(c.parts().length).toBe(1)
  })
})

describe('after a wrap-up', () => {
  /** He said yes to the calls of the wrap-up itself. */
  const ALLOWED: Client = { verdict: { decision: 'allow' } }
  /** Loads the procedure and saves an episode, as calls that the mod sees too. */
  const wrapUp = async ($: any, c: any, n: number) => {
    await c.begin(`wrap up ${n}`)
    c.at.rows.push(...call('mcp__hermod__read_procedure', `load${n}`, '{"served":true}', { name: 'project-wrap-up' }))
    const uuid = `${n}1111111-2222-4333-8444-555555555555`
    c.at.rows.push(...call('mcp__munnin__create_episode', `save${n}`, `{"uuid":"${uuid}"}`, { agent_id: 'architect' }))
    await $.tool.call({ tool: 'mcp__munnin__create_episode', tool_use_id: `save${n}`, agent_id: 'architect', body: 'x' })
    return uuid
  }
  const grow = async (c: any, to: number) => { while (c.size() < to) await c.step() }
  const steps = (text: string) => [...new Set(text.match(/step-\d+(?= )/g) ?? [])]

  test('what it saved is not saved again, what came after it is, and nothing is missing', async ($, on) => {
    const c = talk($, on, ALLOWED)
    await c.begin('the first job')
    await grow(c, 500_000)
    await c.end()
    const before = steps(JSON.stringify(c.at.rows))
    const uuid = await wrapUp($, c, 1)
    await c.end('Wrap-up complete.')
    await c.begin('the second job')
    while (c.parts().length === 0) await c.step()
    const saved = steps(c.parts()[0]!)
    const left = steps(JSON.stringify(c.at.rows))
    expect(saved.filter(name => before.includes(name))).toEqual([])
    const after = c.said.filter(name => name.startsWith('step-') && !before.includes(name))
    expect(after.filter(name => !saved.includes(name) && !left.includes(name))).toEqual([])
    expect(saved.length > 0).toBe(true)
    expect(c.last.forks[0]).toContain('You wrapped up this conversation in between')
    expect(c.last.forks[0]).toContain('your call of mcp__munnin__create_episode')
    const note = c.at.rows.find(row => row.text.startsWith('[joro-context]')).text
    expect(note).toMatch(new RegExp(`You wrapped up this conversation at \\d{4}-\\d\\d-\\d\\d \\d\\d:\\d\\d UTC in Munnin episode ${uuid}`))
    expect(note).toContain('The next wrap-up covers only what came after it')
    expect(note).toContain('may be out of date')
  })

  test('when all that goes was saved by it, no file is written and no fork starts', async ($, on) => {
    const c = talk($, on, ALLOWED)
    await c.begin('the job')
    await grow(c, 795_000)
    await c.end()
    await wrapUp($, c, 1)
    await c.end('Wrap-up complete.')
    await c.begin('next')
    await grow(c, 800_000)
    await c.step()
    expect(c.lines().map(line => line.result)).toEqual(['trimmed'])
    expect([c.parts().length, c.last.forks.length]).toEqual([0, 0])
    expect(c.last.logs.at(-1)).toContain('saved in Munnin already')
  })

  test('the next wrap-up takes the place of the line, and the line outlives a trim', async ($, on) => {
    const c = talk($, on, ALLOWED)
    const note = () => c.at.rows.find(row => row.text.startsWith('[joro-context]')).text as string
    const trims = async (count: number) => { while (c.lines().filter(line => line.result === 'trimmed').length < count) await c.step() }
    await c.begin('one'); await grow(c, 400_000); await c.end()
    const first = await wrapUp($, c, 1); await c.end()
    await c.begin('two'); await trims(2); await c.end()
    expect(note()).toContain(`episode ${first}`)
    const second = await wrapUp($, c, 2); await c.end()
    await c.begin('three'); await trims(3)
    expect(note().includes(`${first}, and everything`)).toBe(false)
    expect(note()).toContain(`${second}, and everything before that is saved`)
    expect(note().split('You wrapped up').length).toBe(2)
  })

  test('its boundary holds when a trim took the load and left the save', async ($, on) => {
    const c = talk($, on, ALLOWED)
    await c.begin('wrap up')
    c.at.rows.push(...call('mcp__hermod__read_procedure', 'load', '{"served":true}', { name: 'project-wrap-up' }))
    await grow(c, 700_000) // it reviews for long before it saves
    const uuid = '11111111-2222-4333-8444-555555555555'
    c.at.rows.push(...call('mcp__munnin__create_episode', 'save1', `{"uuid":"${uuid}"}`, { agent_id: 'architect' }))
    await c.end('Wrap-up complete.')
    await c.begin('next')
    await grow(c, 800_000)
    await c.step()
    const left = JSON.stringify(c.at.rows)
    expect([left.includes('"load"'), left.includes('"save1"'), c.parts().length]).toEqual([false, true, 0])
    const saved = steps(left.slice(0, left.indexOf('"save1"')))
    expect(saved.length > 0).toBe(true)
    while (c.parts().length === 0) await c.step()
    expect(steps(c.parts()[0]!).filter(name => saved.includes(name))).toEqual([])
  })

  test('a message that came while its save ran is not lost', async ($, on) => {
    const c = talk($, on, ALLOWED)
    await c.begin('the job'); await grow(c, 500_000); await c.end()
    await wrapUp($, c, 1)
    await c.append('delivery', 'and use PLUM', 'd1') // after the row of the save's result
    await c.end()
    await c.begin('next')
    while (c.parts().length === 0) await c.step()
    expect(c.parts()[0]).toContain('and use PLUM')
  })

  test('a save is told which later awakenings stay, also when one stands before all that goes', async ($, on) => {
    const c = talk($, on)
    await c.begin('awaken b')
    c.at.rows.push(...call('mcp__munnin__awaken', 'b', '{}', { domain: 'b' }))
    await c.end()
    await c.begin('the job'); await grow(c, 800_000); await c.step()
    c.at.rows.splice(4, 0, c.at.rows.splice(c.at.rows.findIndex(row => row.text.startsWith('[joro-context]')), 1)[0]) // as an earlier trim leaves it
    await grow(c, 800_000); await c.step()
    expect(c.last.forks.length).toBe(2)
    expect(c.last.forks[1]).toContain('"awaken b"')
  })

  test('the result of a call that ran beside its last save goes into the file', async ($, on) => {
    const c = talk($, on, ALLOWED)
    await c.begin('the job'); await grow(c, 500_000); await c.end()
    await c.begin('wrap up')
    c.at.rows.push(...call('mcp__hermod__read_procedure', 'load', '{"served":true}', { name: 'project-wrap-up' }))
    const [side, save] = [call('Read', 'side', 'BESIDE-IT'), call('mcp__munnin__create_episode', 'save1', '{"uuid":"11111111-2222-4333-8444-555555555555"}', { agent_id: 'architect' })]
    c.at.rows.push(side[0], save[0], side[1], save[1])
    await c.end()
    await c.begin('next')
    while (c.parts().length === 0) await c.step()
    expect(JSON.stringify(c.at.rows).includes('BESIDE-IT')).toBe(false)
    expect(c.parts()[0]).toContain('BESIDE-IT')
    expect(c.parts()[0]!.includes('You called mcp__munnin__create_episode')).toBe(false)
  })

  test('no wrap-up: the part is saved as always, and the note says nothing of one', async ($, on) => {
    const c = talk($, on, ALLOWED)
    await c.begin('the job'); await grow(c, 800_000); await c.step()
    expect([c.parts().length, c.last.forks.length]).toEqual([1, 1])
    expect(c.last.forks[0]!.includes('wrapped up')).toBe(false)
    expect(c.at.rows.find(row => row.text.startsWith('[joro-context]')).text.includes('wrapped up')).toBe(false)
  })

  describe('the awakening is renewed', () => {
    const answer = (text: string, isError = false) => ({ result: text, text, ...(isError && { isError }) })
    const FRESH = (e: any) => answer(JSON.stringify({ [e.tool.split('__')[2]]: `FRESH ${c0++}` }))
    let c0 = 0
    /** An awakening with both halves and a first job in one turn, a wrap-up, and more work up to the trim. */
    const lived = async ($: any, on: any, told: Client = {}) => {
      const asked: any[] = []
      const { onServer = FRESH, ...more } = told
      const c = talk($, on, { ...ALLOWED, ...more, onServer: (e: any) => { asked.push(e); return onServer(e) } })
      c.at.rows = [say('user', 'awaken, then work', 'q0'), ...call('mcp__munnin__awaken', 'a', '{"old":"OLD-M"}', { domain: 'architect', mode: 'fresh' }),
        ...call('mcp__hermod__awaken_coder', 'b', '{"old":"OLD-H"}', { domain: 'architect', projects: ['p', 'q'] }),
        ...call('Read', 'f', 'FIRST-JOB', { file_path: 'C:/first' }), say('assistant', 'did it', 'q9')]
      await c.begin('the job'); await grow(c, 400_000); await c.end()
      await wrapUp($, c, 1); await c.end('Wrap-up complete.')
      const text = () => JSON.stringify(c.at.rows)
      const note = () => c.at.rows.find(row => row.text.startsWith('[joro-context] An older')).text as string
      const trims = () => c.lines().filter(line => line.result === 'trimmed')
      return { ...c, c, asked, text, note, trims }
    }
    /** Whether every call has its result, and every result its call. */
    const isPaired = (rows: any[]) => {
      const calls = rows.flatMap(row => row.toolUses.map((each: any) => each.tool_use_id))
      const results = rows.flatMap(row => (row.toolResults ?? []).map((each: any) => each.tool_use_id))
      return JSON.stringify([...calls].sort()) === JSON.stringify([...results].sort()) && new Set(calls).size === calls.length
    }

    test('in the middle of a job: both halves with their arguments, the first job goes, and the note tells', async ($, on) => {
      const l = await lived($, on)
      await l.begin('next')
      while (l.trims().length === 0) await l.step()
      expect(l.asked.map(({ tool, input }) => [tool, input])).toEqual([['mcp__munnin__awaken', { domain: 'architect', mode: 'fresh' }], ['mcp__hermod__awaken_coder', { domain: 'architect', projects: ['p', 'q'] }]])
      expect([/OLD-|FIRST-JOB/.test(l.text()), l.text().split('FRESH').length - 1, isPaired(l.at.rows)]).toEqual([false, 4, true]) // in a call and in its result
      expect(l.at.rows[0].text).toBe('awaken, then work')
      expect(l.note()).toMatch(/Your awakening was renewed after it, at .* do not awaken again/)
      expect([l.note().includes('may be out of date'), l.note().includes('has approved these saves in advance')]).toEqual([false, true])
      expect([l.note().includes('C:/first'), l.note().includes('awaken_coder')]).toEqual([true, false])
      expect(l.trims()[0].awakening).toBe('renewed')
      expect(l.at.rows.filter(row => row.text === 'next').length).toBe(1)
    })

    test('after a typed /compact between two turns, and after no wrap-up it is not', async ($, on) => {
      const l = await lived($, on)
      await l.compact('manual')
      expect([l.text().includes('OLD-'), l.trims()[0].awakening, isPaired(l.at.rows)]).toEqual([false, 'renewed', true])
      await l.begin('go on')
      while (l.trims().length < 2) await l.step()
      expect([l.asked.length, l.trims()[1].awakening]).toEqual([2, undefined])
      expect(l.note()).toContain('Your awakening was renewed after it')
    })

    test('also when it read another agent before, and a wrap-up that is not recognised is named in the log', async ($, on) => {
      const l = await lived($, on)
      const reading = [say('user', 'where is b?', 'w1'), ...call('mcp__hermod__awaken_coder', 'other', 'NOTES-OF-B', { domain: 'b' }), say('assistant', 'there', 'w2')]
      l.at.rows.splice(8, 0, ...reading)
      const save = l.at.rows.find(row => row.toolUses[0]?.tool_use_id === 'save1').toolUses[0]
      save.tool = 'mcp__munnin__prepend_episode_entry'
      save.input = { uuid: '11111111-2222-4333-8444-555555555555' }
      l.at.isTaking = false
      save.text = '{"uuid":"11111111-2222-4333-8444-555555555555","agent_id":"stranger"}'
      await l.compact('manual')
      expect([l.trims()[0].wrapUp, l.trims()[0].awakening]).toEqual(['not recognised: it is not certain which agent saved the episode', undefined])
      l.at.isTaking = true
      save.text = '{"uuid":"11111111-2222-4333-8444-555555555555","agent_id":"architect"}'
      await l.begin('next'); while (l.trims().length < 3) await l.step()
      const last = l.trims().find(line => line.awakening)
      expect([last.awakening, last.wrapUp]).toEqual(['renewed', undefined])
      expect([l.asked.map(({ input }) => input.domain), l.text().includes('NOTES-OF-B')]).toEqual([['architect', 'architect'], false])
      expect(l.note()).toContain('mcp__hermod__awaken_coder (domain: b)')
    })

    test('with two agents, the answer of the save is read from the file that the client put it into', async ($, on) => {
      const files: Record<string, string> = { 'C:/r/save.txt': JSON.stringify({ uuid: '11111111-2222-4333-8444-555555555555', agent_id: 'architect', content: 'x' }) }
      const l = await lived($, on, { files })
      l.at.rows.splice(8, 0, say('user', 'awaken b too', 'w1'), ...call('mcp__munnin__awaken', 'other', 'I-AM-B', { domain: 'b' }), say('assistant', 'there', 'w2'))
      const save = l.at.rows.find(row => row.toolUses[0]?.tool_use_id === 'save1').toolUses[0]
      Object.assign(save, { tool: 'mcp__munnin__prepend_episode_entry', input: { uuid: '11111111' }, text: 'Output too large (90KB). Full output saved to: C:/r/save.txt\n\nPreview' })
      await l.compact('manual')
      expect([l.trims()[0].awakening, l.trims()[0].wrapUp, l.trims()[0].others, l.text().includes('I-AM-B')]).toEqual(['renewed', undefined, undefined, true])
    })

    test('an agent that he may have asked for stays through trims, and the log says why; one that he asked for needs his words only once', async ($, on) => {
      const l = await lived($, on)
      l.at.rows.splice(8, 0, say('user', 'awaken the other one', 'w1'), ...call('mcp__munnin__awaken', 'other', 'I-AM-B', { domain: 'bee' }), say('assistant', 'there', 'w2'),
        say('user', 'awaken dee', 'w3'), say('assistant', 'API Error: overloaded', 'w4'), say('user', 'continue', 'w5'), ...call('mcp__munnin__awaken', 'fourth', 'I-AM-D', { domain: 'dee' }), say('assistant', 'there', 'w6'))
      await l.begin('work')
      await l.step()
      await l.append('delivery', 'awaken cee as well', 'd1')
      l.at.rows.push(...call('mcp__munnin__awaken', 'third', 'I-AM-C', { domain: 'cee' }))
      while (l.trims().length < 1) await l.step()
      await l.end()
      await l.begin('more')
      while (l.trims().length < 3) await l.step()
      expect(l.trims().map(line => line.others)).toEqual(Array(3).fill('kept: it is not certain whether the user asked for the awakening of bee'))
      expect(l.text().includes('awaken dee')).toBe(false)
      expect([l.text().includes('I-AM-B'), l.text().includes('I-AM-C'), l.text().includes('I-AM-D'), isPaired(l.at.rows)]).toEqual([true, true, true, true])
    })

    test('again after the second wrap-up, with trims after each', async ($, on) => {
      const l = await lived($, on)
      await l.begin('two'); while (l.trims().length < 1) await l.step()
      await l.end()
      await wrapUp($, l.c, 2); await l.end()
      await l.begin('three'); while (l.trims().length < 3) await l.step()
      expect([l.asked.length, l.text().split('FRESH').length - 1, isPaired(l.at.rows)]).toEqual([4, 4, true])
      expect(l.trims().map(line => line.awakening)).toEqual(['renewed', 'renewed', undefined])
      expect(l.at.rows[0].text).toBe('awaken, then work')
    })

    const failures: [string, (e: any) => any, string][] = [
      ['one half fails', e => (e.tool.endsWith('__awaken') ? FRESH(e) : answer('store down', true)), 'awaken_coder answered with an error'],
      ['one half is cut short', e => (e.tool.endsWith('__awaken') ? FRESH(e) : answer('{"half')), 'JSON'],
      ['one half is refused', e => (e.tool.endsWith('__awaken') ? FRESH(e) : { deny: 'a rule of yours' }), 'was refused'],
      ['one half is a notice of the client that the mod does not know', e => (e.tool.endsWith('__awaken') ? FRESH(e) : answer('Too long, see elsewhere. Preview: {')), 'JSON'],
      ['one half is empty', e => (e.tool.endsWith('__awaken') ? FRESH(e) : answer('')), 'answered with nothing'],
      ['one half is far too large', e => (e.tool.endsWith('__awaken') ? FRESH(e) : answer(JSON.stringify('x'.repeat(5_000_000)))), 'larger than what a trim leaves'],
    ]
    for (const [name, onServer, why] of failures) {
      test(`${name}: the old awakening stays whole, the trim goes on, and the next one tries again`, async ($, on) => {
        let isDown = true
        const l = await lived($, on, { onServer: e => (isDown ? onServer(e) : FRESH(e)) })
        const old = l.at.rows.slice(0, 8).map(row => [row.text, row.toolUses, row.toolResults])
        await l.begin('next'); while (l.trims().length < 1) await l.step()
        expect(l.at.rows.slice(0, 8).map(row => [row.text, row.toolUses, row.toolResults])).toEqual(old)
        expect([l.trims()[0].awakening.includes('kept: '), l.trims()[0].awakening.includes(why)]).toEqual([true, true])
        expect([l.note().includes('may be out of date'), l.note().includes('renewed')]).toEqual([true, false])
        isDown = false
        while (l.trims().length < 2) await l.step()
        expect([l.trims()[1].awakening, l.text().includes('OLD-'), l.note().includes('Your awakening was renewed')]).toEqual(['renewed', false, true])
      })
    }

    test('a server that hangs holds a trim for ten seconds', async ($, on) => {
      const l = await lived($, on, { onServer: e => (e.tool.endsWith('__awaken') ? FRESH(e) : new Promise(() => {})) })
      let isDone = false
      const done = l.compact('manual').then(answer => { isDone = true; return answer })
      await l.clock.settle()
      await l.clock.advance(9_000)
      expect(isDone).toBe(false)
      await l.clock.advance(1_500)
      expect((await done).skip).toBeUndefined()
      expect([l.text().includes('OLD-M'), l.text().includes('OLD-H'), l.trims()[0].awakening]).toEqual([true, true, 'kept: no whole answer within 10 seconds'])
      expect(l.last.cut > 0).toBe(true) // else the client holds the end of every turn for a minute
    })

    for (const isTaking of [true, false]) {
      test(`after Esc while it waits, the note still tells what he wrote during the job, ${isTaking ? 'at once' : 'also when the client takes only the next offer'}`, async ($, on) => {
        let answerNow = () => {}
        const l = await lived($, on, { onServer: e => (e.tool.endsWith('__awaken') ? FRESH(e) : new Promise(done => { answerNow = () => done(FRESH(e)) })) })
        await l.begin('next')
        await l.step()
        await l.append('delivery', 'and use PLUM', 'd1')
        while (l.size() < 800_000) await l.step()
        l.at.isTaking = isTaking
        const trim = l.compact('auto')
        await l.clock.settle()
        await $.turn.complete({ turnId: 'x', reason: 'aborted', answer: '' } as any)
        answerNow()
        expect((await trim).skip).toBeUndefined()
        l.at.isTaking = true
        await l.clock.advance(2000)
        expect(l.note()).toContain('and use PLUM')
      })
    }

    test('an answer that the client put into a file is read whole, or not used', async ($, on) => {
      const files: Record<string, string> = { 'C:/r/big.txt': JSON.stringify({ big: 'FRESH-BIG'.repeat(900) }) }
      const l = await lived($, on, { files, onServer: e => (e.tool.endsWith('__awaken') ? answer('Output too large (90KB). Full output saved to: C:/r/big.txt\n\nPreview') : FRESH(e)) })
      const old = 'Output too large (90KB). Full output saved to: C:/r/old.txt\n\nPreview'
      l.at.rows.splice(1, 2, ...call('mcp__munnin__awaken', 'a', old, { domain: 'architect', mode: 'fresh' }), ...call('Read', 'o', 'OLD', { file_path: 'C:\\r\\old.txt' }))
      await l.compact('manual')
      expect(l.note().includes('old.txt')).toBe(false) // it holds the old one
      expect(l.note()).toContain('C:/first')
      expect([l.at.rows[2].toolResults[0].text === files['C:/r/big.txt'], l.trims()[0].awakening]).toEqual([true, 'renewed'])
    })

    test('one setting switches it off', async ($, on) => {
      const l = await lived($, on, { files: { [`${ROOT}/config.json`]: '{"renew_awakening": false}' } })
      await l.compact('manual')
      expect([l.asked.length, l.text().includes('OLD-M'), l.trims()[0].awakening]).toEqual([0, true, 'kept: renewing is switched off'])
      expect(l.note()).toContain('You wrapped up this conversation')
    })

    describe('begun by a command, whose text the client does not show', () => {
      const COMMAND = '<command-message>mcp__hermod__awaken-coder</command-message>\n<command-name>/mcp__hermod__awaken-coder</command-name>\n<command-args>architect</command-args>'
      /** The same life, as rows that the mod really gets: the command, then at once the agent, which thinks first. */
      const commanded = async ($: any, on: any, told: Client = {}) => {
        const l = await lived($, on, told)
        l.at.rows.splice(0, 1, say('user', COMMAND, 'q0'), say('assistant', '', 'q1'))
        return l
      }

      test('the awakening is renewed once, old rows go, and Claude does not have to ask again', async ($, on) => {
        const l = await commanded($, on)
        await l.begin('next')
        while (l.lines().length === 0) await l.step()
        expect([l.lines()[0].result, l.lines()[0].awakening, l.size() < 450_000]).toEqual(['trimmed', 'renewed', true])
        expect([l.at.rows[0].text, /OLD-|FIRST-JOB/.test(l.text()), isPaired(l.at.rows)]).toEqual([COMMAND, false, true])
        expect(l.at.rows.some(row => row.toolUses.some((each: any) => each.tool_use_id.startsWith('toolu_joro')))).toBe(true)
        for (let step = 0; step < 5; step++) await l.step()
        expect([l.lines().length, l.asked.length]).toEqual([1, 2])
      })

      test('a wrap-up by command is known at once: the trim waits, and the next one renews', async ($, on) => {
        const l = await commanded($, on)
        // Instead of the wrap-up in his own words.
        l.at.rows.splice(l.at.rows.findIndex(row => row.text === 'wrap up 1'), 3, say('user', COMMAND.replaceAll('awaken-coder', 'project-wrap-up'), 'w0'), say('assistant', '', 'w1'))
        l.at.rows.pop()
        while (l.size() < 800_000) l.at.rows.push(...call('Read', `w${l.at.rows.length}`, 'y'.repeat(4000)))
        l.at.rows.push(say('assistant', 'Wrap-up complete.', 'w2'))
        await l.compact('manual')
        expect([l.trims()[0].awakening, l.trims()[0].wrapUp]).toEqual(['renewed', undefined])
      })
    })

    test('an awakening whose turn is not found is not said to be renewed, and nobody is asked', async ($, on) => {
      const l = await lived($, on)
      l.at.rows.splice(0, 1) // the client shows nothing that began the first turn
      await l.begin('next')
      while (l.lines().length === 0) await l.step()
      expect([l.lines()[0].result, l.lines()[0].awakening, l.asked.length]).toEqual(['trimmed', 'kept: the turn of the old one was not found', 0])
      expect([l.text().includes('OLD-M'), l.note().includes('was renewed'), l.size() < 450_000]).toEqual([true, false, true])
    })

    test('when a fresh one leaves too little to go it is refused, the servers are asked once in five minutes, and nothing is claimed', async ($, on) => {
      const l = await lived($, on)
      l.at.rows = [...l.at.rows.slice(0, 5), say('assistant', 'here', 'z0'), ...l.at.rows.slice(-6)] // the awakening and the wrap-up, and nothing to cut
      await l.begin('a picture of everything')
      l.at.rows.push(...call('Read', 'huge', 'z'.repeat(75_000)))
      const before = l.text()
      for (let step = 0; step < 5; step++) await l.compact('auto')
      expect(l.lines().map(line => [line.result, line.why, line.awakening])).toEqual(Array(5).fill(['refused', 'too little could go', 'kept: with a fresh one too little could go']))
      expect([l.asked.length, l.text() === before, l.parts().length, l.last.forks.length]).toEqual([2, true, 0, 0])
      await l.clock.advance(5 * 60_000)
      await l.compact('auto')
      expect(l.asked.length).toBe(4)
    })

    test('a trim that the client does not take claims nothing, and the next one renews', async ($, on) => {
      const l = await lived($, on)
      l.at.isTaking = false
      await l.compact('manual'); await l.compact('manual')
      l.at.isTaking = true
      await l.compact('manual')
      expect([l.text().includes('OLD-'), l.note().includes('was renewed')]).toEqual([true, false])
      await l.begin('next'); while (l.trims().length < 4) await l.step()
      expect([l.text().includes('OLD-'), l.note().includes('was renewed'), isPaired(l.at.rows)]).toEqual([false, true, true])
    })
  })
})

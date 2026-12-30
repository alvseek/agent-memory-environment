import { describe, expect, mock, test } from 'claude-code/testing'

// The whole mod, for what needs all of its parts: the permission checks of a
// save, and the log of the emergency trims. For the checks a long job is cut by the backstop, the
// job ends, and the part is saved while that save and others use files. A test
// cannot start a fork, so the conversation itself saves, in a turn of its own;
// the live tests cover the fork. The hooks here stand for the client, and
// nothing touches a disk.

const DATA = 'C:/Users/x/.joro/context'
const PART = `${DATA}/S1/part-1.md`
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
  tokens?: number
  rows?: unknown[]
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
  on('session.messages', () => value(told.rows ?? ROWS))
  on('session.usage', () => value({ startedAt: 0, context: { tokens: told.tokens ?? 900_000, window: 1_000_000 } }))
  const clock = mock.clock(on)
  const last = { asked: '' }
  on('prompt.submit', (_: any, e: any) => { last.asked = e.text; return { text: e.text } })
  on('turn.start', (_: any, e: any) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('process.run', () => value({ exitCode: 0, stdout: '', stderr: '' }))
  on('ui.log', () => value(undefined))
  on('agent.spawn', () => ({ deny: 'no forks in a test' }))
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

/** Lets the backstop cut and answers a function that asks for the verdict on a call; unless told otherwise, a save runs then. */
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
    for (let step = 0; step < 10; step++) expect((await trim($)).skip).toContain('could not save')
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
    expect((await trim($)).skip).toContain('could not save')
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

  test('an agent in the background and a typed /compact are not noted', async ($, on) => {
    const { files } = stand(on, {})
    await trim($, ROWS, { agentId: 'fork-1' })
    await $.session.compact({ trigger: 'manual', messages: ROWS } as any)
    expect(files.has(LOG)).toBe(false)
  })

  test('it stays short, and keeps what the guard wrote', async ($, on) => {
    const old = Array.from({ length: 500 }, (_, n) => `{"at":"x","result":"refused","by":"guard","n":${n}}`).join('\n') + '\n'
    const { files } = stand(on, { files: { [LOG]: old } })
    await trim($)
    expect(lines(files).length).toBe(200)
    expect(lines(files).at(-2)).toEqual({ at: 'x', result: 'refused', by: 'guard', n: 499 })
  })
})

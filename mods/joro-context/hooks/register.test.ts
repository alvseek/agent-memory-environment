import { expect, mock, test } from 'claude-code/testing'

// The permission checks of the whole mod: a long job is cut by the backstop, the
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

/** Lets the backstop cut and answers a function that asks for the verdict on a call; unless told otherwise, a save runs then. */
async function client($: any, on: any, told: Client = {}, isSaving = true) {
  const files = new Map<string, string>()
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
  on('session.messages', () => value(ROWS))
  on('session.usage', () => value({ startedAt: 0, context: { tokens: 900_000, window: 1_000_000 } }))
  const clock = mock.clock(on)
  let asked = ''
  on('prompt.submit', (_: any, e: any) => { asked = e.text; return { text: e.text } })
  on('turn.start', (_: any, e: any) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('process.run', () => value({ exitCode: 0, stdout: '', stderr: '' }))
  on('ui.log', () => value(undefined))
  on('agent.spawn', () => ({ deny: 'no forks in a test' }))
  on('settings.read', (_: any, e: any) => value({ permissions: { ask: told.ask?.[e.source] ?? [] } }))
  on('fs.exists', (_: any, e: any) => value(files.has(slashes(e.path))))
  on('fs.write', (_: any, e: any) => { files.set(slashes(e.path), e.data ?? e.text ?? e.content); return value(undefined) })
  on('fs.read', (_: any, e: any) => value(files.get(slashes(e.path)) ?? '{}'))
  on('fs.rename', (_: any, e: any) => { files.set(slashes(e.to), files.get(slashes(e.from))!); return value(undefined) })
  on('fs.stat', (_: any, e: any) => {
    const path = slashes(e.path)
    return value({ kind: 'file', size: (files.get(path) ?? '').length, mtimeMs: 0, isLink: false, version: 1, realPath: (told.links?.[path] ?? path).replace(/\//g, '\\') })
  })
  on('tool.check', () => told.verdict ?? { decision: 'ask' })
  const cut = await $.session.compact({ trigger: 'auto', messages: ROWS })
  expect(cut.skip).toBeUndefined()
  if (isSaving) {
    await $.turn.complete({ turnId: 't1', reason: 'answer', answer: 'done' })
    await clock.advance(1000)
    expect(asked).toContain('[joro-context] Checkpoint')
    await $.turn.start({ turnId: 't2', text: asked })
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

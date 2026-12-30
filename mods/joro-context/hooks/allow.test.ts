import { describe, expect, test } from 'claude-code/testing'
import { askRules, episodesIn, isEinherjarsRule, isNeeded, ownFile, savedAnswer, settled } from './allow'

const E1 = '11111111-2222-4333-8444-555555555555'
const E2 = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
const save = { agents: ['architect'], episodes: [E1] }
const needed = (tool: string, input: Record<string, unknown>) => isNeeded(`mcp__munnin__${tool}`, input, save)

describe('what a save may call', () => {
  test('the one procedure and the one template that the request names', async () => {
    expect(needed('read_procedure', { name: 'update-episodic' })).toBe(true)
    expect(needed('read_procedure', { name: 'archive-old-memories' })).toBe(false)
    expect(needed('read_resource', { name: 'episodic-entry-template' })).toBe(true)
    expect(needed('read_resource', { name: 'copy-lines' })).toBe(false)
  })
  test('lists and new episodes of an agent that awakened here', async () => {
    expect(needed('list_memories', { agent_id: 'architect', record_type: 'episode' })).toBe(true)
    expect(needed('list_memories', { record_type: 'episode' })).toBe(true)
    expect(needed('list_memories', { agent_id: 'someone-else' })).toBe(false)
    expect(needed('create_episode', { agent_id: 'architect', title: 't' })).toBe(true)
    expect(needed('create_episode', { agent_id: 'someone-else', title: 't' })).toBe(false)
    expect(needed('create_episode', { title: 't' })).toBe(false)
  })
  test('an episode only when this save knows it, also by a prefix as Munnin takes it', async () => {
    for (const tool of ['get_memory', 'prepend_episode_entry']) {
      expect(needed(tool, { uuid: E1 })).toBe(true)
      expect(needed(tool, { uuid: E1.replace(/-/g, '').toUpperCase() })).toBe(true)
      expect(needed(tool, { uuid: '111111' })).toBe(true)
      expect(needed(tool, { uuid: '11111' })).toBe(false)
      expect(needed(tool, { uuid: E2 })).toBe(false)
      expect(needed(tool, {})).toBe(false)
    }
  })
  test('of the metadata only the tags', async () => {
    expect(needed('edit_memory_metadata', { uuid: E1, tags: ['to-file'] })).toBe(true)
    expect(needed('edit_memory_metadata', { uuid: E1, tags: ['to-file'], title: null })).toBe(true)
    expect(needed('edit_memory_metadata', { uuid: E1, tags: [], title: 'new' })).toBe(false)
    expect(needed('edit_memory_metadata', { uuid: E1, clearing: ['project'] })).toBe(false)
    expect(needed('edit_memory_metadata', { uuid: E2, tags: [] })).toBe(false)
  })
  test('nothing else', async () => {
    expect(needed('soft_delete_memory', { uuid: E1 })).toBe(false)
    expect(needed('insert_memory', { agent_id: 'architect' })).toBe(false)
    expect(isNeeded('mcp__other__create_episode', { agent_id: 'architect' }, save)).toBe(false)
    expect(isNeeded('Bash', { command: 'ls' }, save)).toBe(false)
  })
})

describe('episodes a save has found', () => {
  const row = (uuid: string, more = {}) => ({ uuid, agent_id: 'architect', record_type: 'episode', title: 'a {brace} and a "quote"', tags: [], ...more })
  test('episodes of its own agent, however the list is wrapped', async () => {
    const rows = [row(E1), row(E2, { agent_id: 'someone-else' }), row('bbbbbbbb-0000', { record_type: 'knowledge' }), row('cccccccc-0000')]
    const found = [E1, 'cccccccc-0000']
    expect(episodesIn(JSON.stringify(rows), ['architect'])).toEqual(found)
    expect(episodesIn(JSON.stringify({ result: rows }), ['architect'])).toEqual(found)
    expect(episodesIn(rows.map(each => JSON.stringify(each, null, 1)).join('\n'), ['architect'])).toEqual(found)
  })
  test('also from a list that was cut short', async () => {
    const text = JSON.stringify({ result: [row(E1), row(E2)] })
    expect(episodesIn(text.slice(0, -30), ['architect'])).toEqual([E1])
    expect(episodesIn('not a list', ['architect'])).toEqual([])
  })
})

test('the file of an answer that was too long is found in both wordings of the client', async () => {
  const path = 'C:\\Users\\x\\tool-results\\mcp-munnin-list_memories-ab1.txt'
  expect(savedAnswer(`Error: result (123,535 characters) exceeds maximum allowed tokens. Output has been saved to ${path}.\nFormat: x`)).toBe(path)
  expect(savedAnswer(`<persisted-output>\nOutput too large (92.1KB). Full output saved to: ${path}\n\nPreview:`)).toBe(path)
  expect(savedAnswer(JSON.stringify([{ uuid: 'x', title: 'nothing of the kind' }]))).toBeUndefined()
})

describe("the mod's own files", () => {
  const folder = 'C:\\Users\\x/.joro/context/S1'
  test('the files it keeps for this session, in both ways to write a Windows path', async () => {
    for (const name of ['part-1.md', 'part-12.json', 'state.json', 'memory.json']) {
      expect(ownFile(`C:\\Users\\x\\.joro\\context\\S1\\${name}`, folder)).toBe(name)
      expect(ownFile(`c:/users/x/.joro/context/s1/${name}`, folder)).toBe(name)
    }
    expect(ownFile('/home/x/.joro/context/S1/part-1.md', '/home/x/.joro/context/S1')).toBe('part-1.md')
  })
  test('no other session, no detour, no other name', async () => {
    const base = 'C:/Users/x/.joro/context'
    for (const path of [
      `${base}/S2/part-1.md`, `${base}/S1/../S2/part-1.md`, `${base}/S1/../S1/part-1.md`, `${base}/S1/sub/part-1.md`, `${base}/S1`, `${base}/S1/`,
      `${base}/S1/notes.md`, `${base}/S1/part-0.md`, `${base}/S1/part-1.md.exe`, `${base}/S1/part-1.md:hidden`, `${base}/S1/part-1.md.`,
      `${base}/S10/part-1.md`, `${base}/README.txt`, '~/.joro/context/S1/part-1.md', 'part-1.md', '', undefined, 7,
    ]) expect(ownFile(path, folder)).toBeUndefined()
    expect(ownFile('/home/x/.JORO/context/S1/part-1.md', '/home/x/.joro/context/S1')).toBeUndefined()
  })
})

describe("Einherjar's rule on file tools", () => {
  const started = ['Bash(git push *)', 'Read', 'Edit', 'Write', 'NotebookEdit', 'Glob', 'Grep']
  test('is known in its worker only', async () => {
    expect(isEinherjarsRule('Read', 'Read', 'ask', started, [])).toBe(true)
    expect(isEinherjarsRule('Write', 'Write', 'ask', started, ['Bash(rm *)'])).toBe(true)
    expect(isEinherjarsRule('Read', 'Read', undefined, started, [])).toBe(false)
    expect(isEinherjarsRule('Read', 'Read', 'spawn', started, [])).toBe(false)
    expect(isEinherjarsRule(undefined, 'Read', 'ask', started, [])).toBe(false)
  })
  test("never stands for the user's own rule on files", async () => {
    for (const own of ['Read', 'Read(~/.joro/**)', 'Edit(/x/**)', 'Write', '*']) {
      expect(isEinherjarsRule('Read', 'Read', 'ask', started, [own])).toBe(false)
    }
    expect(isEinherjarsRule('Read(~/.joro/**)', 'Read', 'ask', started, [])).toBe(false)
    expect(isEinherjarsRule('Read', 'Read', 'ask', [...started, 'Read(~/.joro/**)'], [])).toBe(false)
    expect(isEinherjarsRule('Read', 'Read', 'ask', ['Bash(git push *)'], [])).toBe(false)
  })
  test('rules are read from settings of any shape', async () => {
    expect(askRules({ ask: ['Read', 3] })).toEqual(['Read'])
    for (const odd of [undefined, null, {}, { ask: 'Read' }]) expect(askRules(odd)).toEqual([])
  })
})

describe('whose word counts', () => {
  test('only the question that nobody asked for by a rule or a hook is answered', async () => {
    expect(settled({ decision: 'ask' }, true).decision).toBe('allow')
    expect(settled({ decision: 'ask', reason: 'needs permission' }, true).decision).toBe('allow')
    expect(settled({ decision: 'ask' }, false).decision).toBe('ask')
    expect(settled({ decision: 'ask', rule: 'mcp__munnin__create_episode' }, true).decision).toBe('ask')
    expect(settled({ decision: 'ask', hook: 'PreToolUse' }, true).decision).toBe('ask')
    expect(settled({ decision: 'deny', rule: 'mcp__munnin' }, true).decision).toBe('deny')
    expect(settled({ decision: 'deny' }, true).decision).toBe('deny')
    expect(settled({ decision: 'allow' }, false).decision).toBe('allow')
  })
})

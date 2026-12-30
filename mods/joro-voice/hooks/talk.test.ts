import { describe, expect, test } from 'claude-code/testing'
import { agentIn, fitted, leftRunning, line, linesOf, NOTE, refusal, spoken, switchTo, whyBack, whyNot, wishOf } from './talk'

describe('lines from the speech program', () => {
  test('arrive in pieces of any size', async () => {
    const first = linesOf('{"kind":"ready"}\n{"kind":"hea')
    expect(first.messages).toEqual([{ kind: 'ready' }])
    const second = linesOf(`${first.rest}rd","text":"Hé.","session_id":"s"}\n`)
    expect(second).toEqual({ messages: [{ kind: 'heard', text: 'Hé.', session_id: 's' }], rest: '' })
  })
  test('are left out when they are not known', async () => {
    const odd = ['nonsense', 'null', '[]', '{"kind":"run"}', '{"kind":"heard","text":" ","session_id":"s"}', '{"kind":"heard","text":"x"}',
      '{"kind":"stop","scope":"pc","session_id":"s"}', '{"kind":"problem"}']
    expect(linesOf(`${odd.join('\n')}\n`).messages).toEqual([])
  })
})

test('a message to the speech program is one line', async () => {
  expect(line({ kind: 'reply', text: 'a\nb' })).toBe('{"kind":"reply","text":"a\\nb"}\n')
})

test('spoken words are marked and can never be a command', async () => {
  expect(spoken('/clear')).toBe('[spoken] /clear')
})

test('/talk switches, or does what it is told', async () => {
  expect(['', ' ', 'on', 'OFF', 'status', 'loud'].map(args => wishOf(args, false))).toEqual(['on', 'on', 'on', 'off', 'status', undefined])
  expect(wishOf('', true)).toBe('off')
  expect(['--switch claude aa75', ' --SWITCH admiral ', '--switch', '--switcher', 'on --switch x'].map(args => wishOf(args, true))).toEqual(['switch', 'switch', 'switch', undefined, undefined])
  expect([switchTo('--switch  claude   aa75 '), switchTo('--switch'), switchTo('off')]).toEqual(['claude   aa75', '', undefined])
})

test('voice starts only for a person', async () => {
  expect(refusal('composer', undefined, false)).toBe(undefined)
  expect(refusal('sdk', '1', false)).toBe(undefined)
  expect(refusal('sdk', '0', true)).toBe(undefined)
  expect(refusal('sdk', '0', false)).toContain('nobody')
  expect(refusal('plugin', '1', true)).toContain('Only you')
})

test('a conversation is the agent that awakened in it first', async () => {
  const row = (tool: string, domain: unknown, more = {}) => ({ toolUses: [{ tool, input: { domain }, text: 'ok', ...more }] })
  const [admiral, architect] = [row('mcp__munnin__awaken', 'admiral'), row('mcp__munnin__awaken', 'software-architect')]
  expect(agentIn([{}, row('Bash', 'x'), admiral, architect])).toBe('Admiral')
  expect(agentIn([architect])).toBe('Software Architect')
  expect(agentIn([row('mcp__munnin__awaken', 'admiral', { isError: true }), row('mcp__munnin__awaken', 'admiral', { text: undefined }), row('mcp__munnin__awaken', 7), { toolUses: [] }])).toBe(undefined)
})

test('background work is known by its id', async () => {
  expect(leftRunning({ backgroundTaskId: 'b1' })).toEqual(['b1'])
  expect(leftRunning({ taskId: 'm1' })).toEqual(['m1'])
  expect(leftRunning({ stdout: '' })).toEqual([])
  expect(leftRunning('text')).toEqual([])
})

test('words fit into a draft without touching its own', async () => {
  expect([fitted('x', '', 0), fitted('x', 'a', 1), fitted('x', 'a ', 2), fitted('x', 'ab', 1), fitted('x', 'a\nb', 2)]).toEqual(['x', ' x', 'x', ' x ', 'x '])
})

test('a text box that may have taken the words after all is named so', async () => {
  expect(whyNot('unanswered')).toContain('Look there')
  expect(new Set(['unanswered', 'dialog', 'no_composer', undefined].map(whyNot)).size).toBe(4)
})

test('the agent is asked for another form, not for less', async () => {
  expect(NOTE).toContain('one or two short sentences')
  expect(NOTE).toContain('complete reply')
  expect(NOTE).toContain('no shorter')
})

test('why words came back is told with what to do', async () => {
  expect(whyBack('the prompt was removed from the queue before it ran')).toContain('stopped before it got these words')
  expect(whyBack('the session was stopped and nobody has sent input since')).toContain('until you type')
  for (const each of ['removed from the queue', 'the session was stopped']) expect(whyBack(each)).toContain('Shift')
  expect(whyBack('odd')).toContain('odd')
  for (const each of ['removed from the queue', 'the session was stopped', 'odd']) {
    expect(whyBack(each, false)).toContain('back in the box')
    expect(whyBack(each, false).includes('Shift')).toBe(false)
  }
})

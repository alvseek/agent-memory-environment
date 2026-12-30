import type { Register } from 'claude-code'

// Test only. Beside the session's folder it keeps
//   requests/     the messages of each request the client really sends; no headers
//   agents.jsonl  when each fork starts, each of its steps, and what it cost
// While a file named crash-forks is there, every request of a fork is refused;
// while skip-forks is there, a fork is told to do nothing. The text in a file
// named fork-extra is put in front of what a fork is asked. The text of a file
// named unblock is the path of an empty folder, which goes when a turn of the
// conversation ends. The text of a file
// named speak is submitted once in the user's name, as joro-voice does.
let count = 0
const lines: string[] = []
let writing: Promise<void> = Promise.resolve()

const note = ($: any, row: object) => {
  writing = writing.then(async () => {
    lines.push(JSON.stringify({ at: await $.clock.now(), ...row }))
    await $.fs.write('../agents.jsonl', lines.join('\n') + '\n')
  }).catch(() => {})
  return writing
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    $.clock.every(300, () => {
      void (async () => {
        if (!(await $.fs.exists('../speak'))) return
        const text = await $.fs.read('../speak')
        await $.fs.remove('../speak')
        await $.prompt.submit({ text, asUser: true })
      })().catch(() => {})
    })
    return next(e)
  })

  on('http.fetch', async ($, e, next) => {
    if (e.url.includes('/v1/messages') && typeof e.init?.body === 'string') {
      const body = JSON.parse(e.init.body)
      const name = String(++count).padStart(3, '0')
      if (body.messages) await $.fs.write(`../requests/${Date.now()}-${name}.json`, JSON.stringify(body.messages))
      if (e.init.body.includes('You are a background copy') && (await $.fs.exists('../crash-forks'))) {
        const error = { type: 'error', error: { type: 'invalid_request_error', message: 'refused by the test' } }
        return { value: { status: 400, ok: false, headers: { 'content-type': 'application/json' }, text: JSON.stringify(error) } } as any
      }
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  on('agent.spawn', async ($, e, next) => {
    if (!e.fork) return next(e)
    if (await $.fs.exists('../skip-forks')) return next({ ...e, prompt: 'Call no tool. Reply with just SKIPPED.' })
    const extra = await $.fs.read('../fork-extra').catch(() => '')
    return next({ ...e, prompt: extra + e.prompt })
  })

  on('turn.step', async function* ($, e, next) {
    if (e.agentId) await note($, { kind: 'step', agent: e.agentId })
    return yield* next(e)
  })

  on('turn.complete', async ($, e, next) => {
    if (!e.agentId && (await $.fs.exists('../unblock'))) {
      const path = await $.fs.read('../unblock')
      await $.fs.remove('../unblock')
      await $.process.run(['cmd', '/c', 'rmdir', path.replace(/\//g, '\\')])
    }
    if (e.agentId) await note($, { kind: 'end', agent: e.agentId, reason: e.reason, answer: e.answer, usage: e.usage })
    return next(e)
  })
}

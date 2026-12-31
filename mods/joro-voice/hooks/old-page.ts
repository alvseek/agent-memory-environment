import type { Exchange, Part } from './reading'

// Reads the page as it was until 2026-12-31: Markdown for VS Code's preview. A
// conversation from before goes on with it, because the client no longer has
// what lay before its last trim. Pages go after 14 days, so from 2027-01-15 on
// nothing needs this file any more.

const BLOCK = /<div id="exchange-(\d+)">\n\n([\s\S]*?)\n\n<\/div>(?=<div id="exchange-\d+">|<\/div><\/div>\n$|\n(?:\nOlder exchanges are in the chat\.\n)?$)/g

/** An exchange as text, taken apart: its heading, his words with the line above them, and the rest. */
function taken(text: string): { head: string; his: string; rest: string } {
  const [, head, his, rest] = /^(## .*)\n\n(?:(\*\*You .*\n\n>.*(?:\n>.*)*)(?:\n\n|$))?([\s\S]*)$/.exec(text) ?? []
  return { head: head ?? '', his: his ?? '', rest: rest ?? '' }
}

/**
 * Takes out what version 0.1.0 put into the newest exchange at a trim: the
 * replies that were kept, once more. They end with the exchange's own reply, and
 * before it stand whole earlier replies in their order; nothing else is touched.
 */
function repaired(rest: string, earlier: readonly string[]): string {
  for (let cut = rest.indexOf('\n\n'); cut >= 0 && 2 * cut < rest.length; cut = rest.indexOf('\n\n', cut + 1)) {
    const own = rest.slice(0, cut)
    if (!rest.endsWith(`\n\n${own}`)) continue
    let kept = rest.slice(cut + 2, rest.length - own.length)
    if (kept === '') continue
    for (const each of earlier) if (each !== '' && kept.startsWith(`${each}\n\n`)) kept = kept.slice(each.length + 2)
    if (kept === '') return own
  }
  return rest
}

/** Tags that would have broken that page were written as text. */
const plain = (text: string) => text.replace(/&lt;(?=\/?(div|script|style|textarea|pre|title)\b)/gi, '<')

/** The exchanges of such a page, oldest first. Until 2026-12-29 the newest stood at the top. */
export function fromOldPage(text: string): Exchange[] {
  const earlier: string[] = []
  const blocks = [...text.matchAll(BLOCK)].map(([, number, block]) => ({ number: Number(number), block: block! }))
  return blocks.sort((one, other) => one.number - other.number).map(({ number, block }) => {
    const { head, his, rest } = taken(block)
    const own = repaired(rest, earlier)
    earlier.push(own)
    const time = head.split(' · ')[1]
    const [line, ...quoted] = his.split('\n')
    const parts: Part[] = []
    if (his !== '') {
      const words = quoted.slice(1).map(each => each.replace(/^> ?/, '')).join('\n')
      parts.push({ who: 'you', text: plain(words), ...(line!.startsWith('**You said') && { isSpoken: true }), ...(line!.includes('not sent') && { state: 'unsent' as const }) })
    }
    if (own !== '') parts.push({ who: 'claude', text: plain(own) })
    return { number, ...(time && { time }), parts }
  })
}

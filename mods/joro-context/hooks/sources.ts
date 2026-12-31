import { isPointer, type Row } from './rule'

// Which files and MCP answers did a trim take out of the conversation?
//
// Taken from the rows alone, never from a model. After a trim an agent can
// believe it still knows a file whose text is gone; the pointer names it instead.

/** Something the agent once had in view and now has not. */
export type Removed = {
  /** The same source always has the same key. It holds no text of its own. */
  key: string
  /** A path or an MCP tool; absent once the entry is only counted. */
  name?: string
  isFile?: true
  /** The arguments of an MCP call as they came, until they are put into words. */
  input?: Record<string, unknown>
  /** The arguments in words. */
  about?: string
  /** The client said that this call only reads. */
  isReader?: true
  /** Calls that were still there when this went, but hold something older. */
  despite?: string[]
}

/** How many sources a pointer names. */
export const MOST = 60

// The built-in tools that put a file's content into the conversation.
const FILE_TOOLS: Record<string, { path: string; holds: 'part' | 'all'; isChange: boolean }> = {
  Read: { path: 'file_path', holds: 'all', isChange: false },
  Write: { path: 'file_path', holds: 'all', isChange: true },
  Edit: { path: 'file_path', holds: 'part', isChange: true },
  MultiEdit: { path: 'file_path', holds: 'part', isChange: true },
  NotebookEdit: { path: 'notebook_path', holds: 'part', isChange: true },
}
const PART_OF_FILE = ['offset', 'limit', 'pages']

export const isMcp = (tool: string) => tool.startsWith('mcp__') || tool === 'ReadMcpResourceTool'

/** JSON with sorted names, so that the order of arguments makes no difference. */
const sorted = (value: unknown): unknown =>
  Array.isArray(value)
    ? value.map(sorted)
    : value !== null && typeof value === 'object'
      ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => (a < b ? -1 : 1)).map(([name, each]) => [name, sorted(each)]))
      : value

/** A short fingerprint (cyrb53), so that a key gives away no path or argument. */
function fingerprint(text: string): string {
  let a = 0xdeadbeef
  let b = 0x41c6ce57
  for (let index = 0; index < text.length; index++) {
    const code = text.charCodeAt(index)
    a = Math.imul(a ^ code, 2654435761)
    b = Math.imul(b ^ code, 1597334677)
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909)
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909)
  return (4294967296 * (2097151 & b) + (a >>> 0)).toString(36)
}

/** The arguments of a call as one text, the same for the same ones. */
export const sameInput = (input: Record<string, unknown>) => JSON.stringify(sorted(input))

export const samePath = (path: string) => {
  const plain = path.replace(/\\/g, '/')
  return /^[a-z]:/i.test(plain) ? plain.toLowerCase() : plain // Windows ignores case
}

type Use = {
  id: string
  row: number
  key: string
  name: string
  isFile: boolean
  input: Record<string, unknown>
  text: string
  tool: string
  /** Its result holds the whole source, not only a piece of it. */
  isWhole: boolean
  isChange: boolean
}

/** Every use of a file tool or an MCP tool that succeeded, in order. */
function uses(rows: readonly Row[]): Use[] {
  const results = new Map(rows.flatMap(row => (row.toolResults ?? []).map(result => [result.tool_use_id, result] as const)))
  return rows.flatMap((row, index) => row.toolUses.flatMap((use): Use[] => {
    const result = results.get(use.tool_use_id)
    if (!result || result.isError || use.isError) return []
    const common = { id: use.tool_use_id, row: index, input: use.input, text: result.text, tool: use.tool }
    const file = FILE_TOOLS[use.tool]
    if (file) {
      const path = use.input[file.path]
      if (typeof path !== 'string') return []
      const isWhole = file.holds === 'all' && PART_OF_FILE.every(name => use.input[name] === undefined || use.input[name] === null)
      return [{ ...common, key: fingerprint(`file ${samePath(path)}`), name: path, isFile: true, isWhole, isChange: file.isChange }]
    }
    if (!isMcp(use.tool)) return []
    const key = fingerprint(`${use.tool} ${sameInput(use.input)}`)
    return [{ ...common, key, name: use.tool, isFile: false, isWhole: true, isChange: false }]
  }))
}

function byKey(some: readonly Use[]): Map<string, Use[]> {
  const groups = new Map<string, Use[]>()
  for (const use of some) groups.set(use.key, [...(groups.get(use.key) ?? []), use])
  return groups
}

/**
 * What is gone once some rows go, oldest first: what earlier trims took and was not
 * seen again since, and what goes now. `readers` are the tools of which the
 * client said that they only read.
 */
export function removedSources(rows: readonly Row[], some: readonly Row[], earlier: readonly Removed[], readers: ReadonlySet<string>): Removed[] {
  const going = new Set(some)
  const all = uses(rows)
  const staying = byKey(all.filter(use => !going.has(rows[use.row]!) && !isPointer(rows[use.row])))
  const gone = byKey(all.filter(use => going.has(rows[use.row]!)))

  const old = earlier.filter(entry => {
    if (gone.has(entry.key)) return false // named again below, as the newest
    return !(staying.get(entry.key) ?? []).some(use => use.isWhole && !entry.despite?.includes(use.id))
  })
  const now = [...gone.entries()].flatMap(([key, went]): (Removed & { row: number })[] => {
    const there = staying.get(key) ?? []
    // What stays holds the source if it came later, or if nothing that went after it differs.
    const isThere = there.some(use => use.isWhole &&
      went.every(each => each.row < use.row || (!each.isChange && each.isWhole && each.text === use.text)))
    if (isThere) return []
    const last = went.at(-1)!
    return [{
      key, row: last.row, name: last.name,
      ...(last.isFile ? { isFile: true as const } : { input: last.input }),
      ...(readers.has(last.tool) && !last.isFile ? { isReader: true as const } : {}),
      ...(there.length > 0 ? { despite: there.map(use => use.id) } : {}),
    }]
  })
  return [...old, ...now.sort((a, b) => a.row - b.row).map(({ row, ...entry }) => entry)]
}

/** Keeps the names of the newest; of older ones only the key stays, to count each once. */
export function bounded(list: readonly Removed[]): Removed[] {
  const named = list.filter(entry => entry.name !== undefined)
  const tooOld = new Set(named.slice(0, Math.max(named.length - MOST, 0)))
  return list.map(entry => (tooOld.has(entry) ? { key: entry.key, ...(entry.despite && { despite: entry.despite }) } : entry))
}

const SECRET = /passw|passphrase|secret|token|api[-_ ]?key|private[-_ ]?key|credential|authorization|cookie/i
const HIDDEN = '[hidden]'

/** The arguments of a call as names and texts. Empty ones are left out, and values whose name says "secret" are hidden. */
export function argumentsOf(input: Record<string, unknown>): [string, string][] {
  const hide = (name: string, value: unknown) => (typeof value === 'string' && SECRET.test(name) ? HIDDEN : value)
  return Object.entries(input).flatMap(([name, value]): [string, string][] => {
    if (value === undefined || value === null || value === '') return []
    const shown = hide(name, value)
    return [[name, typeof shown === 'string' ? shown : JSON.stringify(shown, hide)]]
  })
}

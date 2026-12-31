// Shows one talk. Its address names it: `talk.html#<id>`. What was said comes from the file that the speech program
// keeps, and while voice is on, from the program itself, at the moment it is there (speech/pages.py has the messages).
// Nothing goes back: this page can only show.
'use strict'

const READING = '../../reading/' // beside the mod
const LOOK_AGAIN_MS = 2000 // for voice, only while there is no connection

const byId = id => document.getElementById(id)
const [place, question, newest, state] = ['talk', 'asks', 'newest', 'state'].map(byId)

function make(name, className, text) {
  const element = document.createElement(name)
  if (className) element.className = className
  if (text !== undefined) element.textContent = text
  return element
}

// ---- text of agents: Markdown without HTML ---------------------------------------------------

const markdown = window.markdownit({ html: false, linkify: true })
markdown.linkify.set({ fuzzyLink: false, fuzzyEmail: false })
markdown.disable('image') // it would be a request to the internet
// Only the web opens. `src/a.ts` would be a file beside this page, so it stays text.
const isWeb = address => /^https?:\/\//i.test(address)
markdown.validateLink = isWeb
markdown.renderer.rules.link_open = (tokens, index, options, _, self) => {
  tokens[index].attrSet('target', '_blank')
  tokens[index].attrSet('rel', 'noopener noreferrer')
  return self.renderToken(tokens, index, options)
}
markdown.renderer.rules.table_open = () => '<div class="table"><table>'
markdown.renderer.rules.table_close = () => '</table></div>'

/** What each block was made from: a diagram looks different once it is drawn. */
const source = new WeakMap()

/** Brings `text` into `element` and leaves the blocks alone that are the same, so that nobody loses the line they read. */
function fill(element, text, breaks) {
  markdown.set({ breaks })
  const made = make('div')
  made.innerHTML = markdown.render(text)
  const blocks = [...made.children]
  let same = 0
  while (same < blocks.length && source.get(element.children[same]) === blocks[same].outerHTML) same++
  while (element.children.length > same) element.lastElementChild.remove()
  for (const block of blocks.slice(same)) {
    source.set(block, block.outerHTML)
    element.append(block)
    for (const code of [block, ...block.querySelectorAll('pre')].flatMap(each => (each.matches('pre') ? [...each.children] : []))) {
      if (code.matches('.language-mermaid')) void diagram(code.parentElement, code.textContent)
    }
  }
}

// ---- diagrams: 2.6 MB, so they are loaded with the first one ---------------------------------

const drawn = new Map() // the picture by its source
let mermaidReady
let diagrams = 0

function withMermaid() {
  return (mermaidReady ??= new Promise((resolve, reject) => {
    const script = make('script')
    script.src = 'lib/mermaid.min.js'
    script.onload = () => {
      const color = name => getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim()
      const [page, text, quiet, code] = ['page', 'text', 'quiet', 'code'].map(color)
      // strict: labels are text, and no click in a diagram does anything. Grey, so that color keeps its meaning.
      window.mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'base', themeVariables: {
        darkMode: true, fontFamily: 'Segoe UI, sans-serif', background: page, textColor: text, lineColor: quiet, edgeLabelBackground: page, dropShadow: 'none',
        primaryColor: code, primaryTextColor: text, primaryBorderColor: quiet, secondaryColor: code, secondaryTextColor: text, secondaryBorderColor: quiet,
        tertiaryColor: page, tertiaryTextColor: text, tertiaryBorderColor: quiet, noteBkgColor: code, noteTextColor: text, noteBorderColor: quiet,
      } })
      resolve(window.mermaid)
    }
    script.onerror = () => reject(new Error('lib/mermaid.min.js is missing'))
    document.head.append(script)
  }))
}

/** Mermaid's strict mode lets links such as `mailto:` through, and pictures. Here the same holds as for other text. */
function clean(figure) {
  for (const picture of figure.querySelectorAll('image, img')) picture.remove()
  for (const link of figure.querySelectorAll('a')) {
    const address = link.getAttribute('href') ?? link.getAttribute('xlink:href') ?? ''
    for (const name of ['href', 'xlink:href']) link.removeAttribute(name)
    if (!isWeb(address)) continue
    for (const [name, value] of Object.entries({ href: address, target: '_blank', rel: 'noopener noreferrer' })) link.setAttribute(name, value)
  }
}

async function diagram(block, text) {
  try {
    if (!drawn.has(text)) drawn.set(text, withMermaid().then(mermaid => mermaid.render(`diagram-${++diagrams}`, text)))
    const { svg } = await drawn.get(text)
    if (!block.isConnected) return
    const figure = make('div', 'diagram')
    figure.innerHTML = svg
    clean(figure)
    source.set(figure, source.get(block)) // undefined for one within a list, whose block stays
    keep(() => block.replaceWith(figure))
  } catch (error) {
    console.info(`A diagram stays text: ${error.message}`)
  }
}

// ---- the place where he reads ------------------------------------------------------------------

const root = document.documentElement
const isAtEnd = () => root.scrollHeight - innerHeight - scrollY < 8
const toEnd = () => scrollTo(0, root.scrollHeight)

/** At the end the page follows. Further up, what he reads stays where it is; the browser sees to that for what changes above. */
function keep(change) {
  const follows = isAtEnd()
  change()
  if (follows) toEnd()
  return follows
}

let wasAtEnd = true
addEventListener('scroll', () => {
  wasAtEnd = isAtEnd()
  if (wasAtEnd) newest.hidden = true
})
addEventListener('resize', () => { if (wasAtEnd) toEnd() })
newest.addEventListener('click', toEnd)

// ---- a talk --------------------------------------------------------------------------------------

let id = location.hash.slice(1)
let shown // the talk on the page. `talk` is the function that its file calls
let sections = new Map() // by the number of the exchange: its element, and an element for each part

const STATE = { waiting: 'waiting, not yet with Claude', unsent: 'not sent', running: 'writing', cut: 'stopped here' }
const two = value => String(value).padStart(2, '0')

function time({ at, time }) {
  if (at === undefined) return time ?? ''
  const when = new Date(at)
  const clock = `${two(when.getHours())}:${two(when.getMinutes())}`
  return when.toDateString() === new Date().toDateString() ? clock : `${when.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })} ${clock}`
}

function draw(element, part, exchange) {
  element.className = part.who
  if (part.who === 'tools') {
    let folded = element.firstElementChild // once he opened it, it stays open
    if (!folded) element.append(folded = make('details'))
    const { calls } = part
    const names = [...new Set(calls.map(call => call.name))]
    folded.replaceChildren(
      make('summary', '', calls.length === 1 ? `Used ${names[0]}` : `Used ${calls.length} tools: ${names.join(', ')}`),
      ...calls.map(call => make('pre', '', `${call.name}: ${call.text}`))) // never as Markdown
    return
  }
  element.hidden = part.text === ''
  if (!element.firstElementChild) element.append(make('span', 'label'), make('div', 'said'))
  const who = part.who === 'you' ? `You ${part.isSpoken ? 'said' : 'typed'}` : part.who === 'other' ? `${shown.caller || 'Another agent'} to ${shown.name}` : shown.name
  element.firstElementChild.textContent = [who, part === exchange.parts[0] && time(exchange), STATE[part.state]].filter(Boolean).join(' · ')
  fill(element.lastElementChild, part.text, part.who === 'you') // what he typed keeps its lines
}

function drawPart(exchange, index) {
  let section = sections.get(exchange.number)
  if (!section) {
    sections.set(exchange.number, section = { element: make('section'), parts: [] })
    place.append(section.element)
  }
  if (!section.parts[index]) section.element.append(section.parts[index] = make('article'))
  draw(section.parts[index], exchange.parts[index], exchange)
}

function forget(first) {
  for (const [number, { element }] of sections) {
    if (number >= first) break
    element.remove()
    sections.delete(number)
  }
  if (first > 1 && !place.querySelector('.older')) place.prepend(make('p', 'older', shown.is_home ? 'Older exchanges are in the chat.' : 'Older exchanges are not shown.'))
}

/** What the agent asks him now, below everything, because it waits for him. */
function ask(text) {
  if (question.hidden ? !text : question.lastElementChild?.textContent === text) return
  const follows = keep(() => {
    question.hidden = !text
    // The text as it is, never as Markdown.
    question.replaceChildren(...(text ? [make('span', 'label', `${shown.name} asks for permission. Answer at the bar`), make('pre', '', text)] : []))
  })
  if (text && !follows) newest.hidden = false
}

/** The whole talk. The same one again changes only what differs. */
function show(given) {
  const isNew = shown?.id !== given.id
  if (isNew) {
    place.replaceChildren()
    sections = new Map()
    newest.hidden = question.hidden = true
    if (id !== given.id) history.replaceState(null, '', `#${given.id}`)
    id = given.id
  }
  const drawn = () => JSON.stringify([shown.caller, shown.exchanges])
  const before = isNew ? '' : drawn()
  shown = given
  document.title = `${shown.name} · Joro`
  byId('who').textContent = shown.name
  byId('who').className = shown.is_home ? 'home' : ''
  byId('about').textContent = shown.about
  ask(shown.asks)
  if (drawn() === before) return
  const follows = keep(() => {
    forget(shown.exchanges[0]?.number ?? 1)
    for (const exchange of shown.exchanges) exchange.parts.forEach((_, index) => drawPart(exchange, index))
  })
  if (isNew) toEnd()
  else if (!follows) newest.hidden = false
}

function part(message) {
  if (!shown) return
  shown.exchanges = shown.exchanges.filter(each => each.number >= message.first)
  let exchange = shown.exchanges.findLast(each => each.number === message.number)
  if (!exchange) shown.exchanges.push(exchange = { number: message.number, at: message.at, parts: [] })
  exchange.parts[message.index] = message.part
  const follows = keep(() => {
    forget(message.first)
    drawPart(exchange, message.index)
  })
  if (!follows) newest.hidden = false
}

// ---- where it comes from ---------------------------------------------------------------------------

/** A file that says `talk({...})` or `live({...})`, with nothing but data in it. */
function load(name) {
  return new Promise(resolve => {
    const script = make('script')
    script.src = `${READING}${name}.js?${Date.now()}`
    script.onload = script.onerror = event => { script.remove(); resolve(event.type === 'load') }
    document.head.append(script)
  })
}

function say(text, isOff) {
  state.textContent = text
  state.className = isOff ? 'off' : ''
}

let socket
const ELSEWHERE = 'Not live: voice is not in this talk now'

function connect({ port, secret }) {
  const mine = socket = new WebSocket(`ws://127.0.0.1:${port}/${secret}/${id}`)
  mine.onopen = () => say(ELSEWHERE, true) // until this talk comes
  mine.onmessage = event => {
    const message = JSON.parse(event.data)
    if (message.kind === 'talk' && (message.is_asked || message.talk.id === id)) {
      show(message.talk)
      say('Live')
    } else if (message.kind === 'over' && message.id === id) {
      ask(null)
      say(ELSEWHERE, true)
    } else if (message.kind === 'asks' && message.id === id) ask(message.text)
    else if (message.kind === 'part' && message.id === id) part(message)
  }
  mine.onclose = () => {
    if (socket !== mine) return
    socket = undefined
    if (shown) ask(null) // nobody tells any more whether it is still open
    say('Not live: voice is off', true)
    setTimeout(look, LOOK_AGAIN_MS)
  }
}

/** Voice has another port and secret each time it starts. */
async function look() {
  if (socket) return
  await load('live')
  if (!socket) setTimeout(look, LOOK_AGAIN_MS)
}

window.live = where => { if (!socket) connect(where) }
window.talk = given => { if (!shown && given.id === id) show(given) }

history.scrollRestoration = 'manual'
say('Not live: voice is off', true)
if (/^[A-Za-z0-9-]+$/.test(id)) {
  void load(`joro-talk-${id}`).then(isThere => {
    if (!isThere && !shown) place.append(make('p', 'older', 'This talk is not stored any more.'))
    void look()
  })
}

"""The page for reading: the talks in their files, the connection that tells a page what is new, and the page itself.

The page is drawn in the installed Chrome without a window, through Playwright. Without Playwright those tests are
skipped. The one about its window runs on a desktop that nobody sees. Nothing of the person's is touched: every test
has folders of its own, and the browser a profile of its own.
"""

import contextlib
import copy
import http.server
import json
from pathlib import Path
import shutil
import socket
import statistics
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
MOD = HERE.parent / "mods/joro-voice"
sys.path[:0] = [str(HERE / "joro_voice"), str(MOD / "speech")]
import live  # noqa: E402
import pages  # noqa: E402
import unseen  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

ID = "0a1b2c3d"


def you(text, **more):
    return {"who": "you", "text": text, **more}


def claude(text, **more):
    return {"who": "claude", "text": text, **more}


def talk(*exchanges, id=ID, name="Admiral", is_home=True):
    return {"id": id, "name": name, "about": "asgard-deploy", "is_home": is_home,
            "exchanges": [{"number": number, "at": 1_790_000_000_000 + number * 60_000, "parts": list(parts)} for number, parts in enumerate(exchanges, 1)]}


def whole(given, is_asked=False):
    return {"kind": "talk", "is_asked": is_asked, "talk": copy.deepcopy(given)}


def news(number, index, part, id=ID, first=1):
    return {"kind": "part", "id": id, "first": first, "number": number, "at": 1_790_000_000_000, "index": index, "part": part}


class Window:
    """What would open the browser."""

    def __init__(self):
        self.opened, self.raised, self.is_there = [], 0, False

    def raise_window(self):
        self.raised += self.is_there
        return self.is_there

    def open_window(self, address):
        self.opened.append(address)
        self.is_there = True


def until(is_so, what, seconds=5.0):
    end = time.monotonic() + seconds
    while not is_so():
        if time.monotonic() > end:
            raise AssertionError(f"not in {seconds} s: {what}")
        time.sleep(0.005)


def drawn(page, is_so):
    """Asks from outside, because the page itself runs no text as a script."""
    until(lambda: page.evaluate(is_so), is_so)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="joro-page-", ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.reading = self.root / "reading"
        self.window, self.problems = Window(), []

    def begin(self, page=MOD / "page/talk.html"):
        made = pages.Pages(self.reading, self.problems.append, self.window, page)
        self.addCleanup(made.close)
        return made

    def stored(self, id=ID):
        path, end = self.reading / f"joro-talk-{id}.js", time.monotonic() + 2
        while True:
            try:
                text = path.read_text(encoding="ascii")
                break
            except PermissionError:              # it is being replaced at this moment
                self.assertLess(time.monotonic(), end)
                time.sleep(0.005)
        self.assertTrue(text.startswith("talk({") and text.endswith("})\n"))
        return json.loads(text[5:-2])


class StoredTests(Case):
    def test_he_asks_and_it_is_written_opened_and_goes_on(self):
        made = self.begin()
        made.told(whole(talk([you("Hi é 😀"), claude("Hello.")]), is_asked=True))
        until(lambda: self.window.opened, "the window")
        self.assertEqual(self.window.opened, [f"{(MOD / 'page/talk.html').as_uri()}#{ID}"])
        self.assertEqual(self.stored()["exchanges"][0]["parts"][0]["text"], "Hi é 😀")     # there before the window opens
        made.told(news(1, 1, claude("Hello again.")))
        made.told(news(2, 0, you("More", state="waiting")))
        made.told(news(2, 0, you("More")))
        made.close()
        self.assertEqual([[part["text"] for part in each["parts"]] for each in self.stored()["exchanges"]], [["Hi é 😀", "Hello again."], ["More"]])
        self.assertEqual(self.problems, [])

    def test_the_oldest_leave(self):
        made = self.begin()
        made.told(whole(talk([you("1")], [you("2")]), is_asked=True))
        made.told(news(3, 0, you("3"), first=2))
        made.close()
        self.assertEqual([each["number"] for each in self.stored()["exchanges"]], [2, 3])

    def test_nothing_is_written_unasked_or_after_he_deleted_it(self):
        made = self.begin()
        made.told(whole(talk([you("Hi")])))
        made.told(news(1, 1, claude("Hello.")))
        made._write()
        self.assertEqual(list(self.reading.glob("joro-talk-*")), [])
        made.told(whole(talk([you("Hi")]), is_asked=True))
        until(lambda: self.window.opened, "the window")
        (self.reading / f"joro-talk-{ID}.js").unlink()
        made.told(news(1, 1, claude("Hello.")))
        made.close()
        self.assertEqual(list(self.reading.glob("joro-talk-*")), [])

    def test_an_old_markdown_page_gives_way_to_the_new_one(self):
        self.reading.mkdir()
        (self.reading / f"joro-talk-{ID}.md").write_text("x", encoding="utf-8")
        made = self.begin()
        made.told(whole(talk([you("Hi")])))
        made.close()
        self.assertEqual([path.name for path in self.reading.glob("joro-talk-*")], [f"joro-talk-{ID}.js"])

    def test_old_talks_go_and_nothing_else(self):
        import os
        self.reading.mkdir()
        for name in ("joro-talk-old.js", "joro-talk-old.md", "joro-talk-new.js", "mine.js"):
            (self.reading / name).write_text("x", encoding="utf-8")
            if "new" not in name:
                os.utime(self.reading / name, (1, 1))
        self.begin().close()
        self.assertEqual(sorted(path.name for path in self.reading.iterdir()), ["joro-talk-new.js", "mine.js"])

    def test_a_name_cannot_lead_out_of_the_folder(self):
        made = self.begin()
        for bad in ("../x", "a/b", "a\\b", "", "a.b", "x" * 99):
            with self.assertRaises(ValueError):
                made.told(whole(talk([you("Hi")], id=bad), is_asked=True))

    def test_voice_that_goes_off_while_the_talk_is_written_opens_no_window(self):
        made = self.begin()
        write = made._write

        def written_as_voice_ends():
            write()
            made._is_over.set()
        made._write = written_as_voice_ends
        made._talks[ID] = talk([you("Hi")])
        made._show(ID)
        self.assertEqual(self.window.opened, [])

    def test_a_reader_does_not_keep_it_from_being_written(self):
        made = self.begin()
        made.told(whole(talk([you("Hi")]), is_asked=True))
        until(lambda: self.window.opened, "the window")
        with (self.reading / f"joro-talk-{ID}.js").open("rb"):
            threading.Timer(0.3, made.told, [news(1, 1, claude("Hello."))]).start()
            time.sleep(0.4)
        until(lambda: len(self.stored()["exchanges"][0]["parts"]) == 2, "the second part")
        self.assertEqual(self.problems, [])


def ask(port, path, host=None, origin="null", method="GET", more="", upgrade="websocket"):
    """What such a request gets: the first line of the answer, and the open connection."""
    connection = socket.create_connection(("127.0.0.1", port), 3)
    lines = [f"{method} {path} HTTP/1.1", f"Host: {host or f'127.0.0.1:{port}'}", *([f"Origin: {origin}"] if origin else []),
             f"Upgrade: {upgrade}", "Connection: Upgrade", "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==", "Sec-WebSocket-Version: 13", *([more] if more else [])]
    connection.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
    answer = b""
    while b"\r\n\r\n" not in answer:
        piece = connection.recv(1)
        if not piece:
            break
        answer += piece
    return answer.decode().split("\r\n")[0], answer.decode().lower(), connection


class ConnectionTests(Case):
    def setUp(self):
        super().setUp()
        self.live = live.Live(self.reading, lambda id: {"kind": "talk", "id": id} if id == ID else None, threading.RLock())
        self.addCleanup(self.live.close)
        self.port, self.secret = self.live.port, self.live.secret

    def frames(self, connection):
        kind, size = connection.recv(1), connection.recv(1)[0]
        size = size if size < 126 else int.from_bytes(connection.recv(2 if size == 126 else 8))
        data = b""
        while len(data) < size:
            data += connection.recv(size - len(data))
        self.assertEqual(kind, b"\x81")
        return json.loads(data)

    def test_our_page_gets_its_talk_first_and_then_what_is_new(self):
        line, answer, connection = ask(self.port, f"/{self.secret}/{ID}")
        with connection:
            self.assertIn("101", line)
            self.assertIn("s3pplmbitxaq9kygzzhzrbk+xoo=", answer)      # the example of RFC 6455
            self.assertEqual(self.frames(connection), {"kind": "talk", "id": ID})
            for text in ("a", "é" * 200, "x" * 70_000, "y" * 3_000_000):
                self.live.send({"text": text})
                self.assertEqual(self.frames(connection), {"text": text})

    def test_nobody_else_gets_anything(self):
        right = f"/{self.secret}/{ID}"
        cases = {
            "wrong secret": dict(path=f"/{'x' * len(self.secret)}/{ID}"), "no secret": dict(path=f"/{ID}"), "a part of it": dict(path=f"/{self.secret[:-1]}/{ID}"),
            "secret elsewhere": dict(path=f"/x?{self.secret}"), "odd signs": dict(path="/é/x"),
            "another host": dict(path=right, host=f"evil.example:{self.port}"), "localhost": dict(path=right, host=f"localhost:{self.port}"),
            "no port": dict(path=right, host="127.0.0.1"), "a web site": dict(path=right, origin="https://evil.example"),
            "our own address as origin": dict(path=right, origin=f"http://127.0.0.1:{self.port}"), "no origin": dict(path=right, origin=None),
            "two origins": dict(path=right, more="Origin: https://evil.example"), "two hosts": dict(path=right, more="Host: evil.example"),
            "another method": dict(path=right, method="POST"), "no websocket": dict(path=right, upgrade="h2c"),
        }
        for name, case in cases.items():
            with self.subTest(name):
                line, answer, connection = ask(self.port, **case)
                with connection:
                    self.assertEqual(line, "HTTP/1.1 403 Forbidden")
                    self.assertNotIn("access-control", answer)
                    self.assertEqual(connection.recv(100), b"")
        self.assertFalse(self.live.is_seen)

    def test_it_listens_only_on_this_pc_and_every_start_has_another_secret(self):
        self.assertEqual(self.live._server.getsockname()[0], "127.0.0.1")
        other = live.Live(self.root / "other", lambda id: None, threading.RLock())
        self.addCleanup(other.close)
        self.assertNotEqual(other.secret, self.secret)
        self.assertGreaterEqual(len(self.secret), 43)               # 256 bits

    def test_what_comes_in_is_thrown_away(self):
        _, _, connection = ask(self.port, f"/{self.secret}/{ID}")
        with connection:
            self.frames(connection)
            for data in (b'\x81\x85\x00\x00\x00\x00hello', b"\x00" * 5000, json.dumps({"kind": "stop"}).encode()):
                connection.sendall(data)
            self.live.send({"still": "here"})
            self.assertEqual(self.frames(connection), {"still": "here"})

    def test_one_that_takes_nothing_holds_nobody_up_and_is_dropped(self):
        _, _, deaf = ask(self.port, f"/{self.secret}/{ID}")
        _, _, good = ask(self.port, f"/{self.secret}/{ID}")
        with deaf, good:
            self.frames(good)
            began = time.monotonic()
            for number in range(live._MOST_WAITING + 60):
                self.live.send({"n": number, "text": "x" * 20_000})
                self.assertEqual(self.frames(good)["n"], number)
            self.assertLess(time.monotonic() - began, 10)
            until(lambda: len(self.live._pages) == 1, "the deaf one dropped")

    def test_those_who_never_finish_asking_are_few_and_get_one_deadline(self):
        before = threading.active_count()
        crowd = [socket.create_connection(("127.0.0.1", self.port), 3) for _ in range(60)]
        for each in crowd:
            self.addCleanup(each.close)
        time.sleep(0.3)
        self.assertLess(threading.active_count() - before, 20)
        slow, began = crowd[0], time.monotonic()
        with contextlib.suppress(OSError):
            while time.monotonic() - began < 9:               # a byte now and then does not make it longer
                slow.sendall(b"x")
                time.sleep(0.2)
        self.assertLess(time.monotonic() - began, 7)
        line, _, connection = ask(self.port, f"/{self.secret}/{ID}")
        with connection:
            self.assertIn("101", line)

    def test_a_connection_that_cannot_be_served_ends_nothing(self):
        real = threading.Thread
        for broken in ("thread", "accept"):
            with self.subTest(broken):
                server = self.live._server
                if broken == "thread":
                    def none(*_, name=None, **more):
                        if name == "page":
                            raise RuntimeError("can't start new thread")
                        return real(*_, name=name, **more)
                    with mock.patch.object(live.threading, "Thread", none), contextlib.suppress(OSError):
                        ask(self.port, f"/{self.secret}/{ID}")[2].close()
                else:
                    self.live._server = mock.Mock(wraps=server, accept=mock.Mock(side_effect=ConnectionResetError))
                    with contextlib.suppress(OSError):        # the one that waits in the real accept goes first
                        ask(self.port, f"/{self.secret}/{ID}")[2].close()
                    time.sleep(0.2)
                    self.live._server = server
                line, _, connection = ask(self.port, f"/{self.secret}/{ID}")
                with connection:
                    self.assertIn("101", line)

    def test_the_place_goes_with_voice_but_not_when_another_voice_has_it(self):
        self.assertIn(self.secret, (self.reading / "live.js").read_text(encoding="ascii"))
        other = live.Live(self.reading, lambda id: None, threading.RLock())
        self.live.close()
        self.assertIn(other.secret, (self.reading / "live.js").read_text(encoding="ascii"))
        other.close()
        self.assertFalse((self.reading / "live.js").exists())


EVIL = """<script>window.hit=1</script><img src=x onerror="window.hit=2"> <b>b</b>

![p](https://example.com/spy.png) [a](javascript:window.hit=3) [b](file:///C:/Windows/notepad.exe) [c](src/a.ts) [d](https://example.com/ok)
[e](JaVaScRiPt:window.hit=4) [f](data:text/html,<script>window.hit=5</script>) [g](vscode://x) [h](ms-settings:x) <javascript:window.hit=6> [i](//example.com/x) [j](\\\\server\\x)

```mermaid
flowchart LR
  A["<img src=x onerror='window.hit=7'>"] --> B
  click A "javascript:window.hit=8"
```

- in a list
  ```mermaid
  %%{init: {"securityLevel": "loose"}}%%
  flowchart LR
    C["<script>window.hit=9</script>"] --> D
  ```

</script><script>window.hit=10</script>"""


@unittest.skipUnless(sync_playwright, "needs Playwright and Chrome")
class PageTests(Case):
    @classmethod
    def setUpClass(cls):
        cls._playwright = sync_playwright().start()
        cls.addClassCleanup(cls._playwright.stop)
        cls.browser = cls._playwright.chromium.launch(channel="chrome", headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        super().setUp()
        shutil.copytree(MOD / "page", self.root / "mod/page")

    def start(self, given, page="open"):
        made = self.begin(self.root / "mod/page/talk.html")
        made.told(whole(given, is_asked=True))
        until(lambda: self.window.opened, "the window")
        return made, self.open(self.window.opened[-1]) if page else None

    def open(self, address, is_live=True):
        page = self.browser.new_page(viewport={"width": 1000, "height": 700})
        self.addCleanup(page.close)
        page.asked, page.errors = [], []
        page.on("request", lambda request: page.asked.append(request.url))
        page.on("pageerror", lambda error: page.errors.append(str(error)))
        page.goto(address)
        if is_live:
            drawn(page, "document.querySelector('#state').textContent === 'Live'")
        return page

    text = staticmethod(lambda page: page.inner_text("main"))
    rest = staticmethod(lambda page: page.evaluate("document.documentElement.scrollHeight - innerHeight - scrollY"))

    def web(self):
        """A server like one on the internet, and what was asked of it."""
        hits = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server, hits

    def test_it_shows_all_kinds_of_text(self):
        tools = {"who": "tools", "calls": [{"name": "Bash", "text": "echo <b>x</b> **y**"}, {"name": "Read", "text": "{}"}]}
        made, page = self.start(talk([you("A\nB `c`", isSpoken=True), claude("**Yes**, so.\n\n# Big\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- one\n\n```js\nlet a\n```\n\n```mermaid\nflowchart LR\n  A --> B\n```"), tools],
                                     [you("Later", state="waiting")]))
        page.wait_for_selector(".diagram svg")
        for each in ("strong", "h1", "table td", "li", "pre code.language-js", ".you br"):
            self.assertGreater(page.locator(each).count(), 0, each)
        self.assertFalse(page.locator("details pre").first.is_visible())
        page.click("summary")
        self.assertEqual(page.locator("details pre").first.inner_text(), "Bash: echo <b>x</b> **y**")
        self.assertRegex(page.locator(".label").first.inner_text(), r"^You said · .*\d\d:\d\d$")
        self.assertIn("waiting, not yet with Claude", page.locator(".label").last.inner_text())
        self.assertEqual(page.title(), "Admiral · Joro")
        self.assertEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(13, 17, 23)")
        self.assertEqual((page.errors, [each for each in page.asked if not each.startswith(("file:", "ws://127.0.0.1:"))]), ([], []))

    def test_hostile_text_stays_text(self):
        made, page = self.start(talk([you(EVIL), claude(EVIL), {"who": "tools", "calls": [{"name": EVIL, "text": EVIL}]}], name=EVIL))
        made.told(news(1, 1, claude(EVIL + "\n\nmore")))
        page.wait_for_selector("text=more")
        page.evaluate("document.querySelectorAll('details').forEach(each => { each.open = true })")
        drawn(page, "document.querySelectorAll('.diagram svg').length === 4")
        page.wait_for_timeout(300)
        self.assertIsNone(page.evaluate("window.hit ?? null"))
        links = set(page.evaluate("[...document.querySelectorAll('main a')].map(a => a.getAttribute('href') ?? a.getAttribute('xlink:href'))")) - {None}
        self.assertEqual(links, {"https://example.com/ok", "https://example.com/spy.png"})      # each only opens when he clicks it
        self.assertEqual(page.evaluate("[...document.querySelectorAll('main a[href]')].every(a => a.rel === 'noopener noreferrer' && a.target === '_blank')"), True)
        self.assertEqual(page.locator("main img, main script, main iframe").count(), 0)
        self.assertEqual([each for each in page.asked if not each.startswith(("file:", "ws://127.0.0.1:"))], [])

    def test_a_diagram_brings_no_link_or_picture_of_another_kind(self):
        server, hits = self.web()
        kinds = ("mailto:a@example.com", "file:///C:/Windows/notepad.exe", "ms-settings:x", "vscode://x", "//example.com/x", "https://example.com/ok")
        diagrams = ["flowchart LR\n" + "\n".join(f'  N{n}[n{n}]\n  click N{n} href "{kind}" "tip"' for n, kind in enumerate(kinds)),
                    'flowchart LR\n  P@{ img: "file:///C:/x.png", label: "p", w: 60, h: 60 }\n  Q@{ img: "http://127.0.0.1:%s/spy.png", label: "q", w: 60, h: 60 }' % server.server_port,
                    'sequenceDiagram\n  participant A\n  link A: Mail @ mailto:a@example.com\n  link A: File @ file:///C:/x.exe\n  A->>A: hi',
                    "classDiagram\n  class K\n  click K href \"file:///C:/x.exe\" \"tip\"",
                    'gantt\n  dateFormat YYYY-MM-DD\n  section S\n  T :t1, 2026-01-01, 3d\n  click t1 href "file:///C:/x.exe"']
        made, page = self.start(talk([claude("\n\n".join(f"```mermaid\n{each}\n```" for each in diagrams))]))
        drawn(page, f"document.querySelectorAll('.diagram svg').length === {len(diagrams)}")
        found = page.evaluate("""[...document.querySelectorAll('.diagram *')].flatMap(each => [...each.attributes]
          .filter(a => /^(xlink:)?href$|^src$/.test(a.name) && !a.value.startsWith('#')).map(a => `${each.localName} ${a.value}`))""")
        self.assertEqual(set(found) - {"a https://example.com/ok"}, set())
        self.assertEqual(page.locator(".diagram image, .diagram img, .diagram foreignObject a").count(), 0)
        self.assertIn("n0", self.text(page))
        self.assertEqual(hits, [])                # Mermaid asks for the picture to measure it, and the page's policy stops that

    def test_the_page_can_reach_nothing_else(self):
        server, hits = self.web()
        made, page = self.start(talk([you("Hi")]))
        done = page.evaluate("""async url => {
          const image = new Promise(end => { const i = new Image(); i.onload = () => end('image'); i.onerror = () => end('no'); i.src = url + 'image' })
          const script = new Promise(end => { const s = document.createElement('script'); s.onload = () => end('script'); s.onerror = () => end('no'); s.src = url + 'script'; document.head.append(s) })
          return Promise.all([fetch(url + 'fetch').then(() => 'fetch', () => 'no'), image, script])
        }""", f"http://127.0.0.1:{server.server_port}/")
        self.assertEqual((done, hits), (["no"] * 3, []))

    def test_a_running_reply_grows_and_what_stands_there_stays_the_same(self):
        made, page = self.start(talk([you("Hi"), claude("One.\n\n```mermaid\nflowchart LR\n  A --> B\n```", state="running")]))
        page.wait_for_selector(".diagram svg")
        self.assertIn("writing", page.locator(".label").last.inner_text())
        page.evaluate("window.first = document.querySelector('.claude p'); window.picture = document.querySelector('.diagram')")
        made.told(news(1, 1, claude("One.\n\n```mermaid\nflowchart LR\n  A --> B\n```\n\nTwo.")))
        page.wait_for_selector("text=Two.")
        self.assertTrue(page.evaluate("window.first.isConnected && window.picture.isConnected"))
        self.assertNotIn("writing", page.locator(".label").last.inner_text())

    def test_reading_further_up_stays_and_the_end_is_followed(self):
        long = "\n\n".join(f"Line {n}. " + "word " * 60 for n in range(30))
        made, page = self.start(talk(*[[you(f"Question {n}"), claude(long)] for n in range(1, 4)], [you("Question 4"), claude(long, state="running")]))
        self.assertLess(self.rest(page), 8)
        tops = "[...document.querySelectorAll('.claude')].at(-1).querySelectorAll('p')[5].getBoundingClientRect().top"
        page.evaluate(f"scrollBy(0, {tops} - 100)")               # within the reply that is being written
        page.wait_for_timeout(100)
        before = page.evaluate(tops)
        grown = long
        for n in range(5):
            grown += f"\n\nNew {n}. " + "word " * 80 + ("\n\n```mermaid\nflowchart LR\n  A --> B\n```" if n == 2 else "")
            made.told(news(4, 1, claude(grown, state="running")))
        made.told(news(4, 2, {"who": "tools", "calls": [{"name": "Bash", "text": "x"}]}))
        made.told(news(5, 0, you("Question 5")))
        made.told(news(6, 0, you("Question 6"), first=2))         # the oldest leaves above him
        page.wait_for_selector("text=Question 6")
        page.wait_for_selector(".diagram svg")
        page.wait_for_timeout(200)
        self.assertAlmostEqual(page.evaluate(tops), before, delta=1)
        self.assertEqual(page.locator("text=Question 1").count(), 0)
        self.assertIn("Older exchanges are in the chat", self.text(page))
        page.click("#newest")
        self.assertLess(self.rest(page), 8)
        made.told(news(7, 0, claude(long)))
        drawn(page, "document.querySelectorAll('.claude').length === 4")
        self.assertLess(self.rest(page), 8)
        self.assertFalse(page.locator("#newest").is_visible())

    def test_it_says_when_voice_is_off_and_goes_on_when_it_is_back(self):
        made, page = self.start(talk([you("Hi"), claude("Hello.")]))
        port = made._live.port
        made.close()
        drawn(page, "document.querySelector('#state').textContent === 'Not live: voice is off'")
        self.assertIn("Hello.", self.text(page))
        page.reload()                                                        # the stored talk is there without voice
        page.wait_for_selector("text=Hello.")
        self.assertEqual(page.inner_text("#state"), "Not live: voice is off")
        again = self.begin()
        self.assertNotEqual(again._live.port, port)
        drawn(page, "document.querySelector('#state').textContent === 'Not live: voice is not in this talk now'")
        again.told(whole(talk([you("Other")], id="ffff0000", name="Other")))     # not asked for, so it changes nothing here
        again.told(whole(talk([you("Hi"), claude("Hello.")], [you("Meanwhile")])))
        page.wait_for_selector("text=Meanwhile")
        self.assertEqual(page.inner_text("#state"), "Live")
        self.assertEqual(page.locator("text=Hello.").count(), 1)
        self.assertNotIn("Other", self.text(page))
        again.told(news(2, 1, claude("And on.")))
        page.wait_for_selector("text=And on.")

    def test_one_window_for_all_talks_and_it_changes_only_when_he_asks(self):
        made, page = self.start(talk([you("At home")]))
        other = talk([you("With Unreal")], id="unreal-1", name="Unreal", is_home=False)
        made.told(whole(other))
        made.told(news(1, 1, claude("Quiet."), id="unreal-1"))
        page.wait_for_timeout(200)
        self.assertEqual(page.title(), "Admiral · Joro")
        made.told(whole(other, is_asked=True))
        drawn(page, "document.title === 'Unreal · Joro'")
        until(lambda: self.window.raised, "the window in front")
        self.assertNotIn("At home", self.text(page))
        self.assertNotEqual(*(page.evaluate(f"getComputedStyle(document.querySelector('#who'){each}).color") for each in ("", ".parentElement")))
        made.told(news(1, 1, claude("Home goes on.")))
        made.told(news(2, 0, claude("Unreal goes on."), id="unreal-1"))
        page.wait_for_selector("text=Unreal goes on.")
        self.assertNotIn("Home goes on.", self.text(page))
        self.assertEqual(len(self.window.opened), 1)
        made.told(whole(talk([you("At home"), claude("Home goes on.")]), is_asked=True))
        drawn(page, "document.title === 'Admiral · Joro'")
        page.reload()                                                        # it keeps its talk
        page.wait_for_selector("text=Home goes on.")

    def test_the_talk_of_another_agent_with_its_task_and_its_question(self):
        given = talk([{"who": "other", "text": "Build **it**."}, claude("I begin.")], [you("How far?", isSpoken=True)], id="unreal-1", name="Unreal", is_home=False)
        given["asks"] = "Bash: rm **x**\n<b>y</b>"
        made, page = self.start(given)
        self.assertEqual(page.locator(".label").all_inner_texts()[0].split(" · ")[0], "Another agent to Unreal")
        self.assertEqual(page.locator(".asks .label").inner_text(), "Unreal asks for permission. Answer at the bar")
        self.assertEqual(page.locator(".asks pre").inner_text(), "Bash: rm **x**\n<b>y</b>")
        self.assertNotIn("rm **x**", self.stored("unreal-1"))               # in the file it would look open for ever
        painted = lambda: page.evaluate("""[...document.querySelectorAll('main article')].filter(each => each.offsetParent)
            .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top).map(each => each.innerText.split('\\n').at(-1))""")
        self.assertEqual(painted(), ["Build it.", "I begin.", "How far?", "<b>y</b>"])
        # It came before the words that led to it, and stays at the end when they come: a new exchange, a reply, a longer one.
        made.told(news(3, 0, you("And now?"), id="unreal-1"))
        made.told(news(3, 1, claude("I remove"), id="unreal-1"))
        made.told(news(3, 1, claude("I remove the log."), id="unreal-1"))
        drawn(page, "document.body.innerText.includes('the log.')")
        self.assertEqual(painted()[-3:], ["And now?", "I remove the log.", "<b>y</b>"])
        self.assertLess(self.rest(page), 2)                                # he sits at the bottom, and sees it
        self.assertTrue(page.evaluate("(({ bottom }) => bottom <= innerHeight)(document.querySelector('#asks').getBoundingClientRect())"))
        made.told({"kind": "asks", "id": "unreal-1", "text": None})
        drawn(page, "document.querySelector('.asks').hidden")
        made.told({"kind": "asks", "id": "unreal-1", "text": "Bash: ls"})
        drawn(page, "!document.querySelector('.asks').hidden")
        made.told({"kind": "over", "id": "unreal-1"})                       # he left it
        over = "document.querySelector('#state').textContent === 'Not live: voice is not in this talk now'"
        drawn(page, over)
        self.assertTrue(page.evaluate("document.querySelector('.asks').hidden"))
        page.reload()
        drawn(page, over)
        self.assertIn("I begin.", self.text(page))
        given["caller"] = "Admiral"
        made.told(whole(given))                                            # and is there again
        drawn(page, "document.querySelector('.label').textContent.startsWith('Admiral to Unreal')")
        drawn(page, "document.querySelector('#state').textContent === 'Live'")

    def test_a_talk_that_is_gone_or_has_no_name(self):
        page = self.open((self.root / "mod/page/talk.html").as_uri() + "#gone", is_live=False)
        page.wait_for_selector("text=This talk is not stored any more.")
        page = self.open((self.root / "mod/page/talk.html").as_uri() + "#../../x", is_live=False)
        self.assertEqual([each for each in page.asked if "/x" in each and "talk.html" not in each], [])

    def test_two_hundred_exchanges_and_how_long_new_text_takes(self):
        reply = "**Done**, it works.\n\n" + "\n\n".join("Some words about it, " * 12 for _ in range(6)) + "\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```py\nx = 1\n```"
        made, page = self.start(talk(*[[you(f"Question {n}"), {"who": "tools", "calls": [{"name": "Bash", "text": "x" * 500}] * 5}, claude(reply)] for n in range(1, 201)]), page=None)
        began = time.monotonic()
        page = self.open(self.window.opened[-1])
        took = 1000 * (time.monotonic() - began)
        self.assertEqual(page.locator("section").count(), 200)
        # The time of the page's clock when the new text has been painted.
        page.evaluate("""() => { window.seen = {}
          new MutationObserver(() => {
            const text = document.querySelector('#talk').lastElementChild.textContent, found = /Number (\\d+)\\./.exec(text)
            if (found && !(found[1] in seen)) requestAnimationFrame(() => setTimeout(() => { seen[found[1]] ??= performance.timeOrigin + performance.now() }))
          }).observe(document.querySelector('main'), { childList: true, subtree: true, characterData: true }) }""")
        waits = []
        for number in range(201, 231):
            began = time.time() * 1000
            made.told(news(number, 0, claude(f"Number {number}. " + reply), first=number - 199))
            drawn(page, f"{number} in seen")
            waits.append(page.evaluate(f"seen[{number}]") - began)
        waits.sort()
        print(f"\n200 exchanges, {(self.reading / f'joro-talk-{ID}.js').stat().st_size // 1024} KB: the page stands after {took:.0f} ms; "
              f"from the event to the painted text {statistics.median(waits):.0f} ms, at most {waits[-1]:.0f} ms, of {len(waits)}")
        self.assertLess(statistics.median(waits), 250)
        self.assertEqual(page.locator("section").count(), 200)


class WindowTests(Case):
    def test_the_same_window_comes_back_when_he_presses_the_key_again(self):
        shutil.copytree(MOD / "page", self.root / "mod/page")
        output = self.root / "output.txt"
        code = unseen.run([HERE / "joro_voice/page_unseen.py", self.root], output, seconds=50)
        self.assertEqual(code, 0, output.read_text(encoding="utf-8", errors="replace"))
        print("\n" + output.read_text(encoding="utf-8").strip())


class MessageTests(unittest.TestCase):
    def test_a_message_is_one_whole_frame_of_any_size(self):
        for size, head in ((5, b"\x81\x05"), (125, b"\x81\x7d"), (126, b"\x81\x7e\x00\x7e"), (65535, b"\x81\x7e\xff\xff"), (65536, b"\x81\x7f" + (65536).to_bytes(8))):
            made = live.frame("x" * size)
            self.assertEqual((made[:len(head)], len(made)), (head, len(head) + size))


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        unittest.main()

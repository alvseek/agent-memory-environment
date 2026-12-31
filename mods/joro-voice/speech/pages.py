"""The talks as he reads them: kept in a file each, and told to the open page at once.

A talk is {id, name, is_home, about, caller?, exchanges, asks?}. An exchange is what he said and everything until he says something else:
{number, at?, time?, parts}, and hooks/reading.ts says what a part is. This passes them on as they are.

  {kind: "talk", talk, is_asked}                    a whole talk; `is_asked`: he pressed the key for it
  {kind: "part", id, first, number, at?, index, part}   one part is new or has changed; exchanges before `first` are gone
  {kind: "asks", id, text}                          what the agent asks him now, or null; it stands below everything
  {kind: "over", id}                                he is not in this talk any more, so nothing new comes to its page

The page (page/talk.js) reads the file when it opens, and gets the same two messages while voice is on. It changes
to another talk only with one that he asked for.
"""

import json
import os
from pathlib import Path
import re
import threading
import time

import browser
import live

VARIABLE = "JORO_VOICE_READING"
PREFIX = "joro-talk-"
KEEP_DAYS = 14
_PAGE = Path(__file__).resolve().parents[1] / "page/talk.html"
_WRITE_EVERY = 1.0           # seconds, at most; the page itself hears of everything at once
_COMES_BACK_IN = 3.0         # the page looks for us every two seconds


def usual_folder():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Joro/voice/reading"


def folder():
    """Beside the mod, where the page looks for it. Another one only for tests."""
    named = os.environ.get(VARIABLE, "").strip()
    return Path(named) if named else usual_folder()


def remove_old(where, now=None):
    oldest = (now or time.time()) - KEEP_DAYS * 86400
    for path in [*Path(where).glob(f"{PREFIX}*.js"), *Path(where).glob(f"{PREFIX}*.md")]:
        try:
            if path.stat().st_mtime < oldest:
                path.unlink()
        except OSError:
            pass


class Pages:
    """`on_problem(text)` may come from another thread."""

    def __init__(self, where, on_problem, window=browser, page=_PAGE):
        self._folder, self._on_problem, self._window, self._page = Path(where), on_problem, window, page
        self._talks, self._changing = {}, threading.RLock()
        self._over = set()
        self._due, self._has_due, self._is_over = {}, threading.Event(), threading.Event()
        self._opening, self._writing = threading.Lock(), threading.Lock()
        self._opened, self._wanted = float("-inf"), None      # the talk that he asked for while no page was there to hear it
        remove_old(self._folder)
        self._live = live.Live(self._folder, self._first, self._changing)
        self._writer = threading.Thread(target=self._write_on, name="talks", daemon=True)
        self._writer.start()

    def told(self, message):
        with self._changing:
            if message["kind"] == "talk":
                talk, is_asked = message["talk"], message.get("is_asked") is True
                if not re.fullmatch(r"[A-Za-z0-9-]{1,80}", str(talk["id"])):
                    raise ValueError("a talk has a name that cannot be that of a file")
                self._talks[talk["id"]] = json.loads(json.dumps(talk))       # ours, whatever becomes of the other
                self._over.discard(talk["id"])
                if is_asked and not self._live.is_seen:
                    self._wanted = talk["id"]
                self._live.send({"kind": "talk", "talk": talk, "is_asked": is_asked})
                self._keep(talk["id"], is_asked)
                if is_asked:
                    threading.Thread(target=self._show, args=(talk["id"],), name="open the page", daemon=True).start()
            elif message["kind"] == "over":
                self._over.add(message["id"])
                self._live.send(message)
            elif message["kind"] == "asks":
                if message["id"] in self._talks:
                    self._talks[message["id"]]["asks"] = message["text"]
                    self._live.send(message)
            elif message.get("id") in self._talks:
                self._put(self._talks[message["id"]], message)
                self._live.send(message)
                self._keep(message["id"], False)

    def is_kept(self, talk_id):
        """He has read this talk here before."""
        return (self._folder / f"{PREFIX}{talk_id}.js").exists()

    @staticmethod
    def _put(talk, message):
        exchanges = [each for each in talk["exchanges"] if each["number"] >= message["first"]]
        exchange = next((each for each in reversed(exchanges) if each["number"] == message["number"]), None)
        if exchange is None:
            exchange = {"number": message["number"], **({"at": message["at"]} if "at" in message else {}), "parts": []}
            exchanges.append(exchange)
        exchange["parts"][message["index"]:message["index"] + 1] = [json.loads(json.dumps(message["part"]))]
        talk["exchanges"] = exchanges

    def _first(self, talk_id):
        """For a page that has just come."""
        wanted, self._wanted = self._wanted, None
        if wanted is None and talk_id in self._over:
            return {"kind": "over", "id": talk_id}
        talk = self._talks.get(wanted or talk_id)
        return {"kind": "talk", "talk": talk, "is_asked": wanted is not None} if talk else None

    # ---- the window ----------------------------------------------------------------------------
    def _show(self, talk_id):
        """The page changed already if it is there. One that is about to find us again gets a moment for it."""
        if not self._opening.acquire(blocking=False):
            return
        try:
            end = time.monotonic() + _COMES_BACK_IN
            while self._window.raise_window():
                if self._live.is_seen:
                    return
                if time.monotonic() > end:
                    break
                if self._is_over.wait(0.05):
                    return
            if time.monotonic() - self._opened < _COMES_BACK_IN and not self._live.is_seen:
                return                       # it was opened just now, and is on its way
            self._write()
            if self._is_over.is_set():
                return                       # he switched voice off meanwhile
            self._opened = time.monotonic()
            self._window.open_window(f"{self._page.as_uri()}#{talk_id}")
        except OSError as error:
            self._on_problem(f"The page could not be opened: {error}")
        finally:
            self._opening.release()

    # ---- the files -----------------------------------------------------------------------------
    def _keep(self, talk_id, is_asked):
        self._due[talk_id] = self._due.get(talk_id, False) or is_asked
        self._has_due.set()

    def _write_on(self):
        while not self._is_over.is_set():
            self._has_due.wait()
            self._write()
            self._is_over.wait(_WRITE_EVERY)

    def _write(self):
        with self._writing:
            with self._changing:
                due, self._due = self._due, {}
                self._has_due.clear()
                # Without what is asked: whoever reads the file later could take it for open.
                texts = {talk_id: f"talk({json.dumps({**self._talks[talk_id], 'asks': None})})\n" for talk_id in due}
            for talk_id, is_asked in due.items():
                self._write_one(talk_id, texts[talk_id], is_asked)

    def _write_one(self, talk_id, text, is_asked):
        path = self._folder / f"{PREFIX}{talk_id}.js"
        older = path.with_suffix(".md")
        try:
            if is_asked or path.exists() or older.exists():     # one that he deleted stays deleted until he asks again
                beside = path.with_suffix(".new")
                beside.write_text(text, encoding="ascii")
                live.replace(beside, path)
                older.unlink(missing_ok=True)       # until 2026-12-31 the page was Markdown; all of it is in the new one
        except OSError as error:
            self._on_problem(f"The page could not be written: {error}")

    def close(self):
        """What is not written yet is written. The page says from now on that it is not live."""
        self._is_over.set()
        self._has_due.set()
        self._writer.join(3)
        self._write()
        self._live.close()

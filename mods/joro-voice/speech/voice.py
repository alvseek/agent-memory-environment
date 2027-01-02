"""joro-voice's speech program: hold a key and speak, or tap it, speak and tap again. Or type, in a box at the bar.

The Claude Code mod starts it and talks to it over its input and output, one JSON object a line.

  in   {kind: "hello", session_id, typed, name?}    whose voice this is; again when the id or the agent's name changes.
                                                    `typed`: it takes typed words
       {kind: "talk"|"part", ...}                   the conversation for reading, and what is new in it; see pages.py
       {kind: "switch", to, id?}                    he wants to talk to another agent; what stands after /talk --switch. With an id
                                                    the agent of this conversation asks for him, and `to` is a name or an id
       {kind: "asks", is_open}                      a permission question of this conversation waits for him in Claude's panel, or no longer
       {kind: "undrafted", text, why, typed?}       the conversation did not take these words
       {kind: "work", now, ...}                     what is known about the running reply; see progress.py
       {kind: "cache", at?, lifetime?}              when the last request of this conversation went out, in milliseconds since 1970, and
                                                    how many seconds its prompt cache lives. Without `at` nobody knows
       {kind: "waiting", count}                     so many sentences are sent and not in the conversation yet
       {kind: "reply"|"status"|"question"|"warning", text, from?}   shown in the bar
  out  {kind: "ready"}                              the engine is loaded
       {kind: "heard", text, session_id}            a sentence for the conversation
       {kind: "typed", text, session_id}            what he typed in the box at the bar, without mistakes of recognition
       {kind: "open"}                               he wants to read the conversation
       {kind: "stop", scope: "reply"|"everything", session_id}
       {kind: "unsent", text, typed?}               he said or typed it and it is not sent; shown to the person
       {kind: "note", from, agent, platform, outcome: "note"|"none"|"private", text, changed}
                                                    he talked with another agent. For the conversation, and not in his name
       {kind: "switched", id, is_done, text}        the answer to a switch with this id
       {kind: "problem", text}                      shown to the person
       {kind: "moved"}                              another conversation took voice; this ends

It ends when its input is closed. What is said goes nowhere else: no file, no log. Only why each
listening ended is written down; see journal.py.
"""

from collections import deque
from dataclasses import dataclass
import json
import os
from pathlib import Path
import queue
import sys
import threading
import time

import bar
import box
import bridge
import browser
import chime
import connectors
import gesture
import journal
import listen
import pages
import settings
import sound
import talk_key
import talks
import words
import workers


@dataclass(frozen=True)
class Stood:
    """What asked for an answer when he began to speak or type: the Bridge, and the one he was with."""

    bridge: object
    talk: talks.Begun


_UNKNOWN = Stood(None, talks.UNKNOWN)
_KEPT = "keep", "stopped"            # "stopped": by the key, so that nobody tells him that nothing was heard


class Conversation:
    """What a finished sentence, a stop or a message from the mod leads to.

    Whatever he said is sent, or cancelled by him, or waits in the bar, or goes to the chat as a
    notice. It is never dropped without a word.
    """

    def __init__(self, send, there, view, options, clock=time.monotonic, reach=None, wall=time.time):
        self._send, self._bridge, self._view, self._options, self._clock = send, there, view, options, clock
        self._reach = reach               # the other agents; see connectors.Connectors
        self._talks = talks.Talks(view, clock, lambda *said: reach.tell(*said) if reach else None, send, self._give_back, self._open,
                                  options.cache_minutes, wall, self._tell_page, lambda talk: bool(self.pages) and self.pages.is_kept(talk),
                                  lambda: any(purpose != "drop" for purpose, _ in self._purposes))
        self._session = ""
        self._posts = []
        self.control = None
        self._begun = self._typing = None  # what stood in the bar when he began to speak, and to type: a Stood each
        self._kept_from = self._draft_from = _UNKNOWN      # the same for the words that wait, and for what lies in the closed box
        self._purposes = deque()          # of the listenings that ended and whose text is still to come, and what stood there
        self._results = deque()           # texts that wait, because he may still press Space with the key
        self.is_ending = lambda: False    # whether he may: see gesture.Gesture
        self._live, self._unsent_since = "", 0.0
        self.open_file = browser.open_file
        self.pages = None                 # the talks that he reads; see pages.Pages
        self.open_pages = lambda: None    # makes them, or says why not
        self.put_back = lambda text: None  # into the box where he types
        self.add_to_box, self.open_box = lambda text: False, lambda: None
        self._takes_typed = False
        self._names = ()

    def _show(self, **values):
        self._view.change(self._clock(), **values)

    def _beside(self, work):
        """The Bridge, beside everything else: one that hangs must not hold up a stop."""
        self._posts = [thread for thread in self._posts if thread.is_alive()]
        self._posts.append(threading.Thread(target=work, daemon=True))
        self._posts[-1].start()

    def wait(self):
        for thread in self._posts:
            thread.join()

    def told(self, message):
        """A line from the mod."""
        kind, text = message.get("kind"), str(message.get("text", ""))
        if kind == "hello":
            self._session, self._takes_typed = str(message["session_id"]), message.get("typed") is True
            self._talks.at_home(self._session, str(message.get("name") or ""))
        elif kind == "switch":
            if "id" in message:
                self._talks.for_home(str(message.get("to", "")), lambda is_done, text: self._send({"kind": "switched", "id": message["id"], "is_done": is_done, "text": text}))
            else:
                self._talks.switch(str(message.get("to", "")))
        elif kind == "reply":
            self._talks.home(reply=text)
        elif kind in ("status", "question", "warning"):
            self._show(note=text)
        elif kind == "asks":
            self._talks.home_asks(message.get("is_open") is True)
        elif kind == "work":
            self._talks.home_worked(message)
        elif kind == "cache":
            at, lifetime = message.get("at"), message.get("lifetime")
            self._talks.home_cached(None if at is None else float(at) / 1000, None if lifetime is None else float(lifetime))
        elif kind == "waiting":
            self._talks.home(waiting=int(message["count"]))
        elif kind == "undrafted":
            if message.get("typed"):
                self._return_typed(text)
            else:
                self._keep(text, _UNKNOWN)
            self._show(note=str(message.get("why", "")))
        elif kind in ("talk", "part"):
            self._tell_page(message)

    def _tell_page(self, message):
        if not self.pages and message.get("is_asked"):
            self.pages = self.open_pages()       # it could not start before
        if self.pages:
            self.pages.told(message)

    def _open(self, path):
        try:
            self.open_file(path)
        except OSError as error:
            self._show(note=f"The page could not be opened: {error}")

    def read(self):
        """The page of the one he is with, and of nobody else."""
        if not self._talks.read():
            self._send({"kind": "open"})

    def saw(self, control):
        self.control = control
        self._show(control=control)

    # ---- other agents ------------------------------------------------------------------------
    def names(self):
        """Of the agents that are open. The listener asks from its own thread."""
        return self._names

    def heard_from(self, connector, message):
        """A question of one that he is not with is answered at home, like anything else: the agent there passes it on."""
        self._talks.heard(connector, message)
        self._names = self._talks.names()

    def able(self, connector, can):
        self._talks.able(connector, can)

    def hides(self, names):
        self._talks.hide(names)
        self._names = self._talks.names()

    def lost(self, connector):
        self._talks.gone(connector)
        self._names = self._talks.names()

    def _give_back(self, his, why):
        """Words for another agent that did not get in. What he typed goes back into the box, and never becomes spoken."""
        if his.is_spoken:
            self._keep(his.text, _UNKNOWN)
        else:
            self._return_typed(his.text)
        self._show(note=why)

    def _begin(self):
        """He answers what the bar asked when he began."""
        return Stood(self._asked_by(self.control), self._talks.begin())

    def _later(self, stood):
        return Stood(stood.bridge, self._talks.later(stood.talk))

    @staticmethod
    def _asked_by(control):
        """Which question of the Bridge this is, or None: it sets the end of its waiting once for each time it asks."""
        return (control.get("quiet_until") or "asks",) if control and control.get("state") == "checking_with_user" else None

    # ---- a listening -------------------------------------------------------------------------
    def pressed(self):
        self._begun = self._begin()
        self._live = ""
        self._show(listening="pressed", said="", note="")

    def goes_on(self, mode, to_box=False):
        self._show(listening=mode, to_box=to_box)

    def opened(self):
        """The microphone delivers sound: from now on nothing he says is lost."""
        if self._view.listening:
            self._show(is_open=True)

    def ended(self, purpose):
        self._purposes.append((purpose, self._begun or self._begin()))
        self._show(listening=None, is_open=False)

    def live(self, text):
        if text:
            self._live = text
            if self._view.listening:
                self._show(said=text)

    def keep(self):
        """The last listening ended to be sent, and now he stopped."""
        if self._purposes and self._purposes[-1][0] != "drop":
            self._purposes[-1] = "stopped", self._purposes[-1][1]

    def finished(self, result):
        self._results.append(result)
        self._conclude_all()

    def _conclude_all(self):
        while self._results and not self.is_ending():
            self._conclude(self._results.popleft())

    def _conclude(self, result):
        purpose, begun = self._purposes.popleft() if self._purposes else ("send", self._begin())
        if purpose == "drop":
            return
        if isinstance(result, Exception):
            self._keep(getattr(result, "text", ""), begun)
            self.problem(str(result))
            return
        if result.has_cancel:
            self._show(unsent="")
            self._talks.cancel()
        if result.dropped:
            self._tell_unsent(result.dropped)
        if result.text and purpose in _KEPT:
            self._keep(result.text, begun)
        elif result.text and purpose == "send" and self._decides(result.text, begun):
            pass                                   # words that wait are no part of a yes, and go on waiting
        elif result.text and result.stop:
            self._deliver(result.text, purpose, begun)    # what waits is older than the stop, and goes on waiting
        elif result.text:
            text = f"{self._view.unsent} {result.text}".strip()
            self._show(unsent="")
            self._deliver(text, purpose, begun)
        elif result.is_cancelled:
            self._show(said="Cancelled. Nothing was sent.")
        elif not result.stop and purpose != "stopped":
            self._show(said="I heard nothing.")

    def _decides(self, text, begun):
        """Whether it answered what an agent or the bar asked. The Bridge's question comes first; `_deliver` has it."""
        return not (begun.bridge and words.yes_or_no(text) is not None) and self._talks.decides(text, begun.talk)

    def _deliver(self, text, purpose, begun):
        """Into the box at the bar, to the one he is with, or to the Bridge when it answers the bar's question."""
        if purpose == "edit":
            self._write(text, begun)
            return
        self._show(said=text)
        answer = words.yes_or_no(text) if begun.bridge else None
        if answer is None:
            if not self._talks.takes(text, True, begun.talk):
                self._talks.said(text)
                self._send({"kind": "heard", "text": text, "session_id": self._session})
        else:
            self._beside(lambda: self._answer_bridge(begun.bridge, answer))

    def _answer_bridge(self, asked, answer):
        """Looks once more, because what the bar shows can be half a second old and the Bridge takes any answer."""
        if self._asked_by(self._bridge.control()) == asked:
            self._bridge.send("takeover" if answer else "resume")
        else:
            self._show(said="That question is no longer open, so nothing was done.")

    # ---- what he types -------------------------------------------------------------------------
    def writes(self, is_open, text=""):
        """The box opened, or closed with this text in it."""
        if is_open:
            self._typing = self._later(self._draft_from) if self._view.has_draft else self._begin()
        else:
            self._typing, self._draft_from = None, self._typing or _UNKNOWN
        self._show(is_writing=is_open, has_draft=bool(text.strip()))

    def _write(self, text, begun):
        """What he said with Shift: he changes it in the box and sends it there. Together with older words it counts from when those were
        begun, so that a yes never answers a question that came later."""
        if not self.add_to_box(text) and not self._typing:
            self._draft_from = begun
        self._show(said="", has_draft=True)
        if not self._typing:
            self.open_box()

    def typed(self, text):
        """A command only when it is all he typed. Words he spoke and did not send go on waiting, except after "cancel"."""
        begun = self._typing or self._begin()
        command, wish = words.command(text), words.talk_command(text)
        if command == "cancel":
            self._talks.cancel()
            self._show(unsent="", said="Cancelled. Nothing was sent.", note="")
        elif command:
            self.stopped(command)
        elif wish is not None:
            self._show(note="")
            self._talks.switch(wish)
        elif self._talks.decides(text, begun.talk, is_spoken=False) or self._talks.takes(text, False, begun.talk):
            pass
        elif not self._takes_typed:
            self._return_typed(text)
            self._show(note="Not sent: this window still runs the older voice mod. Reload it, then switch voice on again.")
        else:
            self._show(note="")
            self._talks.said(text)
            self._send({"kind": "typed", "text": text, "session_id": self._session})

    def _return_typed(self, text):
        self.put_back(text)
        self._draft_from = _UNKNOWN
        self._typing = self._typing and self._later(_UNKNOWN)
        self._show(has_draft=True)

    # ---- words that are not sent ---------------------------------------------------------------
    def _keep(self, text, begun):
        if text:
            self._kept_from = _UNKNOWN if self._view.unsent else begun      # several pieces together are no answer
            self._unsent_since = self._clock()
            self._show(unsent=f"{self._view.unsent} {text}".strip(), said="")

    def has_unsent(self):
        return bool(self._view.unsent) or bool(self._purposes and self._purposes[-1][0] in _KEPT)

    def send_unsent(self, to_box=False):
        purpose = "edit" if to_box else "send"
        for number in range(len(self._purposes) - 1, -1, -1):
            if self._purposes[number][0] in _KEPT:  # its text is still to come
                self._purposes[number] = purpose, self._later(self._purposes[number][1])
                return
        text = self._view.unsent
        self._show(unsent="")
        begun = self._later(self._kept_from)
        if text and not (purpose == "send" and self._decides(text, begun)):
            self._deliver(text, purpose, begun)

    def _tell_unsent(self, text):
        self._send({"kind": "unsent", "text": text})

    def tick(self):
        """Old words must not go out by a tap that was meant to begin something new."""
        self._talks.tick()
        self._conclude_all()
        if self._view.listening or self._purposes:
            self._unsent_since = self._clock() if self._view.unsent else 0.0
        elif self._view.unsent and self._clock() - self._unsent_since > self._options.unsent_seconds:
            self._tell_unsent(self._view.unsent)
            self._show(unsent="", note="What you had not sent is in the chat now.")

    def leave(self, draft=""):
        """Voice ends. `draft` is what he typed and did not send."""
        if self._results:
            self._purposes = deque(("drop" if purpose == "drop" else "keep", begun) for purpose, begun in self._purposes)
            while self._results:
                self._conclude(self._results.popleft())
        is_open = self._view.listening or any(purpose != "drop" for purpose, _ in self._purposes)
        text = f"{self._view.unsent} {self._live if is_open else ''}".strip()
        self._purposes.clear()
        self._show(unsent="", listening=None, is_open=False)
        if text:
            self._tell_unsent(text)
        for his in self._talks.end():
            self._send({"kind": "unsent", "text": his.text, **({} if his.is_spoken else {"typed": True})})
        if draft.strip():
            self._send({"kind": "unsent", "text": draft.strip(), "typed": True})

    # ---- stop and problems ---------------------------------------------------------------------
    def stopped(self, scope):
        """The reply of the one he is with stops at once, or everything. The Bridge is stopped for "everything", and
        for a plain stop when a task has the PC reserved or nobody can say."""
        away = self._talks.away if scope == "reply" else None
        if away:
            self._talks.stops()
        else:
            self._send({"kind": "stop", "scope": scope, "session_id": self._session})
        self._show(note="Stopped everything." if scope == "everything" else "Stopped.")

        def stop_bridge():
            if scope == "everything" or bridge.may_be_reserved(self._bridge.control()):
                self._bridge.send("stop")

        def stop_agents():
            is_done, why = self._reach.stop_one(*away) if away else self._reach.stop_all()
            if not is_done:
                self._show(note=f"{'It did not stop.' if away else 'Stopped, but not every agent answered.'} {why}".strip())
        self._beside(stop_bridge)
        if self._reach and (away or scope == "everything"):
            self._beside(stop_agents)

    def stop_pressed(self):
        """By the key, without a word."""
        self._show(note="")          # a "Stopped." that still stands there would be no change, and the bar would stay small
        self.stopped("reply")

    def problem(self, text):
        self._show(**{"note" if self._view.unsent else "said": f"Voice has a problem: {text}"})
        self._send({"kind": "problem", "text": text})


class Program:
    """Connects the parts. Only `run` touches Windows, the microphone and the engine."""

    def __init__(self, options, output):
        self._options, self._output, self._writing = options, output, threading.Lock()
        self._work = queue.SimpleQueue()     # for the main thread, which owns the window
        self._recording = None
        self._next_draw = self._began = 0.0
        self._journal = journal.Journal(options.journal_file)

    def send(self, message):
        with self._writing:
            try:
                self._output.write(json.dumps(message, ensure_ascii=False) + "\n")
                self._output.flush()
            except (OSError, ValueError):
                self._work.put(self.quit)

    def quit(self):
        self._is_over = True

    def _open_pages(self):
        """The page for reading. Voice goes on without it."""
        def warn(text):
            self._conversation.told({"kind": "warning", "text": text})
        try:
            return pages.Pages(pages.folder(), self.on_main(warn))
        except Exception as error:
            warn(f"The page for reading could not start: {error}. Voice works without it; Ctrl with the talk key tries again.")
            return None

    def on_main(self, action):
        return lambda *values: self._work.put(lambda: action(*values))

    # ---- one listening, on the main thread: what a Gesture asks for ----------------------------
    def start(self):
        self._listener.press()
        self._conversation.pressed()
        self._is_open, self._began = False, time.monotonic()
        self._recording = sound.Recording(self._hear, self.on_main(self._microphone_failed))

    def _note_end(self, purpose, why):
        self._journal.ended(why, purpose, time.monotonic() - self._began, self._listener.since_voice())

    def end(self, purpose, why):
        self._note_end(purpose, why)
        recording, self._recording = self._recording, None
        recording.stop()
        if why in gesture.NOT_HIS and self._options.end_sound:
            chime.play()  # after the microphone has closed
        self._conversation.ended("stopped" if why == gesture.STOP else purpose)
        self._listener.write(purpose == "edit")
        self._listener.release(is_wanted=purpose != "drop")

    def keep(self):
        self._note_end("keep", gesture.STOP)
        self._conversation.keep()

    def silence(self):
        return self._listener.silence()

    def _stop(self):
        self._gesture.stop()
        self._conversation.stop_pressed()

    def _microphone_failed(self, error):
        self._gesture.fail(gesture.MICROPHONE)
        self._conversation.problem(str(error))

    def _hear(self, data):
        self._listener.hear(data)
        if not self._is_open:
            self._is_open = True
            self.on_main(self._conversation.opened)()

    # ---- the box where he types ----------------------------------------------------------------
    def _write(self):
        """Its key opens it, and closes it again."""
        if self._box.is_open:
            self._box.dismiss()
        else:
            self._open_box()

    def _open_box(self):
        self._conversation.writes(True)
        self._window.draw()              # the box stands below what the bar shows now
        if not self._box.open(self._window.below()):
            self._conversation.told({"kind": "warning", "text": "Windows did not let the text box come to the front. Press its key to open it."})

    # ---- other threads -----------------------------------------------------------------------
    def _read(self, lines):
        for line in lines:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict):
                self._work.put(lambda message=message: self._conversation.told(message))
        self._work.put(self.quit)

    def _own(self, only_one, taken):
        try:
            only_one.take()
        except OSError as error:
            taken.put(error)
            return
        taken.put(None)
        while not only_one.is_asked(1):
            if self._is_over:
                break
        else:
            self.send({"kind": "moved"})
            self._work.put(self.quit)
        self._ended.wait(5)
        only_one.leave()

    def _load(self, engine):
        try:
            engine.start()
            self.send({"kind": "ready"})
        except listen.Cancelled:
            pass
        except Exception as error:
            self.on_main(self._conversation.problem)(str(error))

    def run(self, lines):
        import engine as speech_engine
        import windows
        self._is_over, self._ended = False, threading.Event()
        there = bridge.Bridge(self._options.bridge_url)
        code = talk_key.code_of(self._options.talk_key)
        taken = queue.SimpleQueue()
        owner = threading.Thread(target=self._own, args=(windows.OnlyOne(os.environ.get("JORO_VOICE_NAME", "joro-voice")), taken), daemon=True)
        owner.start()
        refused = taken.get()
        if refused:
            raise refused
        self._view = view = bar.View(self._options.idle_seconds, f"Ctrl + {talk_key.spoken_name(self._options.talk_key)}", self._options.reply_seconds,
                        f"Alt + {talk_key.spoken_name(self._options.talk_key)}")
        others = connectors.Connectors({workers.NAME: workers.Workers()}, self.on_main(lambda *said: self._conversation.heard_from(*said)),
                                       self.on_main(lambda *ready: self._conversation.able(*ready)),
                                       self.on_main(lambda names: self._conversation.hides(names)), self.on_main(lambda name: self._conversation.lost(name)),
                                       lambda text: self.send({"kind": "problem", "text": text}))
        self._conversation = Conversation(self.send, there, view, self._options, reach=others)
        self._gesture = gesture.Gesture(self, self._options, self._conversation.has_unsent, self._conversation.send_unsent)
        self._conversation.is_ending = lambda: self._gesture.is_ending
        engine = speech_engine.Engine(self._options.engine_folder, self._options.engine_model)
        names = words.WordFile(self._options.words_file)
        self._listener = listen.Listener(engine, lambda: names.read().with_names(self._conversation.names()), self.on_main(self._conversation.live),
                                         self._conversation.stopped, self.on_main(self._conversation.finished),
                                         self.on_main(lambda: self._gesture.fail(gesture.ENGINE)))
        rule = talk_key.KeyRule(code, self.on_main(self._gesture.down), self.on_main(self._gesture.up),
                                self.on_main(self._conversation.read), is_down=windows.is_down,
                                on_shift=self.on_main(self._gesture.shift), on_write=self.on_main(self._write),
                                on_stop=self.on_main(self._stop))
        key = talk_key.Listener(rule)
        watch = self._window = self._box = None
        try:
            self._window = bar.Window(view, time.monotonic, self._options.monitor)
            self._box = box.Box(self._conversation.typed, lambda: self._conversation.writes(False, self._box.text))
            self._conversation.put_back, self._conversation.add_to_box, self._conversation.open_box = self._box.put_back, self._box.add, self._open_box
            watch = bridge.Watch(there, self.on_main(self._conversation.saw))
            others.start()
            self._conversation.open_pages = self._open_pages
            self._conversation.pages = self._open_pages()
            threading.Thread(target=self._read, args=(lines,), name="input", daemon=True).start()
            threading.Thread(target=self._load, args=(engine,), name="load", daemon=True).start()
            key.start()  # before the light is looked at: from here on no hand can change it
            if code == talk_key.CAPS_LOCK and not talk_key.switch_capitals_off(windows.are_capitals_on, windows.send_key):
                self._conversation.told({"kind": "warning", "text": "Capitals are still on. Switch voice off, press Caps Lock, and switch it on."})
            while not self._is_over:
                self._turn()
                time.sleep(0.005 if self._box.is_open else 0.02)
        finally:
            self._is_over = True
            if self._recording:
                self._note_end("keep", "voice ended")
            others.close()
            if self._conversation.pages:
                self._conversation.pages.close()
            if self._box:
                self._box.dismiss()
            self._conversation.leave(self._box.text if self._box else "")
            if self._box:
                self._box.close()
            if self._window:
                self._window.close()
            if key.is_running:
                end = time.monotonic() + 1.5
                while (rule.is_held or rule.has_space) and time.monotonic() < end:
                    time.sleep(0.02)  # a key let go only now would reach an app, and switch capitals or write blanks
                key.stop()
            if self._recording:
                self._recording.stop()
            if watch:
                watch.stop()
            others.wait()
            engine.close()
            self._listener.close()
            self._ended.set()
            owner.join(3)

    def _turn(self):
        """What other threads asked for. Draws after that, and four times a second for the rest."""
        is_news = False
        while not self._is_over:
            try:
                action = self._work.get_nowait()
            except queue.Empty:
                break
            action()
            is_news = True
        if self._is_over:
            return
        now = time.monotonic()
        warning = self._gesture.tick(now)
        if self._gesture.mode:
            self._conversation.goes_on(self._gesture.mode, self._gesture.to_box)
            self._listener.write(self._gesture.to_box)
        self._conversation.tick()
        if warning:
            self._conversation.told({"kind": "warning", "text": warning})
        if self._box.is_open:
            self._box.turn(self._window.below())
        if is_news or warning or now >= self._next_draw:
            self._window.draw()
            self._next_draw = now + self._view.pace(now)


def main():
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", newline="\n")
    program = None
    try:
        config = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "config.json"
        program = Program(settings.load(config), sys.stdout)
        program.run(sys.stdin)
    except Exception as error:  # the mod shows it; without this it would only see that we ended
        text = f"{type(error).__name__}: {error}" if not isinstance(error, (OSError, ValueError)) else str(error)
        sys.stdout.write(json.dumps({"kind": "problem", "text": text}, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        os._exit(1)
    os._exit(0)  # a thread that still waits for the engine or the input must not keep us


if __name__ == "__main__":
    main()

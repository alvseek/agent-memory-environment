"""Whom he is with, and what goes back and forth there: at home, or with an agent that a connector offers.

Every talk has its own reply, status and waiting words, so switching only changes which one the bar shows. Words go to
nobody but the one he was with when he began them. The messages are those of tests/joro_voice/agent-connector.yaml.
"""

from dataclasses import dataclass, field
import itertools
from pathlib import Path

import agents
import progress
import words

AT_HOME = (agents.HOME, "")
JOINED_IN = 5.0          # seconds
UNANSWERED = 2.0         # until words that a connector says nothing about are shown as not there yet
MOST_CHOICES = 9
PAGES = {".md", ".html"}
_TASK_MOST = 16

HOW = "Write /talk --switch claude, then an id or a name. /talk --switch home brings you back"


@dataclass(frozen=True)
class Words:
    text: str
    is_spoken: bool

    def and_then(self, more):
        return Words(f"{self.text}{' ' if more.is_spoken else chr(10)}{more.text}", self.is_spoken or more.is_spoken)


@dataclass
class Talk:
    work: progress.Progress = field(default_factory=progress.Progress)
    reply: str = ""
    said: str = ""
    waiting: int = 0             # counted by the mod; for others see Talks


@dataclass(frozen=True)
class Begun:
    """What stood in the bar when he began to speak or type. Only that can be answered by it."""

    to: tuple
    question: str | None = None  # of the agent he is with
    choices: tuple = ()
    held: object = None


@dataclass(frozen=True)
class Held:
    """Words for an agent that is not at rest. He decides."""

    words: Words
    line: str


def held_line(who, state, task):
    """What the bar asks him then. One line, like every status."""
    if state == "asking":
        return f"{who} asks you first. Yes, no, or interrupt"
    task = " ".join(task.split())
    doing = f"works on {task if len(task) <= _TASK_MOST else task[:_TASK_MOST - 1] + '…'}" if task else "is at work"
    return f"{who} {doing}. Say wait or interrupt"


class Talks:
    """Belongs to the main thread, but for `away`.

    `tell(connector, message)` reaches a connector. `give_back(words, why)` gets words that did not get in, and
    `open_page(path)` a page to show.
    """

    def __init__(self, view, clock, tell, give_back, open_page):
        self._view, self._clock, self._tell, self._give_back, self._open = view, clock, tell, give_back, open_page
        self._agents = agents.Agents()
        self._talks = {AT_HOME: Talk()}
        self._key = AT_HOME
        self._can_talk = set()                   # connectors
        self._joining = None                     # the agent, and until when it has to answer
        self._choices, self._held = (), None
        self._out = {}                           # id: whom these words are for, the words, since when, whether they wait there
        self._numbers = itertools.count(1)
        self._has_news = False
        view.work = self._talks[AT_HOME].work

    # ---- what the bar shows ------------------------------------------------------------------
    @property
    def away(self):
        """The agent he is with, as connector and id, or None at home."""
        key = self._key
        return None if key == AT_HOME else key

    def _show(self, **more):
        talk, agent = self._talks[self._key], self._agents.get(self._key)
        is_away, now = self._key != AT_HOME, self._clock()
        there = [out for out in self._out.values() if out[0] == self._key and (out[3] or now - out[2] > UNANSWERED)]
        self._view.work = talk.work
        self._view.change(now, agent=agent.name or (agent.title if is_away else ""), is_away=is_away, who=talk.work.who,
                          question=self._agents.question(self._key), choices=tuple(self._line_of(*each) for each in enumerate(self._choices, 1)),
                          held=self._held.line if self._held else "", waiting=len(there) if is_away else talk.waiting,
                          news=f"{self._agents.home.name or 'Your conversation'} has a new reply" if self._has_news else "",
                          **{"reply": talk.reply, **more})

    @staticmethod
    def _line_of(number, agent):
        return f"{number}   {agent.id[:4]}   " + ", ".join(each for each in (agent.name, agent.task) if each)

    def note(self, text):
        self._show(note=text)

    # ---- home --------------------------------------------------------------------------------
    def at_home(self, session, name):
        self._agents.at_home(session, name)
        self._show()

    def home(self, **values):
        """Its reply, or how many words wait there."""
        talk = self._talks[AT_HOME]
        for name, value in values.items():
            setattr(talk, name, value)
        self._has_news = self._has_news or self._key != AT_HOME and "reply" in values
        self._show()

    def home_worked(self, message):
        self._worked(AT_HOME, message)

    def _worked(self, key, message):
        if key == self._key:
            self._view.worked(self._clock(), message)
        elif key in self._talks:
            self._talks[key].work.told(self._clock(), message)

    # ---- connectors --------------------------------------------------------------------------
    def able(self, connector, can):
        """What a connector that is ready can do."""
        (self._can_talk.add if "talk" in can else self._can_talk.discard)(connector)

    def hide(self, connectors):
        self._agents.hide(connectors)
        self._show()

    def gone(self, connector):
        self._can_talk.discard(connector)
        self._agents.gone(connector)
        self._after_agents()

    def heard(self, connector, message):
        kind, agent = message.get("kind"), message.get("agent")
        if kind in ("here", "question"):
            self._agents.heard(connector, message)
            self._after_agents()
            return
        key = (connector, agent)
        if kind in ("busy", "waiting", "arrived", "returned"):
            self._heard_of_words(kind, message)
        elif kind == "refused":
            if message.get("to") == "join" and self._joining and self._joining[0] == key:
                self._joining = None
            self.note(str(message.get("why", "")))
        elif kind == "joined" and self._joining and self._joining[0] == key:
            self._arrive(key)
        elif key != self._key or key == AT_HOME:
            return               # he is not with it any more
        elif kind == "left":
            self._go_home(str(message.get("why", "")))
        elif kind == "reply" and isinstance(message.get("text"), str):
            self._talks[key].reply = message["text"]
            self._show()
        elif kind == "work":
            self._worked(key, message)
            if not self._talks[key].work.is_running and self._held:
                self._say(self._take_held(), "ask")      # its turn is over, so there is nothing left to choose
        elif kind == "page_ready":
            path = Path(str(message.get("path", "")))
            if path.suffix.lower() in PAGES and path.is_absolute():
                self._open(str(path))
            else:
                self.note("The page could not be opened: it is no page")

    def _after_agents(self):
        """An agent may have closed that he is with, that he is about to join, or that is on the list."""
        self._choices = tuple(each for each in self._choices if self._agents.get(each.key))
        if self._joining and not self._agents.get(self._joining[0]):
            self._joining = None
            self.note("That agent has just closed.")
        if self._key != AT_HOME and not self._agents.get(self._key):
            self._go_home(f"{self._talks[self._key].work.who} has closed.")
        self._show()

    # ---- switching ---------------------------------------------------------------------------
    def switch(self, to):
        """What stands after /talk --switch."""
        platform, _, who = " ".join(to.split()).partition(" ")
        if to.strip().casefold() in {"home", self._agents.home.name.casefold()} - {""}:
            if self._key == AT_HOME:
                self.note("You are at home already.")
            else:
                self._tell_leave()
                self._go_home("")
            return
        there = [agent for agent in self._agents.all()[1:] if agent.platform == platform.casefold()]
        found = [agent for agent in there if not who or agent.is_called(who)]
        self._choices = ()
        if not platform or not there and not who:
            self.note(HOW)
        elif not found:
            self.note(f"No open agent of {platform} is called {who}." if who else f"No agent of {platform} is open.")
        elif len(found) == 1:
            self._join(found[0])
        else:
            self._choices = tuple(found[:MOST_CHOICES])
            self.note(f"The first {MOST_CHOICES} of {len(found)}." if len(found) > MOST_CHOICES else "")

    def _join(self, agent):
        self._choices = ()
        if agent.key == self._key:
            self.note(f"You are with {agent.title} already.")
        elif agent.connector not in self._can_talk:
            self.note(f"{agent.title} is open, but it cannot be reached from here.")
        else:
            if self._key != AT_HOME:
                self._tell_leave()
                self._go_home("")
            self._joining = agent.key, self._clock() + JOINED_IN
            self._tell(agent.connector, {"kind": "join", "agent": agent.id})
            self._show()

    def _arrive(self, key):
        self._joining, self._key = None, key
        self._talks[key] = Talk(progress.Progress(progress.short(self._agents.get(key).title, progress.WHO_MOST), is_home=False))
        self._show(said="", note="")

    def _tell_leave(self):
        self._tell(self._key[0], {"kind": "leave", "agent": self._key[1], "note": False})

    def _go_home(self, why):
        """What was on its way there and is not known to have arrived comes back to him, unless the connector still says so itself."""
        left, held = self._key, self._held
        self._key, self._held, self._has_news = AT_HOME, None, False
        self._talks.pop(left, None)
        self._show(said=self._talks[AT_HOME].said, note=why)
        if held:
            self._give_back(held.words, why or "These words were not sent.")
        if not self._agents.get(left):
            for number in [number for number, out in self._out.items() if out[0] == left]:
                self._give_back(self._out.pop(number)[1], f"{why} It did not say whether it got these words.".strip())

    # ---- his words ---------------------------------------------------------------------------
    def begin(self):
        """He begins to speak or type."""
        return Begun(self._key, self._agents.asks_him(self._key), self._choices, self._held)

    def said(self, text):
        self._talks[self._key].said = text
        self._show(said=text)

    def cancel(self):
        self._choices, self._held = (), None
        self._show()

    def decides(self, text, begun):
        """Whether this was the answer to something that the bar asked. A longer sentence never is."""
        if begun.choices and begun.choices == self._choices:
            number = words.number(text)
            if number is not None and number <= len(self._choices):
                self._join(self._choices[number - 1])
                return True
            self._choices = ()
            self._show()
        if begun.held and begun.held is self._held:
            when = words.choice(text)
            if when:
                self._say(self._take_held(), when)
                return True
        verdict = words.verdict(text)
        if verdict is None or begun.to != self._key:
            return False
        now = self._agents.asks_him(self._key)
        if begun.question is None and now is None:
            return False
        if now is None or now != begun.question:
            self.note("That question is no longer open, so nothing was done." if begun.question else "This question came while you answered. Say it again.")
            return True
        self.said(text)
        self._tell(self._key[0], {"kind": "answer", "agent": self._key[1], "question": now, "allow": verdict})
        return True

    def takes(self, text, is_spoken, begun):
        """Whether these words were for another agent than home, or cannot go where they were meant to."""
        spoken = Words(text, is_spoken)
        if begun.to != self._key or self._joining:
            self._give_back(spoken, "You were switched meanwhile, so these words were not sent.")
            return True
        if self._key == AT_HOME:
            return False
        self.said(text)
        self._say(self._take_held().and_then(spoken) if self._held else spoken, "ask")
        return True

    def _take_held(self):
        held, self._held = self._held, None
        return held.words

    def _say(self, his, when):
        number = str(next(self._numbers))
        self._out[number] = self._key, his, self._clock(), False
        self._tell(self._key[0], {"kind": "say", "agent": self._key[1], "id": number, "text": his.text, "spoken": his.is_spoken, "when": when})
        self._show()

    def _heard_of_words(self, kind, message):
        out = self._out.pop(message.get("id"), None)
        if out is None:
            return
        key, his, since, _ = out
        if kind == "waiting":
            self._out[message["id"]] = key, his, since, True
        elif kind == "returned" or kind == "busy" and key != self._key:
            self._give_back(his, str(message.get("why") or "These words were not sent."))
        elif kind == "busy":
            line = held_line(self._talks[key].work.who, message.get("state"), str(message.get("task", "")))
            self._held = Held(self._held.words.and_then(his) if self._held else his, line)
        self._show()

    # ---- the rest ----------------------------------------------------------------------------
    def read(self):
        """Whether the page is that of another agent, which was asked for it."""
        if self._key == AT_HOME:
            return False
        self._tell(self._key[0], {"kind": "page", "agent": self._key[1]})
        return True

    def tick(self):
        now = self._clock()
        if self._joining and now > self._joining[1]:
            (connector, agent), self._joining = self._joining[0], None
            self._tell(connector, {"kind": "leave", "agent": agent, "note": False})
            self.note("That agent did not answer. You are where you were.")
        if any(not out[3] and UNANSWERED < now - out[2] < 2 * UNANSWERED for out in self._out.values()):
            self._show()

    def end(self):
        """Voice ends: his words that are not known to have arrived."""
        found = [*([self._held.words] if self._held else []), *(out[1] for out in self._out.values())]
        self._held, self._out = None, {}
        return found

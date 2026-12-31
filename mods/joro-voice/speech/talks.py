"""Whom he is with, and what goes back and forth there: at home, or with an agent that a connector offers.

Every talk has its own reply, status and waiting words, so switching only changes which one the bar shows. Words go to
nobody but the one he was with when he began them. The messages are those of tests/joro_voice/agent-connector.yaml.
"""

from dataclasses import dataclass, field, replace
import itertools
from pathlib import Path
import time

import agents
import cache
import progress
import said
import words

AT_HOME = (agents.HOME, "")
JOINED_IN = 5.0          # seconds
HISTORY_IN = 10.0        # until a talk that does not come is given up
RETURNED_IN = 10.0       # after he left: a connector tells at once what became of his words
UNANSWERED = 2.0         # until words that a connector says nothing about are shown as not there yet
MOST_CHOICES = 9
NOTE_IN = 150.0          # until a note that does not come is given up; not while the agent is at work
PAGES = {".md", ".html"}
_TASK_MOST = 16

HOW = "Write /talk --switch claude, then an id or a name. /talk --switch home brings you back"
MOST_NAMED = 6
LAST_MOST = 120          # signs of the last thing that an agent said, after it brought him home


@dataclass(frozen=True)
class Words:
    text: str
    is_spoken: bool

    def and_then(self, more):
        return Words(f"{self.text}{' ' if more.is_spoken else chr(10)}{more.text}", self.is_spoken or more.is_spoken)


@dataclass
class Talk:
    agent: agents.Agent | None = None
    work: progress.Progress = field(default_factory=progress.Progress)
    reply: str = ""
    replies: int = 0             # two with the same text are two
    said: str = ""
    waiting: int = 0             # counted by the mod; for others see Talks
    has_talked: bool = False     # he said or decided something there, so home has to know
    is_private: bool = False
    has_replied: bool = False    # in the turn that runs
    prompt_cache: cache.Cache | None = None  # None: when its last request went out is not known
    asked: float | None = None   # when the newest request of this turn went out, if that was told
    is_cache_told: bool = False  # by the connector itself, so nothing is concluded from its work
    has_nothing: bool = False    # he said that there is nothing to report
    reading: object = None       # what was said here, for the page; see said.Said
    reads_since: float | None = None     # he pressed the key, and the talk has not come yet


@dataclass(frozen=True)
class Begun:
    """What stood in the bar when he began to speak or type. Only that can be answered by it, however late the words are sent."""

    to: tuple | None
    question: tuple | None = None  # of the agent he is with
    has_seen: bool = False       # all of it, so that a yes counts
    choices: tuple = ()
    held: object = None
    stood: object = None         # all that a yes or no could mean there
    is_late: bool = False        # the words had to wait, and go out by another tap


UNKNOWN = Begun(None)            # nobody knows any more when these words were begun, so they answer nothing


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

    `tell(connector, message)` reaches a connector, and `tell_home(message)` the conversation at home. `give_back(words, why)` gets words that did not get in, and
    `open_page(path)` a page to show. `lifetimes` are the minutes that a prompt cache lives, by platform.
    `tell_page(message)` tells the page for reading what pages.py describes, and `is_kept(id)` whether he has read this talk there before.
    `is_still_heard()`: he has finished speaking, and his words are not written down yet.
    """

    def __init__(self, view, clock, tell, tell_home, give_back, open_page, lifetimes=None, wall=time.time, tell_page=lambda message: None,
                 is_kept=lambda talk: False, is_still_heard=lambda: False):
        self._is_still_heard = is_still_heard
        self._lifetimes, self._wall, self._tell_page, self._is_kept = lifetimes or {}, wall, tell_page, is_kept
        self._view, self._clock, self._tell, self._tell_home, self._give_back, self._open = view, clock, tell, tell_home, give_back, open_page
        self._agents = agents.Agents()
        self._talks = {AT_HOME: Talk()}
        self._key = AT_HOME
        self._can = {}                           # connector: what it can do
        self._joining = None                     # the agent, and until when it has to answer
        self._asked_by_home = None               # what tells the agent at home how its wish to switch him ended
        self._choices, self._held = (), None
        self._out = {}                           # id: whom these words are for, the words, since when, whether they wait there
        self._numbers = itertools.count(1)
        self._notes = {}                         # id: the agent that writes one, and until when
        self._has_news = self._asks_at_home = False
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
                          cache=self._cache(talk, agent), is_private=talk.is_private, **self._question(), choices=tuple(self._line_of(*each) for each in enumerate(self._choices, 1)),
                          held=self._held.line if self._held else "", waiting=len(there) if is_away else talk.waiting,
                          news=f"{self._home_name()} {'asks you something' if self._asks_at_home else 'has a new reply'}"
                          if is_away and (self._asks_at_home or self._has_news) else "",
                          **{"reply": talk.reply, **more})

    def _cache(self, talk, agent):
        """A lifetime that was told goes before the one that is usual for the platform."""
        usual = self._lifetimes.get(agent.platform)
        return replace(talk.prompt_cache, lifetime=usual * 60) if talk.prompt_cache and talk.prompt_cache.lifetime is None and usual else talk.prompt_cache

    def _home_name(self):
        return self._agents.home.name or "Your conversation"

    def _question(self):
        """The question as the bar shows it, and what stands there when the screen is too small for it."""
        asked = self._agents.question(self._key)
        if not asked:
            return {"question": "", "instead": ""}
        too_long = f"{asked.who} asks something that is too long for the bar."
        if not asked.is_his:
            return {"question": f"{asked.who} asks: {asked.text}", "instead": f"{too_long} Read it in the chat before you agree"}
        only_no = f"Read it with {self._view.read_key}. Here only no counts. For a yes, go back to {self._agents.home.name or 'your conversation'}"
        end = "yes or no?" if asked.is_whole else f"this is not all of it. {only_no}"
        return {"question": f"{asked.who} asks: {asked.text} · {end}", "instead": f"{too_long} {only_no}"}

    @staticmethod
    def _line_of(number, agent):
        return f"{number}   {agent.id[:4]}   " + ", ".join(each for each in (agent.name, agent.task) if each)

    def note(self, text):
        self._show(note=text)

    # ---- home --------------------------------------------------------------------------------
    def at_home(self, session, name):
        if session != self._agents.home.id:
            self._talks[AT_HOME].prompt_cache = None        # /clear began another conversation
        self._agents.at_home(session, name)
        self._show()

    def home_cached(self, at, lifetime):
        """When its last request went out, in seconds of the wall clock. The mod knows it from the client."""
        self._talks[AT_HOME].prompt_cache = cache.Cache(at, lifetime) if at is not None else None
        self._show()

    def home(self, **values):
        """Its reply, or how many words wait there."""
        talk = self._talks[AT_HOME]
        for name, value in values.items():
            setattr(talk, name, value)
        talk.has_replied = talk.has_replied or "reply" in values
        talk.replies += "reply" in values
        self._show()

    def home_worked(self, message):
        """News is a turn that has ended with a reply, and not each sentence between two tools."""
        talk, now = self._talks[AT_HOME], message.get("now")
        self._worked(AT_HOME, message)
        if now == "began":
            talk.has_replied = False
        elif now == "answer" and talk.has_replied and self._key != AT_HOME:
            self._has_news = True
            self._show()

    def home_asks(self, is_open):
        self._asks_at_home = is_open
        self._show()

    def _worked(self, key, message):
        if key == self._key:
            self._view.worked(self._clock(), message)
        elif key in self._talks:
            self._talks[key].work.told(self._clock(), message)

    def _requested(self, talk, now):
        """A connector tells no time, but each request as it goes out, if it knows. One that nothing answered has renewed nothing.
        One that was answered and not told makes the older time wrong, so then nobody knows it."""
        if talk.is_cache_told:
            return
        if now in ("began", "asked"):
            talk.asked = self._wall() if now == "asked" else None
        elif now in ("thinks", "writes", "wants", "tool", "answer", "refusal"):
            talk.prompt_cache = cache.Cache(talk.asked) if talk.asked is not None else None

    # ---- connectors --------------------------------------------------------------------------
    def able(self, connector, can):
        """What a connector that is ready can do."""
        self._can[connector] = can

    def hide(self, connectors):
        self._agents.hide(connectors)
        self._show()

    def gone(self, connector):
        self._can.pop(connector, None)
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
        elif kind == "note":
            self._heard_note(key, message)
        elif kind == "refused":
            if message.get("to") == "history":
                self._no_history(key, message)
                return
            if message.get("to") == "join" and self._joining and self._joining[0] == key:
                self._joining = None
                self._tell_who_asked(False, f"It was refused: {message.get('why', '')}")
            self.note(str(message.get("why", "")))
        elif kind == "joined" and self._joining and self._joining[0] == key:
            self._arrive(key)
        elif key != self._key or key == AT_HOME:
            return               # he is not with it any more
        elif kind == "left":
            self._go_home(str(message.get("why", "")))
        elif kind == "reply" and isinstance(message.get("text"), str):
            self._talks[key].reply = message["text"]
            self._talks[key].replies += 1
            self._show()
        elif kind == "work":
            self._requested(self._talks[key], message.get("now"))
            self._worked(key, message)
            self._show()
            if not self._talks[key].work.is_running and self._held:
                self._say(self._take_held(), "ask")      # its turn is over, so there is nothing left to choose
        elif kind == "cache":
            self._heard_cache(self._talks[key], message)
        elif kind in ("said", "history_ready"):
            self._heard_said(self._talks[key], message)
        elif kind == "go_home":
            self._brought_home(self._talks[key], message)
        elif kind == "page_ready":
            path = Path(str(message.get("path", "")))
            if path.suffix.lower() in PAGES and path.is_absolute():
                self._open(str(path))
            else:
                self.note("The page could not be opened: it is no page")

    def _heard_cache(self, talk, message):
        at, lifetime = (value if isinstance(value, (int, float)) else None for value in (message.get("at"), message.get("lifetime")))
        if at is not None:
            talk.prompt_cache, talk.is_cache_told = cache.Cache(at / 1000, lifetime), True
            self._show()

    # ---- the page of a talk ------------------------------------------------------------------
    def _heard_said(self, talk, message):
        reading = talk.reading
        if not reading:
            return
        if message["kind"] == "said":
            change = reading.take(message)
            if change and reading.is_whole:
                self._tell_page(change)
        else:
            self._ask_on_page(talk)
            reading.is_whole, is_asked, talk.reads_since = True, talk.reads_since is not None, None
            self._tell_page({"kind": "talk", "is_asked": is_asked, "talk": reading.talk()})

    def _ask_on_page(self, talk):
        """The question that he answers is there too, whole, because the bar can be too small for it."""
        asked = self._agents.question(self._key)
        change = talk.reading and talk.reading.asks(asked.text if asked and asked.is_his else None)
        if change and talk.reading.is_whole:
            self._tell_page(change)

    def _ask_history(self, talk, is_asked):
        home = self._agents.home
        talk.reading = said.Said(self._key[0], talk.agent, home.name if home.id and talk.agent.caller == home.id else "")
        talk.reads_since = self._clock() if is_asked else None
        self._tell(self._key[0], {"kind": "history", "agent": self._key[1]})

    def _no_history(self, key, message):
        talk = self._talks.get(key)
        if key != self._key or not talk or not talk.reading or talk.reading.is_whole:
            return
        is_asked, talk.reading, talk.reads_since = talk.reads_since is not None, None, None
        if is_asked and message.get("code") == "older":
            self._tell(key[0], {"kind": "page", "agent": key[1]})
        elif is_asked:
            self.note(str(message.get("why", "")))

    def _brought_home(self, talk, message):
        """The agent did what he asked for. Not when he has begun something new there meanwhile."""
        if self._held or self._view.listening or self._is_still_heard() or self._view.is_writing or any(out[0] == self._key for out in self._out.values()):
            self.note(f"You stay with {talk.agent.title}, because you went on. Say \"back home\" when you want to go.")
            return
        talk.has_nothing = message.get("report") == "nothing"
        self._go_home(progress.short(f"{talk.agent.title}: {talk.reply}" if talk.reply else f"{talk.agent.title} brought you back.", LAST_MOST), is_there=True)

    def _after_agents(self):
        """An agent may have closed that he is with, that he is about to join, or that is on the list."""
        self._choices = tuple(each for each in self._choices if self._agents.get(each.key))
        if self._joining and not self._agents.get(self._joining[0]):
            self._joining = None
            self._tell_who_asked(False, "That agent has just closed.")
            self.note("That agent has just closed.")
        if self._key != AT_HOME and not self._agents.get(self._key):
            self._go_home(f"{self._talks[self._key].work.who} has closed.")
        for number in [number for number, (writer, _) in self._notes.items() if not self._agents.get(writer.key)]:
            self._report(self._notes.pop(number)[0], "none")
        if self._key != AT_HOME:
            self._ask_on_page(self._talks[self._key])
        for number in [number for number, out in self._out.items() if not self._agents.get(out[0])]:
            self._come_back(number, "That agent has closed.")          # he had left it already
        self._show()

    # ---- switching ---------------------------------------------------------------------------
    def switch(self, to):
        """What stands after /talk --switch."""
        platform, _, who = " ".join(to.split()).partition(" ")
        if self._is_home(to):
            self._come_home()
            return
        there = [agent for agent in self._agents.all()[1:] if agent.platform == platform.casefold()]
        found = [agent for agent in there if not who or agent.is_called(who) or agent.id.casefold().startswith(who.casefold())]
        self._choices = ()
        if not platform or not there and not who:
            self.note(HOW)
        elif not found:
            self.note(f"No open agent of {platform} is called {who}. {self._who_is_open()}" if who else f"No agent of {platform} is open.")
        else:
            self._one_of(found)

    def _is_home(self, who):
        return who.strip().casefold() in {"home", self._agents.home.name.casefold()} - {""}

    def _come_home(self):
        if self._joining:
            self._give_up_joining("You stay at home.")
        elif self._key == AT_HOME:
            self.note("You are at home already.")
        else:
            self._go_home("", is_there=True)

    def _one_of(self, found):
        if len(found) == 1:
            self._join(found[0])
        else:
            self._choices = tuple(found[:MOST_CHOICES])
            self.note(f"The first {MOST_CHOICES} of {len(found)}." if len(found) > MOST_CHOICES else "")

    def _reachable(self):
        return [agent for agent in self._agents.all()[1:] if "talk" in self._can.get(agent.connector, ())]

    def _who_is_open(self):
        names = list(dict.fromkeys(progress.short(agent.title, 30) for agent in self._reachable()))
        if not names:
            return "No other agent can be reached."
        return f"Open: {', '.join(names[:MOST_NAMED])}" + (f" and {len(names) - MOST_NAMED} more" if len(names) > MOST_NAMED else "") + "."

    def _wishes(self, text, is_spoken):
        """Whether these words took him to somebody, or came back to him because nobody is called so. A name is never guessed."""
        wish = words.wants_agent(text)
        if wish is None:
            return False
        who, is_sure = wish
        if self._is_home(who):
            self._come_home()
            return True
        found = [agent for agent in self._agents.all()[1:] if agent.is_called(who)]
        if found:
            self._one_of(found)
        elif self._says_more(who):
            return False                         # so it is a message
        elif is_sure and self._reachable():
            self._give_back(Words(text, is_spoken), f"Nobody who is open is called {who}. {self._who_is_open()}")
        return bool(found) or is_sure and bool(self._reachable())

    def _says_more(self, who):
        """Three words that fit nobody are hardly a name, and a name with something behind it is not all he says."""
        said = who.split()
        names = [" ".join(said[:count]) for count in range(1, len(said))]
        return len(said) > 2 or any(self._is_home(name) or any(agent.is_called(name) for agent in self._agents.all()[1:]) for name in names)

    def for_home(self, who, answer):
        """The agent at home asks to switch him. `answer(is_done, text)` is called once. Without a name it only hears who is open."""
        there = self._reachable()
        listed = "; ".join(f"{agent.name or 'without a name'} ({agent.platform} {agent.id}, {agent.task or 'no task'}, {agent.state})" for agent in there)
        found = [agent for agent in there if agent.id == who or agent.is_called(who)]
        is_open = f"Open and reachable: {listed}." if there else "No other agent is open that can be reached."
        if not who.strip():
            answer(True, is_open)
        elif self._key != AT_HOME or self._joining:
            answer(False, "The user is with another agent now, and only they can leave it.")
        elif len(found) != 1:
            answer(False, f"{'Several are' if found else 'Nobody is'} called {who!r}, so nothing was done. {is_open} Ask the user whom they mean.")
        else:
            self._join(found[0], answer)

    def _tell_who_asked(self, is_done, text):
        answer, self._asked_by_home = self._asked_by_home, None
        if answer:
            answer(is_done, text)

    def _join(self, agent, answer=None):
        self._choices = ()
        if self._joining:
            self._give_up_joining("")
        if agent.key == self._key:
            self.note(f"You are with {agent.title} already.")
        elif "talk" not in self._can.get(agent.connector, ()):
            self.note(f"{agent.title} is open, but it cannot be reached from here.")
        else:
            if self._key != AT_HOME:
                self._go_home("", is_there=True)
            self._joining, self._asked_by_home = (agent.key, self._clock() + JOINED_IN), answer
            self._tell(agent.connector, {"kind": "join", "agent": agent.id})
            self._show()

    def _arrive(self, key):
        self._joining, self._key = None, key
        agent = self._agents.get(key)
        self._talks[key] = Talk(agent, progress.Progress(progress.short(agent.title, progress.WHO_MOST), is_home=False))
        self._show(said="", note=f"{self._home_name()} switched you to {agent.title}." if self._asked_by_home else "")
        self._tell_who_asked(True, f"The user talks to {agent.title} now, and the bar shows it. What they say next goes there and not to you.")
        if self._gives_history() and self._is_kept(said.talk_id(*key)):
            self._ask_history(self._talks[key], is_asked=False)      # the page may still be open, and goes on

    def _give_up_joining(self, why):
        (connector, agent), self._joining = self._joining[0], None
        self._tell(connector, {"kind": "leave", "agent": agent, "note": False})
        self._tell_who_asked(False, "The agent did not answer, or the user changed their mind. They are still with you.")
        self.note(why)

    def _part(self, is_there):
        """The end of a talk. Home hears of it, unless nothing was said. `is_there`: the agent can still be asked for a note."""
        (connector, agent), talk = self._key, self._talks[self._key]
        # Words that wait there come back. Of others nobody knows yet whether the agent has them.
        has_talked = talk.has_talked or any(out[0] == self._key and not out[3] for out in self._out.values())
        is_asked = is_there and has_talked and not talk.is_private and not talk.has_nothing and "note" in self._can.get(connector, ())
        number = {"id": str(next(self._numbers))} if is_asked else {}
        if is_there:
            self._tell(connector, {"kind": "leave", "agent": agent, "note": is_asked, **number})
        if is_asked:
            self._notes[number["id"]] = talk.agent, self._clock() + NOTE_IN
        elif has_talked:
            self._report(talk.agent, "private" if talk.is_private else "nothing" if talk.has_nothing else "none")
        if talk.reading:
            self._tell_page({"kind": "over", "id": talk.reading.id})

    def _report(self, agent, outcome, text="", changed=None):
        self._tell_home({"kind": "note", "from": agent.title, "agent": agent.id, "platform": agent.platform, "outcome": outcome, "text": text, "changed": changed})

    def _heard_note(self, key, message):
        writer = self._notes.get(message.get("id"))
        if not writer or writer[0].key != key:
            return               # given up already
        del self._notes[message["id"]]
        text, changed = message.get("text"), message.get("changed")
        if isinstance(text, str) and text.strip():
            self._report(writer[0], "note", text.strip(), [str(each) for each in changed] if isinstance(changed, list) else None)
        else:
            self._report(writer[0], "none")

    def _go_home(self, why, is_there=False):
        """What was on its way there and is not known to have arrived comes back to him, unless the connector still says so itself."""
        left, held = self._key, self._held
        self._part(is_there)
        self._key, self._held, self._has_news = AT_HOME, None, False
        self._talks.pop(left, None)
        self._show(said=self._talks[AT_HOME].said, note=why)
        if held:
            self._give_back(held.words, why or "These words were not sent.")
        for number in [number for number, out in self._out.items() if out[0] == left]:
            if self._agents.get(left):
                self._out[number] = (*self._out[number][:2], self._clock(), self._out[number][3])     # from now on it has to say what became of them
            else:
                self._come_back(number, why)

    def _come_back(self, number, why):
        self._give_back(self._out.pop(number)[1], f"{why} It did not say whether it got these words.".strip())

    # ---- his words ---------------------------------------------------------------------------
    def begin(self):
        """He begins to speak or type."""
        asked = self._agents.question(self._key)
        return Begun(self._key, self._agents.asks_him(self._key), bool(asked) and asked.is_whole and self._view.has_seen(), self._choices, self._held, self._stands())

    def _stands(self):
        return self._key, self._agents.question(self._key), self._talks[self._key].replies

    def later(self, begun):
        """The same words, sent only now. They go to the one he is with now, because he sees that and taps. What they answer does not move on."""
        is_same = begun.to == self._key
        return replace(begun, to=self._key, question=begun.question if is_same else None, has_seen=is_same and begun.has_seen, is_late=True)

    def said(self, text):
        self._talks[self._key].said = text
        self._show(said=text)

    def cancel(self):
        self._choices, self._held = (), None
        self._show()

    def decides(self, text, begun, is_spoken=True):
        """Whether this was the answer to something that the bar asked, or a wish about the talk. A longer sentence never is."""
        is_private = words.keeps_private(text)
        if is_private is not None and begun.to == self._key and self._key != AT_HOME:
            self._talks[self._key].is_private = is_private
            self.note(f"{self._home_name()} hears only that you talked." if is_private else f"{self._home_name()} gets a note again.")
            return True
        if begun.to == self._key and self._wishes(text, is_spoken):
            return True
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
            if begun.is_late and begun.stood != self._stands():
                self.note("You said that before what stands here now, so nothing was done. Say it again.")
                return True
            return False
        if now is None or now != begun.question:
            is_changed = now and begun.question and now[0] == begun.question[0]
            self.note("The question has changed since you began, so nothing was done. Say it again." if is_changed else
                      "That question is no longer open, so nothing was done." if begun.question else "This question came after you began, so nothing was done. Say it again.")
            return True
        if verdict and not begun.has_seen:
            self.note("A yes does not count here, because you have not seen all of it. No does.")
            return True
        self.said(text)
        self._talks[self._key].has_talked = True
        self._tell(self._key[0], {"kind": "answer", "agent": self._key[1], "question": now[0], "allow": verdict})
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
        if kind == "arrived" and key in self._talks:
            self._talks[key].has_talked = True
        if kind == "waiting":
            self._out[message["id"]] = key, his, since, True
        elif kind == "returned" or kind == "busy" and key != self._key:
            self._give_back(his, str(message.get("why") or "These words were not sent."))
        elif kind == "busy":
            line = held_line(self._talks[key].work.who, message.get("state"), str(message.get("task", "")))
            self._held = Held(self._held.words.and_then(his) if self._held else his, line)
        self._show()

    # ---- the rest ----------------------------------------------------------------------------
    def names(self):
        return self._agents.names()

    def read(self):
        """Whether the page is that of another agent, which was asked for it."""
        if self._key == AT_HOME:
            return False
        talk = self._talks[self._key]
        if not self._gives_history():
            self._tell(self._key[0], {"kind": "page", "agent": self._key[1]})
        elif not talk.reading:
            self._ask_history(talk, is_asked=True)
        elif talk.reading.is_whole:
            self._tell_page({"kind": "talk", "is_asked": True, "talk": talk.reading.talk()})
        elif talk.reads_since is None:
            talk.reads_since = self._clock()
            self._tell(self._key[0], {"kind": "history", "agent": self._key[1]})
        return True

    def _gives_history(self):
        return "said" in self._can.get(self._key[0], ())

    def stops(self):
        """He ends what the agent does. Whoever began that has to know."""
        talk = self._talks.get(self._key)
        if talk:                 # this comes from the thread that listens
            talk.has_talked = True

    def tick(self):
        now = self._clock()
        for number, (writer, until) in list(self._notes.items()):
            agent = self._agents.get(writer.key)
            if agent and agent.state == "working":
                self._notes[number] = writer, now + NOTE_IN      # it can write only when it is free
            elif now > until:
                del self._notes[number]
                self._report(writer, "none")
        talk = self._talks[self._key]
        if talk.reads_since is not None and now - talk.reads_since > HISTORY_IN:
            talk.reads_since = None          # what comes late belongs to the same talk still
            self.note("This agent did not give its conversation to read. Press the key to try again.")
        if self._joining and now > self._joining[1]:
            self._give_up_joining("That agent did not answer. You are where you were.")
        for number in [number for number, out in self._out.items() if out[0] != self._key and now - out[2] > RETURNED_IN]:
            self._come_back(number, "The agent that you left is silent.")
        if any(not out[3] and UNANSWERED < now - out[2] < 2 * UNANSWERED for out in self._out.values()):
            self._show()

    def end(self):
        """Voice ends: his words that are not known to have arrived. Home hears of the talk, and that no note comes any more."""
        if self._key != AT_HOME:
            self._part(is_there=False)
            self._talks[self._key].has_talked = False
        for writer, _ in self._notes.values():
            self._report(writer, "none")
        self._notes = {}
        found = [*([self._held.words] if self._held else []), *(out[1] for out in self._out.values())]
        self._held, self._out = None, {}
        return found

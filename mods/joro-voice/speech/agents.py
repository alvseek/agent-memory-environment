"""The agents he can see from the bar, whoever offers them. Knows no product, no program and no window.

Home is the conversation where he typed /talk. The others come from connectors, in the messages that
tests/joro_voice/agent-connector.yaml describes: `here` and `question`, each a whole state and not an event.
"""

from dataclasses import dataclass
import re
import unicodedata

HOME = "home"
_NAME_MOST, _TITLE_MOST = 24, 60


def _one_line(text, most):
    text = " ".join(str(text).split())
    return text if len(text) <= most else text[:most - 1] + "…"


def _words(name):
    return re.findall(r"[^\W_]+", name.casefold())


def visible(text):
    """All that a text holds, as he would see it: signs without a shape, and blanks that are no common ones, by their number, and
    no blank or line break lost. Where a line ends nothing follows that would show a blank, so it gets a mark there."""
    text = re.sub(r"\r\n?", "\n", str(text))
    text = re.sub(r"(?m)[ \t]+$", lambda blanks: blanks[0].replace(" ", "\u2423"), text)
    text = re.sub(r"\t(?!\t*$)", "    ", text, flags=re.M)
    text = "".join(sign if sign in "\n " or unicodedata.category(sign) not in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs") else f"<{ord(sign):04X}>" for sign in text)
    # Where lines are broken, one blank may go. All others are of the kind that stays.
    return re.sub(r"(?m)^ +| {2,}", lambda blanks: "\u00a0" * len(blanks[0]) if blanks.start() == 0 or text[blanks.start() - 1] == "\n"
                  else " " + "\u00a0" * (len(blanks[0]) - 1), text)


@dataclass(frozen=True)
class Asked:
    """A question that he has to see. `is_his`: he answers it himself. `is_whole`: a yes allows nothing that it leaves out."""

    who: str
    text: str
    is_his: bool
    is_whole: bool


@dataclass(frozen=True)
class Agent:
    connector: str
    id: str              # its own only within its connector
    name: str = ""
    platform: str = ""
    task: str = ""
    state: str = ""
    caller: str = ""     # the session of the one agent that gave it all its tasks, if that is known

    @property
    def key(self):
        return self.connector, self.id

    def is_called(self, who):
        """By its name or its task, however that is written, by whole words of its name, or by the beginning of its id. A word that
        only sounds or looks alike is no name."""
        said, name = _words(who), _words(self.name)
        is_id = len(who) >= 4 and any(sign.isdigit() for sign in who) and self.id.casefold().startswith(who.casefold())
        return bool(said) and (is_id or "".join(said) in ("".join(name), "".join(_words(self.task))) or all(word in name for word in said))

    @property
    def title(self):
        return _one_line(self.name or self.task or "An agent", _TITLE_MOST)


def _agent(connector, given):
    if not isinstance(given, dict) or not isinstance(given.get("id"), str) or not given["id"]:
        return None
    texts = {name: given[name] for name in ("platform", "task", "state", "caller") if isinstance(given.get(name), str)}
    return Agent(connector, given["id"], _one_line(given.get("name") or "", _NAME_MOST), **texts)


class Agents:
    """Belongs to one thread. A connector is known by its name, and may be hidden by another that replaces it."""

    def __init__(self):
        self.home = Agent(HOME, "")
        self._there = {}         # connector: its agents by id
        self._questions = {}     # (connector, agent id): the open question; the longest open stands first
        self._hidden = set()

    def get(self, key):
        """The agent of this connector and id, while it is open."""
        if key[0] == HOME:
            return self.home
        return None if key[0] in self._hidden else self._there.get(key[0], {}).get(key[1])

    def asks_him(self, key):
        """The question that this agent asks him, and that he answers himself: its id and all that a yes would depend on. A
        connector keeps the text of an id; if one does not, the changed text is another question here."""
        question = self._questions.get(key, {})
        return tuple(question.get(name) for name in ("id", "text", "whole")) if question.get("for") == "user" else None

    def at_home(self, session, name):
        self.home = Agent(HOME, session, _one_line(name, _NAME_MOST), "claude")

    def heard(self, connector, message):
        """A message of a connector. One that does not have the agreed form changes nothing."""
        if message.get("kind") == "here" and isinstance(message.get("agents"), list):
            found = [agent for each in message["agents"] if (agent := _agent(connector, each))]
            self._there[connector] = {agent.id: agent for agent in found}
            for key in [key for key in self._questions if key[0] == connector and key[1] not in self._there[connector]]:
                del self._questions[key]
        elif message.get("kind") == "question" and message.get("agent") in self._there.get(connector, {}):
            key, question = (connector, message["agent"]), message.get("question")
            if question is None:
                self._questions.pop(key, None)
            elif isinstance(question, dict) and isinstance(question.get("text"), str):
                self._questions[key] = question

    def gone(self, connector):
        self.heard(connector, {"kind": "here", "agents": []})

    def hide(self, connectors):
        """These offer the same agents as another connector that runs. What they say is kept for when it ends."""
        self._hidden = set(connectors)

    def all(self):
        return [self.home, *(agent for name, found in self._there.items() if name not in self._hidden for agent in found.values())]

    def names(self):
        """Of all that are open, for the speech engine. A task is a sentence and no name."""
        return tuple(dict.fromkeys(agent.name for agent in self.all() if agent.name))

    def question(self, first=None):
        """What an agent asks and he has to see, or None. One at a time, and that of `first` before all."""
        for key in sorted((key for key in self._questions if key[0] not in self._hidden), key=lambda key: key != first):
            question = self._questions[key]
            return Asked(self.get(key).title, visible(question["text"]), key == first and self.asks_him(key) is not None, question.get("whole") is True)
        return None

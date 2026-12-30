"""The agents he can see from the bar, whoever offers them. Knows no product, no program and no window.

Home is the conversation where he typed /talk. The others come from connectors, in the messages that
tests/joro_voice/agent-connector.yaml describes: `here` and `question`, each a whole state and not an event.
"""

from dataclasses import dataclass

HOME = "home"
MOST = 220           # characters of a question in the bar
_NAME_MOST = 24


def _one_line(text, most):
    text = " ".join(str(text).split())
    return text if len(text) <= most else text[:most - 1] + "…"


@dataclass(frozen=True)
class Agent:
    connector: str
    id: str              # its own only within its connector
    name: str = ""
    platform: str = ""
    task: str = ""
    state: str = ""

    @property
    def title(self):
        return _one_line(self.name or self.task or "An agent", MOST)


def _agent(connector, given):
    if not isinstance(given, dict) or not isinstance(given.get("id"), str) or not given["id"]:
        return None
    texts = {name: given[name] for name in ("platform", "task", "state") if isinstance(given.get(name), str)}
    return Agent(connector, given["id"], _one_line(given.get("name") or "", _NAME_MOST), **texts)


class Agents:
    """Belongs to one thread. A connector is known by its name, and may be hidden by another that replaces it."""

    def __init__(self):
        self.home = Agent(HOME, "")
        self._there = {}         # connector: its agents by id
        self._questions = {}     # (connector, agent id): the open question; the longest open stands first
        self._hidden = set()

    @property
    def current(self):
        """Whom he is with."""
        return self.home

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

    def question(self):
        """What an agent asks and he has to see, in one line, or nothing. One at a time."""
        for (connector, agent), question in self._questions.items():
            if connector not in self._hidden:
                return _one_line(f"{self._there[connector][agent].title} asks: {question['text']}", MOST)
        return ""

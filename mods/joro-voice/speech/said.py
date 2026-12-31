"""The talk with another agent, put together from what its connector says, in the form that the page takes: see pages.py.

A connector tells one thing at a time, `said` in tests/joro_voice/agent-connector.yaml. What he says begins a new
exchange, and so does what somebody else tells the agent. Tools one after the other are one part.
"""

import hashlib
import re

MOST = 200                   # exchanges
_WHO = {"user": "you", "other": "other", "agent": "claude"}


def talk_id(connector, agent):
    """Names the file of this talk, whatever signs the connector uses in its ids."""
    name = f"{connector}-{agent}"
    return name if re.fullmatch(r"[A-Za-z0-9-]{1,80}", name) else f"{connector}-{hashlib.sha256(agent.encode()).hexdigest()[:32]}"


class Said:
    def __init__(self, connector, agent):
        self.id = talk_id(connector, agent.id)
        self._head = {"id": self.id, "name": agent.title, "about": agent.task if agent.name else "", "is_home": False}
        self._exchanges = []
        self._places = {}        # number: its exchange, its part, and which call of that part
        self._question = None    # its exchange and part, while one is open
        self.is_whole = False    # all that was said before has come

    def talk(self):
        return {**self._head, "exchanges": self._exchanges}

    def take(self, message):
        """The change for the page, or None when the message does not have the agreed form."""
        number, who, text = (message.get(name) for name in ("number", "who", "text"))
        if not isinstance(number, int) or not isinstance(text, str) or who not in (*_WHO, "tool"):
            return None
        if who == "tool":
            return self._take_call(number, {"name": str(message.get("name") or "a tool"), "text": text})
        part = {"who": _WHO[who], "text": text}
        if who == "user" and message.get("spoken") is True:
            part["isSpoken"] = True
        if who == "agent" and message.get("state") in ("running", "cut"):
            part["state"] = message["state"]
        if number in self._places:
            exchange, old, _ = self._places[number]
            old.clear()
            old.update(part)
            return self._change(exchange, old)
        at = message.get("at")
        exchange = self._exchange(at if isinstance(at, (int, float)) else None, is_new=who != "agent")
        exchange["parts"].append(part)
        self._places[number] = exchange, part, None
        return self._change(exchange, part)

    def _take_call(self, number, call):
        if number in self._places:
            exchange, part, place = self._places[number]
            if place is not None:
                part["calls"][place] = call
            return self._change(exchange, part)
        exchange = self._exchange()
        part = exchange["parts"][-1] if exchange["parts"] and exchange["parts"][-1]["who"] == "tools" else None
        if part is None:
            part = {"who": "tools", "calls": []}
            exchange["parts"].append(part)
        part["calls"].append(call)
        self._places[number] = exchange, part, len(part["calls"]) - 1
        return self._change(exchange, part)

    def asks(self, text):
        """What it asks him now, or None. An answered question goes from the page. None too when nothing changed."""
        if self._question:
            exchange, part = self._question
            if part["text"] == (text or ""):
                return None
        elif text is None:
            return None
        else:
            exchange, part = self._exchange(), {"who": "asks"}
            exchange["parts"].append(part)
        part["text"] = text or ""
        self._question = (exchange, part) if text else None
        return self._change(exchange, part)

    def _exchange(self, at=None, is_new=False):
        if is_new or not self._exchanges:
            number = self._exchanges[-1]["number"] + 1 if self._exchanges else 1
            self._exchanges.append({"number": number, **({"at": at} if at is not None else {}), "parts": []})
            for old in self._exchanges[:-MOST]:
                self._places = {number: place for number, place in self._places.items() if place[0] is not old}
            del self._exchanges[:-MOST]
        return self._exchanges[-1]

    def _change(self, exchange, part):
        index = next(index for index, each in enumerate(exchange["parts"]) if each is part)
        return {"kind": "part", "id": self.id, "first": self._exchanges[0]["number"], **{name: exchange[name] for name in ("number", "at") if name in exchange},
                "index": index, "part": part}

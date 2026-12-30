"""What is known about the reply he waits for, in plain words. Knows nothing of windows.

The mod tells what the client showed it, and this adds only the time. Nothing is guessed: a line that is
dead, a server that is overloaded and an answer that was cut off all look the same to a mod, and before the
first failure they look like a Claude who has not begun yet. So it says how long there has been no sign.

Every line has to fit the bar's width, also with the longest name of a tool: a second line would push the
reply below it down while he reads. test_joro_voice_bar_drawing measures them all.
"""

NO_SIGN_AFTER = 15.0     # seconds; while Claude thinks or writes, something came about every second
COMPLETE_STAYS, FADES = 5.0, 1.0   # seconds; that a reply is complete needs no longer word than that
WANTS_AFTER = 3.0        # until a tool that has not begun is worth a word: most are allowed at once

_NAME_MOST = 18
WHO_MOST = 12             # of an agent's name, that stands beside a tool's

_ENDS = {"answer": "The reply is complete, after {}", "aborted": "Stopped after {}. No more is coming",
         "error": "Ended with an error after {}. No answer is coming", "refusal": "{who} declined to answer, after {}"}
_DOING = {"thinks": "thinks", "writes": "writes", "wants": "works"}
_STATES = {"asked", "tool", "again", *_DOING}


def tool_name(name):
    """Short enough for one line. `mcp__server__tool` is called by its last part."""
    return short(name.rpartition("__")[2] or name)


def short(name, most=_NAME_MOST):
    return name if len(name) <= most else name[:most - 1] + "…"


def lasting(seconds):
    seconds = int(max(0, seconds))
    hours, minutes = seconds // 3600, seconds // 60 % 60
    return f"{hours}:{minutes:02}:{seconds % 60:02}" if hours else f"{minutes}:{seconds % 60:02}"


class Progress:
    """One turn of the conversation. A turn lasts over all its tools and all it says between them."""

    def __init__(self, who="Claude", is_home=True):
        self.who, self._is_home = who, is_home
        self._forget()

    def _forget(self):
        self.state = None        # None before the first turn
        self.is_his = False      # what he sent from here is in this turn, so he waits for it
        self._is_new = False     # and nothing came from Claude since
        self._name, self._count = "", 0
        self._began = self._sign = self._since = self._ended = 0.0

    @property
    def is_running(self):
        return self.state in _STATES

    def told(self, now, message):
        """One `work` message of the mod."""
        state = message.get("now")
        if state == "began":
            self._forget()
            self.state, self._began = "asked", now - float(message.get("seconds", 0))
            self._sign = self._since = now
        elif not self.is_running:
            return               # voice was switched on after the turn's end, or a message came late
        elif state == "his":
            self.is_his = self._is_new = True
        elif state in _ENDS:
            self.state, self._ended = state, now
        elif state in _STATES:
            if state != self.state:
                self._since = now
            if state in ("thinks", "writes", "tool"):
                self._is_new = False
            self.state, self._sign = state, now
            self._name, self._count = tool_name(str(message.get("name", ""))), int(message.get("count", 0))

    def faded(self, now):
        """How far the line has gone, from 0 to 1. Only a good end goes by itself: the others he has to see."""
        return min(1.0, max(0.0, (now - self._ended - COMPLETE_STAYS) / FADES)) if self.state == "answer" else 0.0

    def forget_end(self):
        """The bar has closed over it. It does not come back with the next thing that the bar shows."""
        if not self.is_running:
            self.state = None

    def is_well(self, now):
        """Whether something is known to go on. Only then anything moves."""
        if self.state == "tool":
            return True
        if self.state == "wants":
            return now - self._since < WANTS_AFTER
        return self.is_running and self.state != "again" and now - self._sign < NO_SIGN_AFTER

    def line(self, now):
        if self.state is None or self.faded(now) >= 1:
            return ""
        if not self.is_running:
            return _ENDS[self.state].format(lasting(self._ended - self._began), who=self.who)
        if self.state == "again":
            text = f"No internet, or Claude is overloaded. Trying again ({self._count})"
        elif self.state == "tool":
            text = f"{self.who} runs {self._name}" + (f" and {self._count - 1} more" if self._count > 1 else "")
        elif self.state == "wants" and not self.is_well(now):
            text = f"{self._name} waits. Look at Claude's panel" if self._is_home else f"{self._name} waits for a yes or no"
        else:
            text = f"{self.who} {_DOING[self.state]}" if self.state in _DOING else f"Waiting for {self.who}"
            if self._is_new:
                text = ("Your message is in the conversation. " if self._is_home else "Your message is in. ") + text
            if not self.is_well(now):
                text = f"{'Your message is in' if self._is_new else text}. No sign for {lasting(now - self._sign)}"
        return f"{text} · {lasting(now - self._began)}"

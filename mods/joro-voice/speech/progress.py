"""What is known about the reply he waits for, in plain words. Knows nothing of windows.

The mod tells what the client showed it, and this adds only the time. Nothing is guessed: a line that is
dead, a server that is overloaded and an answer that was cut off all look the same to a mod, and before the
first failure they look like a Claude who has not begun yet. So it says how long there has been no sign.
"""

NO_SIGN_AFTER = 15.0     # seconds; while Claude thinks or writes, something came about every second
WANTS_AFTER = 3.0        # until a tool that has not begun is worth a word: most are allowed at once

_ENDS = {"answer": "The reply is complete, after {}", "aborted": "Stopped after {}. No more is coming",
         "error": "Ended with an error after {}. No answer is coming", "refusal": "Claude declined to answer, after {}"}
_DOING = {"thinks": "Claude thinks", "writes": "Claude writes"}
_STATES = {"asked", "tool", "wants", "again", *_DOING}


def lasting(seconds):
    seconds = int(max(0, seconds))
    hours, minutes = seconds // 3600, seconds // 60 % 60
    return f"{hours}:{minutes:02}:{seconds % 60:02}" if hours else f"{minutes}:{seconds % 60:02}"


class Progress:
    """One turn of the conversation. A turn lasts over all its tools and all it says between them."""

    def __init__(self):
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
            self.__init__()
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
            if state in _DOING or state == "tool":
                self._is_new = False
            self.state, self._sign = state, now
            self._name, self._count = str(message.get("name", "")), int(message.get("count", 0))

    def is_well(self, now):
        """Whether something is known to go on. Only then anything moves."""
        if self.state == "tool":
            return True
        if self.state == "wants":
            return now - self._since < WANTS_AFTER
        return self.is_running and self.state != "again" and now - self._sign < NO_SIGN_AFTER

    def line(self, now):
        if self.state is None:
            return ""
        if not self.is_running:
            return _ENDS[self.state].format(lasting(self._ended - self._began))
        if self.state == "again":
            times = "once" if self._count == 1 else f"{self._count} times"
            text = f"No answer from Claude's server: no internet, or it is overloaded. Failed {times}, trying again"
        elif self.state == "tool":
            text = f"Claude runs {self._name}" + (f" and {self._count - 1} more" if self._count > 1 else "")
        elif self.state == "wants" and not self.is_well(now):
            text = f"{self._name} has not begun. It may wait for you in Claude's panel"
        else:
            text = _DOING.get(self.state, "Claude works" if self.state == "wants" else "Waiting for Claude")
            if self._is_new:
                text = "Your message is in the conversation. " + text
            if not self.is_well(now):
                text += f". No sign for {lasting(now - self._sign)}"
        return f"{text} · {lasting(now - self._began)}"

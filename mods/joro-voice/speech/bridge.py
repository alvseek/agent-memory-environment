"""The Bridge on this PC: who has the mouse and keyboard, and the spoken stop (contract C-1)."""

import http.client
import json
import threading
from urllib.parse import urlsplit

USUAL = "http://127.0.0.1:8110"
TITLE_MOST = 80      # signs of a task's title, which may be of any length
_WAITS = "Bridge connected - waiting for your answer. "


def _title(owner):
    title = " ".join(str(owner).split())
    return title if len(title) <= TITLE_MOST else title[:TITLE_MOST - 1].rstrip() + "…"


def describe(control):
    """The colour of the dot and the words beside it."""
    state = control.get("state") if control else None
    if state == "running":
        if not control.get("owner"):
            return "green", "Bridge connected - no agent using it"
        if control.get("input_begun") is False:  # an older Bridge does not tell, and then the PC counts as used
            return "yellow", "Bridge connected - agent preparing"
        return "red", f"Bridge used - {_title(control['owner'])}"
    if state == "stopped":
        return "pink", _WAITS + "Stopped: say when to go on"
    if state == "user_took_over":
        return "pink", _WAITS + "You have the PC: say when to go on"
    if state == "checking_with_user":
        return "pink", _WAITS + "Did you mean to take over? Say yes or no"
    return "grey", "The Bridge is not running" if control is None else "The Bridge gives an unknown state"


def may_be_reserved(control):
    """Whether a task has the mouse and keyboard, or nobody can say for certain."""
    is_known = bool(control) and control.get("state") in ("running", "stopped", "user_took_over", "checking_with_user")
    return not is_known or bool(control.get("owner"))


class Bridge:
    def __init__(self, url=USUAL):
        address = urlsplit(url)
        if address.scheme != "http" or address.hostname not in ("127.0.0.1", "localhost") or address.username is not None:
            raise ValueError(f"bridge_url: {url!r} is not an http address on this PC")
        self._port = address.port or 80

    def _ask(self, method, path, seconds):
        # Straight to this PC, whatever proxy is set; and no Origin header, which the Bridge refuses.
        connection = http.client.HTTPConnection("127.0.0.1", self._port, timeout=seconds)
        try:
            connection.request(method, path)
            answer = connection.getresponse()
            value = json.loads(answer.read(65536))
            return value if answer.status == 200 and isinstance(value, dict) else None
        except (OSError, ValueError, http.client.HTTPException):
            return None
        finally:
            connection.close()

    def control(self):
        """The present state, or None when no Bridge answers."""
        return self._ask("GET", "/control", 1)

    def send(self, name):
        """stop, resume or takeover. False when the Bridge did not take it."""
        return self._ask("POST", f"/{name}", 2) is not None


class Watch:
    """Asks for the state twice a second and hands it on."""

    def __init__(self, bridge, on_control):
        self._bridge, self._on_control, self._stop = bridge, on_control, threading.Event()
        threading.Thread(target=self._run, name="bridge", daemon=True).start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            self._on_control(self._bridge.control())
            self._stop.wait(0.5)

"""Programs that announced themselves as a way to other agents. tests/joro_voice/agent-connector.yaml is the agreement.

Each is started as our child when voice is switched on, talks over its input and output, one JSON object a
line, and ends with us. A way to agents that is built in speaks the same messages, and a connector may take its
place: it is then silent while that connector runs, and back at once when that ends.
"""

from concurrent.futures import ThreadPoolExecutor
import itertools
import json
import os
from pathlib import Path
import re
import subprocess
import threading

import windows

VARIABLE = "JORO_VOICE_CONNECTORS"
PROTOCOL = 1
MOST_BYTES = 1_000_000                       # of one line
READY_IN, STOPPED_IN, ENDS_IN = 10, 5, 3     # seconds


def usual_folder():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Joro/voice/connectors"


def folder():
    """Where the announcements lie. Another one only for tests: what lies in the usual one is started."""
    named = os.environ.get(VARIABLE, "").strip()
    return Path(named) if named else usual_folder()


def announced(where, on_problem):
    """The name and command of each announcement that has the agreed form."""
    found = {}
    for path in sorted(Path(where).glob("*.json")):
        try:
            given = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(given, dict) or given.get("protocol") != PROTOCOL:
                raise ValueError("it speaks another version")
            if given.get("name") != path.stem or not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", path.stem):
                raise ValueError("its name is not that of its file")
            command = given.get("command")
            if not isinstance(command, list) or not command or not all(isinstance(each, str) for each in command):
                raise ValueError("it has no command")
            program = Path(command[0])
            if not program.is_absolute() or program.suffix.lower() != ".exe" or not program.is_file():
                raise ValueError(f"its program is not the full path of an .exe that exists: {program}")
            found[path.stem] = command
        except (OSError, ValueError) as error:
            on_problem(f"The connector {path.name} was not started: {error}")
    return found


class Connector:
    """One running program. `on_message(name, message)`, `on_state(name)` and `on_problem(text)` come from its own thread."""

    def __init__(self, name, command, on_message, on_state, on_problem, ready_in=READY_IN):
        self.name, self._command = name, command
        self._on_message, self._on_state, self._on_problem = on_message, on_state, on_problem
        self.can, self.replaces, self.is_ready = frozenset(), frozenset(), False
        self._process = self._job = None
        self._is_closing, self._why = False, "it ended by itself"
        self._writing, self._numbers = threading.Lock(), itertools.count(1)
        self._answers = {}       # id of a stop: what waits for its answer, and the answer
        self._late = threading.Timer(ready_in, self._end, ["it did not answer in time"])
        self._late.daemon = True
        self._thread = threading.Thread(target=self._run, name=f"connector {name}", daemon=True)

    def start(self):
        self._thread.start()

    def _run(self):
        try:
            self._process = subprocess.Popen(self._command, cwd=Path(self._command[0]).parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            self._job = windows.end_with_us(self._process)
        except OSError as error:
            self._late.cancel()
            if self._process:
                self._process.kill()
            self._on_problem(f"The connector {self.name} could not be started: {error}")
            return
        if self._is_closing:
            self._end("")
        self._late.start()
        self.tell({"kind": "hello", "protocol": PROTOCOL, "can": ["go_home"]})
        self._read()
        self._late.cancel()
        self._process.kill()     # its output is closed, so nothing can come from it any more
        self._process.wait()
        was_ready, self.is_ready = self.is_ready, False
        for waits, _ in list(self._answers.values()):
            waits.set()
        if was_ready:
            self._on_state(self.name)
        if not self._is_closing:
            self._on_problem(f"The connector {self.name} has stopped: {self._why}")

    def _read(self):
        while line := self._process.stdout.readline(MOST_BYTES + 1):
            if len(line) > MOST_BYTES:
                self._why = "a line was too long"
                return
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if self.is_ready:
                self._heard(message)
            elif message.get("kind") != "ready" or message.get("protocol") != PROTOCOL:
                self._why = "it speaks another version"
                return
            else:
                self._late.cancel()
                self.can, self.replaces = (frozenset(each for each in message.get(name) or () if isinstance(each, str)) for name in ("can", "replaces"))
                self.is_ready = True
                self._on_state(self.name)

    def _heard(self, message):
        if message.get("kind") == "stopped":
            waiting = self._answers.get(message.get("id"))
            if waiting:
                waiting[1].update(message)
                waiting[0].set()
        else:
            self._on_message(self.name, message)

    def tell(self, message):
        with self._writing:
            try:
                self._process.stdin.write(json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n")
                self._process.stdin.flush()
            except (OSError, ValueError):
                pass             # it has ended, and its thread tells that

    def stop_all(self):
        """Interrupts all its agents."""
        return self.stop({"scope": "everything"})

    def stop(self, what):
        """Answers whether it did, and otherwise why not."""
        number, waits, answer = str(next(self._numbers)), threading.Event(), {}
        self._answers[number] = waits, answer
        if self.is_ready:
            self.tell({"kind": "stop", "id": number, **what})
            waits.wait(STOPPED_IN)
        del self._answers[number]
        return answer.get("ok") is True, str(answer.get("why") or "")

    def _end(self, why):
        self._why = why
        self._process.kill()

    def close(self):
        """Tells it to end. `wait` sees to it."""
        self._is_closing = True
        self._late.cancel()
        if self._process:
            try:
                self._process.stdin.close()
            except OSError:
                pass

    def wait(self, seconds=ENDS_IN):
        if self._thread.ident is None:
            return
        self._thread.join(seconds)
        if self._thread.is_alive() and self._process:
            self._process.kill()
            self._thread.join(1)


class Connectors:
    """All ways to agents but home. `built_in` are ways by name, each with `start(on_message)`, `stop_all()` and `close()`.

    `on_message(name, message)`, `on_ready(name, can)`, `on_hidden(names)`, `on_gone(name)` and `on_problem(text)` come from other threads.
    """

    def __init__(self, built_in, on_message, on_ready, on_hidden, on_gone, on_problem):
        self._built_in, self._on_message = dict(built_in), on_message
        self._on_ready, self._on_hidden, self._on_gone, self._on_problem = on_ready, on_hidden, on_gone, on_problem
        self._running = []

    def start(self):
        for name, way in self._built_in.items():
            way.start(lambda message, name=name: self._on_message(name, message))
        for name, command in announced(folder(), self._on_problem).items():
            if name in self._built_in:
                self._on_problem(f"The connector {name} was not started: this name is taken")
                continue
            self._running.append(Connector(name, command, self._on_message, self._changed, self._on_problem))
        for each in self._running:       # only now, because each looks at this list as soon as it is ready
            each.start()

    def _replaced(self, ability):
        return {name for each in list(self._running) if each.is_ready and ability in each.can for name in each.replaces} & set(self._built_in)

    def _changed(self, name):
        self._on_hidden(self._replaced("questions"))
        there = self._ready(name)
        if there:
            self._on_ready(name, there.can)
        else:
            self._on_gone(name)

    def _ready(self, name):
        return next((each for each in list(self._running) if each.name == name and each.is_ready), None)

    def tell(self, name, message):
        """For the connector of this name, if it still runs."""
        there = self._ready(name)
        if there:
            there.tell(message)

    def stop_one(self, name, agent):
        """Ends what this agent does now. Answers whether it did, and otherwise why not."""
        there = self._ready(name)
        return there.stop({"scope": "reply", "agent": agent}) if there else (False, "It cannot be reached any more.")

    def stop_all(self):
        """Interrupts every agent of every way, side by side. Where a connector fails, the way that it replaced is used after all."""
        replaced = self._replaced("stop")
        asked = [each for each in list(self._running) if each.is_ready and "stop" in each.can]

        def by_connector(connector):
            is_done, why = connector.stop_all()
            instead = [self._built_in[name] for name in connector.replaces & set(self._built_in)]
            if is_done or not instead:
                return is_done, why
            done = [way.stop_all() for way in instead]
            return all(is_done for is_done, _ in done), why or next((why for is_done, why in done if not is_done), "")
        with ThreadPoolExecutor() as pool:
            runs = [*(pool.submit(way.stop_all) for name, way in self._built_in.items() if name not in replaced),
                    *(pool.submit(by_connector, each) for each in asked)]
            answers = [run.result() for run in runs]
        return all(is_done for is_done, _ in answers), next((why for is_done, why in answers if not is_done and why), "")

    def close(self):
        for way in self._built_in.values():
            way.close()
        for each in self._running:
            each.close()

    def wait(self):
        for each in self._running:
            each.wait()

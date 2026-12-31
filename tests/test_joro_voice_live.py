"""joro-voice in real headless Claude sessions, with a made-up speech program: no microphone, key or window.

These cost model tokens, so they run only when asked for:

    $env:JORO_LIVE = "1"; python -m unittest tests.test_joro_voice_live -v

JORO_LIVE may also name scenarios: "speak,stop_bash". At most four sessions run at once.
"""

import contextlib
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "joro_voice"))
import apart  # noqa: E402

MODS = HERE.parent / "mods"
AWAKE = HERE.parent / "joro-awake/integrations/claude/joro-keep-awake"
CLAUDE = Path(os.environ.get(
    "JORO_CLAUDE_EXE",
    Path.home() / ".vscode/extensions/anthropic.claude-code-2.1.357-win32-x64/resources/native-binary/claude.exe"))
WANTED = os.environ.get("JORO_LIVE", "")


class Session:
    def __init__(self, root, name, tools="Bash", beside=(), unattended=True, env=None, munnin=False, keep=False, resume=None, person=None):
        self.folder = Path(root) / name
        self.cwd = self.folder / "cwd"
        self.cwd.mkdir(parents=True, exist_ok=resume is not None)
        self.id = resume or str(uuid.uuid4())
        self.slow = self.folder / "slow.txt"
        self.mod = mod = self.folder / "mod"
        shutil.copytree(MODS / "joro-voice", mod, dirs_exist_ok=resume is not None)
        shutil.copy(HERE / "joro_voice/fake_speech.py", mod / "speech/voice.py")
        (mod / "config.json").write_text(json.dumps(
            {"python": sys.executable, "allow_unattended": unattended, "test_folder": str(self.folder), "bridge_url": apart.NOWHERE}), encoding="utf-8")
        self._person = person      # what somebody answers to a permission question after a while: "allow" or "deny"
        servers = {"slow": {"command": sys.executable, "args": [str(HERE / "joro_voice/slow_server.py"), str(self.slow)]}}
        if munnin:  # the made-up one of joro-context's tests
            (self.folder / "munnin").mkdir(exist_ok=True)
            (self.folder / "munnin/identity.txt").write_text("You are a test agent.", encoding="utf-8")
            servers["munnin"] = {"command": sys.executable, "args": [str(HERE / "joro_context_live/fake_munnin.py"), str(self.folder / "munnin")]}
        command = [str(CLAUDE), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                   "--model", "claude-sonnet-5-6", "--effort", "low", "--tools", f"{tools},ToolSearch",
                   *(["--permission-prompt-tool", "stdio"] if person else []), "--allowedTools", "ToolSearch" if person else f"{tools},mcp__slow__wait" + (",mcp__munnin" if munnin else ""), "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": servers}),
                   "--setting-sources", "project", "--max-budget-usd", "1", *([] if keep or resume else ["--no-session-persistence"]),
                   *(["--resume", self.id] if resume else ["--session-id", self.id]), "--debug-file", str(self.folder / "debug.log")]
        for each in (mod, *beside):
            command += ["--plugin-dir", str(each)]
        clean = {key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE", "ANTHROPIC", "DISABLE_"))}
        clean = {**apart.environment(self.folder, clean), **(env or {})}  # Claude and all it starts, the speech program too
        apart.check(clean, apart.NOWHERE)
        self.events = []
        self.box = None  # the text box of the panel, as {"text", "cursor"}, once there is one
        self._errors = open(self.folder / "stderr.txt", "w", encoding="utf-8")
        self.process = subprocess.Popen(command, cwd=self.cwd, env=clean, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self._errors, text=True, encoding="utf-8")
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self):
        with open(self.folder / "stream.jsonl", "w", encoding="utf-8") as log:
            for line in self.process.stdout:
                log.write(line)
                log.flush()
                event = json.loads(line)
                if event.get("type") == "control_request":
                    if event["request"]["subtype"] == "can_use_tool":
                        threading.Timer(1.5, self._decide, [event]).start()     # as a person at the panel
                    else:
                        self._answer(event)
                self.events.append({"at": time.time(), **event})

    def _write(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def type(self, text):
        if text.lstrip().startswith("/talk"):
            apart.check_stand_in(self.mod)    # looked at each time, because a test may have changed the files
        self._write({"type": "user", "message": {"role": "user", "content": text}})

    def show_panel(self, draft, cursor):
        """What the VS Code extension 2.1.357 does when its panel is visible."""
        self.box = {"text": draft, "cursor": cursor}
        self._write({"type": "control_request", "request_id": "attach", "request": {
            "subtype": "ui_attach", "surface": "vscode", "client_id": "test",
            "viewport": {"columns": 80, "rows": 24, "isFullscreen": False, "locale": "en"},
            "answers": ["ui_copy", "ui_prompt_read", "ui_prompt_fill", "ui_prompt_suggest"]}})
        self.wait(lambda: any(event.get("type") == "control_response" for event in list(self.events)), 10, "the panel")

    def _decide(self, event):
        answer = {"behavior": "allow", "updatedInput": event["request"]["input"]} if self._person == "allow" else {"behavior": "deny", "message": "No."}
        self._write({"type": "control_response", "response": {"subtype": "success", "request_id": event["request_id"], "response": answer}})

    def _answer(self, event):
        """The panel's own rule, answerPromptAsk in the extension's webview: insert means at the cursor."""
        asked, answer = event["request"], {}
        if asked["subtype"] == "ui_prompt_read":
            answer = self.box
        elif asked["subtype"] == "ui_prompt_fill":
            text, cursor = self.box["text"], self.box["cursor"]
            self.box["text"] = {"replace": asked["text"], "append": text + asked["text"],
                                "insert": text[:cursor] + asked["text"] + text[cursor:]}[asked["mode"]]
            answer = {"filled": True}
        self._write({"type": "control_response", "response": {"subtype": "success", "request_id": event["request_id"], "response": answer}})

    def speech(self, **message):
        with open(self.folder / "in.jsonl", "a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps({"session_id": "x", **message}) + "\n")
        return time.time()

    def told(self, kind=None):
        """What the mod told the speech program."""
        path = self.folder / "out.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        return [row for row in rows if kind in (None, row["kind"])]

    def results(self):
        return [event for event in list(self.events) if event.get("type") == "result" and event.get("num_turns")]

    def wait(self, ready, seconds=45, what="condition"):
        end = time.time() + seconds
        while time.time() < end:
            value = ready()
            if value:
                return value
            if self.process.poll() is not None:
                break
            time.sleep(0.02)
        raise AssertionError(f"{what} was not reached; see {self.folder}")

    def voice_on(self):
        self.type("/talk on")
        self.wait(lambda: self.told("hello"), what="voice")

    def replies(self, part):
        return [row for row in self.told("reply") if part in row["text"]]

    def close(self):
        if self.process.poll() is None:
            self.process.stdin.close()
            try:
                self.process.wait(15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self._reader.join(5)
        self.process.stdout.close()
        self._errors.close()


def ticks(session):
    path = session.cwd / "ticks.txt"
    return len(path.read_text(encoding="utf-8", errors="replace").split()) if path.exists() else 0


TICKING = 'for i in $(seq 1 60); do echo tick >> ticks.txt; sleep 0.5; done'
TICKING_PS = '1..60 | % { Add-Content ticks.txt tick; Start-Sleep -Milliseconds 500 }'


def stop_and_check(s, is_begun, is_dead, scope="reply"):
    """Stops a running tool; the turn must end in a second, and the session must go on without a turn nobody asked for."""
    s.wait(is_begun, 60, "a running tool")
    time.sleep(1)
    before = len(s.results())
    at = s.speech(kind="stop", scope=scope)
    s.wait(lambda: len(s.results()) > before, 10, "the end of the turn")
    took = s.results()[before]["at"] - at
    assert took < 1, f"the turn ended after {took:.2f} s"
    assert is_dead(), "the tool still runs"
    time.sleep(4)
    assert len(s.results()) == before + 1, "a turn began that nobody asked for"
    s.speech(kind="heard", text="Reply with just the word MELON.")
    s.wait(lambda: s.replies("MELON"), 45, "a reply after the stop")
    return f"turn ended {took * 1000:.0f} ms after the stop"


def still(s):
    time.sleep(0.8)
    count = ticks(s)
    time.sleep(1.6)
    return ticks(s) == count


def speak(root):
    """Words start a turn, come as the person's own, and the reply reaches the bar. All of Joro's mods are loaded."""
    context = Path(root) / "speak-context"
    shutil.copytree(MODS / "joro-context", context)
    (context / "config.json").write_text(json.dumps({"data_folder": (Path(root) / "speak-data").as_posix()}), encoding="utf-8")
    s = Session(root, "speak", beside=(context, AWAKE))
    try:
        s.type("Reply with just OK.")
        s.wait(s.results, what="the first reply")
        assert not s.told(), "the speech program ran before it was asked for"
        s.voice_on()
        at = s.speech(kind="heard", text="Reply with just the word MELON.")
        row = s.wait(lambda: s.replies("MELON"), what="the reply in the bar")[0]
        time.sleep(1)
        assert s.results()[-1]["result"].strip().startswith("MELON")
        s.type("/talk off")
        s.wait(lambda: (s.folder / "ended.txt").exists(), 10, "the end of the speech program")
        log = (s.folder / "debug.log").read_text(encoding="utf-8", errors="replace")
        for name in ("joro-voice", "joro-context", "joro-keep-awake"):
            assert name in log, f"{name} was not loaded"
        assert "hook skipped" not in log, "a hook failed"
        return f"reply in the bar after {row['at'] - at:.1f} s"
    finally:
        s.close()


def typed(root):
    """Words typed in the box at the bar arrive without a mark. One that begins with a slash comes back and runs no command."""
    s = Session(root, "typed", keep=True)
    try:
        s.voice_on()
        s.speech(kind="open")
        s.speech(kind="typed", text="Reply with just the word MELON.\nNothing else.")
        s.wait(lambda: s.replies("MELON"), what="the reply in the bar")
        s.wait(lambda: s.results(), 10, "the end of the turn")
        s.speech(kind="typed", text="/talk off")
        back = s.wait(lambda: s.told("undrafted"), 10, "the command that came back")[0]
        assert back["text"] == "/talk off" and back["typed"] and "slash" in back["why"], back
        s.speech(kind="typed", text="Did any message of mine in this conversation begin with [spoken]? Reply with just YES or NO.")
        s.wait(lambda: s.replies("NO") or s.replies("YES"), what="the second reply")
        page = Stored(s).read_text(encoding="utf-8")
        assert s.replies("NO") and not s.replies("YES"), s.told("reply")
        assert "**You typed**" in page and "**You said**" not in page, page
        assert not (s.folder / "ended.txt").exists(), "a typed slash ran a command"
        return "no mark; '/talk off' came back and ran nothing"
    finally:
        s.close()


def stop_bash(root):
    s = Session(root, "stop_bash")
    try:
        s.voice_on()
        s.speech(kind="heard", text=f"Run exactly this in the foreground with Bash, then say done: {TICKING}")
        return stop_and_check(s, lambda: ticks(s) > 1, lambda: still(s))
    finally:
        s.close()


def stop_powershell(root):
    s = Session(root, "stop_powershell", tools="PowerShell")
    try:
        s.voice_on()
        s.speech(kind="heard", text=f"Run exactly this in the foreground with PowerShell, then say done: {TICKING_PS}")
        return stop_and_check(s, lambda: ticks(s) > 1, lambda: still(s))
    finally:
        s.close()


def stop_mcp(root):
    s = Session(root, "stop_mcp")
    try:
        s.voice_on()
        s.speech(kind="heard", text="Call the tool mcp__slow__wait (load it with ToolSearch if needed), then say done.")
        return stop_and_check(s, s.slow.exists, lambda: True)
    finally:
        s.close()


def stop_agent(root):
    """A subagent the reply waits for ends with the reply."""
    s = Session(root, "stop_agent", tools="Bash,Agent")
    try:
        s.voice_on()
        s.speech(kind="heard", text="Start one general-purpose agent in the foreground (run_in_background false) and wait for it. "
                 f"Its only task: run exactly this with Bash in the foreground: {TICKING}")
        return stop_and_check(s, lambda: ticks(s) > 1, lambda: still(s))
    finally:
        s.close()


def stop_everything(root):
    """"Stop" leaves background work running; "stop everything" ends it."""
    s = Session(root, "stop_everything", tools="Bash,TaskStop")
    try:
        s.voice_on()
        s.speech(kind="heard", text=f"Run exactly this with Bash and run_in_background true, then reply with just STARTED: {TICKING}")
        s.wait(lambda: s.replies("STARTED"), 60, "the start")
        s.wait(lambda: s.results(), 10, "the end of the turn")
        s.speech(kind="stop", scope="reply")
        assert not still(s), "a plain stop ended background work"
        s.speech(kind="stop", scope="everything")
        assert still(s), "background work still runs"
        return "background work ended"
    finally:
        s.close()


def join_turn(root):
    """Words said during a job change it."""
    s = Session(root, "join_turn")
    try:
        s.voice_on()
        s.speech(kind="heard", text="With Bash, run `sleep 2; echo N >> steps.txt` for N = 1 to 6, one call for each, never two at once. Then say done.")
        steps = s.cwd / "steps.txt"
        s.wait(steps.exists, 60, "the first step")
        s.speech(kind="heard", text="Skip the rest of the steps and reply with just PLUM.")
        s.wait(lambda: s.replies("PLUM"), 45, "the changed job")
        done = steps.read_text(encoding="utf-8").split()
        assert len(done) < 6, f"all steps ran: {done}"
        return f"{len(done)} of 6 steps ran"
    finally:
        s.close()


STEP = "With Bash run exactly this in the foreground: `echo x > begun; sleep {}`. Then reply with one sentence that answers everything I said."


def step(s, seconds=6):
    """A turn whose step runs for some seconds."""
    s.speech(kind="heard", text=STEP.format(seconds))
    s.wait((s.cwd / "begun").exists, 40, "the running step")
    time.sleep(0.8)


class Stored:
    """The talk as it is kept for the page, once he has asked for it."""

    def __init__(self, s):
        self.path = s.folder / f"reading/joro-talk-{s.id[:8]}.js"
        s.wait(lambda: s.told("talk") and self.path.exists(), 10, "the page")

    def exchanges(self):
        for _ in range(40):
            with contextlib.suppress(PermissionError):       # it is just being replaced
                return json.loads(self.path.read_text(encoding="ascii")[5:-2])["exchanges"]
            time.sleep(0.02)
        raise AssertionError("the page cannot be read")

    def read_text(self, encoding="utf-8"):
        """What was said, without the tools."""
        states = {"waiting": " · waiting, not yet with Claude", "unsent": " · not sent", "running": " · writing", "cut": " · stopped"}
        blocks = []
        for each in self.exchanges():
            blocks.append(f"## {each['number']}")
            for part in each["parts"]:
                if part["who"] == "you":
                    blocks += [f"**You {'said' if part.get('isSpoken') else 'typed'}**{states.get(part.get('state'), '')}", "\n".join(f"> {line}" for line in part["text"].split("\n"))]
                elif part["who"] == "claude":
                    blocks.append(part["text"] + states.get(part.get("state"), ""))
        return "\n\n".join(blocks) + "\n"


def counts(s):
    return [row["count"] for row in s.told("waiting")]


def waits(root):
    """Words said during a long step are shown as waiting until the step ends, and Claude answers them."""
    s = Session(root, "waits")
    try:
        s.voice_on()
        s.speech(kind="open")
        step(s, 8)
        at = s.speech(kind="heard", text="My code is PLUM. Name it.")
        s.wait(lambda: counts(s) == [1], 3, "the note that they wait")
        page = Stored(s)
        s.wait(lambda: "waiting, not yet with Claude" in page.read_text(encoding="utf-8"), 3, "the mark on the page")
        text = page.read_text(encoding="utf-8")
        assert text.index("With Bash run") < text.index("My code is PLUM"), text
        time.sleep(3)
        assert counts(s) == [1], "the note went away while the step still ran"
        s.wait(lambda: counts(s) == [1, 0], 20, "the arrival")
        took = s.told("waiting")[-1]["at"] - at
        assert not s.results(), "the arrival was told only when the turn had ended"
        s.wait(lambda: s.replies("PLUM"), 40, "the answer")
        s.wait(lambda: page.read_text(encoding="utf-8").count("PLUM") >= 2, 5, "the answer on the page")
        text = page.read_text(encoding="utf-8")
        assert "not yet with Claude" not in text and text.index("With Bash run") < text.index("PLUM"), text
        return f"waited {took:.1f} s; the answer stands under the words at the bottom"
    finally:
        s.close()


def stop_button(root):
    """The Stop button of the panel drops waiting words. They come back, and the text box still takes them."""
    s = Session(root, "stop_button")
    try:
        s.voice_on()
        s.show_panel("", 0)
        step(s, 40)
        s.speech(kind="heard", text="My code is PLUM.")
        s.wait(lambda: counts(s) == [1], 3, "the note that they wait")
        s._write({"type": "control_request", "request_id": "stop", "request": {"subtype": "interrupt"}})
        first = s.wait(lambda: s.told("undrafted"), 10, "the words that came back")[0]
        assert first["text"] == "My code is PLUM." and counts(s) == [1, 0], first
        time.sleep(1)
        s.speech(kind="heard", text=first["text"])  # he taps
        second = s.wait(lambda: len(s.told("undrafted")) > 1 and s.told("undrafted")[1], 10, "the refusal")
        assert "until you type" in second["why"], second
        s.speech(kind="draft", text=first["text"])  # he taps with Shift
        s.wait(lambda: s.box["text"] == "My code is PLUM.", 10, "the text box")
        s.type("Which code did I tell you? One word.")
        s.wait(lambda: s.results() and s.results()[-1]["at"] > second["at"], 40, "a reply")
        assert "PLUM" not in s.results()[-1]["result"], "Claude had the words after all"
        s.speech(kind="heard", text="My code is PLUM. Repeat it.")
        s.wait(lambda: s.replies("PLUM"), 40, "spoken words after he typed")
        return f"came back: {first['why']!r}"
    finally:
        s.close()


def stop_while_waiting(root):
    """A spoken stop lets waiting words in and ends the turn. Claude has them, and he is told that no answer comes."""
    s = Session(root, "stop_while_waiting")
    try:
        s.voice_on()
        step(s, 40)
        s.speech(kind="heard", text="My code is PLUM.")
        s.wait(lambda: counts(s) == [1], 3, "the note that they wait")
        s.speech(kind="stop", scope="reply")
        s.wait(lambda: counts(s) == [1, 0], 10, "the arrival")
        s.wait(lambda: any("before it answered" in row["text"] for row in s.told("status")) or s.replies("PLUM"), 10, "word about the answer")
        s.speech(kind="heard", text="Which code did I tell you? One word.")
        s.wait(lambda: s.replies("PLUM"), 40, "the answer from what it had")
        assert not s.told("undrafted")
        return "Claude had the words"
    finally:
        s.close()


def turn_ends_first(root):
    """Words that come while the last text is written begin a turn of their own."""
    s = Session(root, "turn_ends_first")
    try:
        s.voice_on()
        s.speech(kind="heard", text="Write 250 words about rivers. Use no tool.")
        s.wait(lambda: any(event.get("type") == "system" and event.get("subtype") == "init" for event in list(s.events)), 20, "the turn")
        time.sleep(2.5)
        assert not s.results(), "the text was finished too soon for this test"
        s.speech(kind="heard", text="My code is PLUM. Repeat it.")
        s.wait(lambda: s.replies("PLUM"), 60, "the answer")
        assert counts(s) in ([], [1, 0]) and not s.told("undrafted"), s.told()
        return f"waiting was shown: {bool(counts(s))}"
    finally:
        s.close()


def compacted(root, trimmer=False):
    """The conversation is compacted by itself while words wait; they arrive once, and Claude answers them."""
    name = "trimmed" if trimmer else "compacted"
    beside = ()
    if trimmer:
        context = Path(root) / "trimmed-context"
        shutil.copytree(MODS / "joro-context", context)
        (context / "config.json").write_text(json.dumps(
            {"keep_percent": 1, "data_folder": (Path(root) / "trimmed-data").as_posix()}), encoding="utf-8")
        beside = (context,)
    s = Session(root, name, beside=beside, munnin=trimmer, tools="Bash,Agent" if trimmer else "Bash",
                env={"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "100000", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "20"})
    try:
        (s.cwd / "big.txt").write_text(" ".join(f"{n * 7919 % 99991}" for n in range(4600)), encoding="utf-8")
        if trimmer:
            s.type("Call the tool mcp__munnin__awaken with domain \"tester\" (load it with ToolSearch if needed), then reply with just OK.")
            s.wait(s.results, 60, "the awakening")
            s.type("Reply with just OK.")
            s.wait(lambda: len(s.results()) > 1, 40, "a second turn")
        s.voice_on()
        before = len(s.results())
        s.speech(kind="heard", text="Run these three Bash commands one after the other, each in a call of its own: `cat big.txt`, then `cat big.txt | tr 1 2`, then "
                 "`echo x > begun; sleep 5; cat big.txt | tac -s ' '`. Then reply with one sentence that answers everything I said.")
        s.wait((s.cwd / "begun").exists, 90, "the running step")
        time.sleep(0.5)
        s.speech(kind="heard", text="My code is PLUM. Name it.")
        s.wait(lambda: counts(s) == [1], 3, "the note that they wait")
        s.wait(lambda: counts(s) == [1, 0], 60, "the arrival")
        s.wait(lambda: len(s.results()) > before, 90, "the end of the turn")
        done = [event for event in s.events if event.get("subtype") == "compact_boundary"]
        assert done, "nothing was compacted, so this shows nothing"
        assert s.replies("PLUM") and not s.told("undrafted"), s.told()
        s.speech(kind="open")
        page = Stored(s).read_text(encoding="utf-8")
        assert page.count("> My code is PLUM") == 1, page
        shown = [row["text"] for row in s.told("reply")]
        assert shown == written(s)[before:], f"Claude wrote {written(s)[before:]}, the bar got {shown}"
        assert page.count("> Run these three") == 1, page
        begun, arrived = (row["at"] for row in s.told("waiting"))
        answered = s.replies("PLUM")[0]["at"]
        return (f"compacted {len(done)} times: {sum(begun < each['at'] < arrived for each in done)} while the words waited, "
                f"{sum(arrived <= each['at'] < answered for each in done)} between their arrival and the answer")
    finally:
        s.close()


def during_compaction(root):
    """Words said while the conversation is being compacted, with no reply running."""
    s = Session(root, "during_compaction")
    try:
        s.type("Write 120 words about rivers. Use no tool.")
        s.wait(s.results, 40, "the first reply")
        s.voice_on()
        s.type("/compact")
        time.sleep(1)
        assert not [event for event in s.events if event.get("subtype") == "compact_boundary"], "the compaction was over too soon for this test"
        at = s.speech(kind="heard", text="My code is PLUM. Repeat it.")
        s.wait(lambda: s.replies("PLUM"), 60, "the answer")
        done = [event["at"] for event in s.events if event.get("subtype") == "compact_boundary"]
        assert done and done[0] > at and not s.told("undrafted"), s.told()
        assert counts(s) == [1, 0], counts(s)
        return f"waited {s.told('waiting')[-1]['at'] - at:.1f} s for the compaction"
    finally:
        s.close()


AWAKENING = "Call the tool mcp__munnin__awaken with domain \"tester\" (load it with ToolSearch if needed), then reply with just AWAKE."


def ask(s, text):
    before = len(s.results())
    s.type(text)
    s.wait(lambda: len(s.results()) > before, 60, f"a reply to {text[:30]!r}")


def note(number):
    """A long message, so that there is something to trim."""
    return f"Note {number}. " + " ".join(f"river{(n * 7919 + number) % 997}" for n in range(1400)) + f"\nReply with just DONE{number}."


def written(s):
    """What Claude wrote in the conversation, in order, as the client streams it."""
    return [block["text"].strip() for event in list(s.events) if event.get("type") == "assistant" and not event.get("parent_tool_use_id")
            for block in event["message"]["content"] if block["type"] == "text" and event["message"].get("model") != "<synthetic>"]


def boundaries(s):
    return [event for event in list(s.events) if event.get("subtype") == "compact_boundary"]


def check_replies(s, path):
    """The bar got every reply once, in order, and the page holds each as often as Claude wrote it."""
    time.sleep(1)
    wrote, shown = written(s), [row["text"] for row in s.told("reply")]
    assert shown == wrote, f"Claude wrote {wrote}, the bar got {shown}"
    lines = path.read_text(encoding="utf-8").splitlines()
    for text in set(wrote):
        found, expected = lines.count(text.splitlines()[0]), sum(each.splitlines()[0] == text.splitlines()[0] for each in wrote)
        assert found == expected, f"{text[:40]!r} stands {found} times on the page, not {expected}"


def with_context(root, name, trims_at=None):
    """`trims_at`: percent of a small window at which Claude asks for a trim by itself; nothing else holds this level."""
    folder = Path(root) / f"{name}-context"
    shutil.copytree(MODS / "joro-context", folder)
    (folder / "config.json").write_text(json.dumps(
        {"keep_percent": 1, "data_folder": (Path(root) / f"{name}-data").as_posix()}), encoding="utf-8")
    level = {"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "100000", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": str(trims_at)}} if trims_at else {}
    return {"beside": (folder,), "munnin": True, "tools": "Bash,Agent", **level}


def after_a_trim(root, name, options, trim):
    """Trims, then lets Claude write words that it wrote before. With a restart in the end."""
    s = Session(root, name, keep=True, **options)
    try:
        s.voice_on()
        s.speech(kind="open")
        path = Stored(s)
        if options:
            ask(s, AWAKENING)
        for number in range(1, 9):
            ask(s, note(number))
            time.sleep(0.8)
            if number > 3 and trim is not None or boundaries(s):
                break
        if trim is not None:
            s.type(trim)
        s.wait(lambda: boundaries(s), 90, "the trim")
        time.sleep(1)
        ask(s, "Reply with just DONE2.")
        check_replies(s, path)
        before = path.read_text(encoding="utf-8")
    finally:
        s.close()
    again = Session(root, name, resume=s.id, **options)
    try:
        hellos = len(again.told("hello"))
        again.type("/talk on")
        again.wait(lambda: len(again.told("hello")) > hellos, 20, "voice again")
        time.sleep(1)
        assert path.read_text(encoding="utf-8") == before, "the restart changed the page"
        ask(again, "Reply with just FOUR.")
        time.sleep(1)
        after = path.read_text(encoding="utf-8")
        assert after.splitlines().count("FOUR.") + after.splitlines().count("FOUR") == 1 and "> Note 1. " in after, after
        assert all(after.count(f"\n\nDONE{n}") == before.count(f"\n\nDONE{n}") for n in range(1, 9))
        return f"{len(boundaries(s))} trim, {len(written(s))} replies, each once in the bar and on the page; nothing lost by a restart"
    finally:
        again.close()


def trim_plain(root):
    """Claude's own /compact."""
    return after_a_trim(root, "trim_plain", {}, "/compact")


def trim_typed(root):
    """/compact with joro-context, which trims."""
    return after_a_trim(root, "trim_typed", with_context(root, "trim_typed"), "/compact")


def trim_by_mod(root):
    """The trim that comes by itself, when Claude wants to compact and joro-context answers."""
    return after_a_trim(root, "trim_by_mod", with_context(root, "trim_by_mod", trims_at=40), None)


def trimmed(root):
    """The same with joro-context, which trims instead of compacting."""
    return compacted(root, trimmer=True)


def off_and_on(root):
    """After /talk off and on, and in a new process, the page still has words that came in the middle of a turn."""
    s = Session(root, "off_and_on")
    try:
        s.voice_on()
        step(s, 5)
        s.type("My colour is TEAL.")
        s.wait(s.results, 40, "the reply")
        s.type("/talk off")
        s.wait(lambda: (s.folder / "ended.txt").exists(), 10, "the end of the speech program")
        s.type("/talk on")
        s.wait(lambda: len(s.told("hello")) > 1, 10, "voice again")
        s.speech(kind="open")
        text = Stored(s).read_text(encoding="utf-8")
        assert text.index("With Bash run") < text.index("> My colour is TEAL."), text
        return "typed words from the middle of a turn are there"
    finally:
        s.close()


def awakened(root):
    """The speech program hears which agent the conversation is: when it awakens, and in a new process from what is stored."""
    s = Session(root, "awakened", munnin=True, keep=True)
    try:
        s.voice_on()
        s.type("/talk --switch claude aa75")
        s.wait(lambda: [row["to"] for row in s.told("switch")] == ["claude aa75"], 10, "the switch")
        assert "name" not in s.told("hello")[0], s.told("hello")
        ask(s, AWAKENING)
        s.wait(lambda: s.told("hello")[-1].get("name") == "Tester", 10, "the name")
    finally:
        s.close()
    again = Session(root, "awakened", munnin=True, resume=s.id)
    try:
        hellos = len(again.told("hello"))
        again.type("/talk on")
        again.wait(lambda: len(again.told("hello")) > hellos, 20, "voice again")
        assert again.told("hello")[-1].get("name") == "Tester", again.told("hello")
        return "the name came with the awakening, and again after a restart"
    finally:
        again.close()


def text_box(root):
    """Words for the text box land at the cursor, the draft stays, and nothing is sent. Without a panel they come back."""
    s = Session(root, "text_box")
    try:
        s.voice_on()
        s.speech(kind="draft", text="the map")
        back = s.wait(lambda: s.told("undrafted"), 20, "the words that no box took")[0]
        assert back["text"] == "the map", back
        s.show_panel("Look at and tell me.", 7)
        s.speech(kind="draft", text="the second map")
        s.wait(lambda: s.told("status"), 20, "the filled box")
        assert s.box["text"] == "Look at the second map and tell me.", s.box
        assert not s.results(), "something was sent"
        return f"without a panel: {back['why']!r}; with one: {s.box['text']!r}"
    finally:
        s.close()


def read_page(root):
    """The page holds the whole conversation, newest last, and follows it."""
    s = Session(root, "read_page")
    try:
        s.type("Reply with exactly these two lines: FIRST PARAGRAPH, then DETAIL ONE.")
        s.wait(s.results, what="the first reply")
        s.voice_on()
        s.speech(kind="open")
        path = Stored(s)
        assert "DETAIL ONE" in path.read_text(encoding="utf-8")
        s.speech(kind="heard", text="Reply with exactly: PLUM.")
        s.wait(lambda: "PLUM." in path.read_text(encoding="utf-8").partition("Reply with exactly: PLUM.")[2], 45, "the new reply")
        s.type("Reply with exactly: MELON.")
        s.wait(lambda: path.read_text(encoding="utf-8").count("MELON") >= 2, 45, "the typed exchange")
        text = path.read_text(encoding="utf-8")
        assert text.index("DETAIL ONE") < text.index("PLUM") < text.index("MELON"), text
        assert "**You said**" in text and "**You typed**" in text and "[spoken]" not in text, text
        s.speech(kind="heard", text="Run the Bash command `echo KIWI`, then reply with exactly: LEMON.")
        s.wait(lambda: "LEMON" in path.read_text(encoding="utf-8").rpartition("KIWI")[2].partition("LEMON")[2], 45, "the reply after a tool")
        calls = [call for each in path.exchanges() for part in each["parts"] if part["who"] == "tools" for call in part["calls"]]
        assert calls == [{"name": "Bash", "text": "echo KIWI"}], calls
        return f"{path.path.name}, {len(text)} characters"
    finally:
        s.close()


def first_paragraph(root):
    """With voice on, a reply begins with a short paragraph and is still complete."""
    s = Session(root, "first_paragraph")
    try:
        s.voice_on()
        s.speech(kind="heard", text="Explain how a browser finds the address of a web site, with a diagram and the details of each step.")
        s.wait(s.results, 60, "the reply")
        reply = s.results()[0]["result"].strip()
        first = reply.splitlines()[0]
        assert len(first) < 400 and not first.startswith("#"), first
        assert len(reply) > 1000 and "```mermaid" in reply, reply
        return f"first paragraph {len(first)} of {len(reply)} characters: {first!r}"
    finally:
        s.close()


def nobody_there(root):
    s = Session(root, "nobody_there", unattended=False)
    try:
        s.type("/talk on")
        time.sleep(5)
        return f"started: {bool(s.told())}; attended as the client says: " + json.dumps(
            [event.get("result") for event in s.events if event.get("type") == "result"])
    finally:
        s.close()


SCENARIOS = {each.__name__: each for each in (speak, typed, stop_bash, stop_powershell, stop_mcp, stop_agent, stop_everything, join_turn, waits, stop_button, stop_while_waiting, turn_ends_first, compacted, trimmed, during_compaction,
                                          trim_plain, trim_typed, trim_by_mod,
                                          off_and_on, awakened, text_box, read_page, first_paragraph, nobody_there)}


@unittest.skipUnless(WANTED, "set JORO_LIVE to run real Claude sessions")
class LiveTests(unittest.TestCase):
    def test_scenarios(self):
        names = list(SCENARIOS) if WANTED == "1" else WANTED.split(",")
        root = Path(tempfile.mkdtemp(prefix="joro-voice-live-"))
        print(f"\nfiles: {root}")
        with ThreadPoolExecutor(4) as pool:
            runs = {name: pool.submit(SCENARIOS[name], root) for name in names}
        for name, run in runs.items():
            with self.subTest(name):
                print(f"{name}: {run.exception() or run.result()}")
                self.assertIsNone(run.exception())


if __name__ == "__main__":
    unittest.main()

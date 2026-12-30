"""Drive one long-lived Claude Code session for the live tests, as the VS Code extension does."""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "joro_voice"))
import apart  # noqa: E402

CLAUDE = Path(os.environ.get(
    "JORO_CLAUDE_EXE",
    Path.home() / ".vscode/extensions/anthropic.claude-code-2.1.357-win32-x64/resources/native-binary/claude.exe"))
MODEL = "claude-sonnet-5-6"


class Session:
    """One test session in its own folder: cwd/, control/ (the fake Munnin), stream.jsonl, debug.log."""

    def __init__(self, folder, mods=(), env=None, settings=None, resume=None, keep=False, budget="2", tools="Read,Agent",
                 hermod=False):
        self.folder = Path(folder)
        self.cwd, self.control = self.folder / "cwd", self.folder / "control"
        for path in (self.cwd, self.control):
            path.mkdir(parents=True, exist_ok=True)
        identity = self.control / "identity.txt"
        if not identity.exists():
            identity.write_text("You are a test agent.", encoding="utf-8")
        self.id = resume or str(uuid.uuid4())
        config = {"mcpServers": {"munnin": {"command": sys.executable,
                                            "args": [str(HERE / "fake_munnin.py"), str(self.control)]}}}
        if hermod:
            config["mcpServers"]["hermod"] = {"command": sys.executable, "args": [str(HERE / "fake_hermod.py"), str(self.control)]}
        command = [str(CLAUDE), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                   "--model", MODEL, "--effort", "low", "--tools", f"{tools},ToolSearch",
                   "--permission-mode", "default", "--permission-prompt-tool", "stdio", "--strict-mcp-config", "--mcp-config", json.dumps(config),
                   "--setting-sources", "project", "--max-budget-usd", budget,
                   "--debug-file", str(self.folder / f"debug-{time.time_ns()}.log"),
                   *(["--resume", self.id] if resume else ["--session-id", self.id]),
                   *([] if keep or resume else ["--no-session-persistence"]),
                   *(["--settings", json.dumps(settings)] if settings else [])]
        for mod in mods:
            command += ["--plugin-dir", str(mod)]
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "DISABLE_"))}
        clean = apart.environment(self.folder, clean)  # no worker of this PC can be seen or stopped
        self.events = []
        self.asked = []  # every permission question, as the client put it
        self._writing = threading.Lock()
        self._errors = open(self.folder / "stderr.txt", "a", encoding="utf-8")
        self.process = subprocess.Popen(command, cwd=self.cwd, env={**clean, **(env or {})}, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=self._errors, text=True, encoding="utf-8")
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self):
        with open(self.folder / "stream.jsonl", "a", encoding="utf-8") as log:
            for line in self.process.stdout:
                log.write(line)
                log.flush()
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "control_request" and event["request"].get("subtype") == "can_use_tool":
                    self._answer(event)
                self.events.append(event)

    def _answer(self, event):
        """Answer a permission question as a user would who is only at the main conversation.

        What an agent in the background asks is refused, so a save that has to ask fails its scenario.
        """
        question = event["request"]
        self.asked.append(question)
        answer = {"behavior": "deny", "message": "Nobody is there to answer."} if question.get("agent_id") else \
            {"behavior": "allow", "updatedInput": question["input"]}
        self._write({"type": "control_response",
                     "response": {"subtype": "success", "request_id": event["request_id"], "response": answer}})

    def _write(self, message):
        with self._writing:
            self.process.stdin.write(json.dumps(message) + "\n")
            self.process.stdin.flush()

    def results(self, commands=False):
        """Finished replies. A slash command also ends in a result, but in none of its own turns."""
        return [e for e in list(self.events) if e.get("type") == "result" and (commands or e.get("num_turns"))]

    def calls(self, name=None):
        path = self.control / "calls.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        return [row for row in rows if name in (None, row["tool"])]

    def wait(self, ready, seconds=90, what="condition"):
        end = time.time() + seconds
        while time.time() < end:
            value = ready()
            if value:
                return value
            if self.process.poll() is not None:
                break
            time.sleep(0.1)
        raise TimeoutError(f"{what} not reached; see {self.folder}")

    def send(self, text):
        self._write({"type": "user", "message": {"role": "user", "content": text}})

    def interrupt(self):
        """Stop the running turn, as the Stop button does."""
        self._write({"type": "control_request", "request_id": str(uuid.uuid4()), "request": {"subtype": "interrupt"}})

    def ask(self, text, seconds=60):
        """Send one message and return the text of the next finished reply."""
        command = text.startswith("/")
        before = len(self.results(command))
        self.send(text)
        self.wait(lambda: len(self.results(command)) > before, seconds, f"a reply to {text[:40]!r}")
        return self.results(command)[before].get("result") or ""

    def close(self):
        if self.process.poll() is None:
            self.process.stdin.close()
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self._reader.join(5)
        self.process.stdout.close()
        self._errors.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

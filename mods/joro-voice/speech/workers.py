"""Einherjar's workers on this PC: the spoken "stop everything", and a question that waits for the user.

Each open worker has a file, `open/<id>.json` in Einherjar's folder. Of it this uses `state`, `task`,
`folder`, `question.text` and `with_user`: the agent has brought the question to the user.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

MOST = 220


def usual_folder():
    named = os.environ.get("EINHERJAR_CONFIG_DIR", "").strip()
    return Path(named) if named else Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "einherjar"


class Workers:
    def __init__(self, folder=None, command="einherjar"):
        self._open, self._command = Path(folder or usual_folder()) / "open", command

    def _files(self):
        try:
            return sorted(self._open.glob("*.json"))
        except OSError:
            return []

    def question(self):
        """What a worker asks the user, in one line, or nothing."""
        for path in self._files():
            try:
                worker = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # it is being replaced, or the worker has just closed
            if isinstance(worker, dict) and worker.get("state") == "asking" and worker.get("with_user"):
                name = worker.get("task") or Path(str(worker.get("folder", ""))).name or "A worker"
                text = " ".join(f"{name} asks: {(worker.get('question') or {}).get('text', '')}".split())
                return text if len(text) <= MOST else text[:MOST - 1] + "…"
        return ""

    def stop_all(self):
        """Interrupts every worker. False when that did not work for all; they stay open."""
        if not self._files():
            return True
        command = shutil.which(self._command)
        if command is None:
            return False
        try:
            done = subprocess.run([command, "stop", "--all"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return done.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False


class Watch:
    """Looks for a question twice a second and hands on what is new."""

    def __init__(self, workers, on_question):
        self._workers, self._on_question, self._stop = workers, on_question, threading.Event()
        threading.Thread(target=self._run, name="workers", daemon=True).start()

    def stop(self):
        self._stop.set()

    def _run(self):
        last = ""
        while not self._stop.is_set():
            question = self._workers.question()
            if question != last:
                self._on_question(question)
                last = question
            self._stop.wait(0.5)

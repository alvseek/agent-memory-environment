"""Einherjar's workers on this PC, for as long as Einherjar has no connector of its own there.

This is the one place that knows Einherjar. It speaks a connector's messages from inside, so a real connector takes
its place without a change anywhere else. When that has proven itself, this file goes, and its line in voice.py.

Each open worker has a file, `open/<id>.json` in Einherjar's folder. Of it this uses `state`, `task`, `folder`,
`question` and `with_user`: the agent has brought the question to the user. `session_ref` is the worker's id, by which
`einherjar` knows it too; `agent` and `platform` are missing in the files of older versions.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

NAME = "workers"


def usual_folder():
    named = os.environ.get("EINHERJAR_CONFIG_DIR", "").strip()
    return Path(named) if named else Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "einherjar"


class Workers:
    def __init__(self, folder=None, command="einherjar"):
        self._open, self._command = Path(folder or usual_folder()) / "open", command
        self._over = threading.Event()

    def _files(self):
        try:
            return sorted(self._open.glob("*.json"))
        except OSError:
            return []

    def look(self):
        """The messages that tell what is there now."""
        agents, questions = [], []
        for path in self._files():
            try:
                worker = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # it is being replaced, or the worker has just closed
            if not isinstance(worker, dict):
                continue
            task = worker.get("task") or Path(str(worker.get("folder", ""))).name
            ref = str(worker.get("session_ref") or path.stem)
            name = " ".join(word[:1].upper() + word[1:] for word in str(worker.get("agent") or "").replace("_", "-").split("-"))
            agents.append({"id": ref, "platform": worker.get("platform") or "claude", "task": task, "state": worker.get("state", ""), **({"name": name} if name else {})})
            asked = worker.get("question") or {}
            is_his = worker.get("state") == "asking" and worker.get("with_user")
            text = str(asked.get("text", ""))
            questions.append({"kind": "question", "agent": ref,
                              "question": {"id": str(asked.get("id", "")) or text, "text": text, "for": "show"} if is_his else None})
        return [{"kind": "here", "agents": agents}, *questions]

    def start(self, on_message):
        """Looks twice a second and hands on what is new."""
        threading.Thread(target=self._watch, args=(on_message,), name=NAME, daemon=True).start()

    def _watch(self, on_message):
        last = None
        while not self._over.is_set():
            now = self.look()
            if now != last:
                for message in now:
                    on_message(message)
                last = now
            self._over.wait(0.5)

    def stop_all(self):
        """Interrupts every worker; they stay open. Answers whether that worked for all, and otherwise where to look."""
        where = "Look at the tray icon."
        if not self._files():
            return True, ""
        command = shutil.which(self._command)
        if command is None:
            return False, where
        try:
            done = subprocess.run([command, "stop", "--all"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return done.returncode == 0, "" if done.returncode == 0 else where
        except (OSError, subprocess.TimeoutExpired):
            return False, where

    def close(self):
        self._over.set()

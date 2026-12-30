"""Keeps the voice tests away from this PC's real workers and its real Bridge.

"Stop everything" runs `einherjar stop --all`, and a stop goes to the Bridge. So whatever starts the
speech program or a live session with voice gets an Einherjar folder of its own with one made-up
worker, and a command `einherjar` that only writes down what it was asked. Nothing starts without them.
"""

import json
import os
from pathlib import Path
import shutil
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mods/joro-voice/speech"))
import bridge  # noqa: E402

NOWHERE = "http://127.0.0.1:9"  # a Bridge address where nothing listens


def environment(folder, others=os.environ):
    """The variables for one test program, with everything of Einherjar's in this temporary folder."""
    home = Path(folder) / "einherjar"
    (home / "open").mkdir(parents=True, exist_ok=True)
    (home / "open/made-up.json").write_text(json.dumps({"state": "working", "task": "made-up", "folder": str(folder)}), encoding="utf-8")
    (home / "bin").mkdir(exist_ok=True)
    (home / "bin/einherjar.cmd").write_text('@echo %* >> "%~dp0..\\asked.txt"\n', encoding="utf-8")
    clean = {name: value for name, value in others.items() if not name.upper().startswith("EINHERJAR_")}
    path = next((name for name in clean if name.upper() == "PATH"), "PATH")
    return {**clean, "EINHERJAR_CONFIG_DIR": str(home), path: str(home / "bin") + os.pathsep + clean.get(path, "")}


def asked(folder):
    """What the made-up command was asked to do."""
    path = Path(folder) / "einherjar/asked.txt"
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def check(environment, bridge_url):
    """Raises when a program with these variables and this Bridge address could reach the real ones."""
    named = environment.get("EINHERJAR_CONFIG_DIR", "").strip()
    if not named:
        raise RuntimeError("a voice test would use this PC's real Einherjar folder: EINHERJAR_CONFIG_DIR is not set")
    home = Path(named).resolve()
    if home == (Path(environment.get("APPDATA") or Path.home() / "AppData/Roaming") / "einherjar").resolve():
        raise RuntimeError("a voice test would use this PC's real Einherjar folder")
    path = next((value for name, value in environment.items() if name.upper() == "PATH"), "")
    command = shutil.which("einherjar", path=path)
    if command is None or home not in Path(command).resolve().parents:
        raise RuntimeError(f"a voice test would run the real einherjar: {command}")
    if urlsplit(bridge_url or bridge.USUAL).port == urlsplit(bridge.USUAL).port:
        raise RuntimeError("a voice test would use the real Bridge")

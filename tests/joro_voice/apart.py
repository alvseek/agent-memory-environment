"""Keeps the voice tests away from this PC's real workers, its real Bridge and the voice he has switched on.

"Stop everything" runs `einherjar stop --all`, and a stop goes to the Bridge. So whatever starts the
speech program or a live session with voice gets an Einherjar folder of its own with one made-up
worker, and a command `einherjar` that only writes down what it was asked. Nothing starts without them.

Only one speech program has a name, and the newest one takes it: a test under the usual name ends his voice.
So each folder has a name of its own. Two programs with the same folder still take voice from each other.

The speech program starts whatever has announced itself in its folder of connectors, and tells it to stop all
its agents. So a test has a folder for that as well, and it is empty until the test puts something there.

It also keeps the talks that he reads, and removes old ones. A test has a folder of its own for them, and opens no window.
"""

import hashlib
import inspect
import json
import os
from pathlib import Path
import shutil
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mods/joro-voice/speech"))
import bridge  # noqa: E402
import connectors  # noqa: E402
import pages  # noqa: E402
import windows  # noqa: E402

NOWHERE = "http://127.0.0.1:9"  # a Bridge address where nothing listens
VOICE = "JORO_VOICE_NAME"
USUAL_VOICE = inspect.signature(windows.OnlyOne).parameters["name"].default
_STAND_IN = Path(__file__).resolve().parent / "fake_speech.py"


def environment(folder, others=os.environ):
    """The variables for one test program, with everything of Einherjar's in this temporary folder."""
    home = Path(folder) / "einherjar"
    (home / "open").mkdir(parents=True, exist_ok=True)
    (home / "open/made-up.json").write_text(json.dumps({"state": "working", "task": "made-up", "folder": str(folder)}), encoding="utf-8")
    (home / "bin").mkdir(exist_ok=True)
    announced = Path(folder) / "connectors"
    announced.mkdir(exist_ok=True)
    (Path(folder) / "reading").mkdir(exist_ok=True)
    (home / "bin/einherjar.cmd").write_text('@echo %* >> "%~dp0..\\asked.txt"\n', encoding="utf-8")
    clean = {name: value for name, value in others.items() if not name.upper().startswith(("EINHERJAR_", VOICE, connectors.VARIABLE, pages.VARIABLE))}
    path = next((name for name in clean if name.upper() == "PATH"), "PATH")
    voice = f"joro-voice-test-{hashlib.sha256(str(Path(folder).resolve()).lower().encode()).hexdigest()[:16]}"
    return {**clean, VOICE: voice, connectors.VARIABLE: str(announced), pages.VARIABLE: str(Path(folder) / "reading"),
            "EINHERJAR_CONFIG_DIR": str(home), path: str(home / "bin") + os.pathsep + clean.get(path, "")}


def asked(folder):
    """What the made-up command was asked to do."""
    path = Path(folder) / "einherjar/asked.txt"
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def check_stand_in(mod):
    """Raises when `/talk` in a session with this copy of the mod would start the real speech program: it catches
    the real key and shows a bar, whatever its name is."""
    program = Path(mod) / "speech/voice.py"
    if program.read_bytes() != _STAND_IN.read_bytes():
        raise RuntimeError(f"a voice test would start the real speech program: {program} is not the stand-in")


def _real(folder, environment):
    return (Path(environment.get("LOCALAPPDATA") or Path.home()) / folder.relative_to(os.environ.get("LOCALAPPDATA", Path.home()))).resolve()


def check(environment, bridge_url):
    """Raises when a program with these variables and this Bridge address could reach the real ones."""
    voice = next((value for name, value in environment.items() if name.upper() == VOICE), "").strip()
    if not voice or voice.casefold() == USUAL_VOICE.casefold():
        raise RuntimeError(f"a voice test would end his running voice: {VOICE} is {voice or 'not set'}")
    announced = next((value for name, value in environment.items() if name.upper() == connectors.VARIABLE), "").strip()
    if not announced or Path(announced).resolve() == _real(connectors.usual_folder(), environment):
        raise RuntimeError(f"a voice test would start this PC's real connectors: {connectors.VARIABLE} is {announced or 'not set'}")
    reading = next((value for name, value in environment.items() if name.upper() == pages.VARIABLE), "").strip()
    if not reading or Path(reading).resolve() == _real(pages.usual_folder(), environment):
        raise RuntimeError(f"a voice test would write into the talks that he reads: {pages.VARIABLE} is {reading or 'not set'}")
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

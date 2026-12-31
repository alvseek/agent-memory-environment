"""Stands for speech/voice.py in the live tests: passes lines between the mod and files.

Lines the test appends to in.jsonl go to the mod; what the mod says goes to out.jsonl, with `came`, because
some messages have an `at` of their own. The talks that he reads are
kept by the real pages.py, in the test's own folder, and no window is opened.
"""

import json
import os
from pathlib import Path
import sys
import threading
import time
import types

import pages

folder = Path(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["test_folder"])
ended = threading.Event()
(folder / "voice-name.txt").write_text("\n".join(os.environ.get(name, "") for name in ("JORO_VOICE_NAME", "JORO_VOICE_CONNECTORS")), encoding="utf-8")


pages._WRITE_EVERY = 0.05
window = types.SimpleNamespace(raise_window=lambda: False, open_window=lambda address: None)
talks = pages.Pages(folder / "reading", lambda text: (folder / "problems.txt").write_text(text, encoding="utf-8"), window)      # beside this copy of the mod


def read():
    with open(folder / "out.jsonl", "a", encoding="utf-8") as out:
        for line in sys.stdin:
            message = json.loads(line)
            if message["kind"] in ("talk", "part"):
                talks.told(message)
            out.write(json.dumps({"at": time.time(), **message, "came": time.time()}) + "\n")
            out.flush()
    ended.set()


sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
threading.Thread(target=read, daemon=True).start()
print(json.dumps({"kind": "ready"}), flush=True)
already = folder / "in.jsonl"
seen = len(already.read_text(encoding="utf-8")) if already.exists() else 0  # voice may be switched on a second time
while not ended.is_set():
    path = folder / "in.jsonl"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if text.endswith("\n") and len(text) > seen:
        sys.stdout.write(text[seen:])
        sys.stdout.flush()
        seen = len(text)
    time.sleep(0.01)
talks.close()
(folder / "ended.txt").write_text("input closed", encoding="utf-8")

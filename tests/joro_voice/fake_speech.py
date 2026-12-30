"""Stands for speech/voice.py in the live tests: passes lines between the mod and files.

Lines the test appends to in.jsonl go to the mod; what the mod says goes to out.jsonl.
"""

import json
import os
from pathlib import Path
import sys
import threading
import time

folder = Path(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["test_folder"])
ended = threading.Event()
(folder / "voice-name.txt").write_text("\n".join(os.environ.get(name, "") for name in ("JORO_VOICE_NAME", "JORO_VOICE_CONNECTORS")), encoding="utf-8")


def read():
    with open(folder / "out.jsonl", "a", encoding="utf-8") as out:
        for line in sys.stdin:
            out.write(json.dumps({"at": time.time(), **json.loads(line)}) + "\n")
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
(folder / "ended.txt").write_text("input closed", encoding="utf-8")

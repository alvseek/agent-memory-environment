"""A connector that is nobody's: the tests write what it says, and read what it was told.

Its only argument is a folder. `first.jsonl` holds the lines that it says at once after `hello`, and what is added to
`more.jsonl` it says as it comes; the line END ends it. `heard.jsonl` gets every line from joro-voice. `on-stop.json` is its answer to `stop`,
without the id; when that file is missing it does not answer.
"""

import json
import os
from pathlib import Path
import sys
import threading
import time

folder = Path(sys.argv[1])
writing = threading.Lock()


def say(text):
    with writing:
        sys.stdout.buffer.write(text.encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()


def follow():
    path, seen = folder / "more.jsonl", 0
    while True:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if text.endswith("\n") and len(text) > seen:
            for line in text[seen:].splitlines():
                if line == "END":
                    os._exit(0)
                say(line)
            seen = len(text)
        time.sleep(0.02)


for line in sys.stdin.buffer:
    with open(folder / "heard.jsonl", "ab") as log:
        log.write(line)
    message = json.loads(line)
    if message["kind"] == "hello":
        for each in (folder / "first.jsonl").read_text(encoding="utf-8").splitlines():
            say(each)
        threading.Thread(target=follow, daemon=True).start()
    if message["kind"] == "stop" and (folder / "on-stop.json").exists():
        say(json.dumps({"kind": "stopped", "id": message["id"], **json.loads((folder / "on-stop.json").read_text(encoding="utf-8"))}))
(folder / "ended.txt").write_text("its input was closed", encoding="utf-8")

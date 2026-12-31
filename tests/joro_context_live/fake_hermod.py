"""A tiny stand-in for Hermod: only awaken_coder, for live tests of joro-context.

usage: fake_hermod.py <control folder>
The code in its answer comes from coder.txt there. While a file named "hermod-fails" exists it
answers with an error, while "hermod-hangs" exists it does not answer at all, and while "hermod-slow"
exists it answers after five seconds. It makes a file "hermod-asked" before it waits.
"""

import json
from pathlib import Path
import sys
import time

CONTROL = Path(sys.argv[1])

TOOL = {"name": "awaken_coder", "description": "Load the coding half of an agent's awakening.",
        "inputSchema": {"type": "object", "properties": {"domain": {"type": "string"}, "projects": {"type": "array", "items": {"type": "string"}}}, "required": ["domain"]}}
CODE = "CODER-8812"


def respond(request):
    if request["method"] == "initialize":
        return {"protocolVersion": request["params"]["protocolVersion"], "capabilities": {"tools": {}},
                "serverInfo": {"name": "hermod", "version": "test"}}
    if request["method"] == "tools/list":
        return {"tools": [TOOL]}
    if request["method"] == "tools/call":
        if (CONTROL / "hermod-fails").exists():
            return {"content": [{"type": "text", "text": "store unavailable (test)"}], "isError": True}
        own = CONTROL / "coder.txt"
        code = own.read_text(encoding="utf-8") if own.exists() else CODE
        with open(CONTROL / "calls.jsonl", "a", encoding="utf-8") as log:
            log.write(json.dumps({"tool": "awaken_coder", "arguments": request["params"].get("arguments"), "failed": False}) + "\n")
        return {"content": [{"type": "text", "text": json.dumps({"served": True, "content": f"You are the coding half of this agent. Coder code: {code}."})}], "isError": False}
    return {}


for line in sys.stdin:
    message = json.loads(line)
    if message.get("method") == "tools/call" and (CONTROL / "hermod-hangs").exists():
        continue
    if message.get("method") == "tools/call" and (CONTROL / "hermod-slow").exists():
        (CONTROL / "hermod-asked").touch()
        time.sleep(5)
    if "id" in message and "method" in message:
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": respond(message)}), flush=True)

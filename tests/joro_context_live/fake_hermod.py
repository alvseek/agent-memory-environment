"""A tiny stand-in for Hermod: only awaken_coder, for live tests of joro-context.

usage: fake_hermod.py <control folder>
"""

import json
import sys

TOOL = {"name": "awaken_coder", "description": "Load the coding half of an agent's awakening.",
        "inputSchema": {"type": "object", "properties": {"domain": {"type": "string"}}, "required": ["domain"]}}
RESULT = {"served": True, "content": "You are the coding half of this agent. Coder code: CODER-8812."}


def respond(request):
    if request["method"] == "initialize":
        return {"protocolVersion": request["params"]["protocolVersion"], "capabilities": {"tools": {}},
                "serverInfo": {"name": "hermod", "version": "test"}}
    if request["method"] == "tools/list":
        return {"tools": [TOOL]}
    if request["method"] == "tools/call":
        with open(sys.argv[1] + "/calls.jsonl", "a", encoding="utf-8") as log:
            log.write(json.dumps({"tool": "awaken_coder", "arguments": request["params"].get("arguments"), "failed": False}) + "\n")
        return {"content": [{"type": "text", "text": json.dumps(RESULT)}], "isError": False}
    return {}


for line in sys.stdin:
    message = json.loads(line)
    if "id" in message and "method" in message:
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": respond(message)}), flush=True)

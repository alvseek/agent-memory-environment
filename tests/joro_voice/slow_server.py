"""An MCP server with one tool that takes a minute. It notes when a call begins and ends."""

import json
from pathlib import Path
import sys
import threading
import time

log = Path(sys.argv[1])


def answer(request, result):
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)


def work(request):
    log.write_text("begun", encoding="utf-8")
    time.sleep(60)
    answer(request, {"content": [{"type": "text", "text": "done"}]})


for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    if method == "initialize":
        answer(request, {"protocolVersion": request["params"]["protocolVersion"], "capabilities": {"tools": {}},
                         "serverInfo": {"name": "slow", "version": "1"}})
    elif method == "tools/list":
        answer(request, {"tools": [{"name": "wait", "description": "Waits a minute.", "inputSchema": {"type": "object", "properties": {}}}]})
    elif method == "tools/call":
        threading.Thread(target=work, args=(request,), daemon=True).start()
    elif "id" in request:
        answer(request, {})

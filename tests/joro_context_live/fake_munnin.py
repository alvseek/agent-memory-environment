"""A tiny stand-in for Munnin, spoken over stdio, for live tests of joro-context.

usage: fake_munnin.py <control folder>
Every call is written to calls.jsonl there. While a file named "fail" exists,
the calls that save an episode answer with an error.
"""

import json
from pathlib import Path
import sys
import uuid

CONTROL = Path(sys.argv[1])
SAVES = ("create_episode", "prepend_episode_entry")
READERS = ("awaken", "read_procedure", "read_resource", "list_memories", "get_memory")
TEXT = {"type": "string"}
TAGS = {"type": "array", "items": TEXT}

PROCEDURE = """# Update Episodic Memory Protocol (short test version)
1. Call list_memories(agent_id, record_type="episode") once.
2. If it lists episodes, call prepend_episode_entry(uuid, entry_title, body, content_summary) on the one titled tester-boxes, or else on the first one.
   Otherwise call create_episode(agent_id, title, entry_title, body, content_summary).
3. Keep the body under 200 words, with the exact names and codes. If the call fails, do not repeat it; say that it failed.
"""

TOOLS = {
    "awaken": ({"domain": TEXT}, ["domain"], "Load an agent's identity."),
    "read_procedure": ({"name": TEXT, "argument": TEXT}, ["name"], "Fetch a named procedure and follow it."),
    "list_memories": ({"agent_id": TEXT, "record_type": TEXT, "project": TEXT}, [], "List memory records."),
    "get_memory": ({"uuid": TEXT, "limit": {"type": "integer"}}, ["uuid"], "Read a memory record."),
    "read_resource": ({"name": TEXT}, ["name"], "Read a named resource, such as a template."),
    "edit_memory_metadata": ({"uuid": TEXT, "tags": TAGS}, ["uuid"], "Replace a record's whole tag list."),
    "create_episode": ({**{k: TEXT for k in ("agent_id", "title", "entry_title", "body", "content_summary", "project")}, "tags": TAGS},
                       ["agent_id", "title", "entry_title", "body", "content_summary"],
                       "Create a rolling episode with its first entry."),
    "prepend_episode_entry": ({k: TEXT for k in ("uuid", "entry_title", "body", "content_summary")},
                              ["uuid", "entry_title", "body", "content_summary"],
                              "Prepend a dated entry to an episode."),
}


def episodes():
    path = CONTROL / "episodes.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def store(items):
    (CONTROL / "episodes.json").write_text(json.dumps(items), encoding="utf-8")


def answer(name, args):
    if name in SAVES and (CONTROL / "fail").exists():
        raise RuntimeError("store unavailable (test)")
    if name == "awaken":
        if args.get("domain") == "nobody":
            raise RuntimeError("no agent with that domain")
        own = CONTROL / f"identity-{args['domain']}.txt"
        code = (own if own.exists() else CONTROL / "identity.txt").read_text(encoding="utf-8")
        return {"agent_id": args["domain"], "identity": [{"title": "Identity", "content": code}]}
    if name == "read_procedure":
        return {"served": True, "name": args["name"], "content": PROCEDURE}
    if name == "read_resource":
        return {"served": True, "name": args["name"], "content": "**Summary**: ...\n**What happened**: ...\n**Tech Debts**: ...\n**Next Steps**: ..."}
    if name == "list_memories":
        return [{"uuid": e["uuid"], "agent_id": e.get("agent_id", "tester"), "record_type": "episode",
                 **{k: e[k] for k in ("title", "content_summary", "tags")}} for e in episodes()]
    if name == "get_memory":
        return next(e for e in episodes() if e["uuid"] == args["uuid"])
    items = episodes()
    if name == "create_episode":
        item = {"uuid": str(uuid.uuid4()), "agent_id": args["agent_id"], "title": args["title"], "content_summary": args["content_summary"],
                "content": args["body"], "tags": args.get("tags") or []}
        store([*items, item])
        return item
    item = next(e for e in items if e["uuid"] == args["uuid"])
    if name == "edit_memory_metadata":
        item["tags"] = args.get("tags") or []
        store(items)
        return item
    item.update(content=args["body"] + "\n\n" + item["content"], content_summary=args["content_summary"])
    store(items)
    return item


def call(params):
    name, args = params["name"], params.get("arguments") or {}
    try:
        text, failed = json.dumps(answer(name, args)), False
    except (RuntimeError, StopIteration, KeyError) as error:
        text, failed = f"Error calling tool '{name}': {error}", True
    with open(CONTROL / "calls.jsonl", "a", encoding="utf-8") as log:
        log.write(json.dumps({"tool": name, "arguments": args, "failed": failed}) + "\n")
    return {"content": [{"type": "text", "text": text}], "isError": failed}


def respond(request):
    method = request["method"]
    if method == "initialize":
        return {"protocolVersion": request["params"]["protocolVersion"], "capabilities": {"tools": {}},
                "serverInfo": {"name": "munnin", "version": "test"}}
    if method == "tools/list":
        return {"tools": [{"name": name, "description": description,
                           "inputSchema": {"type": "object", "properties": properties, "required": required},
                           "annotations": {"readOnlyHint": name in READERS}}
                          for name, (properties, required, description) in TOOLS.items()]}
    if method == "tools/call":
        return call(request["params"])
    return {}


for line in sys.stdin:
    message = json.loads(line)
    if "id" in message and "method" in message:
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": respond(message)}), flush=True)

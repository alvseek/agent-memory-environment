"""A made-up Claude API on this PC, so that a test can break the line at will. Costs nothing and asks nobody.

The newest message of the person says what happens, one word of it is enough:

    SLOW       thinks for some seconds, piece by piece, then answers
    PARTS      writes its answer in five pieces, half a second apart
    SILENT     takes the request and sends nothing for some seconds, then answers
    BUSY       refuses twice with "overloaded", then answers
    CUT        breaks off in the middle of the first answer, then answers
    BAD        refuses for good
    TOOL       says a sentence, runs a command for three seconds, and answers after it
    ASK        the same with a command that somebody has to allow
    CHOICE     asks the person to choose, with the client's own tool for it
    SWITCH     calls the tool that lets the person talk to another agent
    else       answers at once

`offline(True)` closes the port, as if there were no internet.
"""

import http.server
import json
import threading
import time

SECONDS = 6
NAMES = {"CHOICE": "AskUserQuestion", "SWITCH": "mcp__joro-voice__talk_to_agent"}
CALLS = {"TOOL": {"command": "sleep 3", "description": "wait"}, "ASK": {"command": "echo x > asked.txt", "description": "write"},
         "SWITCH": {"agent": "unreal"},
         "CHOICE": {"questions": [{"question": "Which map?", "header": "Map", "multiSelect": False,
                                   "options": [{"label": "One", "description": "The first"}, {"label": "Two", "description": "The second"}]}]}}


PARTS = ("**First** par", "agraph.\n\nSec", "ond one.\n\n```js\na\n", "\nb\n```\n\nThe", " end.")


def _last_words(messages):
    """The newest text of the person, and whether a tool has answered since."""
    has_result = False
    for message in reversed(messages):
        content = message["content"]
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        if message["role"] != "user":
            continue
        has_result = has_result or any(block["type"] == "tool_result" for block in blocks)
        text = " ".join(block["text"] for block in blocks if block["type"] == "text" and not block["text"].lstrip().startswith("<system-reminder>"))
        if text.strip():
            return text, has_result
    return "", has_result


class Api:
    def __init__(self):
        self.asked = []      # what each request was told to do, and when
        self.texts = []      # and the words of it
        self.usage = {}      # more of what an answer says about its tokens, such as those that went into the cache
        self._tries = {}
        self._server = None
        self.offline(False)
        self.port = self._server.server_port
        self.url = f"http://127.0.0.1:{self.port}"

    def offline(self, is_offline):
        if is_offline:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
            return
        api = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                try:
                    api._answer(self, body)
                except OSError:
                    pass     # the client gave up

            def do_GET(self):
                self.send_error(404)
            do_HEAD = do_GET

            def log_message(self, *_):
                pass
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", self.port if hasattr(self, "port") else 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def _answer(self, to, body):
        if "messages" not in to.path or "count_tokens" in to.path or not body.get("stream"):
            self._json(to, 200, {"id": "m", "type": "message", "role": "assistant", "model": body.get("model", "x"), "content": [{"type": "text", "text": "ok"}],
                                 "stop_reason": "end_turn", "stop_sequence": None, "input_tokens": 1, "usage": {"input_tokens": 1, "output_tokens": 1}})
            return
        text, has_result = _last_words(body["messages"])
        order = next((word for word in ("SLOW", "SILENT", "BUSY", "CUT", "BAD", "TOOL", "ASK", "CHOICE", "SWITCH", "PARTS") if word in text), "")
        self._tries[text] = tries = self._tries.get(text, 0) + 1
        self.asked.append((time.time(), order, tries))
        self.texts.append(text)
        if order == "BAD":
            return self._json(to, 400, {"type": "error", "error": {"type": "invalid_request_error", "message": "a made-up refusal"}})
        if order == "BUSY" and tries < 3:
            return self._json(to, 529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}})
        if order == "SILENT":
            time.sleep(SECONDS)
        to.send_response(200)
        to.send_header("Content-Type", "text/event-stream")
        to.end_headers()

        def send(kind, **more):
            to.wfile.write(f"event: {kind}\ndata: {json.dumps({'type': kind, **more})}\n\n".encode())
            to.wfile.flush()

        def block(index, start, deltas, pause=0.0):
            send("content_block_start", index=index, content_block=start)
            for delta in deltas:
                time.sleep(pause)
                send("content_block_delta", index=index, delta=delta)
            send("content_block_stop", index=index)
        send("message_start", message={"id": f"msg_{time.time_ns()}", "type": "message", "role": "assistant", "model": body["model"], "content": [],
                                       "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 5, "output_tokens": 1, **self.usage}})
        index = 0
        if order == "SLOW":
            block(0, {"type": "thinking", "thinking": "", "signature": ""},
                  [*({"type": "thinking_delta", "thinking": "hm "} for _ in range(SECONDS * 2)), {"type": "signature_delta", "signature": "x"}], 0.5)
            index = 1
        reason = "end_turn"
        if order in CALLS and not has_result:
            block(index, {"type": "text", "text": ""}, [{"type": "text_delta", "text": "I look first."}])
            block(index + 1, {"type": "tool_use", "id": f"toolu_{time.time_ns()}", "name": NAMES.get(order, "Bash"), "input": {}},
                  [{"type": "input_json_delta", "partial_json": json.dumps(CALLS[order])}])
            reason = "tool_use"
        elif order == "CUT" and tries == 1:
            send("content_block_start", index=0, content_block={"type": "text", "text": ""})
            send("content_block_delta", index=0, delta={"type": "text_delta", "text": "Half an"})
            time.sleep(0.5)
            to.connection.shutdown(2)
            return
        elif order == "PARTS":
            block(index, {"type": "text", "text": ""}, [{"type": "text_delta", "text": text} for text in PARTS], 0.5)
        else:
            block(index, {"type": "text", "text": ""}, [{"type": "text_delta", "text": "**Done**. It is finished."}])
        send("message_delta", delta={"stop_reason": reason, "stop_sequence": None}, usage={"output_tokens": 5})
        send("message_stop")

    @staticmethod
    def _json(to, status, value):
        data = json.dumps(value).encode()
        to.send_response(status)
        to.send_header("Content-Type", "application/json")
        to.send_header("Content-Length", str(len(data)))
        to.end_headers()
        to.wfile.write(data)

    def close(self):
        if self._server:
            self.offline(True)

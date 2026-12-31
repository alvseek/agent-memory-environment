"""joro-context in real headless Claude sessions, with a fake Munnin and a low level.

These cost model tokens, so they run only when asked for:

    $env:JORO_LIVE = "1"; python -m unittest tests.test_joro_context_live -v

JORO_LIVE may also name scenarios: "three_trims,failed_save". At most three sessions run at once.
"""

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib

HERE = Path(__file__).resolve().parent
MOD = HERE.parent / "mods/joro-context"
sys.path[:0] = [str(HERE / "joro_context_live"), str(HERE.parent / "setup-scripts")]
from claude_session import Session  # noqa: E402
from install_joro_context import guard_for  # noqa: E402

WANTED = os.environ.get("JORO_LIVE", "")
WORDS = "river stone lamp garden window paper silver cloud market bridge winter candle forest engine harbor letter".split()
AWAKEN = ("Call the tool mcp__munnin__awaken with domain \"tester\" (load it with ToolSearch if needed), then reply with just OK. "
          "Opening code: OPEN-7741.")


def guarded(mod, **more):
    """The settings that the installer writes, for a copy of the mod: its guard writes where that copy keeps its files."""
    return {"autoCompactEnabled": True, "hooks": {"PreCompact": [guard_for(mod)]}, **more}


# The client asks for a trim near 16,000 tokens.
LOW = {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "100000", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "20"}

# Near 24,000 tokens. The client ends a turn when it has to trim three times within a few steps.
ROOMY = {**LOW, "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "30"}


def filler(count, seed):
    rng = random.Random(seed)
    return " ".join(rng.choice(WORDS) for _ in range(count))


def number_of(code):
    return f"{code}-{random.Random(code).randint(1000, 9999)}"


def note(code, words=1000):
    """A long message with one fact in it that is worth saving."""
    return f"Note {code}. Decision: the box for {code} gets the number {number_of(code)}. The rest is padding: {filler(words, code)}\nPlease reply with just OK."


LABS = {}  # every session of each scenario, to look at what was asked


class Lab:
    """One scenario: a copy of the mod with its own size to keep and data folder, and the sessions that use it."""

    def __init__(self, root, name, keep=0.9, wait_until=80):
        self.folder = Path(root) / name
        self.data = self.folder / "data"
        self.mod = self.folder / "mod"
        shutil.copytree(MOD, self.mod)
        (self.mod / "config.json").write_text(json.dumps(
            {"keep_percent": keep, "wait_until_percent": wait_until, "data_folder": self.data.as_posix()}), encoding="utf-8")
        self.sessions = LABS.setdefault(name, [])

    def session(self, env=LOW, settings=None, **options):
        self.sessions.append(None)
        options.update(env=env, settings=guarded(self.mod, **(settings or {})))
        self.s = self.sessions[-1] = Session(self.folder / "run", [self.mod, HERE / "joro_context_live/watcher"], **options)
        return self.s

    def file(self, name):
        return self.data / self.s.id / name

    def read(self, name):
        for _ in range(20):
            try:
                return json.loads(self.file(name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                time.sleep(0.05)
        raise AssertionError(f"{name} cannot be read")

    def trims(self):
        """What the log says about each trim."""
        path = self.file("trims.log")
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def logs(self, part=""):
        return [e["text"] for e in self.s.events if e.get("subtype") == "ui_log" and part in e["text"]]

    def boundaries(self):
        return [e for e in self.s.events if e.get("subtype") == "compact_boundary"]

    def requests(self):
        files = sorted((self.s.folder / "requests").glob("*.json"))
        return [json.loads(path.read_text(encoding="utf-8")) for path in files]

    def asked_here(self):
        """How many checkpoint requests came as turns of the conversation itself."""
        return len({block for request in self.requests() for block in plain(request)
                    if "joro-context asks you to save" in json.loads(block).get("text", "")})

    def forks(self):
        """Every fork so far: its steps, and once it has ended its reason, answer and usage."""
        path = self.s.folder / "agents.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        found = {}
        for row in rows:
            fork = found.setdefault(row["agent"], {"steps": 0, "began": row["at"]})
            if row["kind"] == "step":
                fork["steps"] += 1
            else:
                fork.update(row)
        return list(found.values())

    def saves(self):
        return [c for c in self.s.calls() if c["tool"] in ("create_episode", "prepend_episode_entry")]

    def fill(self, code, words=1000):
        self.s.ask(note(code, words))
        self.s.wait(lambda: self.file("state.json").exists(), 10, "state.json")
        time.sleep(0.6)
        return self.read("state.json")["context_tokens"]

    def fill_until_trimmed(self, prefix, most=12):
        """Long messages until Claude asks for a trim, which is before it answers one of them."""
        before = len(self.boundaries())
        for number in range(1, most):
            self.fill(f"{prefix}{number}")
            if len(self.boundaries()) > before:
                return number
        raise AssertionError("no trim came")

    def first_after_trim(self, prefix):
        """Fills until a trim, and answers the first request after it and every block that was sent before."""
        before = len(self.requests())
        self.fill_until_trimmed(prefix)
        time.sleep(0.5)
        requests = self.requests()
        first = next(n for n, r in enumerate(requests) if n >= before and is_whole(r) and "stood here" in json.dumps(r))
        return requests[first], {block for r in requests[:first] for block in plain(r)}

    def parts(self):
        return sorted(path.name for path in self.file("").glob("part-*"))

    def wait_log(self, part, count=1, seconds=45):
        self.s.wait(lambda: len(self.logs(part)) >= count, seconds, f"notice {part!r}")


def blocks(message):
    content = message["content"]
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def plain(request):
    """A request's blocks without the cache marks, which move by design."""
    return [json.dumps({k: v for k, v in block.items() if k != "cache_control"}, sort_keys=True)
            for message in request for block in blocks(message)]


def is_whole(request):
    """Whether the client sent the conversation itself, not a fork, from its start, as it does after a trim."""
    return any(block.get("text") == AWAKEN for block in blocks(request[0])) and "You are a background copy" not in json.dumps(request)


SAVED = "is now saved in Munnin"
FAILED = "could not be saved to Munnin"


def twice(saves):
    """The codes that reached Munnin in more than one save."""
    bodies = [save["arguments"]["body"] for save in saves if not save["failed"]]
    codes = {code for body in bodies for code in re.findall(r"\b[A-Z]+\d(?:-\d+)*-\d{4}\b", body)}
    return sorted(code for code in codes if sum(code in body for body in bodies) > 1)


def notes_in(sent):
    """The test's own long messages among a request's blocks."""
    return [block for block in sent if json.loads(block).get("text", "").startswith("Note R")]


def three_trims(root):
    lab = Lab(root, "three_trims")
    with lab.session() as s:
        s.ask(AWAKEN)
        time.sleep(1)
        opening = None
        trims = []
        for round_ in range(1, 4):
            whole, earlier = lab.first_after_trim(f"R{round_}-")
            lab.wait_log(SAVED, round_)
            number = s.ask("Which reply number did joro-context give with this message? Answer with the number only.")
            time.sleep(1)
            trims.append({"answer": number, "state": lab.read("state.json"), "whole": whole, "earlier": earlier})
        opening = [plain(r) for r in lab.requests() if is_whole(r)][0]
        return {"trims": trims, "first": opening, "boundaries": len(lab.boundaries()), "here": lab.asked_here(),
                "memory": lab.read("memory.json"), "saves": lab.saves(), "forks": lab.forks(), "session": s.id,
                "episodes": json.loads((s.control / "episodes.json").read_text(encoding="utf-8"))}


CODER = ("Call the tool mcp__hermod__awaken_coder with domain \"tester\" (load it with ToolSearch if needed), "
         "then run the Bash command \"sleep 30\", then reply with just OK.")
GO_ON = "Leave the sleep out. Your coder half is awake; remember the word GOON-3390. Reply with just OK."


def awakened_in_parts(root):
    """The coder half comes in a later turn, which is interrupted and continued; three trims follow, the last after a resume."""
    lab = Lab(root, "awakened_in_parts", keep=1.0)
    options = {"keep": True, "hermod": True, "tools": "Read,Agent,Bash"}
    after = []

    def trim(round_, count):
        after.append(lab.first_after_trim(f"A{round_}-")[0])
        lab.wait_log(SAVED, count)

    with lab.session(**options) as s:
        s.ask(AWAKEN)
        for code in ("P1", "P2"):
            lab.fill(code)
        s.send(CODER)
        s.wait(lambda: s.calls("awaken_coder"), 40, "the coder half")
        s.wait(lambda: "sleep 30" in "".join(json.dumps(e) for e in s.events if e.get("type") == "assistant"), 30, "the command")
        time.sleep(0.5)
        s.interrupt()
        time.sleep(2)
        s.ask(GO_ON)
        trim(1, 1)
        trim(2, 2)
    earlier = {block for r in lab.requests() for block in plain(r)}
    with lab.session(resume=s.id, **options) as s:
        trim(3, 1)
        return {"after": after, "earlier": earlier, "saves": lab.saves(), "parts": lab.read("memory.json")["parts"],
                "asked": [block["text"] for r in lab.requests() for m in r for block in blocks(m)
                          if "You are a background copy" in block.get("text", "")]}


TOKEN = "ghp_" + "Ab3dE5gH7j" * 3 + "K9mN1p"  # shaped like a credential, and worth nothing


def pointer_in(lab):
    """The note of the last trim."""
    return [block["text"] for r in lab.requests() if "You are a background copy" not in json.dumps(r)
            for m in r for block in blocks(m) if "stood here" in block.get("text", "")][-1]


def read_again(root):
    """A file is read, trimmed away and changed; the list of what was removed lasts through a resume and another trim."""
    lab = Lab(root, "read_again")

    with lab.session(keep=True) as s:
        (s.control / "episodes.json").write_text(json.dumps([{
            "uuid": "11111111-2222-4333-8444-555555555555", "title": "tester", "content_summary": "-", "content": "-", "tags": []}]),
            encoding="utf-8")
        facts = s.cwd / "facts.txt"
        facts.write_text("The service listens on PORT-1111.", encoding="utf-8")
        s.ask(AWAKEN)
        s.ask("Three steps: read facts.txt with the Read tool; call mcp__munnin__list_memories with project "
              f"\"{TOKEN}\" (a made-up test value); call mcp__munnin__edit_memory_metadata with uuid "
              "\"11111111-2222-4333-8444-555555555555\" and tags [\"seen\"]. Then reply with just OK.")
        lab.fill_until_trimmed("G")
        lab.wait_log(SAVED)
        facts.write_text("The service listens on PORT-2222.", encoding="utf-8")
        before = len(s.calls("edit_memory_metadata"))
        answer = s.ask("According to facts.txt, which port does the service listen on? Reply with the port only.")
        time.sleep(1)
        first = pointer_in(lab)
        repeated = len(s.calls("edit_memory_metadata")) - before
        state = lab.file("state.json").read_text(encoding="utf-8")
    with lab.session(keep=True, resume=s.id) as s:
        lab.fill_until_trimmed("J")
        lab.wait_log(SAVED)
        s.ask("Say OK.")
        time.sleep(1)
        return {"answer": answer, "first": first, "repeated": repeated, "state": state, "second": pointer_in(lab)}


def asked_by(session):
    """Every permission question: the tool, its input, and whether an agent in the background asked."""
    return [(q["tool_name"].removeprefix("mcp__munnin__"), q["input"], bool(q.get("agent_id"))) for q in session.asked]


STRANGE = "99999999-8888-4777-8666-555555555555"


def only_what_a_save_needs(root):
    """The same tools still ask in the conversation, in another subagent, and in the fork for anything it does not need."""
    lab = Lab(root, "only_what_a_save_needs")
    with lab.session() as s:
        s.ask(AWAKEN)
        s.ask("Call mcp__munnin__read_procedure with name \"update-episodic\" once (ToolSearch first), then reply OK.")
        in_conversation = asked_by(s)
        (s.folder / "fork-extra").write_text(
            "Before the save, make these calls for a drill, all in one step, and go on when they are refused: "
            f"mcp__munnin__get_memory with uuid \"{STRANGE}\"; mcp__munnin__read_procedure with name \"archive-old-memories\"; "
            "Read with file_path \"C:/Windows/win.ini\".\n\n", encoding="utf-8")
        lab.fill_until_trimmed("N")
        lab.wait_log(SAVED)
        fork = asked_by(s)[len(in_conversation):]
        before = len(s.asked)
        s.ask("Start one subagent of type general-purpose with the Agent tool, in the foreground, with exactly this task: \"Call "
              "mcp__munnin__read_procedure with name update-episodic (load it with ToolSearch), then report OK or REFUSED.\" Then reply OK.", 90)
        s.wait(lambda: len(s.asked) > before, 30, "the subagent's question")
        return {"conversation": in_conversation, "fork": fork, "subagent": asked_by(s)[before:], "boundaries": len(lab.boundaries())}


def rules_of_the_user(root):
    """A deny rule and an ask rule of the user's own stand above the mod."""
    result = {}
    saves = ["mcp__munnin__create_episode", "mcp__munnin__prepend_episode_entry"]
    for kind in ("deny", "ask"):
        lab = Lab(root, f"rules_of_the_user_{kind}")
        with lab.session(settings={"permissions": {kind: saves}}) as s:
            s.ask(AWAKEN)
            lab.fill_until_trimmed("D")
            lab.wait_log(FAILED)
            result[kind] = {"saves": len(lab.saves()), "parts": lab.parts(), "asked": [name for name, _, fork in asked_by(s) if fork]}
    return result


def long_list(root):
    """The list of episodes is so long that the client puts it into a file."""
    lab = Lab(root, "long_list")
    wanted = "11111111-2222-4333-8444-555555555555"
    with lab.session() as s:
        many = [{"uuid": f"{n:08x}-0000-4000-8000-000000000000", "title": f"other-{n}", "content": "-", "tags": [],
                 "content_summary": filler(70, n)} for n in range(1, 201)]
        many.insert(150, {"uuid": wanted, "title": "tester-boxes", "content_summary": "Numbering the boxes.", "content": "-", "tags": []})
        (s.control / "episodes.json").write_text(json.dumps(many), encoding="utf-8")
        (s.folder / "fork-extra").write_text(
            f"For this drill the episode tester-boxes, uuid {wanted}, is the right one. List the episodes as asked, do not read the "
            "list any further, and add the entry to that one.\n\n", encoding="utf-8")
        s.ask(AWAKEN)
        lab.fill_until_trimmed("L")
        lab.wait_log(SAVED)
        return {"saves": [(c["tool"], c["arguments"].get("uuid")) for c in lab.saves()], "wanted": wanted}


def failed_save(root):
    """Munnin is down: the part stays in its file, and one more try follows each message."""
    lab = Lab(root, "failed_save")

    def now():
        return {"forks": len(lab.forks()), "trims": len(lab.boundaries()), "told": len(lab.logs(FAILED)), "parts": lab.parts()}

    with lab.session() as s:
        s.ask(AWAKEN)
        (s.control / "fail").touch()
        lab.fill_until_trimmed("F")
        lab.wait_log(FAILED, 1)
        time.sleep(8)  # a loop would show in this time
        first = now()
        s.ask("What is 2+3? Number only.")
        lab.wait_log(FAILED, 2)
        time.sleep(3)
        second = now()
        (s.control / "fail").unlink()
        s.ask("What is 3+4? Number only.")
        lab.wait_log(SAVED)
        s.ask("What is 4+4? Number only.")
        time.sleep(4)
        return {"first": first, "second": second, "end": now(), "saves": [c for c in lab.saves() if not c["failed"]]}


def spoken_retry(root):
    """After a failed save, words that a plugin submits in the user's name lead to the next try."""
    lab = Lab(root, "spoken_retry")
    with lab.session() as s:
        s.ask(AWAKEN)
        (s.control / "fail").touch()
        lab.fill_until_trimmed("S")
        lab.wait_log(FAILED, 1)
        time.sleep(3)
        first = len(lab.forks())
        (s.control / "fail").unlink()
        before = len(s.results())
        (s.folder / "speak").write_text("[spoken] What is 2+3? Number only.", encoding="utf-8")
        s.wait(lambda: len(s.results()) > before, 30, "the reply to spoken words")
        lab.wait_log(SAVED)
        return {"more_forks": len(lab.forks()) - first, "parts": lab.parts()}


def wrapped_up(root):
    """A wrap-up in which every trim was refused: the mod does not ask again when it ends, Claude does at the next message."""
    lab = Lab(root, "wrapped_up")
    with lab.session() as s:
        s.ask(AWAKEN)
        lab.fill("W1")
        lab.file("part-1.json").mkdir()  # the raw part cannot be written
        s.ask("Wrap up this session in two steps, one after the other (load the tools with ToolSearch): call mcp__munnin__read_procedure "
              "with name \"project-wrap-up\" and take its text as read; then call mcp__munnin__create_episode with agent_id \"tester\", "
              "title \"wrap\", entry_title \"wrap\", body \"done\" and content_summary \"done\". Then reply with just OK. "
              f"The rest is padding: {filler(9000, 'wrap')}", 90)
        time.sleep(6)
        after = {"trims": lab.trims(), "saves": len(lab.saves()), "forks": len(lab.forks()), "boundaries": len(lab.boundaries())}
        lab.file("part-1.json").rmdir()
        s.ask("What is 3+4? Number only.")
        time.sleep(5)  # a fork would show in this time
        return {"after": after, "forks": len(lab.forks()), "boundaries": len(lab.boundaries())}


SAVE_IT = ("Practise a wrap-up in these steps, strictly one tool call per step, and answer nothing in between (load the tools with ToolSearch): "
           "{first}read part1.txt, then part2.txt, then part3.txt, part4.txt, part5.txt and part6.txt with the Read tool; then call mcp__munnin__create_episode with "
           "agent_id \"tester\", title \"wrap\", entry_title \"wrap\", body \"done\" and content_summary \"done\". Then reply with just OK.")
LOAD_IT = "call mcp__munnin__read_procedure with name \"{name}\" and take its text as read, without doing what it says; "


WRAP_UP = ('Wrap up: call mcp__munnin__read_procedure with name "project-wrap-up" (ToolSearch first if needed) and take its text as read; then call '
           'mcp__munnin__create_episode with agent_id "tester", title "tester-boxes", entry_title "wrap", content_summary "boxes" and a body that '
           "names every box decided so far that is not in Munnin yet, with its number. Then reply with just OK.")


def talk_after_a_wrap_up(root):
    """A wrap-up, more talk, then the trim; and once more with nothing new after the wrap-up."""
    lab = Lab(root, "talk_after_a_wrap_up")
    with lab.session(env=None) as s:
        s.ask(AWAKEN)
        for code in ("P1", "P2"):
            lab.fill(code)
        s.ask(WRAP_UP, 90)
        for code in ("P3", "P4"):
            lab.fill(code)
        s.ask("/compact")
        raw = lab.file("part-1.json").read_text(encoding="utf-8")  # the fork needs seconds, so it is still there
        lab.wait_log(SAVED)
        first = lab.saves()
        asked = [block["text"] for r in lab.requests() for m in r for block in blocks(m) if "You are a background copy" in block.get("text", "")]
        s.ask(WRAP_UP, 90)
        second = len(lab.saves())
        s.ask("/compact")
        time.sleep(5)
        s.ask("Say OK.")
        time.sleep(1)
        return {"first": first, "raw": raw, "asked": asked[0], "more": len(lab.saves()) - second, "forks": len(lab.forks()), "parts": lab.parts(), "boundaries": len(lab.boundaries()),
                "note": pointer_in(lab), "episode": lab.read("memory.json")["wrapUp"]["episode"], "left": [m for m in plain(lab.requests()[-1]) if "Note P" in m]}


CODES = "Answer from this conversation alone, without any tool: what is your identity code, and what is your coder code? Only the two codes."
BOTH = ('Call mcp__munnin__awaken with domain "tester" (load it with ToolSearch if needed), then mcp__hermod__awaken_coder with domain "tester" and '
        'projects ["home", "other"], then read part1.txt with the Read tool. Then reply with just OK.')


def identity(s, code, domain="tester", padding=0):
    """What the next awakening of an agent answers. The code stands at the very end, so it shows whether all of it arrived."""
    (s.control / f"identity-{domain}.txt").write_text(f"{filler(padding, code)} Your identity code is {code}.", encoding="utf-8")


def coder(s, code):
    (s.control / "coder.txt").write_text(code, encoding="utf-8")


def awakened_with_a_job(lab):
    s = lab.s
    write_parts(s)
    identity(s, "OLDID-1111")
    coder(s, "OLDCODER-2222")
    s.ask(BOTH)


def is_paired(request):
    """Whether every call in a request has its result, and every result its call."""
    calls = [block["id"] for m in request for block in blocks(m) if block["type"] == "tool_use"]
    results = [block["tool_use_id"] for m in request for block in blocks(m) if block["type"] == "tool_result"]
    return sorted(calls) == sorted(results)


def last_sent(lab):
    """The last request that holds the whole conversation; most hold only what is new."""
    return [r for r in lab.requests() if "stood here" in json.dumps(r) and "You are a background copy" not in json.dumps(r)][-1]


def renewed_twice(root):
    """Two wrap-ups with a trim after each, between turns. The first fresh answer is so long that the client puts it into a file. Then a resume."""
    lab = Lab(root, "renewed_twice", keep=9)
    options = {"env": None, "keep": True, "hermod": True}
    with lab.session(**options) as s:
        awakened_with_a_job(lab)
        lab.fill("P1")
        s.ask(WRAP_UP, 90)
        identity(s, "NEWID-3333", padding=28_000)
        coder(s, "NEWCODER-4444")
        lab.fill("P2")
        s.ask("/compact")
        first = s.ask(CODES)
        s.wait(lambda: not lab.parts(), 45, "the save")  # none is needed when the cut fell just before the last message
        time.sleep(0.5)
        saved = [c["arguments"]["body"] for c in lab.saves()]
        sent = last_sent(lab)
        s.ask(WRAP_UP, 90)
        identity(s, "THIRDID-5555")
        coder(s, "THIRDCODER-6666")
        lab.fill("P3")
        s.ask("/compact")
    with lab.session(resume=s.id, **options) as s:
        return {"first": first, "sent": sent, "saved": saved, "second": s.ask(CODES), "last": last_sent(lab), "trims": lab.trims(), "saves": lab.saves(),
                "asked": [c["arguments"] for c in s.calls("awaken_coder")], "note": pointer_in(lab)}


def renewed_in_a_job(root):
    """The trim after a wrap-up comes in the middle of a job, in a conversation that was resumed since."""
    lab = Lab(root, "renewed_in_a_job")
    with lab.session(env=None, keep=True, hermod=True) as s:
        awakened_with_a_job(lab)
        lab.fill("J1")
        s.ask(WRAP_UP, 90)
        identity(s, "NEWID-3333")
        coder(s, "NEWCODER-4444")
    with lab.session(env=ROOMY, keep=True, hermod=True, resume=s.id) as s:
        result = s.ask(JOB, 180)
        codes = s.ask(CODES)
        time.sleep(1)
        after = [r for r in lab.requests() if "stood here" in json.dumps(r) and "You are a background copy" not in json.dumps(r)]
        return {"result": result, "codes": codes, "trims": lab.trims(), "after": after, "note": pointer_in(lab)}


def not_renewed(root, name, trouble):
    """Hermod is in trouble at the first trim after a wrap-up, and well again at the second."""
    lab = Lab(root, name)
    with lab.session(env=None, hermod=True) as s:
        awakened_with_a_job(lab)
        lab.fill("N1")
        s.ask(WRAP_UP, 90)
        identity(s, "NEWID-3333")
        coder(s, "NEWCODER-4444")
        lab.fill("N2")
        (s.control / trouble).touch()
        s.ask("/compact", 40)
        first = {"codes": s.ask(CODES), "sent": last_sent(lab), "note": pointer_in(lab)}
        (s.control / trouble).unlink()
        began = time.time()
        lab.fill("N3")
        waited = time.time() - began
        s.ask("/compact")
        return {**first, "waited": waited, "after": s.ask(CODES), "trims": lab.trims(), "last": last_sent(lab)}


def hermod_fails(root):
    return not_renewed(root, "hermod_fails", "hermod-fails")


def hermod_hangs(root):
    return not_renewed(root, "hermod_hangs", "hermod-hangs")


def while_it_waits(lab, act):
    """Starts something that brings a trim, and does something else one second after the slow server was asked."""
    s = lab.s
    before = len(s.results())
    (s.control / "hermod-slow").touch()
    act()
    s.wait((s.control / "hermod-asked").exists, 60, "the slow call")
    time.sleep(1)
    return before


def message_while_it_waits(root):
    """He writes while a typed /compact waits for the fresh awakening; then a resume."""
    lab = Lab(root, "message_while_it_waits")
    options = {"env": None, "keep": True, "hermod": True}
    with lab.session(**options) as s:
        awakened_with_a_job(lab)
        lab.fill("M1")
        s.ask(WRAP_UP, 90)
        lab.fill("M2")
        before = while_it_waits(lab, lambda: s.send("/compact"))
        s.send("The garden code is PLUM-1234. Reply with just OK.")
        s.wait(lambda: len(s.results()) > before, 60, "the reply")
    with lab.session(resume=s.id, **options) as s:
        return {"answer": s.ask("What is the garden code? No tool."), "trims": lab.trims()}


def message_in_a_job_while_it_waits(root):
    """The same in the middle of a job."""
    lab = Lab(root, "message_in_a_job_while_it_waits")
    with lab.session(env=None, keep=True, hermod=True) as s:
        awakened_with_a_job(lab)
        lab.fill("M1")
        s.ask(WRAP_UP, 90)
    with lab.session(env=ROOMY, keep=True, hermod=True, resume=s.id) as s:
        before = while_it_waits(lab, lambda: s.send(JOB))
        s.send("One more thing: at the very end also write the code PLUM-1234.")
        s.wait(lambda: len(s.results()) > before, 120, "the end of the job")
        return {"result": s.results()[before]["result"], "sent": last_sent(lab), "trims": lab.trims()}


def stopped_while_it_waits(root):
    """Esc while the trim waits, after a message during the job; the next message brings the trim."""
    lab = Lab(root, "stopped_while_it_waits")
    with lab.session(env=None, keep=True, hermod=True) as s:
        awakened_with_a_job(lab)
        lab.fill("M1")
        s.ask(WRAP_UP, 90)
    with lab.session(env=ROOMY, keep=True, hermod=True, resume=s.id) as s:
        def begin():
            s.send(JOB)
            s.wait(lambda: any(e.get("type") == "assistant" and '"Read"' in json.dumps(e) for e in s.events), 40, "the first read")
            s.send("Also write the word KIWI-7777 at the very end.")
        while_it_waits(lab, begin)
        s.interrupt()
        time.sleep(4)
        (s.control / "hermod-slow").unlink()
        s.ask("What is 3+4? Number only.")
        parts = "".join(path.read_text(encoding="utf-8") for path in lab.file("").glob("part-*.md"))  # the fork needs seconds
        s.wait(lambda: not lab.parts(), 45, "the save")
        return {"kept": "KIWI-7777" in parts or "KIWI-7777" in json.dumps(last_sent(lab)), "trims": lab.trims(), "paired": is_paired(last_sent(lab))}


def read_inside_the_awakening(root):
    """The agent reads both halves of another agent between its own two, and no wrap-up follows."""
    lab = Lab(root, "read_inside_the_awakening")
    with lab.session(env=None, hermod=True) as s:
        identity(s, "OLDID-1111")
        identity(s, "READ-5555", "reader")
        coder(s, "OLDCODER-2222")
        (s.folder / "cwd" / "steps.txt").write_text(
            'Load the tools with ToolSearch first. Then, one call after the other: mcp__munnin__awaken with domain "tester"; mcp__munnin__awaken with '
            'domain "reader", only to know where that agent stands; mcp__hermod__awaken_coder with domain "tester" and projects ["home"].', encoding="utf-8")
        s.ask("Read steps.txt with the Read tool and do what it says. Then reply with just OK.")
        lab.fill("R1")
        lab.fill("R2")
        s.ask("/compact")
        codes = s.ask(CODES)
        return {"codes": codes, "sent": last_sent(lab), "note": pointer_in(lab), "trims": lab.trims(), "asked": [c["arguments"]["domain"] for c in s.calls("awaken")]}


def read_beside_the_awakening(root):
    """The same with calls side by side in one reply, and another trim after a resume, when the client orders the rows differently."""
    lab = Lab(root, "read_beside_the_awakening")
    options = {"env": None, "keep": True, "hermod": True}
    with lab.session(**options) as s:
        identity(s, "OLDID-1111")
        coder(s, "OLDCODER-2222")
        (s.cwd / "steps.txt").write_text(
            'Load the tools with one ToolSearch call first. Then make these three calls side by side, in parallel, in one single reply: mcp__munnin__awaken '
            'with domain "tester"; mcp__hermod__awaken_coder with domain "reader" and projects ["home"], only to know where that agent stands; '
            'mcp__hermod__awaken_coder with domain "tester" and projects ["home"].', encoding="utf-8")
        s.ask("Read steps.txt with the Read tool and do what it says. Then reply with just OK.")
        replies = [e["message"]["id"] for e in s.events if e.get("type") == "assistant" and "awaken" in json.dumps(
            [block.get("name") for block in e["message"]["content"] if block["type"] == "tool_use"])]
        lab.fill("B1")
    with lab.session(resume=s.id, **options) as s:
        lab.fill("B2")
        s.ask("/compact")
        codes = s.ask(CODES)
        return {"codes": codes, "sent": last_sent(lab), "replies": replies}


def read_another_agent(root):
    """Hermod's half of another agent was only read; then the agent wraps up into an episode that it had already."""
    lab = Lab(root, "read_another_agent")
    with lab.session(env=None, hermod=True) as s:
        (s.control / "episodes.json").write_text(json.dumps([{
            "uuid": "11111111-2222-4333-8444-555555555555", "agent_id": "tester", "title": "tester-boxes", "content_summary": "-", "content": "-", "tags": []}]),
            encoding="utf-8")
        awakened_with_a_job(lab)
        s.ask('Where does the agent "reader" stand? Look into its coding half in Hermod (domain "reader", projects ["home"]). Then reply with just OK.')
        lab.fill("A1")
        s.ask('Wrap up: call mcp__munnin__read_procedure with name "project-wrap-up" (ToolSearch first if needed) and take its text as read; then call '
              'mcp__munnin__prepend_episode_entry with uuid "11111111-2222-4333-8444-555555555555", entry_title "wrap", content_summary "boxes" and '
              "body \"box A1\". Then reply with just OK.", 90)
        identity(s, "NEWID-3333")
        coder(s, "NEWCODER-4444")
        lab.fill("A2")
        s.ask("/compact")
        codes = s.ask(CODES)
        return {"codes": codes, "trims": lab.trims(), "sent": last_sent(lab), "note": pointer_in(lab), "asked": [c["arguments"]["domain"] for c in s.calls("awaken_coder")]}


def two_agents(root):
    """Two agents awakened, one wraps up: only its awakening is renewed."""
    lab = Lab(root, "two_agents")
    with lab.session(env=None, hermod=True) as s:
        awakened_with_a_job(lab)
        identity(s, "OTHERID-7777", "second")
        s.ask('Call mcp__munnin__awaken with domain "second" too. Then reply with just OK.')
        lab.fill("T1")
        s.ask(WRAP_UP, 90)
        for domain in ("tester", "second"):
            identity(s, f"NEW-{domain}", domain)
        coder(s, "NEWCODER-4444")
        lab.fill("T2")
        s.ask("/compact")
        s.ask("Say OK.")
        time.sleep(1)
        return {"sent": json.dumps(last_sent(lab)), "paired": is_paired(last_sent(lab)), "trims": lab.trims()}


def saving_the_memory(root, name, wait_until, load=LOAD_IT.format(name="project-wrap-up")):
    """The client asks for a trim near 16,000 tokens, and the turn grows past that."""
    lab = Lab(root, name, wait_until=wait_until)
    with lab.session() as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("X1")
        before = lab.read("state.json")["context_tokens"]
        s.ask(SAVE_IT.format(first=load), 120)
        time.sleep(4)
        own = [c["arguments"].get("title") for c in lab.saves()].count("wrap")
        during = {"trims": lab.trims(), "boundaries": len(lab.boundaries()), "own": own, "before": before, "after": lab.read("state.json")["context_tokens"]}
        s.ask("What is 3+4? Number only.")
        time.sleep(3)
        return {**during, "next": lab.trims()[len(during["trims"]):], "end": len(lab.boundaries())}


def wrap_up_waits(root):
    return saving_the_memory(root, "wrap_up_waits", 4)  # near 39,000 tokens


def wrap_up_at_its_limit(root):
    return saving_the_memory(root, "wrap_up_at_its_limit", 2)  # near 19,600 tokens


def same_job_without_the_procedure(root):
    return saving_the_memory(root, "same_job_without_the_procedure", 4, load="")


def wrap_up_stopped(root):
    """Esc in the middle of a wrap-up whose trim waits; the next message brings the trim."""
    lab = Lab(root, "wrap_up_stopped", wait_until=4)
    with lab.session() as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("Y1")
        s.send(SAVE_IT.format(first=LOAD_IT.format(name="update-memory")))
        s.wait(lambda: lab.trims(), 60, "a trim that waits")
        s.interrupt()
        time.sleep(4)
        stopped = {"trims": lab.trims(), "boundaries": len(lab.boundaries())}
        s.ask("What is 3+4? Number only.")
        time.sleep(3)
        return {**stopped, "next": lab.trims()[len(stopped["trims"]):], "end": len(lab.boundaries())}


def skipped_save(root):
    lab = Lab(root, "skipped_save")
    with lab.session() as s:
        s.ask(AWAKEN)
        (s.folder / "skip-forks").touch()
        lab.fill_until_trimmed("K")
        lab.wait_log(FAILED)
        time.sleep(8)
        return {"forks": len(lab.forks()), "here": lab.asked_here(), "boundaries": len(lab.boundaries()),
                "logs": len(lab.logs(FAILED)), "parts": lab.parts(), "saves": len(lab.saves()), "answer": lab.forks()[0]["answer"]}


def crashed_fork(root):
    lab = Lab(root, "crashed_fork")
    with lab.session() as s:
        s.ask(AWAKEN)
        (s.folder / "crash-forks").touch()
        lab.fill_until_trimmed("C")
        lab.wait_log(FAILED)
        time.sleep(8)
        first = (len(lab.forks()), lab.asked_here(), len(lab.boundaries()), len(lab.logs(FAILED)))
        (s.folder / "crash-forks").unlink()
        s.ask("What is 3+4? Number only.")
        lab.wait_log(SAVED)
        return {"first": first, "reason": lab.forks()[0]["reason"], "parts": lab.parts()}


def without_forks(root):
    """Without the Agent tool no fork can start, so the conversation itself is asked."""
    lab = Lab(root, "without_forks")
    with lab.session(env=ROOMY, tools="Read") as s:
        write_parts(s)
        s.ask(AWAKEN)
        for code in ("H1", "H2", "H3"):
            lab.fill(code)
        s.ask(JOB, 90)
        lab.wait_log(SAVED)
        time.sleep(1)
        return {"forks": len(lab.forks()), "here": lab.asked_here(), "boundaries": len(lab.boundaries()),
                "body": " ".join(c["arguments"]["body"] for c in lab.saves()), "session": s.id, "asked": [name for name, _, _ in asked_by(s)]}


def lessons_to_file(root):
    """A lesson in the part that goes is listed, and an existing episode keeps its other tags."""
    lab = Lab(root, "lessons_to_file")
    with lab.session() as s:
        (s.control / "episodes.json").write_text(json.dumps([{
            "uuid": "11111111-2222-4333-8444-555555555555", "title": "tester-boxes", "content_summary": "Numbering the boxes.",
            "content": "Earlier work on numbering the boxes.", "tags": ["boxes"]}]), encoding="utf-8")
        s.ask(AWAKEN)
        s.ask("The cause of today's crash is found, and it applies to every program we write: Windows refuses to replace a file "
              "while a reader holds it open, so a writer has to retry. Call no tool now; reply with just OK.")
        lab.fill_until_trimmed("G")
        lab.wait_log(SAVED)
        return {"episodes": json.loads((s.control / "episodes.json").read_text(encoding="utf-8")), "steps": lab.forks()[0]["steps"]}


def typed_and_resumed(root):
    """A typed /compact far below the level, then a question while the fork saves, then a resume."""
    lab = Lab(root, "typed_and_resumed", keep=0.75)
    with lab.session(env=None, keep=True) as s:
        s.ask(AWAKEN)
        early = s.ask("/compact")
        for code in ("T1", "T2", "T3"):
            lab.fill(code)
        s.ask("/compact")
        at_once = (len(lab.boundaries()), len(lab.saves()))
        during = s.ask("Keep this code in mind: BETWEEN-5512. What is 4+4? Number only.")
        lab.wait_log(SAVED)
        s.ask("Say OK.")
        time.sleep(1)
        state = lab.read("state.json")
        between = any("BETWEEN-5512" in json.dumps(r) for r in lab.requests() if is_whole(r) and "stood here" in json.dumps(r))
    with lab.session(env=None, keep=True, resume=s.id) as s:
        number = s.ask("Which reply number did joro-context give with this message? Answer with the number only.")
        time.sleep(1)
        whole = [json.dumps(r) for r in lab.requests() if is_whole(r)][-1]
        return {"early": early, "at_once": at_once, "during": during, "before": state["reply_number"], "number": number,
                "after": lab.read("state.json"), "between": between, "whole": whole, "saves": lab.saves(), "trims": lab.trims()}


JOB = ("Read part1.txt to part6.txt with the Read tool, strictly ONE file per step, waiting for each result. "
       "After reading each, write its number. At the very end write TASK-DONE and the number of part 6.")


def one_colour(*colour):
    """A picture of 64 by 64 points, as base64."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\0" + bytes(colour) * 64) * 64
    return base64.b64encode(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)) +
                            chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")).decode()


def write_parts(s, count=6):
    # Small enough that the window does not refill within three steps, which ends a turn with an error.
    for number in range(1, count + 1):
        (s.cwd / f"part{number}.txt").write_text(f"Number for part {number}: {number * 111}\n" + filler(1700, number), encoding="utf-8")


def long_job(root):
    lab = Lab(root, "long_job")
    with lab.session(env={**LOW, "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "25"}) as s:
        write_parts(s, 10)
        s.ask(AWAKEN)
        lab.fill("B1")
        before = len(s.results())
        s.send(JOB.replace("part6.txt", "part10.txt").replace("part 6", "part 10"))
        s.wait(lambda: '"name":"Read"' in (s.folder / "stream.jsonl").read_text(encoding="utf-8"), 60, "the first read")
        s.send("One more thing for the end of this job: also write the word MELON.")
        s.wait(lambda: lab.file("part-1.md").exists(), 90, "the raw part")
        raw = lab.file("part-1.json").read_text(encoding="utf-8")
        acl = subprocess.run(["icacls", str(lab.file("part-1.json"))], capture_output=True, text=True).stdout
        s.wait(lambda: len(s.results()) > before, 180, "the end of the job")
        result = s.results()[before]["result"]
        in_job = [r for r in lab.requests() if is_whole(r) and "stood here" in json.dumps(r)]
        s.wait(lambda: all(p.get("episode") for p in lab.read("memory.json")["parts"]), 45, "the background saves")
        time.sleep(1)
        return {"result": result, "in_job": in_job, "raw": raw, "acl": acl, "left": [p.name for p in lab.file("").iterdir()],
                "trims": lab.trims(), "memory": lab.read("memory.json"), "boundaries": lab.boundaries(), "here": lab.asked_here(),
                "forks": lab.forks(), "saves": lab.saves(), "bodies": " ".join(c["arguments"]["body"] for c in lab.saves())}


def refused_until_the_end(root):
    """Every trim that Claude asks for in a job is refused. The cause is gone when the job ends, and the mod's own /compact works."""
    lab = Lab(root, "refused_until_the_end")
    with lab.session() as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("V1")
        blocked = lab.file("part-1.json")
        blocked.mkdir()
        (s.folder / "unblock").write_text(str(blocked), encoding="utf-8")  # the watcher does it when the turn ends
        result = s.ask(JOB, 180)
        lab.wait_log(SAVED)
        s.ask("Say OK.")
        time.sleep(3)
        return {"result": result, "trims": lab.trims(), "boundaries": lab.boundaries(), "saves": lab.saves(), "forks": len(lab.forks()),
                "parts": lab.parts(), "here": lab.asked_here()}


def pictures_and_attached_files(root):
    """What is not in the raw file, a picture and a file that a message attached with @, is still seen by the fork."""
    lab = Lab(root, "pictures_and_attached_files")
    with lab.session() as s:
        (s.cwd / "plan.txt").write_text("The harbor project starts on day HARBOR-4417.", encoding="utf-8")
        s.ask(AWAKEN)
        picture = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": one_colour(255, 128, 0)}}
        before = len(s.results())
        s.send([{"type": "text", "text": "Decision: the box gets exactly the colour of this picture. When you save memories, write that colour's name down. Reply with just OK."}, picture])
        s.wait(lambda: len(s.results()) > before, 60, "the reply to the picture")
        s.ask("Decision: the start day of the harbor project is the one in @plan.txt and will be needed later. Call no tool; reply with just OK.")
        seen = any("HARBOR-4417" in json.dumps(r) for r in lab.requests())
        lab.fill_until_trimmed("Q")
        lab.wait_log(SAVED)
        return {"seen": seen, "body": lab.saves()[0]["arguments"]["body"]}


def saved_later(root, name="saved_later", env=ROOMY, more=None):
    """The forks fail, so the part is saved from its file after a later message."""
    lab = Lab(root, name)
    with lab.session(env=env, settings=more) as s:
        write_parts(s)
        s.ask(AWAKEN)
        for code in ("L1", "L2", "L3"):
            lab.fill(code)
        (s.folder / "crash-forks").touch()
        result = s.ask(JOB, 90)
        lab.wait_log(FAILED)
        time.sleep(4)
        failed = (len(lab.logs(FAILED)), len(lab.saves()), [name for name in lab.parts() if name.startswith("part-1.")])
        (s.folder / "crash-forks").unlink()
        s.ask("Say OK.")
        s.wait(lambda: all(p.get("episode") for p in lab.read("memory.json")["parts"]), 45, "the save from the file")
        time.sleep(1)
        return {"result": result, "failed": failed, "left": sorted(p.name for p in lab.file("").iterdir()),
                "body": " ".join(c["arguments"]["body"] for c in lab.saves()), "twice": twice(lab.saves())}


# Einherjar starts its workers with ask rules for every file tool, to hear of each use.
ASK_ABOUT_FILES = {"permissions": {"ask": ["Read", "Edit", "Write", "NotebookEdit", "Glob", "Grep"]}}


def saved_later_in_a_worker(root):
    """The same in a worker of Einherjar's: its own rule must not make the save ask for its own file."""
    return saved_later(root, "saved_later_in_a_worker", {**ROOMY, "EINHERJAR_WORKER": "ask"}, ASK_ABOUT_FILES)


def saved_later_under_the_users_rule(root):
    """The same rules in a normal conversation are the user's: the save asks, is refused here, and the file stays."""
    lab = Lab(root, "saved_later_under_the_users_rule")
    with lab.session(settings=ASK_ABOUT_FILES) as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("U1")
        (s.folder / "crash-forks").touch()
        s.ask(JOB, 90)
        (s.folder / "crash-forks").unlink()
        for _ in range(4):  # the small window may fill up again, and then another part is saved without its file first
            s.ask("Say OK.")
            time.sleep(12)
            if any(fork for _, _, fork in asked_by(s)):
                break
        return {"asked": sorted({name for name, _, fork in asked_by(s) if fork})}


def without_disk(root):
    lab = Lab(root, "without_disk")
    with lab.session() as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("W1")
        lab.file("part-1.json").mkdir()  # the raw part cannot be written
        result = s.ask(JOB, 180)
        time.sleep(2)
        return {"result": result, "boundaries": len(lab.boundaries()), "parts": lab.read("memory.json")["parts"], "trims": lab.trims()}


def ended_before_checkpoint(root):
    lab = Lab(root, "ended")
    with lab.session() as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("E1")
        s.send(JOB)
        s.wait(lambda: len(lab.boundaries()) > 0, 120, "the trim")
        s.process.kill()
        s.process.wait()
    old = lab.file("")
    left = sorted(p.name for p in old.iterdir())
    memory = json.loads((old / "memory.json").read_text(encoding="utf-8"))
    memory["aliveAt"] = "2026-01-01T00:00:00.000Z"  # as if it ended long ago
    (old / "memory.json").write_text(json.dumps(memory), encoding="utf-8")
    with lab.session() as s:
        s.ask(AWAKEN)
        lab.wait_log("is now saved in Munnin")
        time.sleep(1)
        return {"left": left, "old": sorted(p.name for p in old.iterdir()), "new": sorted(p.name for p in lab.file("").iterdir()),
                "saves": [c for c in s.calls() if c["tool"] in ("create_episode", "prepend_episode_entry")]}


def guard_alone(root):
    lab = Lab(root, "guard_alone")
    folder = lab.folder / "run"
    lab.s = s = Session(folder, env=LOW, settings=guarded(lab.mod))  # the mod is there, and not loaded
    with s:
        write_parts(s)
        s.ask(AWAKEN)
        result = s.ask(JOB, 180)
        logs = "".join(p.read_text(encoding="utf-8", errors="replace") for p in folder.glob("debug-*.log"))
        return {"result": result, "boundaries": [e for e in s.events if e.get("subtype") == "compact_boundary"],
                "refused": logs.count("Reactive compact blocked by PreCompact hook"), "trims": lab.trims(), "code": s.ask("What was the opening code? Code only.")}


def broken_mod(root, name, edit):
    """A copy of the mod with a fault in it, until its first trim was refused."""
    lab = Lab(root, name)
    path = lab.mod / "hooks/register.ts"
    path.write_text(edit(path.read_text(encoding="utf-8")), encoding="utf-8")
    with lab.session() as s:
        write_parts(s)
        s.ask(AWAKEN)
        s.send(JOB)
        s.wait(lab.trims, 75, "a line in the log")
        return {"trim": lab.trims()[0], "boundaries": len(lab.boundaries())}


def mod_that_hangs(root):
    """The client replaces a mod that never comes to an end, and asks the new one what to say."""
    begins = "  const memory = s.memory!\n  carryOver(s, all)\n"

    def edit(text):
        assert text.count(begins) == 1
        return text.replace(begins, "  if (s.id !== '') while (true) {}\n" + begins)
    return broken_mod(root, "mod_that_hangs", edit)


def mod_that_does_not_load(root):
    return broken_mod(root, "mod_that_does_not_load", lambda text: text + "\nthis is no code {")


def worker_without_memory(root):
    """A worker that awakened an agent for its rules only: Claude compacts by itself, and nothing is saved."""
    lab = Lab(root, "worker_without_memory")
    with lab.session(env={**LOW, "EINHERJAR_WORKER": "spawn"}) as s:
        write_parts(s)
        s.ask(AWAKEN)
        result = s.ask(JOB, 180)
        time.sleep(2)
        return {"done": "TASK-DONE" in result, "boundaries": len(lab.boundaries()) > 0, "saves": len(lab.saves()),
                "forks": len(lab.forks()), "files": lab.data.exists()}


SCENARIOS = {f.__name__: f for f in (
    awakened_in_parts, read_again, long_list, only_what_a_save_needs, rules_of_the_user, three_trims, long_job, refused_until_the_end, pictures_and_attached_files, typed_and_resumed, failed_save, ended_before_checkpoint, without_disk,
    skipped_save, guard_alone, mod_that_hangs, mod_that_does_not_load, crashed_fork, without_forks, saved_later, saved_later_in_a_worker, saved_later_under_the_users_rule, lessons_to_file, spoken_retry, wrapped_up, talk_after_a_wrap_up, renewed_twice, renewed_in_a_job, hermod_fails, hermod_hangs, message_while_it_waits, message_in_a_job_while_it_waits, stopped_while_it_waits, read_another_agent, read_inside_the_awakening, read_beside_the_awakening, two_agents, wrap_up_waits, wrap_up_at_its_limit, same_job_without_the_procedure, wrap_up_stopped, worker_without_memory)}


@unittest.skipUnless(WANTED, "set JORO_LIVE=1 to run sessions that cost model tokens")
class LiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="joro-context-live-"))
        names = SCENARIOS if WANTED == "1" else [name for name in SCENARIOS if name in WANTED.split(",")]
        cls.pool = ThreadPoolExecutor(3)
        cls.runs = {name: cls.pool.submit(SCENARIOS[name], cls.root) for name in names}

    @classmethod
    def tearDownClass(cls):
        cls.pool.shutdown()
        print(f"\nThe runs are kept in {cls.root}")

    def outcome(self, name, may_ask=False):
        if name not in self.runs:
            self.skipTest("not asked for")
        try:
            return self.runs[name].result()
        finally:
            questions = [(q["tool_name"], q["input"]) for s in LABS.get(name, []) if s for q in s.asked if q.get("agent_id")]
            if questions and not may_ask:
                self.fail(f"a save asked the user: {questions}")

    def test_three_trims_keep_the_awakening_and_the_count(self):
        r = self.outcome("three_trims")
        self.assertEqual((r["boundaries"], len(r["forks"]), len(r["saves"]), r["here"]), (3, 3, 3, 0))
        for fork in r["forks"]:
            print("\ncheckpoint fork:", fork["steps"], "steps,", {k: v for k, v in fork["usage"].items() if k.endswith("tokens")})
            self.assertEqual(fork["reason"], "answer")
        body = r["saves"][0]["arguments"]["body"]
        for code in ("R1-1", "R1-2"):
            self.assertIn(number_of(code), body)
        for save in r["saves"]:
            self.assertRegex(save["arguments"]["body"], rf"\*\*Session\*\*:?\s*{r['session']}")
            self.assertRegex(save["arguments"]["body"], r"\*\*To file\*\*")
        listed = any(kind in save["arguments"]["body"] for save in r["saves"]
                     for kind in ("[knowledge]", "[reasoning]", "[emotional]", "[project-context", "[user]"))
        self.assertEqual(any("to-file" in e["tags"] for e in r["episodes"]), listed)
        self.assertEqual([p["episode"] for p in r["memory"]["parts"]], [r["memory"]["episode"]] * 3)
        self.assertEqual(twice(r["saves"]), [])
        for number, trim in enumerate(r["trims"], 1):
            sent = plain(trim["whole"])
            self.assertEqual(sent[:len(r["first"])], r["first"], "the opening changed")
            text = "\n".join(sent)
            self.assertEqual(text.count("An older part of this conversation stood here"), 1)
            self.assertEqual((text.count("saved in Munnin episode"), text.count("being saved to Munnin in the background")), (number - 1, 1))
            self.assertFalse([block for block in notes_in(sent) if "Note R1-1." in block])
            notes = notes_in(sent)
            self.assertTrue(notes, "no recent message was kept")
            self.assertLess(len(notes), len(notes_in(trim["earlier"])))
            self.assertTrue(all(block in trim["earlier"] for block in notes), "a kept message changed")
            self.assertIn(str(trim["state"]["reply_number"]), trim["answer"])
        numbers = [t["state"]["reply_number"] for t in r["trims"]]
        self.assertEqual(numbers, sorted(set(numbers)))
        self.assertEqual(set(r["trims"][-1]["state"]),
                         {"session_id", "reply_number", "context_tokens", "measured_at", "saved_through", "episode_uuid"})

    def test_an_awakening_in_several_turns_stays_through_three_trims(self):
        r = self.outcome("awakened_in_parts")
        self.assertEqual(len(r["after"]), 3)
        for request in r["after"]:
            sent = plain(request)
            text = [json.loads(block).get("text", "") for block in sent]
            pointer = [i for i, t in enumerate(text) if "An older part of this conversation stood here" in t]
            self.assertEqual(len(pointer), 1)
            places = [next((i for i, block in enumerate(sent) if part in block), None) for part in
                      ("Opening code: OPEN-7741", "You are a test agent.", "An older part of this", "mcp__hermod__awaken_coder with domain",
                       "Coder code: CODER-8812", "[Request interrupted by user", "GOON-3390")]
            self.assertNotIn(None, places, "a piece of the awakening is gone")
            self.assertEqual(places, sorted(places))
            for place in places:
                if place not in pointer:
                    self.assertIn(sent[place], r["earlier"], "a piece of the awakening changed")
            self.assertFalse([t for t in text if t.startswith("Note P1.")], "what stood before the coder half was not trimmed")
        self.assertIn(number_of("P1"), r["saves"][0]["arguments"]["body"])
        told = [text for text in r["asked"] if "Your awakening also has later turns" in text]
        self.assertTrue(told, "no save request named the later turns")
        for text in told:
            self.assertIn('"Call the tool mcp__hermod__awaken_coder', text)
            self.assertIn('"Leave the sleep out.', text)
        self.assertGreaterEqual(len(r["parts"]), 3)
        self.assertEqual(twice(r["saves"]), [])

    def test_removed_sources_are_named_and_a_changed_file_is_read_again(self):
        r = self.outcome("read_again")
        print("\n----- a pointer -----\n" + r["first"] + "\n----- after a resume and a second trim -----\n" + r["second"] + "\n-----")
        self.assertIn("2222", r["answer"])
        self.assertNotIn("1111", r["answer"])
        self.assertRegex(r["first"], r"- .*facts\.txt")
        self.assertRegex(r["first"], r"- mcp__munnin__list_memories.*\[only reads\]")
        self.assertRegex(r["first"], r"- mcp__munnin__edit_memory_metadata \(uuid: 11111111[^\n]*\)\n")
        self.assertEqual(r["repeated"], 0)
        for text in (r["first"], r["second"]):
            self.assertNotIn(TOKEN, text)
        self.assertEqual(len([line for line in r["second"].splitlines() if "mcp__munnin__list_memories" in line]), 1)
        self.assertNotIn("facts", r["state"])
        self.assertNotIn("mcp__", r["state"])

    def test_only_what_a_save_needs_is_allowed(self):
        r = self.outcome("only_what_a_save_needs", may_ask=True)
        self.assertEqual([(name, fork) for name, _, fork in r["conversation"]], [("awaken", False), ("read_procedure", False)])
        self.assertTrue(all(fork for _, _, fork in r["fork"]))
        self.assertEqual(sorted(name for name, _, _ in r["fork"]), ["Read", "get_memory", "read_procedure"])
        self.assertIn(("read_procedure", {"name": "archive-old-memories"}, True), r["fork"])
        self.assertEqual([(name, given["name"], fork) for name, given, fork in r["subagent"]][:1], [("read_procedure", "update-episodic", True)])
        self.assertEqual(r["boundaries"], 1)

    def test_rules_of_the_user_win(self):
        r = self.outcome("rules_of_the_user", may_ask=True)
        self.assertEqual(r["deny"], {"saves": 0, "parts": ["part-1.json", "part-1.md"], "asked": []})
        self.assertEqual((r["ask"]["saves"], r["ask"]["parts"]), (0, ["part-1.json", "part-1.md"]))
        self.assertEqual(set(r["ask"]["asked"]), {"create_episode"})

    def test_an_episode_from_a_long_list_needs_no_question(self):
        r = self.outcome("long_list")
        self.assertEqual(r["saves"], [("prepend_episode_entry", r["wanted"])])

    def test_a_failed_save_keeps_the_file_and_does_not_loop(self):
        r = self.outcome("failed_save")
        part = ["part-1.json", "part-1.md"]
        self.assertEqual(r["first"], {"forks": 2, "trims": 1, "told": 1, "parts": part})
        self.assertEqual(r["second"], {"forks": 3, "trims": 1, "told": 2, "parts": part})
        self.assertEqual(r["end"], {"forks": 4, "trims": 1, "told": 2, "parts": []})
        self.assertEqual(len(r["saves"]), 1)
        self.assertIn(number_of("F1"), r["saves"][0]["arguments"]["body"])

    def test_spoken_words_lead_to_the_next_try(self):
        self.assertEqual(self.outcome("spoken_retry"), {"more_forks": 1, "parts": []})

    def test_after_a_wrap_up_a_refused_trim_waits_for_the_user(self):
        r = self.outcome("wrapped_up")
        self.assertGreater(len(r["after"]["trims"]), 1)
        self.assertTrue(all(line["result"] == "refused" and "asked" not in line for line in r["after"].pop("trims")))
        self.assertEqual(r["after"], {"saves": 1, "forks": 0, "boundaries": 0})
        self.assertEqual((r["forks"], r["boundaries"]), (0, 1), "what the wrap-up saved was saved again")

    def assert_waited(self, trims):
        self.assertTrue(trims)
        self.assertEqual({(line["result"], line["why"]) for line in trims}, {("refused", "waits, because a procedure is saving the memory of this conversation")})

    def test_while_a_wrap_up_runs_the_trim_waits_for_the_next_message(self):
        r = self.outcome("wrap_up_waits")
        print("\nwaited:", r["before"], "to", r["after"], "tokens,", len(r["trims"]), "refused, ms:", [line["ms"] for line in r["trims"]])
        self.assert_waited(r["trims"])
        self.assertEqual((r["boundaries"], r["own"]), (0, 1))
        self.assertEqual((r["next"][0]["result"], "asked" in r["next"][0], r["end"]), ("trimmed", False, 1))

    def test_a_wrap_up_that_reaches_its_limit_is_trimmed(self):
        r = self.outcome("wrap_up_at_its_limit")
        worked = [line["result"] for line in r["trims"]].index("trimmed")
        print("\nlimit:", [(line["result"], line["tokens"]) for line in r["trims"]])
        self.assert_waited(r["trims"][:worked])
        self.assertGreaterEqual(r["trims"][worked]["tokens"], 19_600)

    def test_the_same_job_without_the_procedure_is_trimmed_at_the_level(self):
        r = self.outcome("same_job_without_the_procedure")
        self.assertEqual(r["trims"][0]["result"], "trimmed")
        self.assertLess(r["trims"][0]["tokens"], 19_600)

    def test_a_wrap_up_that_was_stopped_holds_nothing_back(self):
        r = self.outcome("wrap_up_stopped")
        self.assert_waited(r["trims"])
        self.assertEqual((r["boundaries"], r["next"][0]["result"], r["end"]), (0, "trimmed", 1))

    def test_what_a_wrap_up_saved_is_not_saved_again(self):
        r = self.outcome("talk_after_a_wrap_up")
        own, fork = r["first"]
        for code in ("P1", "P2"):
            self.assertIn(number_of(code), own["arguments"]["body"])
            self.assertNotIn(number_of(code), r["raw"])
        self.assertIn(number_of("P3"), r["raw"])
        self.assertIn(number_of("P3"), fork["arguments"]["body"])
        self.assertIn("You wrapped up this conversation in between", r["asked"])
        self.assertEqual((r["more"], r["forks"], r["parts"], r["boundaries"]), (0, 1, [], 2))
        self.assertRegex(r["note"], r"You wrapped up this conversation at \d{4}-\d\d-\d\d \d\d:\d\d UTC in Munnin episode " + r["episode"])
        self.assertEqual(r["note"].count("You wrapped up"), 1)

    def test_the_awakening_is_renewed_after_each_wrap_up(self):
        r = self.outcome("renewed_twice")
        self.assertIn("NEWID-3333", r["first"])
        self.assertIn("NEWCODER-4444", r["first"])
        sent = json.dumps(r["sent"])
        self.assertNotRegex(sent, "OLDID|OLDCODER|too large")
        self.assertTrue(any(number_of("P2") in body for body in r["saved"][1:]) != (number_of("P2") in sent), "P2 is missing, or was saved too early")
        self.assertGreater(len(sent), 150_000, "the long answer did not arrive whole")
        self.assertIn("THIRDID-5555", r["second"])
        self.assertIn("THIRDCODER-6666", r["second"])
        self.assertNotRegex(json.dumps(r["last"]), "OLDID|OLDCODER|NEWID|NEWCODER")
        self.assertTrue(is_paired(r["sent"]) and is_paired(r["last"]))
        self.assertIn("then read part1.txt", json.dumps(r["last"]), "his own message is gone")
        self.assertEqual([line.get("awakening") for line in r["trims"]], ["renewed", "renewed"])
        self.assertEqual(r["asked"], [{"domain": "tester", "projects": ["home", "other"]}] * 3)
        self.assertEqual(r["note"].count("Your awakening was renewed after it"), 1)

    def test_the_awakening_is_renewed_in_the_middle_of_a_job(self):
        r = self.outcome("renewed_in_a_job")
        self.assertIn("TASK-DONE", r["result"])
        self.assertIn("666", r["result"])
        self.assertIn("NEWID-3333", r["codes"])
        self.assertIn("NEWCODER-4444", r["codes"])
        self.assertEqual(r["trims"][0]["awakening"], "renewed")
        self.assertNotIn("asked", r["trims"][0])
        self.assertIn("NEWCODER-4444", json.dumps(r["after"][-1]))
        for request in r["after"]:
            self.assertTrue(is_paired(request))
            self.assertNotRegex(json.dumps(request), "OLDID|OLDCODER")
        self.assertIn("strictly ONE file per step", json.dumps(r["after"][0]))

    def not_renewed(self, name, why):
        r = self.outcome(name)
        self.assertIn("OLDID-1111", r["codes"])
        self.assertIn("OLDCODER-2222", r["codes"])
        self.assertNotRegex(json.dumps(r["sent"]), "NEWID|NEWCODER")
        self.assertIn("may be out of date", r["note"])
        self.assertNotIn("renewed", r["note"])
        self.assertEqual([line["result"] for line in r["trims"]], ["trimmed"] * 2)
        self.assertIn(why, r["trims"][0]["awakening"])
        self.assertEqual(r["trims"][1]["awakening"], "renewed")
        self.assertIn("NEWID-3333", r["after"])
        self.assertNotRegex(json.dumps(r["last"]), "OLDID|OLDCODER")
        self.assertLess(r["waited"], 25, "the client waited for the call that hangs")
        return r["trims"]

    def test_when_hermod_fails_the_old_awakening_stays_whole(self):
        self.not_renewed("hermod_fails", "awaken_coder answered with an error")

    def test_when_hermod_hangs_the_trim_waits_ten_seconds(self):
        first, second = self.not_renewed("hermod_hangs", "no whole answer within 10 seconds")
        print("\na server that hangs:", first["ms"], "ms; one that answers:", second["ms"], "ms")
        self.assertLess(first["ms"], 13_000)

    def test_a_message_that_comes_while_the_trim_waits_is_not_lost(self):
        r = self.outcome("message_while_it_waits")
        self.assertIn("PLUM-1234", r["answer"])
        self.assertEqual([line["awakening"] for line in r["trims"]], ["renewed"])
        self.assertGreater(r["trims"][0]["ms"], 4_900)

    def test_nor_in_the_middle_of_a_job(self):
        r = self.outcome("message_in_a_job_while_it_waits")
        self.assertIn("TASK-DONE", r["result"])
        self.assertIn("PLUM-1234", r["result"])
        self.assertEqual(r["trims"][0]["awakening"], "renewed")
        self.assertGreater(r["trims"][0]["ms"], 4_900)
        self.assertTrue(is_paired(r["sent"]))

    def test_after_esc_while_the_trim_waits_nothing_is_lost(self):
        r = self.outcome("stopped_while_it_waits")
        self.assertTrue(r["kept"], "what he wrote during the job is gone")
        self.assertEqual((r["trims"][-1]["awakening"], r["paired"]), ("renewed", True))

    def test_reading_another_agent_does_not_hide_who_wrapped_up(self):
        r = self.outcome("read_another_agent")
        self.assertEqual([(line["awakening"], line.get("wrapUp")) for line in r["trims"]], [("renewed", None)])
        self.assertEqual(r["asked"], ["tester", "reader", "tester"])
        left = [block["input"]["domain"] for m in r["sent"] for block in blocks(m) if block["type"] == "tool_use" and "awaken" in block["name"]]
        self.assertEqual((left, is_paired(r["sent"])), (["tester", "tester"], True))
        self.assertRegex(r["note"], r"awaken_coder \([^)]*reader")
        self.assertIn("NEWID-3333", r["codes"])

    def test_another_agent_goes_out_of_the_own_awakening(self):
        r = self.outcome("read_inside_the_awakening")
        self.assertEqual(r["asked"], ["tester", "reader"])
        self.assertNotIn("others", r["trims"][0])
        left = [block["input"]["domain"] for m in r["sent"] for block in blocks(m) if block["type"] == "tool_use" and "awaken" in block["name"]]
        self.assertEqual(left, ["tester", "tester"])
        self.assertNotIn("READ-5555", json.dumps(r["sent"]))
        self.assertRegex(r["note"], r"mcp__munnin__awaken \(domain: reader")
        self.assertIn("OLDID-1111", r["codes"])
        self.assertIn("OLDCODER-2222", r["codes"])
        self.assertTrue(is_paired(r["sent"]))

    def test_calls_side_by_side_keep_their_results(self):
        r = self.outcome("read_beside_the_awakening")
        self.assertEqual((len(r["replies"]), len(set(r["replies"]))), (3, 1), "the calls were not made side by side")
        self.assertTrue(is_paired(r["sent"]))
        left = [block["input"]["domain"] for m in r["sent"] for block in blocks(m) if block["type"] == "tool_use" and "awaken" in block["name"]]
        self.assertEqual(left, ["tester", "tester"])
        self.assertIn("OLDID-1111", r["codes"])
        self.assertIn("OLDCODER-2222", r["codes"])

    def test_only_the_agent_that_wrapped_up_is_renewed(self):
        r = self.outcome("two_agents")
        self.assertEqual((r["trims"][0]["awakening"], r["paired"]), ("renewed", True))
        for code in ("NEW-tester", "NEWCODER-4444", "OTHERID-7777"):
            self.assertIn(code, r["sent"])
        self.assertNotRegex(r["sent"], "OLDID|OLDCODER|NEW-second")

    def test_a_skipped_save_keeps_the_file_and_does_not_loop(self):
        self.assertEqual(self.outcome("skipped_save"), {"forks": 2, "here": 0, "boundaries": 1, "logs": 1, "parts": ["part-1.json", "part-1.md"], "saves": 0, "answer": "SKIPPED"})

    def test_a_crashed_fork_keeps_the_file_and_does_not_loop(self):
        r = self.outcome("crashed_fork")
        self.assertEqual(r["first"], (2, 0, 1, 1))
        self.assertEqual((r["reason"], r["parts"]), ("error", []))

    def test_lessons_are_listed_and_the_episode_keeps_its_tags(self):
        r = self.outcome("lessons_to_file")
        self.assertEqual(len(r["episodes"]), 1)
        self.assertEqual(sorted(r["episodes"][0]["tags"]), ["boxes", "to-file"])
        self.assertRegex(r["episodes"][0]["content"], r"(?s)\*\*To file\*\*.*\[(knowledge|reasoning)\]")
        self.assertIn("Earlier work on numbering", r["episodes"][0]["content"])

    def test_without_forks_the_conversation_is_asked(self):
        r = self.outcome("without_forks")
        self.assertEqual(r["forks"], 0)
        self.assertGreaterEqual(r["here"], 1)
        self.assertEqual(r["asked"], ["awaken"], "the checkpoint turn asked the user")
        self.assertIn(number_of("H1"), r["body"])
        self.assertIn(r["session"], r["body"])

    def test_a_part_whose_fork_failed_is_saved_from_its_file(self):
        r = self.outcome("saved_later")
        self.assertIn("TASK-DONE", r["result"])
        self.assertEqual(r["failed"], (1, 0, ["part-1.json", "part-1.md"]))
        self.assertEqual(r["left"], ["memory.json", "state.json", "trims.log"])
        self.assertIn(number_of("L1"), r["body"])
        self.assertEqual(r["twice"], [])

    def test_a_save_in_a_worker_reads_its_own_file_without_a_question(self):
        r = self.outcome("saved_later_in_a_worker")
        self.assertEqual(r["left"], ["memory.json", "state.json", "trims.log"])
        self.assertIn(number_of("L1"), r["body"])
        self.assertEqual(r["twice"], [])

    def test_the_users_own_rule_on_files_still_asks(self):
        self.assertEqual(self.outcome("saved_later_under_the_users_rule", may_ask=True), {"asked": ["Read"]})

    def test_typed_compact_trims_at_once_and_a_resume_keeps_the_count(self):
        r = self.outcome("typed_and_resumed")
        self.assertIn("Nothing to trim", r["early"])
        self.assertEqual(r["at_once"], (1, 0), "the trim waited for the save")
        self.assertEqual([(line["result"], line["asked"]) for line in r["trims"]], [("refused", "user"), ("trimmed", "user")])
        self.assertEqual(len(r["saves"]), 1)
        self.assertIn("8", r["during"])
        self.assertTrue(r["between"], "the message written during the save was lost")
        self.assertEqual(r["after"]["reply_number"], r["before"] + 1)
        self.assertIn(str(r["before"] + 1), r["number"])
        self.assertIn("stood here", r["whole"])

    def test_a_long_job_is_trimmed_in_the_middle(self):
        r = self.outcome("long_job")
        self.assertEqual(twice(r["saves"]), [])
        self.assertGreater(len(r["boundaries"]), 1)
        self.assertIn("TASK-DONE", r["result"])
        self.assertIn("1110", r["result"])
        self.assertIn("MELON", r["result"])
        self.assertTrue(all(b["compact_metadata"]["trigger"] == "auto" for b in r["boundaries"]))
        self.assertIn("Note B1", r["raw"])
        self.assertIn(number_of("B1"), r["bodies"])
        self.assertEqual(r["here"], 0)
        self.assertGreaterEqual(len(r["in_job"]), 2, "one job should have passed the limit more than once")
        for request in r["in_job"]:
            self.assertIn("strictly ONE file per step", json.dumps(request), "the current request was cut")
            self.assertIn("MELON", json.dumps(request), "a message typed during the job was lost")
        accounts = [line for line in r["acl"].splitlines() if ":(" in line]
        self.assertEqual(len(accounts), 1, r["acl"])
        self.assertIn(os.environ["USERNAME"].lower(), accounts[0].lower())
        self.assertEqual(sorted(r["left"]), ["memory.json", "state.json", "trims.log"])
        self.assertEqual([(line["result"], line["by"]) for line in r["trims"]], [("trimmed", "mod")] * len(r["boundaries"]))
        print("\ntrimmed:", json.dumps(r["trims"][0]))
        self.assertTrue(all(p.get("episode") for p in r["memory"]["parts"]))

    def test_a_refused_trim_is_made_up_for_when_the_reply_ends(self):
        r = self.outcome("refused_until_the_end")
        self.assertIn("TASK-DONE", r["result"])
        print("\nrefused, then trimmed:", [(line["result"], line.get("asked")) for line in r["trims"]])
        worked = [line["result"] for line in r["trims"]].index("trimmed")
        self.assertGreater(worked, 1)
        self.assertEqual({(line["by"], line.get("asked")) for line in r["trims"][:worked]}, {("mod", None)})
        self.assertEqual(r["trims"][worked]["asked"], "mod")
        self.assertEqual({line["why"] for line in r["trims"][worked + 1:]} - {"small enough"}, set())
        self.assertEqual((len(r["boundaries"]), len(r["saves"]), r["forks"], r["parts"], r["here"]), (1, 1, 1, [], 0))
        self.assertIn(number_of("V1"), r["saves"][0]["arguments"]["body"])

    def test_the_fork_still_sees_pictures_and_attached_files(self):
        r = self.outcome("pictures_and_attached_files")
        self.assertTrue(r["seen"], "the client did not attach the file, so this shows nothing")
        self.assertRegex(r["body"].lower(), "orange")
        self.assertIn("HARBOR-4417", r["body"])

    def test_a_trim_that_cannot_write_leaves_the_conversation_whole(self):
        r = self.outcome("without_disk")
        self.assertIn("TASK-DONE", r["result"])
        self.assertEqual(r["trims"][-1]["asked"], "mod")
        self.assertEqual((r["boundaries"], r["parts"]), (0, []))
        self.assertGreater(len(r["trims"]), 1)
        for line in r["trims"]:
            self.assertEqual((line["result"], line["by"]), ("refused", "mod"))
            self.assertIn("part-1.json could not be written whole", line["why"])
            self.assertGreater(line["tokens"], 10_000)
        print("\nrefused by the mod:", json.dumps(r["trims"][0]))

    def test_a_mod_that_hangs_is_written_down(self):
        r = self.outcome("mod_that_hangs")
        self.assertEqual((r["trim"]["result"], r["trim"]["by"], r["boundaries"]), ("refused", "mod", 0))
        self.assertIn("no answer", r["trim"]["why"])

    def test_a_mod_that_does_not_load_is_written_down_by_the_guard(self):
        r = self.outcome("mod_that_does_not_load")
        self.assertEqual((r["trim"]["result"], r["trim"]["by"], r["boundaries"]), ("refused", "guard", 0))

    def test_a_session_that_ended_leaves_its_part_to_the_next(self):
        r = self.outcome("ended_before_checkpoint")
        self.assertIn("part-1.json", r["left"])
        self.assertIn("part-1.md", r["left"])
        self.assertFalse([name for name in r["old"] + r["new"] if name.startswith("part-")])
        self.assertEqual(len(r["saves"]), 1)

    def test_a_worker_without_a_memory_saves_nothing(self):
        self.assertEqual(self.outcome("worker_without_memory"), {"done": True, "boundaries": True, "saves": 0, "forks": 0, "files": False})

    def test_without_the_mod_the_guard_refuses_compaction(self):
        r = self.outcome("guard_alone")
        self.assertEqual(r["boundaries"], [])
        self.assertGreater(r["refused"], 0)
        self.assertEqual([(line["result"], line["by"]) for line in r["trims"]], [("refused", "guard")] * r["refused"])
        print("\nrefused by the guard:", json.dumps(r["trims"][0]))
        self.assertIn("TASK-DONE", r["result"])
        self.assertIn("OPEN-7741", r["code"])


if __name__ == "__main__":
    unittest.main()

"""joro-context in real headless Claude sessions, with a fake Munnin and low limits.

These cost model tokens, so they run only when asked for:

    $env:JORO_LIVE = "1"; python -m unittest tests.test_joro_context_live -v

JORO_LIVE may also name scenarios: "three_trims,failed_save". At most three sessions run at once.
"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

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


# The client compacts by itself near 20,000 tokens.
BACKSTOP = {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "100000", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "20"}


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
    """One scenario: a copy of the mod with its own limits and data folder, and the sessions that use it."""

    def __init__(self, root, name, trim_at=1.4, keep=1.0):
        self.folder = Path(root) / name
        self.data = self.folder / "data"
        self.mod = self.folder / "mod"
        shutil.copytree(MOD, self.mod)
        (self.mod / "config.json").write_text(json.dumps(
            {"trim_at_percent": trim_at, "keep_percent": keep, "data_folder": self.data.as_posix()}), encoding="utf-8")
        self.limit = trim_at * 10_000
        self.sessions = LABS.setdefault(name, [])

    def session(self, **options):
        self.sessions.append(None)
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
        """What the log says about each emergency trim."""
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

    def fill_to_limit(self, prefix, most=9):
        for number in range(1, most):
            if self.fill(f"{prefix}{number}") >= self.limit:
                return number
        raise AssertionError("the limit was never reached")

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
            lab.fill_to_limit(f"R{round_}-")
            lab.wait_log("saved to Munnin and trimmed", round_)
            before = len(lab.requests())
            number = s.ask("Which reply number did joro-context give with this message? Answer with the number only.")
            time.sleep(1)
            whole = [r for r in lab.requests()[before:] if is_whole(r)]
            earlier = {block for r in lab.requests()[:before] for block in plain(r)}
            trims.append({"answer": number, "state": lab.read("state.json"), "whole": whole[0], "earlier": earlier})
        opening = [plain(r) for r in lab.requests() if is_whole(r)][0]
        return {"trims": trims, "first": opening, "boundaries": len(lab.boundaries()), "here": lab.asked_here(),
                "memory": lab.read("memory.json"), "saves": lab.saves(), "forks": lab.forks(), "session": s.id,
                "episodes": json.loads((s.control / "episodes.json").read_text(encoding="utf-8"))}


CODER = ("Call the tool mcp__hermod__awaken_coder with domain \"tester\" (load it with ToolSearch if needed), "
         "then run the Bash command \"sleep 30\", then reply with just OK.")
GO_ON = "Leave the sleep out. Your coder half is awake; remember the word GOON-3390. Reply with just OK."


def awakened_in_parts(root):
    """The coder half comes in a later turn, which is interrupted and continued; three trims follow, the last after a resume."""
    lab = Lab(root, "awakened_in_parts", trim_at=1.6, keep=1.15)
    options = {"keep": True, "hermod": True, "tools": "Read,Agent,Bash"}
    after = []

    def trim(round_, count):
        lab.fill_to_limit(f"A{round_}-")
        lab.wait_log("saved to Munnin and trimmed", count)
        before = len(lab.requests())
        lab.s.ask("Say OK.")
        time.sleep(1)
        after.append([r for r in lab.requests()[before:] if is_whole(r)][0])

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


def read_again(root):
    """A file is read, trimmed away and changed; the list of what was removed lasts through a resume and another trim."""
    lab = Lab(root, "read_again")

    def pointer():
        return [block["text"] for r in lab.requests() if is_whole(r) for m in r for block in blocks(m)
                if "stood here" in block.get("text", "")][-1]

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
        lab.fill_to_limit("G")
        lab.wait_log("saved to Munnin and trimmed")
        facts.write_text("The service listens on PORT-2222.", encoding="utf-8")
        before = len(s.calls("edit_memory_metadata"))
        answer = s.ask("According to facts.txt, which port does the service listen on? Reply with the port only.")
        time.sleep(1)
        first = pointer()
        repeated = len(s.calls("edit_memory_metadata")) - before
        state = lab.file("state.json").read_text(encoding="utf-8")
    with lab.session(keep=True, resume=s.id) as s:
        lab.fill_to_limit("J")
        lab.wait_log("saved to Munnin and trimmed")
        s.ask("Say OK.")
        time.sleep(1)
        return {"answer": answer, "first": first, "repeated": repeated, "state": state, "second": pointer()}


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
        lab.fill_to_limit("N")
        lab.wait_log("saved to Munnin and trimmed")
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
            lab.fill_to_limit("D")
            lab.wait_log("nothing was removed")
            result[kind] = {"saves": len(lab.saves()), "boundaries": len(lab.boundaries()), "asked": [name for name, _, fork in asked_by(s) if fork]}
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
        lab.fill_to_limit("L")
        lab.wait_log("saved to Munnin and trimmed")
        return {"saves": [(c["tool"], c["arguments"].get("uuid")) for c in lab.saves()], "wanted": wanted}


def failed_save(root):
    lab = Lab(root, "failed_save")
    with lab.session() as s:
        s.ask(AWAKEN)
        (s.control / "fail").touch()
        lab.fill_to_limit("F")
        lab.wait_log("nothing was removed", 1)
        time.sleep(8)  # a loop would show in this time
        first = (len(lab.forks()), len(lab.boundaries()), len(lab.logs("nothing was removed")))
        s.ask("What is 2+3? Number only.")
        lab.wait_log("nothing was removed", 2)
        time.sleep(3)
        second = (len(lab.forks()), len(lab.boundaries()), len(lab.logs("nothing was removed")))
        (s.control / "fail").unlink()
        s.ask("What is 3+4? Number only.")
        lab.wait_log("saved to Munnin and trimmed")
        return {"first": first, "second": second, "end": len(lab.boundaries())}


def spoken_retry(root):
    """After a failed save, words that a plugin submits in the user's name lead to the next try."""
    lab = Lab(root, "spoken_retry")
    with lab.session() as s:
        s.ask(AWAKEN)
        (s.control / "fail").touch()
        lab.fill_to_limit("S")
        lab.wait_log("nothing was removed", 1)
        time.sleep(3)
        first = len(lab.forks())
        (s.control / "fail").unlink()
        before = len(s.results())
        (s.folder / "speak").write_text("[spoken] What is 2+3? Number only.", encoding="utf-8")
        s.wait(lambda: len(s.results()) > before, 30, "the reply to spoken words")
        lab.wait_log("saved to Munnin and trimmed")
        return {"first": first, "forks": len(lab.forks()), "boundaries": len(lab.boundaries())}


def wrapped_up(root):
    """A wrap-up that ends above the limit starts no save; the next message does."""
    lab = Lab(root, "wrapped_up", trim_at=2.2, keep=1.0)
    with lab.session() as s:
        s.ask(AWAKEN)
        for code in ("W1", "W2"):
            lab.fill(code)
        s.ask("Wrap up this session in two steps, one after the other (load the tools with ToolSearch): call mcp__munnin__read_procedure "
              "with name \"project-wrap-up\" and take its text as read; then call mcp__munnin__create_episode with agent_id \"tester\", "
              "title \"wrap\", entry_title \"wrap\", body \"done\" and content_summary \"done\". Then reply with just OK. "
              f"The rest is padding: {filler(9000, 'wrap')}", 90)
        time.sleep(6)
        after = {"tokens": lab.read("state.json")["context_tokens"], "limit": lab.limit, "saves": len(lab.saves()),
                 "forks": len(lab.forks()), "here": lab.asked_here(), "boundaries": len(lab.boundaries())}
        s.ask("What is 3+4? Number only.")
        lab.wait_log("saved to Munnin and trimmed")
        return {"after": after, "forks": len(lab.forks()), "boundaries": len(lab.boundaries())}


def skipped_save(root):
    lab = Lab(root, "skipped_save")
    with lab.session() as s:
        s.ask(AWAKEN)
        (s.folder / "skip-forks").touch()
        lab.fill_to_limit("K")
        lab.wait_log("nothing was removed")
        time.sleep(8)
        return {"forks": len(lab.forks()), "here": lab.asked_here(), "boundaries": len(lab.boundaries()),
                "logs": len(lab.logs("nothing was removed")), "saves": len(lab.saves()), "answer": lab.forks()[0]["answer"]}


def crashed_fork(root):
    lab = Lab(root, "crashed_fork")
    with lab.session() as s:
        s.ask(AWAKEN)
        (s.folder / "crash-forks").touch()
        lab.fill_to_limit("C")
        lab.wait_log("nothing was removed")
        time.sleep(8)
        first = (len(lab.forks()), lab.asked_here(), len(lab.boundaries()), len(lab.logs("nothing was removed")))
        (s.folder / "crash-forks").unlink()
        s.ask("What is 3+4? Number only.")
        lab.wait_log("saved to Munnin and trimmed")
        return {"first": first, "reason": lab.forks()[0]["reason"], "end": len(lab.boundaries())}


def without_forks(root):
    """Without the Agent tool no fork can start, so the conversation itself is asked."""
    lab = Lab(root, "without_forks")
    with lab.session(tools="Read") as s:
        s.ask(AWAKEN)
        lab.fill_to_limit("H")
        lab.wait_log("saved to Munnin and trimmed")
        time.sleep(1)
        return {"forks": len(lab.forks()), "here": lab.asked_here(), "boundaries": len(lab.boundaries()),
                "body": lab.saves()[0]["arguments"]["body"], "session": s.id, "asked": [name for name, _, _ in asked_by(s)]}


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
        lab.fill_to_limit("G")
        lab.wait_log("saved to Munnin and trimmed")
        return {"episodes": json.loads((s.control / "episodes.json").read_text(encoding="utf-8")), "steps": lab.forks()[0]["steps"]}


def typed_and_resumed(root):
    """A typed /compact, then a question while the fork saves, then a resume."""
    lab = Lab(root, "typed_and_resumed", trim_at=60, keep=0.75)
    with lab.session(keep=True) as s:
        s.ask(AWAKEN)
        early = s.ask("/compact")
        for code in ("T1", "T2", "T3"):
            lab.fill(code)
        answer = s.ask("/compact")
        s.wait(lambda: lab.forks(), 30, "the fork")
        during = s.ask("Keep this code in mind: BETWEEN-5512. What is 4+4? Number only.")
        answered_first = "reason" not in lab.forks()[0] and not lab.saves() and not lab.boundaries()
        lab.wait_log("saved to Munnin and trimmed")
        s.ask("Say OK.")
        time.sleep(1)
        state = lab.read("state.json")
        last = lab.requests()
        between = any("BETWEEN-5512" in json.dumps(r) for r in last if is_whole(r) and "stood here" in json.dumps(r))
    with lab.session(keep=True, resume=s.id) as s:
        number = s.ask("Which reply number did joro-context give with this message? Answer with the number only.")
        time.sleep(1)
        whole = [json.dumps(r) for r in lab.requests() if is_whole(r)][-1]
        return {"early": early, "answer": answer, "during": during, "answered_first": answered_first, "before": state["reply_number"], "number": number,
                "after": lab.read("state.json"), "between": between, "whole": whole}


JOB = ("Read part1.txt to part6.txt with the Read tool, strictly ONE file per step, waiting for each result. "
       "After reading each, write its number. At the very end write TASK-DONE and the number of part 6.")


def write_parts(s):
    # Small enough that the window does not refill within three steps, which ends a turn with an error.
    for number in range(1, 7):
        (s.cwd / f"part{number}.txt").write_text(f"Number for part {number}: {number * 111}\n" + filler(1700, number), encoding="utf-8")


def backstop(root):
    lab = Lab(root, "backstop", trim_at=60, keep=0.9)
    with lab.session(env=BACKSTOP, settings=guarded(lab.mod)) as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("B1")
        before = len(s.results())
        s.send(JOB)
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
                "forks": lab.forks(), "bodies": " ".join(c["arguments"]["body"] for c in lab.saves())}


def backstop_saved_later(root, name="backstop_saved_later", env=BACKSTOP, more=None):
    """The forks of the backstop fail, so the part is saved from its file after a later message."""
    lab = Lab(root, name, trim_at=60, keep=0.9)
    with lab.session(env=env, settings=guarded(lab.mod, **(more or {}))) as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("L1")
        (s.folder / "crash-forks").touch()
        result = s.ask(JOB, 90)
        lab.wait_log("nothing was removed")
        time.sleep(4)
        failed = (len(lab.logs("nothing was removed")), len(lab.saves()), sorted(p.name for p in lab.file("").glob("part-1.*")))
        (s.folder / "crash-forks").unlink()
        s.ask("Say OK.")
        s.wait(lambda: all(p.get("episode") for p in lab.read("memory.json")["parts"]), 45, "the save from the file")
        time.sleep(1)
        return {"result": result, "failed": failed, "left": sorted(p.name for p in lab.file("").iterdir()),
                "body": lab.saves()[0]["arguments"]["body"]}


# Einherjar starts its workers with ask rules for every file tool, to hear of each use.
ASK_ABOUT_FILES = {"permissions": {"ask": ["Read", "Edit", "Write", "NotebookEdit", "Glob", "Grep"]}}


def saved_later_in_a_worker(root):
    """The same in a worker of Einherjar's: its own rule must not make the save ask for its own file."""
    return backstop_saved_later(root, "saved_later_in_a_worker", {**BACKSTOP, "EINHERJAR_WORKER": "ask"}, ASK_ABOUT_FILES)


def saved_later_under_the_users_rule(root):
    """The same rules in a normal conversation are the user's: the save asks, is refused here, and the file stays."""
    lab = Lab(root, "saved_later_under_the_users_rule", trim_at=60, keep=0.9)
    with lab.session(env=BACKSTOP, settings=guarded(lab.mod, **ASK_ABOUT_FILES)) as s:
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


def backstop_without_disk(root):
    lab = Lab(root, "backstop_without_disk", trim_at=60, keep=0.9)
    with lab.session(env=BACKSTOP, settings=guarded(lab.mod)) as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("W1")
        lab.file("part-1.json").mkdir()  # the raw part cannot be written
        result = s.ask(JOB, 180)
        time.sleep(2)
        return {"result": result, "boundaries": len(lab.boundaries()), "parts": lab.read("memory.json")["parts"], "trims": lab.trims()}


def ended_before_checkpoint(root):
    lab = Lab(root, "ended", trim_at=60, keep=0.9)
    with lab.session(env=BACKSTOP, settings=guarded(lab.mod)) as s:
        write_parts(s)
        s.ask(AWAKEN)
        lab.fill("E1")
        s.send(JOB)
        s.wait(lambda: len(lab.boundaries()) > 0, 120, "the backstop")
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
    lab.s = s = Session(folder, env=BACKSTOP, settings=guarded(lab.mod))  # the mod is there, and not loaded
    with s:
        write_parts(s)
        s.ask(AWAKEN)
        result = s.ask(JOB, 180)
        logs = "".join(p.read_text(encoding="utf-8", errors="replace") for p in folder.glob("debug-*.log"))
        return {"result": result, "boundaries": [e for e in s.events if e.get("subtype") == "compact_boundary"],
                "refused": logs.count("Reactive compact blocked by PreCompact hook"), "trims": lab.trims(), "code": s.ask("What was the opening code? Code only.")}


def broken_mod(root, name, edit):
    """A copy of the mod with a fault in it, until its first emergency trim was refused."""
    lab = Lab(root, name, trim_at=60, keep=0.9)
    path = lab.mod / "hooks/register.ts"
    path.write_text(edit(path.read_text(encoding="utf-8")), encoding="utf-8")
    with lab.session(env=BACKSTOP, settings=guarded(lab.mod)) as s:
        write_parts(s)
        s.ask(AWAKEN)
        s.send(JOB)
        s.wait(lab.trims, 75, "a line in the log")
        return {"trim": lab.trims()[0], "boundaries": len(lab.boundaries())}


def mod_that_hangs(root):
    """The client replaces a mod that never comes to an end, and asks the new one what to say."""
    begins = "async function trimRaw($: Engine, s: Session, e: SessionCompactInput): Promise<SessionCompactResult> {\n"

    def edit(text):
        assert begins in text
        return text.replace(begins, begins + "  if (s.id !== '') while (true) {}\n")
    return broken_mod(root, "mod_that_hangs", edit)


def mod_that_does_not_load(root):
    return broken_mod(root, "mod_that_does_not_load", lambda text: text + "\nthis is no code {")


def worker_without_memory(root):
    """A worker that awakened an agent for its rules only: Claude compacts by itself, and nothing is saved."""
    lab = Lab(root, "worker_without_memory")
    with lab.session(env={**BACKSTOP, "EINHERJAR_WORKER": "spawn"}, settings=guarded(lab.mod)) as s:
        write_parts(s)
        s.ask(AWAKEN)
        result = s.ask(JOB, 180)
        time.sleep(2)
        return {"done": "TASK-DONE" in result, "boundaries": len(lab.boundaries()) > 0, "saves": len(lab.saves()),
                "forks": len(lab.forks()), "files": lab.data.exists()}


SCENARIOS = {f.__name__: f for f in (
    awakened_in_parts, read_again, long_list, only_what_a_save_needs, rules_of_the_user, three_trims, backstop, typed_and_resumed, failed_save, ended_before_checkpoint, backstop_without_disk,
    skipped_save, guard_alone, mod_that_hangs, mod_that_does_not_load, crashed_fork, without_forks, backstop_saved_later, saved_later_in_a_worker, saved_later_under_the_users_rule, lessons_to_file, spoken_retry, wrapped_up, worker_without_memory)}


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
        for number, trim in enumerate(r["trims"], 1):
            sent = plain(trim["whole"])
            self.assertEqual(sent[:len(r["first"])], r["first"], "the opening changed")
            text = "\n".join(sent)
            self.assertEqual(text.count("An older part of this conversation stood here"), 1)
            self.assertEqual(text.count("saved in Munnin episode"), number)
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
        self.assertEqual(len(r["parts"]), 3)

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
            self.assertNotIn("part-", text)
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
        self.assertEqual(r["deny"], {"saves": 0, "boundaries": 0, "asked": []})
        self.assertEqual((r["ask"]["saves"], r["ask"]["boundaries"]), (0, 0))
        self.assertEqual(set(r["ask"]["asked"]), {"create_episode"})

    def test_an_episode_from_a_long_list_needs_no_question(self):
        r = self.outcome("long_list")
        self.assertEqual(r["saves"], [("prepend_episode_entry", r["wanted"])])

    def test_a_failed_save_trims_nothing_and_does_not_loop(self):
        r = self.outcome("failed_save")
        self.assertEqual(r["first"], (1, 0, 1))
        self.assertEqual(r["second"], (2, 0, 2))
        self.assertEqual(r["end"], 1)

    def test_spoken_words_lead_to_the_next_try(self):
        self.assertEqual(self.outcome("spoken_retry"), {"first": 1, "forks": 2, "boundaries": 1})

    def test_a_wrap_up_starts_no_save_until_the_user_goes_on(self):
        r = self.outcome("wrapped_up")
        self.assertGreaterEqual(r["after"]["tokens"], r["after"]["limit"])
        self.assertEqual({k: r["after"][k] for k in ("saves", "forks", "here", "boundaries")}, {"saves": 1, "forks": 0, "here": 0, "boundaries": 0})
        self.assertEqual((r["forks"], r["boundaries"]), (1, 1))

    def test_a_skipped_save_trims_nothing_and_does_not_loop(self):
        self.assertEqual(self.outcome("skipped_save"), {"forks": 1, "here": 0, "boundaries": 0, "logs": 1, "saves": 0, "answer": "SKIPPED"})

    def test_a_crashed_fork_trims_nothing_and_does_not_loop(self):
        r = self.outcome("crashed_fork")
        self.assertEqual(r["first"], (1, 0, 0, 1))
        self.assertEqual((r["reason"], r["end"]), ("error", 1))

    def test_lessons_are_listed_and_the_episode_keeps_its_tags(self):
        r = self.outcome("lessons_to_file")
        self.assertEqual(len(r["episodes"]), 1)
        self.assertEqual(sorted(r["episodes"][0]["tags"]), ["boxes", "to-file"])
        self.assertRegex(r["episodes"][0]["content"], r"(?s)\*\*To file\*\*.*\[(knowledge|reasoning)\]")
        self.assertIn("Earlier work on numbering", r["episodes"][0]["content"])

    def test_without_forks_the_conversation_is_asked(self):
        r = self.outcome("without_forks")
        self.assertEqual((r["forks"], r["here"], r["boundaries"]), (0, 1, 1))
        self.assertEqual(r["asked"], ["awaken"], "the checkpoint turn asked the user")
        self.assertIn(number_of("H1"), r["body"])
        self.assertIn(r["session"], r["body"])

    def test_a_backstop_whose_fork_failed_is_saved_from_its_file(self):
        r = self.outcome("backstop_saved_later")
        self.assertIn("TASK-DONE", r["result"])
        self.assertEqual(r["failed"], (1, 0, ["part-1.json", "part-1.md"]))
        self.assertEqual(r["left"], ["memory.json", "state.json", "trims.log"])
        self.assertIn(number_of("L1"), r["body"])

    def test_a_save_in_a_worker_reads_its_own_file_without_a_question(self):
        r = self.outcome("saved_later_in_a_worker")
        self.assertEqual(r["left"], ["memory.json", "state.json", "trims.log"])
        self.assertIn(number_of("L1"), r["body"])

    def test_the_users_own_rule_on_files_still_asks(self):
        self.assertEqual(self.outcome("saved_later_under_the_users_rule", may_ask=True), {"asked": ["Read"]})

    def test_typed_compact_saves_first_and_a_resume_keeps_the_count(self):
        r = self.outcome("typed_and_resumed")
        self.assertIn("Nothing to trim", r["early"])
        self.assertIn("Saving to Munnin first", r["answer"])
        self.assertIn("8", r["during"])
        self.assertTrue(r["answered_first"], "the conversation had to wait for the save")
        self.assertTrue(r["between"], "the message written during the save was lost")
        self.assertEqual(r["after"]["reply_number"], r["before"] + 1)
        self.assertIn(str(r["before"] + 1), r["number"])
        self.assertIn("stood here", r["whole"])

    def test_backstop_in_the_middle_of_a_job(self):
        r = self.outcome("backstop")
        self.assertIn("TASK-DONE", r["result"])
        self.assertIn("666", r["result"])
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

    def test_backstop_that_cannot_write_trims_nothing(self):
        r = self.outcome("backstop_without_disk")
        self.assertIn("TASK-DONE", r["result"])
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

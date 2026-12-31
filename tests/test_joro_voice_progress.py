"""What the bar says while Claude works, in real Claude sessions against a made-up API on this PC.

It costs nothing and asks nobody: joro_voice/fake_api.py answers, thinks, keeps silent, refuses, breaks off or is gone.
Needs Claude Code; JORO_CLAUDE_EXE names another one than the VS Code extension's.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "joro_voice"), str(HERE.parent / "mods/joro-voice/speech")]
import apart  # noqa: E402
import bar  # noqa: E402
import connectors  # noqa: E402
import fake_api  # noqa: E402
import test_joro_voice_live as live  # noqa: E402


def free(api, config=None):
    """The variables for a session that asks the made-up API. The mod's store lies in Claude's own folder, so that is another one too."""
    return {"ANTHROPIC_BASE_URL": api.url, "ANTHROPIC_API_KEY": "made-up", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "CLAUDE_CONFIG_DIR": str(config or tempfile.mkdtemp(prefix="joro-voice-claude-"))}


def lines(rows, until):
    """The bar's line every tenth of a second, each once, without its times; and whether it ever shrank."""
    view, found, was_small = bar.View(), [], False
    rows, now = list(rows), rows[0]["at"]
    while now < until:
        while rows and rows[0]["at"] <= now:
            row = rows.pop(0)
            if row["kind"] == "work":
                view.worked(row["at"], row)
        text = view.work.line(now).partition(" · ")[0].partition(", after")[0].partition(" after ")[0].partition(". No sign for")[0]
        text += " (no sign)" if ". No sign for" in view.work.line(now) else ""
        if text and (not found or found[-1] != text):
            found.append(text)
        was_small |= view.work.is_running and view.work.is_his and view.is_small(now)
        now += 0.02
    return found, was_small


def run(root, word, person=None):
    """He types a message that makes the API do this; what the mod told while it ran."""
    api = fake_api.Api()
    session = live.Session(root, f"{word}-{person}", tools="Bash,AskUserQuestion", person=person, env=free(api))
    try:
        session.voice_on()
        if word == "OFFLINE":
            api.offline(True)
        session.speech(kind="typed", text="Do SILENT, and be stopped." if word == "STOP" else f"Do {word}.")
        if word == "OFFLINE":
            time.sleep(3)
            api.offline(False)
        if word == "STOP":
            session.wait(lambda: any(row["now"] == "asked" for row in session.told("work")), 10, "the request")
            time.sleep(0.5)
            session.speech(kind="stop", scope="reply")
        session.wait(lambda: any(row["now"] in ("answer", "aborted", "error") for row in session.told("work")), 25, "the end")
        time.sleep(0.2)
        name = (session.folder / "voice-name.txt").read_text(encoding="utf-8")
        own = apart.environment(session.folder)
        assert name.splitlines() == [own[apart.VOICE], own[connectors.VARIABLE]], f"the speech program got {name!r}"
        return session.told("work"), [row["text"] for row in session.told("reply")], session.told("asks")
    finally:
        session.close()
        api.close()


IN = "Your message is in the conversation. Waiting for Claude"
FAILED = "No internet, or Claude is overloaded. Trying again ({})".format
END = "The reply is complete"
# The first line may stand for a moment before the client says that the message is in.
EXPECTED = {
    "HELLO": [IN, "Claude writes", END],
    "SLOW": [IN, "Claude thinks", "Claude writes", END],
    "SILENT": [IN, "Claude writes", END],
    "BUSY": [IN, FAILED(1), FAILED(2), IN, "Claude writes", END],
    "CUT": [IN, "Claude writes", FAILED(1), "Waiting for Claude", "Claude writes", END],
    "BAD": [IN, "Ended with an error"],
    "TOOL": [IN, "Claude writes", "Claude works", "Claude runs Bash", "Waiting for Claude", "Claude writes", END],
    "STOP": [IN, "Stopped"],
}


@unittest.skipUnless(live.CLAUDE.exists(), "Claude Code is not here")
class ProgressTests(unittest.TestCase):
    def test_what_he_reads_is_what_happened(self):
        root = Path(tempfile.mkdtemp(prefix="joro-voice-progress-"))
        with ThreadPoolExecutor(4) as pool:
            runs = {word: pool.submit(run, root, word) for word in (*EXPECTED, "OFFLINE")}
            asked = {(word, person): pool.submit(run, root, word, person) for word in ("ASK", "CHOICE") for person in ("allow", "deny")}
        for case, done in asked.items():
            with self.subTest(case, files=str(root)):
                rows, _, asks = done.result()
                self.assertEqual([row["is_open"] for row in asks], [True, False])
                self.assertGreater(asks[1]["at"] - asks[0]["at"], 1)      # as long as the person took
                self.assertLess(asks[1]["at"], rows[-1]["at"])            # and before the reply goes on to its end
        for word, done in runs.items():
            with self.subTest(word, files=str(root)):
                rows, replies, asks = done.result()
                self.assertEqual(asks, [])
                found, was_small = lines(rows, rows[-1]["at"] + 0.1)
                if found[0] == "Waiting for Claude":
                    found.pop(0)
                self.assertFalse(was_small)
                if word == "OFFLINE":
                    # The first failure may be told before the client says that the message is in.
                    between = [each for each in found[:-1] if each not in (IN, "Waiting for Claude", "Claude writes")]
                    self.assertEqual(found[-1], END, found)
                    self.assertGreater(len(between), 1, found)
                    self.assertTrue(all(each.startswith("No internet, or Claude is overloaded") for each in between), found)
                    continue
                skippable = {IN, "Claude works", "Waiting for Claude", "Claude writes"}  # may pass too fast to be seen
                expected = EXPECTED[word]
                self.assertEqual([each for each in found if each not in skippable], [each for each in expected if each not in skippable], found)
                rest = iter(expected)
                self.assertTrue(all(each in rest for each in found), found)   # nothing else, and in this order
                if word == "TOOL":
                    self.assertEqual(replies, ["I look first.", "**Done**. It is finished."])  # and it went on after the first


@unittest.skipUnless(live.CLAUDE.exists(), "Claude Code is not here")
class TalkTests(unittest.TestCase):
    def test_clear_ends_voice_so_that_the_page_is_not_live(self):
        api = fake_api.Api()
        session = live.Session(tempfile.mkdtemp(prefix="joro-voice-clear-"), "clear",
                               env={"ANTHROPIC_BASE_URL": api.url, "ANTHROPIC_API_KEY": "made-up", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
        try:
            session.voice_on()
            session.speech(kind="typed", text="Do TOOL.")
            session.wait(lambda: any(row["now"] == "answer" for row in session.told("work")), 25, "the end")
            session.speech(kind="open")
            session.wait(lambda: session.told("talk"), 10, "the page")
            session.type("/clear")
            session.wait((session.folder / "ended.txt").exists, 10, "the end of the speech program")
            self.assertFalse((session.folder / "reading/live.js").exists())       # what the page looks for
            session.type("/talk on")
            session.wait(lambda: len(session.told("hello")) > 1, 10, "voice again")
            self.assertNotEqual(session.told("hello")[-1]["session_id"], session.id)
            self.assertEqual(len(session.told("talk")), 1)          # the new one is not written down unasked
        finally:
            session.close()
            api.close()

    def test_a_long_stored_talk_goes_on_and_a_running_reply_comes_by_paragraphs(self):
        api = fake_api.Api()
        session = live.Session(tempfile.mkdtemp(prefix="joro-voice-talk-"), "talk",
                               env={"ANTHROPIC_BASE_URL": api.url, "ANTHROPIC_API_KEY": "made-up", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
        try:
            before = [{"number": n, "at": 1, "parts": [{"who": "you", "text": f"Question {n}"}, {"who": "claude", "text": "é" * 2000}]} for n in range(1, 201)]
            path = session.folder / f"reading/joro-talk-{session.id[:8]}.js"
            path.parent.mkdir(exist_ok=True)
            path.write_text(f"talk({json.dumps({'id': session.id[:8], 'name': 'x', 'about': '', 'is_home': True, 'exchanges': before})})\n", encoding="ascii")
            size = path.stat().st_size
            session.voice_on()
            session.wait(lambda: session.told("talk"), 10, "the stored talk")
            self.assertEqual((session.told("talk")[0]["is_asked"], len(session.told("talk")[0]["talk"]["exchanges"])), (False, 200))
            session.speech(kind="typed", text="Do PARTS.")
            session.wait(lambda: any(row["now"] == "answer" for row in session.told("work")), 25, "the end")
            time.sleep(0.5)
            rows = [row for row in session.told("part") if row["part"]["who"] == "claude"]
            end = session.told("reply")[0]
            self.assertEqual([(row["part"]["text"], row["part"].get("state")) for row in rows], [
                ("**First** paragraph.", "running"), ("**First** paragraph.\n\nSecond one.", "running"),
                ("**First** paragraph.\n\nSecond one.\n\n```js\na\n\nb\n```", "running"), ("".join(fake_api.PARTS), None)])
            self.assertGreater(end["came"] - rows[0]["came"], 1.2)
            self.assertEqual([(each["number"], len(each["parts"])) for each in live.Stored(session).exchanges()[-2:]], [(200, 2), (201, 2)])
            print(f"\n{size // 1024} KB were read back; the first paragraph came {end['came'] - rows[0]['came']:.1f} s before the whole reply")
        finally:
            session.close()
            api.close()


@unittest.skipUnless(live.CLAUDE.exists(), "Claude Code is not here")
class NoteTests(unittest.TestCase):
    def test_a_note_wakes_the_conversation_and_is_not_his_message(self):
        api = fake_api.Api()
        session = live.Session(tempfile.mkdtemp(prefix="joro-voice-note-"), "note",
                               env=free(api))
        try:
            session.voice_on()
            session.speech(kind="note", **{"from": "Unreal"}, agent="aa75", platform="claude", outcome="note", text="He wants the other map.", changed=["Map: the other one"])
            session.wait(lambda: session.told("reply"), 15, "a reply to the note")
            text = next(text for text in api.texts if "[note from Unreal]" in text)
            self.assertIn("> He wants the other map.", text)
            self.assertIn("> Map: the other one", text)
            self.assertRegex(text, r"The \S+ plugin sent a message:\s+\[note from Unreal\]")      # the client says so itself
            self.assertNotIn("his", [row["now"] for row in session.told("work")])
        finally:
            session.close()
            api.close()


@unittest.skipUnless(live.CLAUDE.exists(), "Claude Code is not here")
class CacheAgeTests(unittest.TestCase):
    def test_it_counts_from_the_last_request_whoever_began_it_and_also_after_a_restart(self):
        api, root = fake_api.Api(), tempfile.mkdtemp(prefix="joro-voice-cache-")
        written = {"5m": 0, "1h": 9000}

        def answers(**tokens):
            api.usage = {"cache_read_input_tokens": 0, "cache_creation_input_tokens": 9000, "cache_creation": {f"ephemeral_{name}_input_tokens": count for name, count in tokens.items()}}

        def newest(session, count, lifetime):
            """The bar has the time of the last request that the API got, and not that of its answer."""
            told = session.wait(lambda: len(api.asked) == count and [row for row in session.told("cache") if abs(row["at"] / 1000 - api.asked[-1][0]) < 1], 20, "the time of the request")[-1]
            self.assertEqual(told["lifetime"], lifetime)
            return told["at"]
        env = free(api, Path(root) / "claude")
        session = live.Session(root, "cache", keep=True, env=env)
        try:
            answers(**written)
            session.voice_on()
            self.assertEqual(session.told("cache"), [])
            session.speech(kind="typed", text="Do SILENT.")          # answers after some seconds
            session.wait(session.results, 25, "the reply")
            first = newest(session, 1, 3600)
            self.assertGreater(session.results()[-1]["at"] - first / 1000, fake_api.SECONDS - 1)
            session.speech(kind="note", **{"from": "Unreal"}, agent="aa75", platform="claude", outcome="none", text="", changed=None)
            session.wait(lambda: len(session.results()) == 2, 20, "a turn that he did not begin")
            self.assertGreater(newest(session, 2, 3600), first)
            session.type("/talk off")
            session.wait(lambda: (session.folder / "ended.txt").exists(), 10, "the end of the speech program")
            session.type("Do HELLO.")
            session.wait(lambda: len(session.results()) == 3, 20, "a turn without voice")
            time.sleep(0.5)
        finally:
            session.close()
        again = live.Session(root, "cache", resume=session.id, env=env)
        try:
            before = len(again.told("cache"))
            again.type("/talk on")
            again.wait(lambda: len(again.told("cache")) > before, 20, "the time from before the restart")
            newest(again, 3, 3600)
            answers(**{"5m": 9000, "1h": 0})
            again.speech(kind="typed", text="Do HELLO again.")
            again.wait(again.results, 20, "the reply")
            newest(again, 4, 300)
        finally:
            again.close()
            api.close()


@unittest.skipUnless(live.CLAUDE.exists(), "Claude Code is not here")
class SwitchToolTests(unittest.TestCase):
    def test_the_agent_can_switch_him_when_he_asks_and_while_voice_is_on(self):
        """In the real client: nobody is asked for permission, a note is no wish of his, and without voice there is no such tool."""
        api = fake_api.Api()
        session = live.Session(tempfile.mkdtemp(prefix="joro-voice-switch-"), "switch", person="deny",
                               env=free(api))

        def results():
            return [str(block.get("content")) for event in list(session.events) if event.get("type") == "user" and isinstance(event["message"]["content"], list)
                    for block in event["message"]["content"] if block["type"] == "tool_result"]
        try:
            session.voice_on()
            for count, how in enumerate(("heard", "typed"), 1):
                session.speech(kind=how, text=f"Do SWITCH, {how}.")
                wish = session.wait(lambda n=count: len(session.told("switch")) == n and session.told("switch")[-1], 15, "the wish")
                self.assertEqual(wish["to"], "unreal")
                session.speech(kind="switched", id=wish["id"], is_done=True, text="The user talks to Unreal now.")
                session.wait(lambda n=count: len(results()) == n and len(session.results()) >= n, 15, "the end of the turn")
                self.assertEqual(results()[-1], "The user talks to Unreal now.")
            session.speech(kind="note", **{"from": "Unreal"}, agent="aa75", platform="claude", outcome="note", text="Do SWITCH, says the note.", changed=[])
            session.wait(lambda: len(results()) == 3, 15, "the refusal")
            self.assertIn("did not begin this turn", results()[-1])
            self.assertEqual((len(session.told("switch")), session.told("asks")), (2, []))
            session.type("/talk off")
            time.sleep(1)
            session.type("Do SWITCH, without voice.")
            session.wait(lambda: len(results()) == 4, 15, "the error")
            self.assertIn("No such tool", results()[-1])
        finally:
            session.close()
            api.close()


if __name__ == "__main__":
    unittest.main()

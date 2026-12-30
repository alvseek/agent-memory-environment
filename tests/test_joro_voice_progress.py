"""What the bar says while Claude works, in real Claude sessions against a made-up API on this PC.

It costs nothing and asks nobody: joro_voice/fake_api.py answers, thinks, keeps silent, refuses, breaks off or is gone.
Needs Claude Code; JORO_CLAUDE_EXE names another one than the VS Code extension's.
"""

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
    session = live.Session(root, f"{word}-{person}", tools="Bash,AskUserQuestion", person=person, env={"ANTHROPIC_BASE_URL": api.url, "ANTHROPIC_API_KEY": "made-up", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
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
class NoteTests(unittest.TestCase):
    def test_a_note_wakes_the_conversation_and_is_not_his_message(self):
        api = fake_api.Api()
        session = live.Session(tempfile.mkdtemp(prefix="joro-voice-note-"), "note",
                               env={"ANTHROPIC_BASE_URL": api.url, "ANTHROPIC_API_KEY": "made-up", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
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


if __name__ == "__main__":
    unittest.main()

"""The text box at the bar, with real windows and keys. Started by test_joro_voice_box on a desktop that nobody sees."""

import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "mods/joro-voice/speech"), str(HERE), str(HERE.parent)]
import apart  # noqa: E402
import bar  # noqa: E402
import box  # noqa: E402
import contract  # noqa: E402
import panel  # noqa: E402
import talk_key  # noqa: E402
import unseen  # noqa: E402
import windows  # noqa: E402
from test_joro_voice_connectors import ASKS, READY, UNREAL, MadeUp  # noqa: E402
from test_joro_voice_page import ask  # noqa: E402

user = ctypes.WinDLL("user32", use_last_error=True)
user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user.GetActiveWindow.restype = user.GetFocus.restype = wintypes.HWND
user.SetActiveWindow.argtypes = user.IsWindowVisible.argtypes = [wintypes.HWND]
user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
ENTER, ESC, SHIFT, CTRL, ALT = 0x0D, 0x1B, 0x10, 0x11, 0x12


def setUpModule():
    unseen.check()
    windows.use_real_pixels()


class App(panel.Panel):
    """The window he works in. Notes the keys it gets."""

    _traits, _style = panel._TRAITS["layered"], 0x10CF0000  # WS_VISIBLE, WS_OVERLAPPEDWINDOW

    def __init__(self):
        self.keys = []
        super().__init__("#303030")

    def _answer(self, window, message, first, second):
        if message in (0x100, 0x101, 0x102, 0x104, 0x105):
            self.keys.append((message, first))
        return super()._answer(window, message, first, second)


class BoxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.other = App(), App()        # once, because Windows needs up to seconds to make such a window here

    @classmethod
    def tearDownClass(cls):
        cls.app.close()
        cls.other.close()

    def setUp(self):
        self.pressed, self.sent, self.closed = [], [], []
        # A desktop that nobody sees has no window in front, only an active one for each thread.
        # Windows itself does not always bring one to the front there, so that is done for it.
        give_back = windows.give_back
        for name, stand_in in (("in_front", user.GetActiveWindow), ("_send_the_last_input", lambda: user.SetActiveWindow(self.box.handle)),
                               ("give_back", lambda window: (give_back(window), user.SetActiveWindow(window))),
                               ("send_key", lambda *values: self.pressed.append(values)), ("is_down", lambda code: True)):
            self.addCleanup(setattr, windows, name, getattr(windows, name))
            setattr(windows, name, stand_in)
        user.SetActiveWindow(self.app.handle)
        self.app.keys.clear()
        self.view = bar.View(write_key="Alt + Caps Lock")
        self.window = bar.Window(self.view, lambda: 0)
        self.addCleanup(self.window.close)
        self.window.draw()
        self.box = box.Box(self.sent.append, lambda: self.closed.append(self.box.text))
        self.addCleanup(self.box.close)

    def open(self):
        self.assertTrue(self.box.open(self.window.below()))

    def turn(self):
        self.window.draw()
        self.box.turn(self.window.below())

    def write(self, text):
        for letter in text:
            user.PostMessageW(self.box._edit, 0x102, 0x0D if letter == "\n" else ord(letter), 1)
        self.turn()

    def key(self, code, *messages, held=(), repeat=False):
        keys = (ctypes.c_ubyte * 256)()
        for each in held:
            keys[each] = 0x80
        user.SetKeyboardState(keys)
        for message in messages or (0x100, 0x101):
            is_up = message in (0x101, 0x105)    # Windows tells it in the message, and makes no letter of a release
            user.PostMessageW(self.box._edit, message, code, 0xC0000001 if is_up else 1 | repeat << 30)
        self.turn()
        user.SetKeyboardState((ctypes.c_ubyte * 256)())

    def place(self, handle=None):
        found = wintypes.RECT()
        user.GetWindowRect(handle or self.box.handle, ctypes.byref(found))
        return found.left, found.top, found.right, found.bottom

    def test_it_takes_the_keyboard_and_gives_it_back(self):
        self.assertEqual(user.GetActiveWindow(), self.app.handle)
        self.open()
        self.assertEqual((user.GetActiveWindow(), user.GetFocus()), (self.box.handle, self.box._edit))
        self.key(ord("H"))                       # a key, not a letter: Windows makes the letter
        self.write("i.")
        self.key(ENTER)
        self.assertEqual((self.sent, self.closed, self.box.is_open), (["hi."], [""], False))
        self.assertEqual((user.GetActiveWindow(), user.IsWindowVisible(self.box.handle)), (self.app.handle, 0))
        self.assertEqual(self.app.keys, [])

    def test_the_app_gets_nothing_of_a_held_enter(self):
        """It keeps the keyboard until he lets go, and sends once."""
        self.open()
        self.write("Go.")
        self.key(ENTER, 0x100)
        for _ in range(5):
            self.key(ENTER, 0x100, repeat=True)
        self.assertEqual((self.sent, self.box.is_open, user.GetActiveWindow()), (["Go."], True, self.box.handle))
        self.key(ENTER, 0x101)
        self.assertEqual((self.sent, self.box.is_open, self.app.keys), (["Go."], False, []))

    def test_an_enter_that_was_held_before_does_nothing(self):
        self.open()
        self.key(ENTER, 0x100, repeat=True)
        self.key(ENTER, 0x101)
        self.assertTrue(self.box.is_open)

    def test_esc_keeps_the_words_for_the_next_time(self):
        self.open()
        self.write("Half a thou")
        self.key(ESC)
        self.assertEqual((self.sent, self.closed, user.GetActiveWindow()), ([], ["Half a thou"], self.app.handle))
        self.open()
        self.write("ght")                        # the caret stands at the end
        self.key(ENTER)
        self.assertEqual(self.sent, ["Half a thought"])

    def test_another_window_that_comes_to_the_front_closes_it_and_keeps_the_words(self):
        self.open()
        self.write("Half a thought")
        user.SetActiveWindow(self.other.handle)
        self.turn()
        self.assertEqual((self.box.is_open, self.closed, user.GetActiveWindow()), (False, ["Half a thought"], self.other.handle))

    def test_its_key_and_alt_f4_close_it_too(self):
        for close in (self.box.dismiss, lambda: user.PostMessageW(self.box.handle, 0x0010, 0, 0)):
            self.open()
            close()
            self.turn()
            self.assertEqual((self.box.is_open, user.GetActiveWindow()), (False, self.app.handle))

    def test_shift_enter_makes_a_line_and_the_other_keys_edit(self):
        self.open()
        self.write("one")
        self.key(ENTER, held=(SHIFT,))
        self.write("two three")
        self.assertEqual(self.box.text, "one\ntwo three")
        self.key(0x08, 0x100, held=(CTRL,))
        self.assertEqual(self.box.text, "one\ntwo ")
        self.key(ord("A"), 0x100, held=(CTRL,))
        self.write("x")
        self.assertEqual(self.box.text, "x")
        self.key(ALT, 0x104, 0x105)              # he still holds Alt when it opens
        self.assertTrue(self.box.is_open)

    def test_letters_of_other_alphabets_and_an_empty_box(self):
        self.open()
        self.write("é, 漢 and … “so”")
        self.key(ENTER)
        self.open()
        self.write("  \n ")
        self.key(ENTER)
        self.assertEqual((self.sent, self.closed), (["é, 漢 and … “so”"], ["", ""]))

    def test_a_long_text_makes_it_taller_until_it_scrolls_and_all_of_it_is_sent(self):
        self.open()
        one = self.place()
        self.write("a word " * 14)
        some = self.place()
        self.assertGreater(some[3], one[3])
        self.assertEqual((some[:3], self.box._tell(0xCE)), (one[:3], 0))  # EM_GETFIRSTVISIBLELINE
        long = "\n".join(f"line {number}" for number in range(60))
        self.box._fill("")
        self.write(long)
        most = self.place()
        line = self.place(self.box._edit)
        self.assertEqual((line[3] - line[1]) % box.MOST_LINES, 0)
        self.assertLessEqual(most[3] - most[1], bar.BOX_ROOM * self.window.below()[4])     # what the bar keeps free for it
        self.assertGreater(self.box._tell(0xCE), 0)
        self.assertLess(most[3], self.window.below()[3][3])
        self.key(ENTER)
        self.assertEqual(self.sent, [long])

    def test_it_stands_below_the_bar_and_follows_it(self):
        self.open()
        self.view.change(0, is_writing=True)
        self.turn()
        before = self.place()
        self.view.change(1, reply="**Done**. " + "It works. " * 30)
        self.turn()
        after, above = self.place(), self.place(self.window.handle)
        self.assertGreater(after[1], before[1])
        self.assertEqual((after[0], after[2]), (above[0], above[2]))
        self.assertGreater(after[1], above[3])

    def test_words_that_come_back_stand_before_what_he_types(self):
        self.open()
        self.write("newer")
        self.box.put_back("older")
        self.write("!")
        self.assertEqual(self.box.text, "older\nnewer!")
        self.key(ESC)
        self.box._fill("")
        self.box.put_back("older")
        self.assertEqual(self.box.text, "older")

    def test_new_words_come_after_what_stands_there_with_the_caret_behind_them(self):
        for held, whole in (("", "Second."), ("First.", "First. Second."), ("First.\n", "First.\nSecond."), (" \n", "Second.")):
            with self.subTest(held):
                self.box._fill(held)
                self.assertEqual(self.box.add("Second."), bool(held.strip()))
                self.open()
                self.write("!")
                self.assertEqual(self.box.text, f"{whole}!")
                self.key(ESC)
        self.open()
        self.box._fill("one two")
        self.box._tell(0xB1, 0, 3)                                  # his selection is not written over
        self.box.add("three")
        self.write(".")
        self.assertEqual(self.box.text, "one two three.")
        self.box._fill("\n".join(f"line {number}" for number in range(60)))
        self.box.add("the end")
        self.turn()
        self.assertGreater(self.box._tell(0xCE), 40)                # and he sees them, also in a long text

    def test_windows_that_refuse_leave_everything_as_it_was(self):
        windows.in_front = lambda: self.app.handle
        self.assertFalse(self.box.open(self.window.below()))
        self.assertEqual((self.box.is_open, user.IsWindowVisible(self.box.handle)), (False, 0))

    def test_alt_is_hidden_from_the_app_with_the_bridges_mark(self):
        self.open()
        self.assertEqual(self.pressed, [(0xE8, False, talk_key.BRIDGE_TAG), (0xE8, True, talk_key.BRIDGE_TAG)])
        self.box.dismiss()
        windows.is_down = lambda code: False
        self.open()
        self.assertEqual(len(self.pressed), 2)

    def test_it_is_not_in_screen_pictures_and_the_bar_still_takes_nothing(self):
        found = wintypes.DWORD()
        user.GetWindowDisplayAffinity(wintypes.HWND(self.box.handle), ctypes.byref(found))
        self.assertEqual(found.value, 0x11)
        traits = panel.user.GetWindowLongPtrW(self.window.handle, -20)
        self.assertEqual(traits & sum(panel._TRAITS.values()), sum(panel._TRAITS.values()))


class ProgramTests(unittest.TestCase):
    """The whole program with its real box: only the key, the microphone and the engine are missing."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.config = self.folder / "config.json"
        self.config.write_text(json.dumps({"bridge_url": apart.NOWHERE, "engine_folder": str(self.folder), "words_file": str(self.folder / "words.txt"),
                                      "journal_file": str(self.folder / "listening.log")}), encoding="utf-8")
        self.begin()

    def begin(self):
        self.errors = open(self.folder / "errors.txt", "w+", encoding="utf-8")
        self.addCleanup(self.errors.close)
        self.process = subprocess.Popen([sys.executable, "-B", str(HERE / "driven.py"), str(self.config)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self.errors, text=True, encoding="utf-8",
                                        env=apart.environment(self.folder))
        self.addCleanup(self.end)
        self.said = []
        self.reader = threading.Thread(target=lambda: self.said.extend(map(json.loads, self.process.stdout)), daemon=True)
        self.reader.start()

    def end(self):
        self.process.kill()
        self.process.wait()
        self.reader.join(5)
        self.process.stdin.close()
        self.process.stdout.close()

    def tell(self, *kinds, kind=None, **more):
        for kind in kinds or [kind]:
            self.process.stdin.write(json.dumps({"kind": kind, **more}) + "\n")
        self.process.stdin.flush()

    def write(self, text, end="enter"):
        self.tell("write")
        self.tell("type", text=text)
        self.tell(end)

    def finish(self):
        """Everything it said, after its input closed, but for the missing engine."""
        self.process.stdin.close()
        self.assertEqual(self.process.wait(15), 0, (self.folder / "errors.txt").read_text(encoding="utf-8"))
        self.reader.join(5)
        return [each for each in self.said if each["kind"] != "problem"]

    def test_from_the_key_to_the_conversation(self):
        self.tell("hello", session_id="s1", typed=True)
        self.write("Look at the map.")
        self.write("stop")
        self.write("cancel")
        self.assertEqual(apart.asked(self.folder), [])
        self.write("Stop everything!")
        self.write("Don't stop the server", end="esc")
        self.write(", please.")
        self.tell("write", "write")                                  # opened, and closed by its key
        self.tell("undrafted", text="It came back.", typed=True, why="Claude was stopped.")
        self.tell("write")
        self.tell("type", text=" Now go.")
        self.tell("esc")
        said = self.finish()
        self.assertEqual(said, [{"kind": "typed", "text": "Look at the map.", "session_id": "s1"},
                                {"kind": "stop", "scope": "reply", "session_id": "s1"},
                                {"kind": "stop", "scope": "everything", "session_id": "s1"},
                                {"kind": "typed", "text": "Don't stop the server, please.", "session_id": "s1"},
                                {"kind": "unsent", "text": "It came back. Now go.", "typed": True}])
        end = time.monotonic() + 5
        while not apart.asked(self.folder) and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(apart.asked(self.folder), ["stop --all"])   # the made-up workers

    def test_the_key_and_space_stop_the_reply_and_touch_no_words(self):
        self.tell("hello", session_id="s1", typed=True)
        self.tell("stop")
        self.tell(kind="stop", first="space")
        self.tell("write")
        self.tell("type", text="Look at")
        self.tell("stop")                                            # the box stays open, with the keyboard
        self.tell(kind="stop", first="space")
        self.tell("type", text=" the map.")
        self.tell("enter")
        self.write("Later", end="esc")
        self.tell("stop")
        stop = {"kind": "stop", "scope": "reply", "session_id": "s1"}
        self.assertEqual(self.finish(), [stop] * 4 + [{"kind": "typed", "text": "Look at the map.", "session_id": "s1"}, stop,
                                                      {"kind": "unsent", "text": "Later", "typed": True}])
        self.assertEqual(apart.asked(self.folder), [])               # the made-up worker goes on
        self.assertFalse((self.folder / "opened.txt").exists())      # no page
        ends = [json.loads(line) for line in (self.folder / "listening.log").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(each["why"], each["words"]) for each in ends], [("stop key", "keep")] * 3)      # and with Space first no listening

    def test_words_spoken_with_shift_wait_in_the_box_until_enter(self):
        self.tell("hello", session_id="s1", typed=True)
        self.tell("shifted", text="Look at the mep.")
        self.tell("type", text=" Now.")                              # it has the keyboard, and the caret is at the end
        self.tell("esc")
        self.tell("shifted", text="Stop. And the lights.")           # it opens again with what it kept
        self.tell("shifted", text="Open. Cancel.")
        self.tell("shifted", text="All of them.")                    # it is open already
        self.tell("enter")
        self.tell("shifted", text="stop the")
        self.tell("backspace", count=4)
        self.tell("enter")                                           # a command, but only now
        said = self.finish()
        self.assertEqual(said, [{"kind": "typed", "text": "Look at the mep. Now. Stop. And the lights. All of them.", "session_id": "s1"},
                                {"kind": "stop", "scope": "reply", "session_id": "s1"}])

    def test_the_talk_he_reads_from_the_mod_to_the_page(self):
        reading = self.folder / "reading"
        talk = {"id": "a1", "name": "Admiral", "about": "", "is_home": True, "exchanges": [{"number": 1, "parts": [{"who": "you", "text": "Hi"}]}]}
        self.tell("hello", session_id="s1", typed=True)
        self.tell("talk", talk=talk, is_asked=True)
        self.wait(lambda: (self.folder / "opened.txt").exists() and (self.folder / "opened.txt").stat().st_size)
        self.assertRegex((self.folder / "opened.txt").read_text(encoding="utf-8"), r"^file:///.*/page/talk\.html#a1\n$")
        place = json.loads((reading / "live.js").read_text(encoding="ascii")[5:-2])
        line, _, page = ask(place["port"], f"/{place['secret']}/a1")
        waits = []
        with page, page.makefile("rb") as frames:
            def frame():
                self.assertEqual(frames.read(1), b"\x81")
                size = frames.read(1)[0]
                return json.loads(frames.read(size if size < 126 else int.from_bytes(frames.read(2 if size == 126 else 8))))
            self.assertIn("101", line)
            self.assertEqual(frame(), {"kind": "talk", "talk": talk, "is_asked": True})      # he asked before a page was there
            for number in range(1, 31):
                part = {"kind": "part", "id": "a1", "first": 1, "number": 1, "index": number, "part": {"who": "claude", "text": f"Part {number}"}}
                began = time.perf_counter()
                self.tell(**part)
                self.assertEqual(frame(), part)
                waits.append(1000 * (time.perf_counter() - began))
                time.sleep(0.013)
        said = self.finish()
        self.assertEqual(said, [])
        self.assertEqual(sorted(path.name for path in reading.iterdir()), ["joro-talk-a1.js"])      # the port and the secret are gone with voice
        self.assertEqual(len(json.loads((reading / "joro-talk-a1.js").read_text(encoding="ascii")[5:-2])["exchanges"][0]["parts"]), 31)
        print(f"from the mod's line to the page's connection: {sorted(waits)[15]:.0f} ms, at most {max(waits):.0f} ms")

    def test_a_page_that_cannot_start_does_not_keep_voice_from_starting(self):
        self.end()
        place = self.folder / "reading/live.js"
        place.write_text("live({})", encoding="ascii")
        talk = {"id": "a1", "name": "Admiral", "about": "", "is_home": True, "exchanges": [{"number": 1, "parts": [{"who": "you", "text": "Hi"}]}]}
        with place.open(encoding="ascii"):               # Windows does not let it be replaced
            self.begin()
            self.tell("hello", session_id="s1", typed=True)
            self.write("Look at the map.")
            self.wait(lambda: any(each["kind"] == "typed" for each in self.said))
        self.tell("talk", talk=talk, is_asked=True)       # and once nobody holds it, the key brings the page
        self.wait((self.folder / "opened.txt").exists)
        self.assertEqual([each["text"] for each in self.finish()], ["Look at the map."])

    def wait(self, is_so, seconds=15):
        end = time.monotonic() + seconds
        while not is_so():
            self.assertLess(time.monotonic(), end, (self.folder / "errors.txt").read_text(encoding="utf-8"))
            time.sleep(0.02)

    def questions(self):
        """What the bar showed in pink, one after the other."""
        path = self.folder / "questions.txt"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def until(self, ready):
        end = time.monotonic() + 10
        while not ready():
            self.assertLess(time.monotonic(), end, (self.questions(), self.said, (self.folder / "errors.txt").read_text(encoding="utf-8")))
            time.sleep(0.02)

    def test_a_connector_takes_over_and_the_built_in_way_comes_back(self):
        """The seam in the whole program: one question at a time, and "stop everything" always reaches somebody, once."""
        worker = {"state": "asking", "with_user": True, "task": "login fix", "question": {"id": "q", "text": "Bash: git push"}}
        asking = self.folder / "einherjar/open/made-up.json"
        asking.write_text(json.dumps(worker), encoding="utf-8")
        self.until(lambda: self.questions() == ["login fix asks: Bash: git push"])    # without any connector
        self.end()
        (self.folder / "questions.txt").unlink()

        made_up = MadeUp(self.folder, first=(READY, {"kind": "here", "agents": [UNREAL]}, ASKS), on_stop={"ok": True})
        self.begin()
        asking.write_text(json.dumps(worker), encoding="utf-8")      # each start makes its made-up worker anew
        self.tell("hello", session_id="s1", typed=True, name="Admiral")
        self.until(lambda: self.questions()[-1:] == ["Unreal asks: Bash: git push"])
        self.write("stop everything")
        self.until(lambda: "stop" in [message["kind"] for message in made_up.heard()])
        self.assertEqual(apart.asked(self.folder), [])
        made_up.say({**ASKS, "question": None})
        self.until(lambda: self.questions()[-1:] == [""])
        made_up.say(ASKS, "END")
        self.until(lambda: self.questions()[-1:] == ["login fix asks: Bash: git push"])
        self.write("stop everything")
        self.until(lambda: apart.asked(self.folder) == ["stop --all"])
        for message in made_up.heard():
            contract.check(message)
        self.finish()
        self.assertEqual([each["text"] for each in self.said if each["kind"] == "problem" and "made-up" in each["text"]],
                         ["The connector made-up has stopped: it ended by itself"])

    def test_without_any_connector_all_is_as_before(self):
        """Only the built-in way to Einherjar's workers, with the files that its released versions write."""
        worker = {"keeper": "k", "session_ref": "aa750f2d-4bd1-4140-a71d-74ffa536e0d3", "folder": "C:/x/arena", "kind": "ask", "state": "asking", "with_user": True,
                  "task": "login fix", "question": {"text": "Bash: git push origin main && " + "rm -r build " * 30}}
        asking = self.folder / "einherjar/open/made-up.json"
        asking.write_text(json.dumps(worker), encoding="utf-8")
        self.tell("hello", session_id="s1", typed=True, name="Admiral")
        self.until(lambda: self.questions()[-1:] and self.questions()[-1].startswith("login fix asks: Bash: git push origin main && rm -r build"))
        self.assertEqual(self.questions()[-1].count("rm -r build"), 30)      # whole, and no "yes or no?", because he answers at home
        self.assertNotIn("yes or no", self.questions()[-1])
        for text in ("yes", "Switch to dark mode.", "Talk to Unreal.", "Keep it between us."):
            self.write(text)
        self.write("/talk --switch claude aa75")
        self.tell("switch", to="", id="1")
        self.write("stop everything")
        self.until(lambda: apart.asked(self.folder) == ["stop --all"])
        said = self.finish()
        self.assertEqual([each["text"] for each in said if each["kind"] == "typed"], ["yes", "Switch to dark mode.", "Talk to Unreal.", "Keep it between us."])
        self.assertEqual([each["text"] for each in said if each["kind"] == "switched"], ["No other agent is open that can be reached."])
        self.assertEqual({each["kind"] for each in said}, {"typed", "switched", "stop"})

    def test_a_talk_with_another_agent(self):
        """From the key to the connector and back, with the real program: switch, speak to a busy agent, answer, read, stop, come home."""
        self.end()
        made_up = MadeUp(self.folder, first=({**READY, "can": ["stop", "questions", "talk", "page", "note"]}, {"kind": "here", "agents": [UNREAL]}), on_stop={"ok": True})

        def heard(kind, count=1):
            self.until(lambda: len([each for each in made_up.heard() if each["kind"] == kind]) >= count)
            return [each for each in made_up.heard() if each["kind"] == kind][count - 1]
        self.begin()
        self.tell("hello", session_id="s1", typed=True, name="Admiral")
        self.until(lambda: made_up.heard())
        time.sleep(0.3)
        self.write("/talk --switch claude unreal")
        self.assertEqual(heard("join")["agent"], UNREAL["id"])
        made_up.say({"kind": "joined", "agent": UNREAL["id"]})
        time.sleep(0.3)
        self.write("Use the other map.")
        made_up.say({"kind": "busy", "agent": UNREAL["id"], "id": heard("say")["id"], "state": "working", "task": "the arena"})
        time.sleep(0.3)
        self.write("interrupt")
        self.assertEqual((heard("say", 2)["text"], heard("say", 2)["when"]), ("Use the other map.", "interrupt"))
        made_up.say({"kind": "arrived", "agent": UNREAL["id"], "id": heard("say", 2)["id"]},
                    {**ASKS, "question": {"id": "q1", "text": "Bash: git push", "whole": True, "for": "user"}})
        self.until(lambda: self.questions()[-1:] == ["Unreal asks: Bash: git push · yes or no?"])
        self.write("okay, go ahead")
        self.assertEqual((heard("answer")["question"], heard("answer")["allow"]), ("q1", True))
        self.write("stop")
        self.assertEqual((heard("stop")["scope"], heard("stop")["agent"]), ("reply", UNREAL["id"]))
        self.tell("stop")                                             # the same by the key
        self.assertEqual((heard("stop", 2)["scope"], heard("stop", 2)["agent"]), ("reply", UNREAL["id"]))
        self.write("/talk --switch admiral")
        self.assertEqual(heard("leave")["note"], True)
        made_up.say({"kind": "note", "agent": UNREAL["id"], "id": heard("leave")["id"], "text": "He wants the other map.", "changed": ["Map: the other one"]})
        self.until(lambda: "note" in [each["kind"] for each in self.said])
        self.write("Home again.")
        for message in made_up.heard():
            contract.check(message)
        note = {"kind": "note", "from": "Unreal", "agent": UNREAL["id"], "platform": "claude", "outcome": "note", "text": "He wants the other map.", "changed": ["Map: the other one"]}
        self.assertEqual(self.finish(), [note, {"kind": "typed", "text": "Home again.", "session_id": "s1"}])

    def test_with_an_older_mod_nothing_is_lost(self):
        self.tell("hello", session_id="s1")
        self.write("Look at the map.")
        self.assertEqual(self.finish(), [{"kind": "unsent", "text": "Look at the map.", "typed": True}])


if __name__ == "__main__":
    unittest.main()

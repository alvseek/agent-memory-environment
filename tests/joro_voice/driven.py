"""The real speech program with a made-up key and microphone, for test_joro_voice_whole.

An input line {"kind": "speak", "wav": path} holds the key while that file is "said". With "way": "tap" the key
is tapped, the file is said, and silence follows until {"kind": "tap"} or the program ends the listening.

Only on a desktop that nobody sees (unseen.py): {"kind": "write"} presses Alt and the key, {"kind": "stop", "first"} the key and Space, or Space and the key, {"kind": "type", "text"} writes
into the box, {"kind": "backspace", "count"} takes signs away, and {"kind": "enter"} and {"kind": "esc"} press and release those keys
there. {"kind": "shifted", "text"} is what the engine made of words that were spoken with Shift, without an engine.

What the bar shows in pink is written to `questions.txt` beside the settings, a line for each change.
"""

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import threading
import time

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "mods/joro-voice/speech"), str(Path(__file__).parent)]
import apart  # noqa: E402
import bar  # noqa: E402
import box  # noqa: E402
import browser  # noqa: E402
import chime  # noqa: E402
import measure  # noqa: E402
import sound  # noqa: E402
import talk_key  # noqa: E402
import unseen  # noqa: E402
import voice  # noqa: E402
import windows  # noqa: E402
import words  # noqa: E402

# Before anything starts: "stop everything" must not reach the real workers of this PC.
apart.check(os.environ, json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")).get("bridge_url"))
os.environ["PYTHONUTF8"] = "1"
# No window of the page either, and none of his is touched: what would be opened is written down.
browser.raise_window = lambda: False
browser.open_window = lambda address: Path(sys.argv[1]).with_name("opened.txt").open("a", encoding="utf-8").write(f"{address}\n")
rule, wav, said, typing, program = None, None, threading.Event(), None, None
user = ctypes.WinDLL("user32")
user.SetActiveWindow.argtypes = [wintypes.HWND]
post = user.PostMessageW
post.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


class Key:
    is_running = False

    def __init__(self, given):
        global rule
        rule = given

    def start(self):
        self.is_running = True

    def stop(self):
        pass


class Recording:
    def __init__(self, on_sound, on_error):
        self._sound, self._on_sound, self._stop = measure.read(wav) if wav else b"", on_sound, threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        begin = time.perf_counter()
        for number, at in enumerate(range(0, len(self._sound), sound.BUFFER), 1):
            self._on_sound(self._sound[at:at + sound.BUFFER])
            time.sleep(max(0, begin + number * sound.BUFFER / 2 / sound.RATE - time.perf_counter()))
        said.set()
        number = len(self._sound) // sound.BUFFER + 1
        while not self._stop.wait(max(0, begin + number * sound.BUFFER / 2 / sound.RATE - time.perf_counter())):
            self._on_sound(bytes(sound.BUFFER))  # silence, at the speed of a real microphone
            number += 1

    def stop(self):
        self._stop.set()
        self._thread.join()


def press(message):
    assert rule.handle(talk_key.CAPS_LOCK, message, 0), "the key was not caught"


def tap(path=None):
    global wav
    wav = path
    press(0x100)
    time.sleep(0.1)
    press(0x101)


def speak(path, way="hold"):
    global wav
    wav = path
    said.clear()
    if way == "tap":
        tap(path)
        said.wait()
        return
    press(0x100)
    said.wait()
    press(0x101)
    print(json.dumps({"kind": "released", "at": time.time()}), flush=True)


class Box(box.Box):
    """There is no window in front on such a desktop, but an active one for each thread."""

    def __init__(self, *arguments):
        global typing
        super().__init__(*arguments)
        typing = self

    def open(self, area):
        unseen.check()
        windows._send_the_last_input = lambda: user.SetActiveWindow(self.handle)     # Windows itself brings nothing to the front there
        windows.send_key = lambda *_: None
        windows.in_front = ctypes.WinDLL("user32").GetActiveWindow
        windows.in_front.restype = wintypes.HWND
        is_open = super().open(area)
        assert is_open, "the box did not open"
        return is_open


def until(ready):
    end = time.monotonic() + 5
    while not ready():
        assert time.monotonic() < end, "the box did not follow"
        time.sleep(0.01)


def write():
    unseen.check()
    was_open = typing.is_open
    windows.is_down = lambda code: True
    rule._is_down = windows.is_down
    for code, message in ((0xA4, 0x104), (talk_key.CAPS_LOCK, 0x104), (talk_key.CAPS_LOCK, 0x105), (0xA4, 0x101)):
        assert rule.handle(code, message, 0) == (code == talk_key.CAPS_LOCK)
    until(lambda: typing.is_open != was_open)
    time.sleep(0.05)


def stop(first="key"):
    """Both are held for a moment, so the second repeats. The app sees of Space only what came before the key."""
    unseen.check()
    was_open, space = typing.is_open, 0x20
    windows.is_down = rule._is_down = lambda code: code == space and first == "space"
    program._work.put(lambda: program._view.change(0, note=""))
    until(lambda: not program._view.note)
    pressed = [(talk_key.CAPS_LOCK, 0x100), (space, 0x100)]
    if first == "space":
        pressed.reverse()
    passed = [rule.handle(code, message, 0) for code, message in (*pressed, pressed[1], pressed[1], (talk_key.CAPS_LOCK, 0x101), (space, 0x100), (space, 0x101))]
    assert passed == ([False, True, True, True, True, True, False] if first == "space" else [True] * 7), passed
    until(lambda: program._view.note == "Stopped.")
    assert typing.is_open == was_open


def type_text(text):
    unseen.check()
    for letter in text:
        post(typing._edit, 0x102, ord(letter), 0)
    time.sleep(0.1)


def press_there(code):
    unseen.check()
    post(typing._edit, 0x100, code, 1)
    post(typing._edit, 0x101, code, 0xC0000001)
    until(lambda: not typing.is_open)


def shifted(text):
    """From the end of the listening on."""
    unseen.check()
    done = threading.Event()

    def finish():
        there = program._conversation
        there.pressed()
        there.ended("edit")
        there.finished(words.interpret(text, is_for_box=True))
        done.set()
    program._work.put(finish)
    assert done.wait(5)
    time.sleep(0.05)


def lines():
    for line in real_input:
        message = json.loads(line)
        if message["kind"] == "speak":
            speak(message["wav"], message.get("way", "hold"))
        elif message["kind"] == "tap":
            tap()
        elif message["kind"] == "write":
            write()
        elif message["kind"] == "stop":
            stop(message.get("first", "key"))
        elif message["kind"] == "type":
            type_text(message["text"])
        elif message["kind"] == "shifted":
            shifted(message["text"])
        elif message["kind"] == "backspace":
            type_text("\b" * message["count"])
        elif message["kind"] in ("enter", "esc"):
            press_there({"enter": 0x0D, "esc": 0x1B}[message["kind"]])
        else:
            yield line


def note_questions(self, now, **values):
    before = self.question
    real_change(self, now, **values)
    if self.question != before:
        with open(Path(sys.argv[1]).with_name("questions.txt"), "a", encoding="utf-8") as file:
            file.write(self.question + "\n")


talk_key.Listener, sound.Recording, box.Box = Key, Recording, Box
real_change, bar.View.change = bar.View.change, note_questions
bar.place = lambda *_: (-6000, -6000)  # beside every monitor: a real bar may stand at the usual place
talk_key.switch_capitals_off = lambda *_: True  # sends no real key
chime.play = lambda: print(json.dumps({"kind": "sound"}), flush=True)  # plays nothing
real_input = sys.stdin
real_run = voice.Program.run


def run(self, _):
    global program
    program = self
    real_run(self, lines())


voice.Program.run = run
voice.main()

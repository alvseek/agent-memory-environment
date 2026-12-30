"""The real speech program with a made-up key and microphone, for test_joro_voice_whole.

An input line {"kind": "speak", "wav": path} holds the key while that file is "said". With "way": "tap" the key
is tapped, the file is said, and silence follows until {"kind": "tap"} or the program ends the listening.
"""

import json
import os
from pathlib import Path
import sys
import threading
import time

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "mods/joro-voice/speech"), str(Path(__file__).parent)]
import apart  # noqa: E402
import bar  # noqa: E402
import chime  # noqa: E402
import measure  # noqa: E402
import sound  # noqa: E402
import talk_key  # noqa: E402
import voice  # noqa: E402

# Before anything starts: "stop everything" must not reach the real workers of this PC.
apart.check(os.environ, json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")).get("bridge_url"))
os.environ["PYTHONUTF8"] = "1"
rule, wav, said = None, None, threading.Event()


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


def lines():
    for line in real_input:
        message = json.loads(line)
        if message["kind"] == "speak":
            speak(message["wav"], message.get("way", "hold"))
        elif message["kind"] == "tap":
            tap()
        else:
            yield line


talk_key.Listener, sound.Recording = Key, Recording
bar.place = lambda *_: (-6000, -6000)  # beside every monitor: a real bar may stand at the usual place
talk_key.switch_capitals_off = lambda *_: True  # sends no real key
chime.play = lambda: print(json.dumps({"kind": "sound"}), flush=True)  # plays nothing
real_input = sys.stdin
real_run = voice.Program.run
voice.Program.run = lambda self, _: real_run(self, lines())
voice.main()

"""The whole speech program: real engine and bar, made-up key and sound. Needs the installed engine.

It loads the engine and draws the bar outside of the screen, and runs only when asked for:

    $env:JORO_VOICE_WAV = "<folder>"; python -m unittest tests.test_joro_voice_whole -v

The folder holds synthetic speech; tests/joro_voice/make_speech.ps1 writes it. JORO_VOICE_ENGINE and
JORO_VOICE_MODEL name another folder and model file than the installed ones.
"""

import contextlib
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "joro_voice"))
import apart  # noqa: E402

WAV = os.environ.get("JORO_VOICE_WAV", "")
ENGINE = {name: os.environ[variable] for name, variable in (("engine_folder", "JORO_VOICE_ENGINE"), ("engine_model", "JORO_VOICE_MODEL"))
          if os.environ.get(variable)}
NAME = f"joro-voice-test-{os.getpid()}"  # so that voice in a real conversation is left alone


class Bridge:
    """A made-up Bridge."""

    def __init__(self):
        self.posts, self.state = [], {"state": "running"}
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(outer.state).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                outer.posts.append((self.path, time.time()))
                self.do_GET()

            def log_message(self, *_):
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class Speech:
    def __init__(self, folder, bridge, silence=3):
        config = Path(folder) / "config.json"
        config.write_text(json.dumps({**ENGINE, "bridge_url": f"http://127.0.0.1:{bridge.server.server_port}",
                                      "words_file": str(HERE.parent / "mods/joro-voice/words.txt"), "tap_silence_seconds": silence,
                                      "journal_file": str(Path(folder) / "listening.log")}), encoding="utf-8")
        self.errors = tempfile.TemporaryFile("w+", encoding="utf-8")
        self.process = subprocess.Popen([sys.executable, str(HERE / "joro_voice/driven.py"), str(config)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=self.errors, text=True, encoding="utf-8",
                                        env={**apart.environment(folder), "JORO_VOICE_NAME": NAME})
        self.said = []
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        self.tell(kind="hello", session_id="s1")

    def _read(self):
        for line in self.process.stdout:
            self.said.append({"came": time.time(), **json.loads(line)})

    def tell(self, **message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def wait(self, kind, count=1, seconds=20):
        end = time.time() + seconds
        while time.time() < end:
            found = [each for each in self.said if each["kind"] == kind]
            if len(found) >= count:
                return found[count - 1]
            time.sleep(0.01)
        self.errors.seek(0)
        raise AssertionError(f"no {kind}: {self.said} {self.errors.read()[-600:]}")

    def end(self):
        self.process.kill()
        self.process.wait()
        self._reader.join(5)
        for pipe in (self.process.stdout, self.process.stdin, self.errors):
            with contextlib.suppress(OSError):
                pipe.close()

    def engines(self):
        return children(self.process.pid)


def children(pid):
    command = f"(Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid} and Name=\"whisper-server.exe\"').ProcessId"
    found = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.split()
    return [int(each) for each in found]


def lives(pid):
    return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout


@unittest.skipUnless(WAV, "set JORO_VOICE_WAV to run the real engine and bar")
class WholeTests(unittest.TestCase):
    def test_one_conversation_after_another(self):
        bridge = Bridge()
        self.addCleanup(bridge.server.server_close)
        self.addCleanup(bridge.server.shutdown)
        with tempfile.TemporaryDirectory() as folder:
            first = Speech(folder, bridge)
            self.addCleanup(first.end)
            first.wait("ready")
            engine, = first.engines()

            first.tell(kind="speak", wav=str(Path(WAV) / "David-names.wav"))
            heard = first.wait("heard")
            self.assertEqual((heard["text"], heard["session_id"]), ("Ask Hermod and Munnin about the TBPA and the LSGI project.", "s1"))
            print(f"\nsent {heard['came'] - first.wait('released')['came']:.2f} s after letting go")

            first.tell(kind="speak", wav=str(Path(WAV) / "Zira-stop.wav"))
            stop = first.wait("stop")
            self.assertEqual(stop["scope"], "reply")
            print(f"stop {stop['came'] - first.wait('released', 2)['came']:.2f} s after letting go")
            time.sleep(0.3)
            self.assertEqual(bridge.posts, [])   # nobody had the PC
            bridge.state = {"state": "running", "owner": "Unreal test"}
            first.tell(kind="speak", wav=str(Path(WAV) / "David-stop.wav"))
            first.wait("stop", 2)
            time.sleep(0.3)
            self.assertEqual([path for path, _ in bridge.posts], ["/stop"])

            first.tell(kind="speak", wav=str(Path(WAV) / "Zira-cancel.wav"))
            first.wait("released", 4)
            time.sleep(1.5)
            self.assertEqual(len([each for each in first.said if each["kind"] == "heard"]), 1)

            second = Speech(folder, bridge)  # another conversation switches voice on
            self.addCleanup(second.end)
            first.wait("moved")
            self.assertEqual(first.process.wait(8), 0)
            self.assertFalse(lives(engine))
            second.wait("ready")
            engine, = second.engines()

            second.tell(kind="speak", way="tap", wav=str(Path(WAV) / "Zira-names.wav"))
            time.sleep(1)
            second.tell(kind="tap")              # tap, speak, tap
            self.assertIn("LSGI", second.wait("heard")["text"])
            second.tell(kind="speak", way="tap", wav=str(Path(WAV) / "Zira-short.wav"))
            time.sleep(4.5)                      # silence ends it, and nothing is sent
            self.assertEqual(len([each for each in second.said if each["kind"] == "heard"]), 1)
            second.tell(kind="tap")
            self.assertEqual(second.wait("heard", 2)["text"], "Open the Unreal editor and run the skill test.")
            second.tell(kind="speak", way="tap", wav=str(Path(WAV) / "David-stopall.wav"))
            self.assertEqual(apart.asked(folder), [])    # the plain stops before left the workers alone
            bridge.posts.clear()
            self.assertEqual(second.wait("stop")["scope"], "everything")  # without another tap
            end = time.time() + 5
            while not apart.asked(folder) and time.time() < end:
                time.sleep(0.05)
            self.assertEqual(apart.asked(folder), ["stop --all"])  # it reached the made-up workers, once
            self.assertEqual([path for path, _ in bridge.posts], ["/stop"])
            time.sleep(3.5)
            second.tell(kind="speak", way="tap", wav=str(Path(WAV) / "David-short.wav"))
            time.sleep(4.5)
            second.process.stdin.close()     # its conversation ends
            self.assertEqual(second.process.wait(8), 0)
            self.assertIn("Unreal", second.wait("unsent")["text"])  # not lost with it
            self.assertFalse(lives(engine))

            third = Speech(folder, bridge)   # it is killed
            self.addCleanup(third.end)
            third.wait("ready")
            engine, = third.engines()
            third.process.kill()
            time.sleep(1)
            self.assertFalse(lives(engine))

    def test_a_long_pause_ends_nothing_and_adds_nothing(self):
        bridge = Bridge()
        self.addCleanup(bridge.server.server_close)
        self.addCleanup(bridge.server.shutdown)
        with tempfile.TemporaryDirectory() as folder:
            speech = Speech(folder, bridge, silence=0)
            self.addCleanup(speech.end)
            speech.wait("ready")
            speech.tell(kind="speak", way="tap", wav=str(Path(WAV) / "Zira-short.wav"))
            time.sleep(35)
            speech.tell(kind="tap")
            self.assertEqual(speech.wait("heard")["text"], "Open the Unreal editor and run the skill test.")
            self.assertEqual([each["kind"] for each in speech.said if each["kind"] == "sound"], [])
            line = json.loads((Path(folder) / "listening.log").read_text(encoding="utf-8"))
            self.assertEqual((line["why"], line["words"]), ("tap", "send"))
            self.assertAlmostEqual(line["since_voice"], 32.5, delta=1.5)  # the 35 seconds without the 3.3 that he speaks


if __name__ == "__main__":
    unittest.main()

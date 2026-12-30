"""For the person, on the real desktop: does Windows give the text box the keyboard, and the app gets it back?

    python tests/joro_voice/box_check.py

It takes about ten seconds and takes the keyboard meanwhile, so keep your hands off. It shows a window of its own and then
a borderless full-screen one, opens the box over each five times, writes "Hi", sends it to nobody and closes the box. It catches
no key and presses none but Alt's mask, so it also runs beside voice. No other test may do this; see unseen.py.
"""

import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys
import threading
import time

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "mods/joro-voice/speech"), str(Path(__file__).resolve().parent)]
import bar  # noqa: E402
import box  # noqa: E402
import panel  # noqa: E402
import windows  # noqa: E402

TIMES = 5


def app(kind):
    """Another program: a window that comes to the front for each line of input, and tells every key it gets."""
    windows.use_real_pixels()
    size = (0, 0, *(ctypes.WinDLL("user32").GetSystemMetrics(each) for each in (0, 1))) if kind == "full screen" else (200, 200, 900, 600)

    class App(panel.Panel):
        _traits, _style = panel._TRAITS["layered"], 0x80000000 if kind == "full screen" else 0x00CF0000

        def _answer(self, window, message, first, second):
            if message in (0x100, 0x101, 0x102):
                print("key", hex(message), hex(first), flush=True)
            return super()._answer(window, message, first, second)
    window, wanted = App("#303030"), []
    threading.Thread(target=lambda: [wanted.append(line) for line in sys.stdin] + [wanted.append("")], daemon=True).start()
    print(window.handle, flush=True)
    while True:
        window.pump()
        time.sleep(0.005)
        if wanted:
            if not wanted.pop(0):
                return
            window.show(*size, [])
            windows.bring_forward(window.handle, window.pump)


def check(kind):
    there = subprocess.Popen([sys.executable, "-B", __file__, kind], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    said = []
    handle = int(there.stdout.readline())
    threading.Thread(target=lambda: said.extend(there.stdout), daemon=True).start()
    view, sent = bar.View(), []
    window, typing = bar.Window(view, time.monotonic), box.Box(sent.append, lambda: None)
    post = panel._library("user32", {"PostMessageW": (ctypes.c_int, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)}).PostMessageW
    came, given, took = 0, 0, []

    def settle(ready, seconds=1):
        end = time.monotonic() + seconds
        while not ready() and time.monotonic() < end:
            window.draw()
            if typing.is_open:
                typing.turn(window.below())
            time.sleep(0.005)
        return ready()
    try:
        for _ in range(TIMES):
            there.stdin.write("front\n")
            there.stdin.flush()
            if not settle(lambda: windows.in_front() == handle):
                return None, f"{kind}: the test's own window did not come to the front"
            time.sleep(0.2)
            begin = time.perf_counter()
            is_open = typing.open(window.below())
            took.append((time.perf_counter() - begin) * 1000)
            came += is_open
            if is_open:
                for message, key, more in ((0x102, ord("H"), 1), (0x102, ord("i"), 1), (0x100, 0x0D, 1), (0x101, 0x0D, 0xC0000001)):
                    post(typing._edit, message, key, more)
                settle(lambda: not typing.is_open)
                given += settle(lambda: windows.in_front() == handle)
            time.sleep(0.2)
    finally:
        typing.close()
        window.close()
        there.stdin.close()
        there.wait(5)
    is_good = came == given == TIMES and sent == ["Hi"] * TIMES and not said
    return is_good, f"{kind}: opened {came} of {TIMES}, slowest {max(took):.0f} ms; keyboard given back {given} of {TIMES}; keys the app got: {len(said)}"


def main():
    if len(sys.argv) > 1:
        return app(sys.argv[1])
    windows.use_real_pixels()
    results = [check(kind) for kind in ("window", "full screen")]
    for is_good, text in results:
        print({True: "ok", False: "FAILED", None: "CANNOT BE CHECKED NOW"}[is_good], "-", text)
    return 0 if all(is_good for is_good, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())

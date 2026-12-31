"""The page's real window in the real browser, on a desktop that nobody sees. For test_joro_voice_page.

The folder in the first argument holds a copy of the page. The browser gets a profile of its own there, so that it is
another one than the person's. What such a desktop cannot show is that Windows hands the keyboard over.
"""

import ctypes
from ctypes import wintypes
import faulthandler
from pathlib import Path
import subprocess
import sys
import time
import types

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "mods/joro-voice/speech"), str(Path(__file__).parent)]
import unseen  # noqa: E402

unseen.check()
import browser  # noqa: E402
import pages  # noqa: E402
import windows  # noqa: E402

root = Path(sys.argv[1])
user = ctypes.WinDLL("user32")
started = []

def with_own_profile(command, **more):
    started.append(subprocess.Popen([command[0], f"--user-data-dir={root / 'profile'}", "--no-first-run", "--no-default-browser-check", *command[1:]], **more))
    return started[-1]


def until(is_so, what, seconds=12.0):
    end = time.monotonic() + seconds
    while not is_so():
        if time.monotonic() > end:
            raise AssertionError(f"not in {seconds} s: {what}")
        time.sleep(0.02)


def ours():
    """The windows of the page, and how many others stand before each."""
    return [(window, title, before) for before, (window, title) in enumerate(windows.titles()) if title.endswith(browser.ENDING)]


def talk(id, name):
    return {"kind": "talk", "is_asked": True, "talk": {"id": id, "name": name, "about": "", "is_home": True, "exchanges": [{"number": 1, "parts": [{"who": "you", "text": "Hi"}]}]}}


browser.subprocess = types.SimpleNamespace(**{**vars(subprocess), "Popen": with_own_profile})    # for that module alone
sys.stdout.reconfigure(line_buffering=True)
faulthandler.dump_traceback_later(40, exit=True)      # says where it stands, when it stands still
made = pages.Pages(root / "reading", print, page=root / "mod/page/talk.html")
try:
    began = time.monotonic()
    made.told(talk("a1", "Admiral"))
    until(lambda: made._live.is_seen and [title for _, title, _ in ours()] == ["Admiral · Joro"], "the window")
    print(f"open and live after {time.monotonic() - began:.1f} s")
    window = ours()[0][0]

    started.append(subprocess.Popen([started[0].args[0], f"--user-data-dir={root / 'profile'}", "--new-window", "about:blank"]))
    until(lambda: ours()[0][2] == 1, "another window before it")
    began = time.monotonic()
    made.told(talk("b2", "Unreal"))
    until(lambda: ours() == [(window, "Unreal · Joro", 0)], "the same window, first of all, with the other talk")
    print(f"the same window first again, with the other talk, after {1000 * (time.monotonic() - began):.0f} ms")

    user.ShowWindow(wintypes.HWND(window), 6)
    until(lambda: user.IsIconic(wintypes.HWND(window)), "minimized")
    made.told(talk("b2", "Unreal"))
    until(lambda: not user.IsIconic(wintypes.HWND(window)), "its size again")

    made.close()                    # voice goes off and on again, with the window open, and he presses the key at once
    made = pages.Pages(root / "reading", print, page=root / "mod/page/talk.html")
    made.told(talk("a1", "Admiral"))
    until(lambda: made._live.is_seen and [each[:2] for each in ours()] == [(window, "Admiral · Joro")], "the same window after a restart")
    time.sleep(3.2)                 # as long as the first program would still have waited for the page
    assert len(ours()) == 1 and len(started) == 2, (ours(), len(started))

    user.PostMessageW(wintypes.HWND(window), 0x10, 0, 0)      # he closes it
    until(lambda: not ours() and not made._live.is_seen, "closed")
    made.told(talk("a1", "Admiral"))
    until(lambda: made._live.is_seen and len(ours()) == 1, "a new window")
    print("kept through a restart of voice, and opened anew only after he closed it")
finally:
    made.close()
    for process in started:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)

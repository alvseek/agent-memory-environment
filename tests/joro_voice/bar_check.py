"""Shows the real bar for about a second and checks what Windows says about it.

    python tests/joro_voice/bar_check.py [folder for a drawing]

No focus, clicks pass through, not in screen pictures, top right on the monitor. Each check first
proves that it could fail; where it cannot, as on a locked PC, it says so and does not count as passed.
Needs Pillow, only for this check.
"""

import ctypes
import os
from ctypes import wintypes
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mods/joro-voice/speech"))
import bar  # noqa: E402
import panel  # noqa: E402
import windows  # noqa: E402


def main():
    from PIL import ImageGrab
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = user.WindowFromPoint.restype = wintypes.HWND
    user.WindowFromPoint.argtypes = [wintypes.POINT]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    in_front = []  # one after another, from before the bar until after it: "ours", "none", or a number

    def watch():
        last = 0.5
        while not is_done.is_set():
            window = user.GetForegroundWindow()
            if window != last:
                owner = wintypes.DWORD()
                user.GetWindowThreadProcessId(window, ctypes.byref(owner))
                in_front.append("none" if not window else "ours" if owner.value == os.getpid() else window)
                last = window
            time.sleep(0.002)
    is_done = threading.Event()
    watcher = threading.Thread(target=watch)
    watcher.start()
    time.sleep(0.05)
    view = bar.View(idle_seconds=0.6)
    window = bar.Window(view, time.monotonic)
    work, scale = windows.monitor()
    checks = {}

    def rect():
        found = wintypes.RECT()
        user.GetWindowRect(window.handle, ctypes.byref(found))
        return found.left, found.top, found.right, found.bottom

    def picture(area):
        return ImageGrab.grab(area, all_screens=True).convert("RGB")

    def has_dot(image):
        """The bar's dot and its dark ground, at their exact places. Something else on the screen has not both."""
        size = round(bar.DOT * scale)
        return looks_like(image.crop((size // 3, size // 3, size * 2 // 3, size * 2 // 3)), bar.COLOURS["red"]) and \
            looks_like(image.crop((image.width - size, 4, image.width - 4, size)), bar._BACK)

    def looks_like(image, colour):
        wanted = tuple(int(colour[at:at + 2], 16) for at in (1, 3, 5))
        flat = image.tobytes()
        near = sum(all(abs(flat[at + part] - wanted[part]) < 45 for part in range(3)) for at in range(0, len(flat), 3))
        return near > len(flat) / 3 * 0.7

    def settle(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            window.draw()
            time.sleep(0.01)

    view.change(time.monotonic(), control={"state": "running", "owner": "Unreal test"}, said="Open the map and start the encounter.",
                reply="The encounter is running. The boss has half of its health left.", is_listening=True)
    settle(0.35)
    big = rect()
    middle = wintypes.POINT((big[0] + big[2]) // 2, (big[1] + big[3]) // 2)
    checks["inside the monitor, top right"] = big[2] <= work[2] and big[0] > (work[0] + work[2]) / 2 and big[1] >= work[1]
    user.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    style = panel.user.GetWindowLongPtrW(window.handle, -20)
    user.SetWindowLongPtrW(window.handle, -20, style & ~0x20)  # for a moment a window that takes clicks
    can_be_hit = user.WindowFromPoint(middle) == window.handle
    user.SetWindowLongPtrW(window.handle, -20, style)
    checks["clicks pass through"] = user.WindowFromPoint(middle) != window.handle if can_be_hit else None
    is_hidden = not has_dot(picture(big))
    affinity = wintypes.DWORD()
    user.GetWindowDisplayAffinity(wintypes.HWND(window.handle), ctypes.byref(affinity))
    checks["Windows keeps it out of captures"] = affinity.value == 0x11
    user.SetWindowDisplayAffinity(wintypes.HWND(window.handle), 0)  # the one moment it may be pictured
    settle(0.15)
    shot = picture(big)
    user.SetWindowDisplayAffinity(wintypes.HWND(window.handle), 0x11)
    checks["not in pictures"] = is_hidden if has_dot(shot) else None
    if len(sys.argv) > 1:
        shot.save(Path(sys.argv[1]) / "bar.png")
    view.change(time.monotonic(), is_listening=False)
    settle(0.8)
    small = rect()
    checks["shrinks to a dot in the same corner"] = small[2] == big[2] and small[2] - small[0] == round(bar.DOT * scale)
    window.close()
    time.sleep(0.1)
    is_done.set()
    watcher.join()
    others = [each for each in in_front if isinstance(each, int)]
    checks["the app in front kept the focus"] = len(in_front) == 1 if len(set(others)) == 1 else None  # None: he changed windows meanwhile
    print(f"scale {scale}, free area {work}, bar {big}, dot {small}")
    for name, is_good in checks.items():
        print({True: "ok", False: "FAILED", None: "CANNOT BE CHECKED NOW"}[is_good], "-", name)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

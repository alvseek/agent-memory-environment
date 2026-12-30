"""Draws the bar with its real drawing code into memory. Nothing is shown on the screen.

    python tests/joro_voice/bar_picture.py <file.png> <scale, such as 1.75> <reply in Markdown>

Needs Pillow, only for the file.
"""

import ctypes
from ctypes import wintypes
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mods/joro-voice/speech"))
import bar  # noqa: E402
import panel  # noqa: E402

_gdi = panel._library("gdi32", {"CreateDIBSection": (wintypes.HANDLE, wintypes.HANDLE, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                                     wintypes.HANDLE, wintypes.DWORD), "GdiFlush": (ctypes.c_int,)})


def pixels(window, width, height, shapes):
    """What a panel.Panel paints for these shapes, as rows from the top, four bytes a pixel: blue, green, red, nothing."""
    header = (ctypes.c_int32 * 10)(40, width, -height, 1 | 32 << 16)
    bits = ctypes.c_void_p()
    device = panel.gdi.CreateCompatibleDC(None)
    picture = _gdi.CreateDIBSection(device, header, 0, ctypes.byref(bits), None, 0)
    before = panel.gdi.SelectObject(device, picture)
    try:
        panel.gdi.SetBkMode(device, 1)
        for shape in [panel.Box(0, 0, width, height, window._ground), *shapes]:
            window._draw(device, shape)
        _gdi.GdiFlush()
        return ctypes.string_at(bits, width * height * 4)
    finally:
        panel.gdi.SelectObject(device, before)
        panel.gdi.DeleteObject(picture)
        panel.gdi.DeleteDC(device)


def main():
    from PIL import Image
    path, scale, reply = sys.argv[1:]
    view = bar.View(read_key="Ctrl + Caps Lock")
    view.change(0, control={"state": "running"}, said="Does the bar show bold now?", reply=reply)
    window = bar.Window(view, lambda: 0)  # made, and never shown
    try:
        width, height, shapes = window._layout(float(scale), False)
        Image.frombuffer("RGB", (width, height), pixels(window._window, width, height, shapes), "raw", "BGRX").save(path)
    finally:
        window.close()


if __name__ == "__main__":
    main()

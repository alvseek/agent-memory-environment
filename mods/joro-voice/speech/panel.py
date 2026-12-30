"""A window that can only be looked at: it never has the focus, clicks pass through it, and it is not
in screen pictures. It has these traits from the moment it is made.

It is drawn with Windows' own functions. A window library would do for the drawing, but Tk, for one,
activates its first window by itself, and that takes the keyboard away from the app in front.
"""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import functools
import re

_TRAITS = {"no activation": 0x08000000, "layered": 0x00080000, "tool window": 0x00000080, "clicks pass": 0x00000020, "topmost": 0x00000008}
_NOT_IN_PICTURES = 0x11              # WDA_EXCLUDEFROMCAPTURE
_ALPHA = 235
_WRAP = 0x0010 | 0x0800              # DT_WORDBREAK, DT_NOPREFIX

_PROCEDURE = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    right: int
    bottom: int
    colour: str
    is_round: bool = False


@dataclass(frozen=True)
class Line:
    left: int
    top: int
    right: int
    bottom: int
    colour: str
    width: int


@dataclass(frozen=True)
class Text:
    left: int
    top: int
    width: int
    text: str
    colour: str
    size: int
    is_bold: bool = False


class _Class(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("procedure", _PROCEDURE), ("class_extra", ctypes.c_int), ("window_extra", ctypes.c_int),
                ("instance", wintypes.HINSTANCE), ("icon", wintypes.HICON), ("cursor", wintypes.HANDLE), ("ground", wintypes.HBRUSH),
                ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]


class _Paint(ctypes.Structure):
    _fields_ = [("device", wintypes.HDC), ("erase", wintypes.BOOL), ("area", wintypes.RECT), ("restore", wintypes.BOOL),
                ("update", wintypes.BOOL), ("reserved", ctypes.c_byte * 32)]


def _library(name, functions):
    """A private copy, so that these prototypes are nobody else's."""
    library = ctypes.WinDLL(name, use_last_error=True)
    for function, (answer, *arguments) in functions.items():
        getattr(library, function).restype, getattr(library, function).argtypes = answer, arguments
    return library


_W, _H, _I, _U, _D = wintypes.HWND, wintypes.HANDLE, ctypes.c_int, wintypes.UINT, wintypes.DWORD
_POINTER = ctypes.c_void_p
user = _library("user32", {
    "RegisterClassW": (wintypes.ATOM, ctypes.POINTER(_Class)), "UnregisterClassW": (_I, wintypes.LPCWSTR, _H),
    "CreateWindowExW": (_W, _D, wintypes.LPCWSTR, wintypes.LPCWSTR, _D, _I, _I, _I, _I, _W, _H, _H, _POINTER), "DestroyWindow": (_I, _W),
    "DefWindowProcW": (ctypes.c_ssize_t, _W, _U, wintypes.WPARAM, wintypes.LPARAM),
    "GetWindowLongPtrW": (ctypes.c_ssize_t, _W, _I), "SetLayeredWindowAttributes": (_I, _W, _D, ctypes.c_byte, _D),
    "SetWindowDisplayAffinity": (_I, _W, _D), "SetWindowPos": (_I, _W, _W, _I, _I, _I, _I, _U),
    "InvalidateRect": (_I, _W, ctypes.POINTER(wintypes.RECT), _I), "UpdateWindow": (_I, _W),
    "BeginPaint": (_H, _W, ctypes.POINTER(_Paint)), "EndPaint": (_I, _W, ctypes.POINTER(_Paint)),
    "FillRect": (_I, _H, ctypes.POINTER(wintypes.RECT), _H), "DrawTextW": (_I, _H, wintypes.LPCWSTR, _I, ctypes.POINTER(wintypes.RECT), _U),
    "TranslateMessage": (_I, ctypes.POINTER(wintypes.MSG)), "LoadCursorW": (_H, _H, _POINTER),
    "PeekMessageW": (_I, ctypes.POINTER(wintypes.MSG), _W, _U, _U, _U), "DispatchMessageW": (ctypes.c_ssize_t, ctypes.POINTER(wintypes.MSG)),
})
gdi = _library("gdi32", {
    "CreateSolidBrush": (_H, _D), "CreatePen": (_H, _I, _I, _D), "SelectObject": (_H, _H, _H), "DeleteObject": (_I, _H),
    "CreateCompatibleDC": (_H, _H), "DeleteDC": (_I, _H), "CreateCompatibleBitmap": (_H, _H, _I, _I),
    "BitBlt": (_I, _H, _I, _I, _I, _I, _H, _I, _I, _D), "Ellipse": (_I, _H, _I, _I, _I, _I),
    "MoveToEx": (_I, _H, _I, _I, _POINTER), "LineTo": (_I, _H, _I, _I), "SetTextColor": (_D, _H, _D), "SetBkMode": (_I, _H, _I),
    "CreateFontW": (_H, *[_I] * 5, *[_D] * 8, wintypes.LPCWSTR),
})
kernel = _library("kernel32", {"GetModuleHandleW": (_H, wintypes.LPCWSTR)})


def _colour(text):
    red, green, blue = (int(text[at:at + 2], 16) for at in (1, 3, 5))
    return red | green << 8 | blue << 16


def broken(parts, width, wide):
    """Text in parts as lines of parts, broken at spaces. `wide(text, is_bold)` says how wide a piece is."""
    def joined(line, more):
        """One piece for each weight, because letters are set closer or wider by their neighbours."""
        line = list(line)
        for text, is_bold in more:
            if line and line[-1][1] == is_bold:
                line[-1] = line[-1][0] + text, is_bold
            else:
                line.append((text, is_bold))
        return line

    def fits(line):
        return sum(wide(*piece) for piece in line) <= width
    words = [[]]  # each is a space, or pieces without one: a weight may change inside a word
    for text, is_bold in parts:
        for piece in re.findall(r" |[^ ]+", text):
            if piece == " ":
                words += [[(piece, is_bold)], []]
            else:
                words[-1].append((piece, is_bold))
    lines, line, space = [], [], []
    for word in words:
        if word and word[0][0] == " ":
            space = word
            continue
        longer = joined(line, space + word)
        if line and not fits(longer):
            lines.append(line)
            longer = word
        if not fits(longer):  # a word wider than a line, such as a long path, goes on in the next one
            line = []
            for letter in ((letter, is_bold) for text, is_bold in longer for letter in text):
                if line and not fits(joined(line, [letter])):
                    lines.append(line)
                    line = []
                line = joined(line, [letter])
        else:
            line = longer
    return [*lines, line] if line else lines


class Panel:
    """Belongs to the thread that makes it, which must call `pump` often."""

    _traits, _style = sum(_TRAITS.values()), 0x80000000  # WS_POPUP
    _all = []                    # that are open; one pump serves all windows of a thread

    def __init__(self, ground):
        self._ground, self._shapes, self._size, self._fonts, self._flows = ground, [], (1, 1), {}, {}
        self._procedure = _PROCEDURE(self._answer)  # must live as long as the window
        self._module = kernel.GetModuleHandleW(None)
        self._name = f"joro-voice-{id(self)}"
        if not user.RegisterClassW(ctypes.byref(_Class(procedure=self._procedure, instance=self._module, name=self._name,
                                                         cursor=user.LoadCursorW(None, 32512)))):
            raise ctypes.WinError(ctypes.get_last_error())
        traits = self._traits
        self.handle = user.CreateWindowExW(traits, self._name, "joro-voice", self._style, 0, 0, 1, 1, None, None, self._module, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        # All before it is shown for the first time.
        if user.GetWindowLongPtrW(self.handle, -20) & traits != traits or \
                not user.SetLayeredWindowAttributes(self.handle, 0, _ALPHA, 2) or \
                not user.SetWindowDisplayAffinity(self.handle, _NOT_IN_PICTURES):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error
        self._all.append(self)

    def _answer(self, window, message, first, second):
        if message == 0x000F:    # WM_PAINT
            self._paint(window)
            return 0
        if message == 0x0014:    # WM_ERASEBKGND: all is painted at once, so nothing flickers
            return 1
        if message == 0x0021:    # WM_MOUSEACTIVATE
            return 4             # neither activate nor take the click
        return user.DefWindowProcW(window, message, first, second)

    # ---- drawing -----------------------------------------------------------------------------
    def _font(self, size, is_bold):
        if (size, is_bold) not in self._fonts:
            self._fonts[size, is_bold] = gdi.CreateFontW(-size, 0, 0, 0, 600 if is_bold else 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        return self._fonts[size, is_bold]

    def _write(self, device, shape, flags):
        area = wintypes.RECT(shape.left, shape.top, shape.left + shape.width, shape.top + 10_000)
        before = gdi.SelectObject(device, self._font(shape.size, shape.is_bold))
        height = user.DrawTextW(device, shape.text, -1, ctypes.byref(area), _WRAP | flags)
        gdi.SelectObject(device, before)
        return height, area.right - area.left

    def wide(self, text, size, is_bold):
        """The width of a text on one line."""
        device = gdi.CreateCompatibleDC(None)
        try:
            return self._write(device, Text(0, 0, 1_000_000, text, "#000000", size, is_bold), 0x0400)[1]
        finally:
            gdi.DeleteDC(device)

    def whole(self, left, top, width, text, colour, size, is_bold):
        """Like `flow`, for a text of which every sign has to be seen: its own line breaks stay, and a word wider than a line goes on in the next."""
        device = gdi.CreateCompatibleDC(None)

        @functools.cache
        def measure(piece, is_bold):
            return self._write(device, Text(0, 0, 1_000_000, piece, colour, size, is_bold), 0x0400)
        try:
            tall, lines = measure("Ag", is_bold)[0], []
            for line in text.split("\n"):
                lines += broken(((line, is_bold),), width, lambda *piece: measure(*piece)[1]) or [[]]
            return [Text(left, top + number * tall, width, piece, colour, size, is_bold) for number, line in enumerate(lines) for piece, _ in line], tall * len(lines)
        finally:
            gdi.DeleteDC(device)

    def flow(self, left, top, width, parts, colour, size):
        """Shapes for text in parts, each a text and whether it is bold, and how tall they are together.

        Most of the bar stays the same while one line counts the seconds, so the last answers are kept."""
        asked = left, top, width, parts, colour, size
        if asked not in self._flows:
            if len(self._flows) > 30:
                self._flows.clear()
            self._flows[asked] = self._flow(*asked)
        return self._flows[asked]

    def _flow(self, left, top, width, parts, colour, size):
        device = gdi.CreateCompatibleDC(None)

        @functools.cache  # a line is measured again with each word that joins it
        def measure(text, is_bold, within):
            return self._write(device, Text(0, 0, within, text, colour, size, is_bold), 0x0400)  # DT_CALCRECT
        try:
            if len(parts) == 1:  # one weight: Windows breaks the lines itself
                (text, is_bold), = parts
                return [Text(left, top, width, text, colour, size, is_bold)], measure(text, is_bold, width)[0]
            shapes, down = [], 0
            for line in broken(parts, width, lambda text, is_bold: measure(text, is_bold, 1_000_000)[1]):
                along = tall = 0
                for text, is_bold in line:
                    shapes.append(Text(left + along, top + down, width - along, text, colour, size, is_bold))
                    height, wide = measure(text, is_bold, 1_000_000)
                    along, tall = along + wide, max(tall, height)
                down += tall
            return shapes, down
        finally:
            gdi.DeleteDC(device)

    def _paint(self, window):
        paint = _Paint()
        screen = user.BeginPaint(window, ctypes.byref(paint))
        width, height = self._size
        device, picture = gdi.CreateCompatibleDC(screen), gdi.CreateCompatibleBitmap(screen, width, height)
        before = gdi.SelectObject(device, picture)
        try:
            gdi.SetBkMode(device, 1)
            area = paint.area
            for shape in [Box(0, 0, width, height, self._ground), *self._shapes]:
                if not isinstance(shape, Text) or shape.left < area.right and shape.top < area.bottom and shape.left + shape.width > area.left:
                    self._draw(device, shape)
            gdi.BitBlt(screen, area.left, area.top, area.right - area.left, area.bottom - area.top, device, area.left, area.top, 0x00CC0020)  # SRCCOPY
        finally:
            gdi.SelectObject(device, before)
            gdi.DeleteObject(picture)
            gdi.DeleteDC(device)
            user.EndPaint(window, ctypes.byref(paint))

    def _draw(self, device, shape):
        colour = _colour(shape.colour)
        if isinstance(shape, Text):
            gdi.SetTextColor(device, colour)
            self._write(device, shape, 0)
            return
        pen, brush = gdi.CreatePen(0, getattr(shape, "width", 1), colour), gdi.CreateSolidBrush(colour)
        before = gdi.SelectObject(device, pen), gdi.SelectObject(device, brush)
        if isinstance(shape, Line):
            gdi.MoveToEx(device, shape.left, shape.top, None)
            gdi.LineTo(device, shape.right, shape.bottom)
        elif shape.is_round:
            gdi.Ellipse(device, shape.left, shape.top, shape.right, shape.bottom)
        else:
            user.FillRect(device, ctypes.byref(wintypes.RECT(shape.left, shape.top, shape.right, shape.bottom)), brush)
        for each in before:
            gdi.SelectObject(device, each)
        gdi.DeleteObject(pen)
        gdi.DeleteObject(brush)

    # ---- the window --------------------------------------------------------------------------
    def show(self, left, top, width, height, shapes):
        """Above all others, and without the focus."""
        self._shapes, self._size = shapes, (width, height)
        user.SetWindowPos(self.handle, _W(-1), left, top, width, height, 0x0010 | 0x0040 | 0x0200)  # NOACTIVATE, SHOWWINDOW, NOOWNERZORDER
        user.InvalidateRect(self.handle, None, False)
        user.UpdateWindow(self.handle)

    def change(self, area, shapes):
        """Other shapes in one small area, that lie in no other. Only that is painted."""
        left, top, right, bottom = area
        self._shapes = [each for each in self._shapes if not (isinstance(each, Box) and each.is_round and left <= each.left and each.right <= right
                                                              and top <= each.top and each.bottom <= bottom)] + shapes
        user.InvalidateRect(self.handle, ctypes.byref(wintypes.RECT(*area)), False)
        user.UpdateWindow(self.handle)

    def takes(self, message):
        """Whether this message goes no further. The bar gets no keys."""
        return False

    @classmethod
    def pump(cls):
        message = wintypes.MSG()
        while user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            if not any(each.takes(message) for each in tuple(cls._all)):
                user.TranslateMessage(ctypes.byref(message))
                user.DispatchMessageW(ctypes.byref(message))

    def close(self):
        if self in self._all:
            self._all.remove(self)
        if self.handle:
            user.DestroyWindow(self.handle)
            self.handle = None
            user.UnregisterClassW(self._name, self._module)
            for font in self._fonts.values():
                gdi.DeleteObject(font)

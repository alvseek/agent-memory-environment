"""The text box at the bar: he types to the conversation while he works in another app, or changes there what he said.

Unlike the bar it takes the keyboard, and gives it back to the window he came from. The words he
has not sent stay in it while it is hidden, and nowhere else.

It gives the keyboard back when he lets go of Enter or Esc, not when he presses it: a key that is
held repeats, and the app would get the rest.
"""

import ctypes
from ctypes import wintypes

import panel
import windows

MOST_LINES = 10              # shown at once; a longer text scrolls
_SIZE, _HINT_SIZE = 15, 13
_BACK, _TEXT, _FAINT, _EDGE = "#0d1117", "#f0f6fc", "#a5afba", "#58a6ff"
HINT = "Enter sends. Shift + Enter: new line. Esc closes and keeps it"

_ENTER, _ESC, _BACKSPACE, _SHIFT, _CTRL, _ALT = 0x0D, 0x1B, 0x08, 0x10, 0x11, 0x12
_KEY_DOWN, _KEY_UP, _CHAR, _ALT_DOWN, _ALT_UP, _WHEEL = 0x0100, 0x0101, 0x0102, 0x0104, 0x0105, 0x020A
_SET_TEXT, _GET_TEXT, _TEXT_LENGTH, _SET_FONT = 0x000C, 0x000D, 0x000E, 0x0030
_GET_SELECTION, _SELECT, _SCROLL, _SHOW_CARET, _LINES, _REPLACE, _LIMIT, _MARGINS = 0xB0, 0xB1, 0xB6, 0xB7, 0xBA, 0xC2, 0xC5, 0xD3

_user = panel._library("user32", {
    "SendMessageW": (ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p),
    "SetFocus": (wintypes.HWND, wintypes.HWND), "ShowWindow": (ctypes.c_int, wintypes.HWND, ctypes.c_int), "GetKeyState": (ctypes.c_short, ctypes.c_int),
    "MoveWindow": (ctypes.c_int, wintypes.HWND, *[ctypes.c_int] * 5),
})
_gdi = panel._library("gdi32", {"SetBkColor": (wintypes.DWORD, wintypes.HANDLE, wintypes.DWORD)})


class Box(panel.Panel):
    """Belongs to the thread that makes it, which must call `turn` often while it is open.

    `on_send(text)` gets what he typed, and `on_closed()` tells that the box is gone.
    """

    _traits = sum(panel._TRAITS[name] for name in ("layered", "tool window", "topmost"))
    _style = 0x80000000 | 0x02000000     # WS_POPUP, WS_CLIPCHILDREN

    def __init__(self, on_send, on_closed):
        self._edit, self._brush = None, None
        super().__init__(_BACK)
        self._on_send, self._on_closed = on_send, on_closed
        self._came_from = None
        self._ending = None      # the key that closes it, until he lets go of it
        self._is_lost = self._is_asked = False
        self._placed = None
        self.is_open = False
        self._brush = panel.gdi.CreateSolidBrush(panel._colour(_BACK))
        # WS_CHILD, WS_VISIBLE; ES_MULTILINE, ES_AUTOVSCROLL, ES_WANTRETURN
        self._edit = panel.user.CreateWindowExW(0, "EDIT", "", 0x50000000 | 0x0004 | 0x0040 | 0x1000, 0, 0, 1, 1, self.handle, None, self._module, None)
        if not self._edit:
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error
        self._tell(_LIMIT, 0x7FFFFFFE)

    def _tell(self, message, first=0, second=None):
        return _user.SendMessageW(self._edit, message, first, second)

    # ---- its words ---------------------------------------------------------------------------
    @property
    def text(self):
        length = self._tell(_TEXT_LENGTH)
        found = ctypes.create_unicode_buffer(length + 1)
        self._tell(_GET_TEXT, length + 1, ctypes.addressof(found))
        return found.value.replace("\r\n", "\n")

    def put_back(self, text):
        """Words that did not reach the conversation. What he typed meanwhile stays behind them, and so does the caret."""
        mine = self.text
        end = ctypes.c_uint32()
        self._tell(_GET_SELECTION, None, ctypes.addressof(end))
        self._fill(f"{text}\n{mine}" if mine else text)
        if mine:
            at = len(_for_windows(f"{text}\n").encode("utf-16-le")) // 2 + end.value
            self._tell(_SELECT, at, at)

    def add(self, text):
        """New words, behind what stands here, and the caret behind them. Whether anything stood here."""
        mine = self.text if self.text.strip() else ""
        self._fill(f"{mine}{' ' if mine and not mine[-1].isspace() else ''}{text}")
        self._tell(_SHOW_CARET)
        return bool(mine)

    def _fill(self, text):
        held = ctypes.create_unicode_buffer(_for_windows(text))
        self._tell(_SET_TEXT, 0, ctypes.addressof(held))
        self._tell(_SELECT, 0x7FFFFFFF, 0x7FFFFFFF)
        self._placed = None

    # ---- opening and closing -----------------------------------------------------------------
    def open(self, area):
        """Below the bar's `area`. False when Windows does not let it come to the front."""
        self._came_from = windows.in_front()
        self._ending, self._is_lost, self._is_asked, self._placed = None, False, False, None
        windows.hide_alt_from_the_app()
        self.is_open = True
        self.place(area)
        if not windows.bring_forward(self.handle, self.pump):
            self._leave()
            return False
        self._is_lost = False
        _user.SetFocus(self._edit)
        return True

    def dismiss(self):
        """He pressed its key again, or voice ends."""
        if self.is_open:
            self._leave()

    def _leave(self):
        is_ours = windows.in_front() == self.handle
        self.is_open, self._ending = False, None
        if is_ours and self._came_from:
            windows.give_back(self._came_from)   # before it is hidden, or Windows chooses the next window
        _user.ShowWindow(self.handle, 0)
        self._on_closed()

    def turn(self, area):
        """Takes his keys."""
        self.pump()
        if self.is_open and (self._is_lost or self._is_asked):  # he went to another window, or closed it as a window
            self._leave()
        if self.is_open:
            self.place(area)

    # ---- the look ----------------------------------------------------------------------------
    def place(self, area):
        """As wide as the open bar, as tall as its lines, and inside the monitor."""
        left, top, width, work, scale = area
        count = self._tell(_LINES)
        if (area, count) == self._placed:
            return
        is_wider = self._placed is None or self._placed[0][2:] != area[2:]

        def unit(size):
            return round(size * scale)
        inset, right, gap = unit(26), unit(12), unit(8)
        if is_wider:
            self._tell(_SET_FONT, self._font(unit(_SIZE), False), 0)
            self._tell(_MARGINS, 3, 0)
            _user.MoveWindow(self._edit, inset, gap, width - inset - right, unit(_SIZE) * 2, 0)
            count = self._tell(_LINES)       # another width breaks the lines elsewhere
        hint, hint_height = self.flow(inset, 0, width - inset - right, ((HINT, False),), _FAINT, unit(_HINT_SIZE))
        _, line = self.flow(0, 0, width, (("Ag", False),), _TEXT, unit(_SIZE))
        room = (work[3] - work[1] - 3 * gap - hint_height) // line
        shown = max(1, min(count, MOST_LINES, room))
        height = gap + shown * line + gap // 2 + hint_height + gap
        _user.MoveWindow(self._edit, inset, gap, width - inset - right, shown * line, 1)
        if shown == count:
            self._tell(_SCROLL, 0, -count)   # it had scrolled before there was room for the new line
        self._tell(_SHOW_CARET)
        hint, _ = self.flow(inset, gap + shown * line + gap // 2, width - inset - right, ((HINT, False),), _FAINT, unit(_HINT_SIZE))
        top = max(work[1], min(top, work[3] - height))
        self.show(left, top, width, height, [panel.Box(0, 0, unit(4), height, _EDGE), *hint])
        self._placed = area, count

    # ---- what Windows tells it ---------------------------------------------------------------
    def _answer(self, window, message, first, second):
        if message == 0x0133 and self._brush:    # WM_CTLCOLOREDIT
            panel.gdi.SetTextColor(first, panel._colour(_TEXT))
            _gdi.SetBkColor(first, panel._colour(_BACK))
            return self._brush
        if message == 0x0006:                    # WM_ACTIVATE
            if first & 0xFFFF:
                _user.SetFocus(self._edit)
            else:
                self._is_lost = True
            return 0
        if message == 0x0010:                    # WM_CLOSE, from Alt + F4
            self._is_asked = True
            return 0
        if message == 0x0112 and first & 0xFFF0 == 0xF100:  # WM_SYSCOMMAND, SC_KEYMENU: Alt alone opens nothing here
            return 0
        if message == 0x0021:                    # WM_MOUSEACTIVATE: a click belongs to it
            return 1
        return super()._answer(window, message, first, second)

    def takes(self, message):
        """Whether this message is not for the edit field. Looks at his keys before the field gets them."""
        if message.hWnd != self._edit:
            return False
        kind, key = message.message, message.wParam
        if kind in (_ALT_DOWN, _ALT_UP) and key == _ALT:
            return True
        if self._ending:
            if kind == _KEY_UP and key == self._ending:
                self._leave()
            return kind in (_KEY_DOWN, _KEY_UP, _CHAR)
        if kind == _KEY_DOWN:
            return self._takes_key(key, message.lParam & 1 << 30)
        if kind == _WHEEL:
            self._tell(_SCROLL, 0, -3 if ctypes.c_int32(key).value > 0 else 3)
            return True
        return kind == _CHAR and key in (0x01, 0x7F)  # what Ctrl + A and Ctrl + Backspace write

    def _takes_key(self, key, is_repeat):
        def is_held(code):
            return _user.GetKeyState(code) < 0
        if key == _ENTER and not is_held(_SHIFT) or key == _ESC:
            if is_repeat:
                return True      # held since before the box was there
            self._ending = key
            if key == _ENTER:
                text = self.text.strip()
                self._fill("")
                if text:
                    self._on_send(text)
            return True
        if key == ord("A") and is_held(_CTRL):
            self._tell(_SELECT, 0, -1)
            return True
        if key == _BACKSPACE and is_held(_CTRL):
            self._remove_word()
            return True
        return False

    def _remove_word(self):
        """The field itself writes a box character for Ctrl + Backspace."""
        start, end = ctypes.c_uint32(), ctypes.c_uint32()
        self._tell(_GET_SELECTION, ctypes.addressof(start), ctypes.addressof(end))
        if start.value == end.value:
            before = _for_windows(self.text).encode("utf-16-le")[:start.value * 2].decode("utf-16-le", "ignore")
            kept = before.rstrip()
            kept = kept[:max(kept.rfind(each) for each in " \n\t") + 1]
            self._tell(_SELECT, len(kept.encode("utf-16-le")) // 2, end.value)
        empty = ctypes.create_unicode_buffer("")
        self._tell(_REPLACE, 1, ctypes.addressof(empty))

    def close(self):
        super().close()
        if self._brush:
            panel.gdi.DeleteObject(self._brush)
            self._brush = None


def _for_windows(text):
    return text.replace("\r\n", "\n").replace("\n", "\r\n")

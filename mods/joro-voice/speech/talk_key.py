"""The talk key: caught before any app sees it. Of other keys only Ctrl, Shift, Alt and Space matter, and only while held."""

import ctypes
from ctypes import wintypes
import threading
import time

BRIDGE_TAG = 0x42525945      # the Bridge marks its own input with this: no hand did it
_DOWN, _UP = {0x0100, 0x0104}, {0x0101, 0x0105}
CAPS_LOCK = 0x14
# The names and the choice are those of BRYES_TALK_KEY, so that one word serves both programs.
_KEYS = {"capslock": CAPS_LOCK, "ctrlleft": 0xA2, "ctrlright": 0xA3, "shiftleft": 0xA0, "shiftright": 0xA1, "altleft": 0xA4,
         "altright": 0xA5, **{f"f{number}": 0x6F + number for number in range(1, 25)}}
_RENEW_MS = 60_000
_LOST_AFTER = 2.0            # seconds without a repeat, after which another press means that the release was lost


_NAMES = {"capslock": "Caps Lock", "ctrlleft": "left Ctrl", "ctrlright": "right Ctrl", "shiftleft": "left Shift",
          "shiftright": "right Shift", "altleft": "left Alt", "altright": "right Alt"}
_CTRL, _SHIFT, _ALT = {0xA2, 0xA3}, {0xA0, 0xA1}, {0xA4, 0xA5}
_SPACE = 0x20
_THEIRS, _MUTED, _CAUGHT = "theirs", "muted", "caught"   # a held Space: see KeyRule


def spoken_name(name):
    """The key's name for the person."""
    name = str(name).strip().lower()
    return _NAMES.get(name, name.upper())


def code_of(name):
    code = _KEYS.get(str(name).strip().lower())
    if code is None:
        raise ValueError(f"talk_key: {name!r} cannot be the talk key; use one of {', '.join(_KEYS)}")
    return code


def switch_capitals_off(is_on, send):
    """Called when voice starts, because from then on the key can no longer do it.

    The press carries the Bridge's own mark. So the Bridge does not take it for a hand, and
    KeyRule lets it through. False when capitals are on all the same.
    """
    if not is_on():
        return True
    for is_up in (False, True):
        send(CAPS_LOCK, is_up, BRIDGE_TAG)
    end = time.monotonic() + 0.5
    while is_on():
        if time.monotonic() > end:
            return False
        time.sleep(0.02)
    return True


class KeyRule:
    """Decides about one key event: caught (True) or passed on. Must return at once.

    The press, its repeats and the release are all caught, so Caps Lock never switches capitals.
    `on_down(time, to_box)` and `on_up(time)` begin and end a press; with Shift held, `to_box` is
    True. `on_shift()` tells of a Shift that comes while the key is held, because two keys pressed
    together arrive in either order. With Ctrl held there is only `on_read()`,
    and with Alt only `on_write()`.

    Space and this key together are `on_stop()`, once. When Space comes second, the app gets nothing of
    it, whichever key is let go first. When it comes first, the app has its press already: then it gets
    the release too, but no more repeats, and this press of the key does nothing else.

    Ctrl, Shift and Alt themselves always pass whole, so none can be left hanging in an app. This rule
    only remembers which of the six are held by hand, and asks Windows (`is_down`) again before
    it relies on one, because a release can be missed.
    """

    def __init__(self, code, on_down, on_up, on_read, clock=time.monotonic, is_down=lambda code: True,
                 on_shift=lambda: None, on_write=lambda: None, on_stop=lambda: None):
        self._code, self._on_down, self._on_up, self._on_read = code, on_down, on_up, on_read
        self._on_shift, self._on_write, self._on_stop = on_shift, on_write, on_stop
        self._clock, self._is_down = clock, is_down
        self._last = 0.0
        self._modifiers = set()
        self._is_other = False   # this press reads, writes or stops, and does not talk
        self._is_silenced = False  # Space, Ctrl, Shift or Alt was pressed since, so a held key repeats no more
        self._is_typing = False    # any other key was, so perhaps the release of this one was lost
        self._space, self._space_at = None, 0.0
        self.is_held = False

    @property
    def has_space(self):
        """The app would get the repeats of a Space that is held, if nobody caught them."""
        return self._space in (_MUTED, _CAUGHT)

    def _has(self, modifiers):
        return any(self._is_down(code) for code in self._modifiers & modifiers)

    def _is_surely_held(self, now):
        """Not when its release may have been lost: typing would then stop replies."""
        return self.is_held and not self._is_typing and (self._is_silenced or now - self._last <= _LOST_AFTER)

    def _takes_space(self, now, message):
        if message not in _DOWN:
            before, self._space = self._space, None
            return before == _CAUGHT
        # Windows does not know of one that was caught, so only its repeats tell that it is still held.
        is_repeat = now - self._space_at <= _LOST_AFTER if self._space == _CAUGHT else self._space and self._is_down(_SPACE)
        self._space_at = now
        if not is_repeat:
            self._space = _CAUGHT if self._is_surely_held(now) else _THEIRS
            if self._space == _CAUGHT:
                self._on_stop()
        return self._space != _THEIRS

    def handle(self, code, message, tag):
        if tag == BRIDGE_TAG:
            return False
        now = self._clock()
        if code != self._code:
            is_caught = code == _SPACE and self._takes_space(now, message)
            if message in _DOWN and code in {_SPACE} | _CTRL | _SHIFT | _ALT:
                self._is_silenced = self._is_surely_held(now)
            elif message in _DOWN:
                self._is_typing = True
            if code in _CTRL | _SHIFT | _ALT:
                (self._modifiers.add if message in _DOWN else self._modifiers.discard)(code)
                if code in _SHIFT and message in _DOWN and self.is_held and not self._is_other:
                    self._on_shift()
            return is_caught
        if message in _DOWN:
            if not self.is_held or now - self._last > _LOST_AFTER:
                self.is_held, self._is_other = True, True
                if self._space in (_THEIRS, _MUTED):
                    self._space = _MUTED if self._is_down(_SPACE) else None
                if self._space == _MUTED:
                    self._on_stop()
                elif self._has(_CTRL):
                    self._on_read()
                elif self._has(_ALT):
                    self._on_write()
                else:
                    self._is_other = False
                    self._on_down(now, self._has(_SHIFT))
            self._last, self._is_silenced, self._is_typing = now, False, False
            return True
        if message in _UP and self.is_held:
            self.is_held = False
            if not self._is_other:
                self._on_up(now)
            return True
        return False


class _Event(ctypes.Structure):
    """KBDLLHOOKSTRUCT."""

    _fields_ = [("code", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("tag", ctypes.c_size_t)]


class Listener:
    """The low-level keyboard hook, on a thread that does nothing else.

    Windows drops a hook that answers too slowly and tells nobody, so it is installed anew every
    minute, while the key is up. When this process ends, Windows removes it and the key is normal.
    """

    def __init__(self, rule):
        self._rule, self._id, self._error = rule, None, None
        self.is_running = False
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="talk-key", daemon=True)

    def start(self):
        self._thread.start()
        self._ready.wait()
        if self._error:
            raise OSError(f"the talk key cannot be caught: {self._error}")
        self.is_running = True

    def stop(self):
        ctypes.WinDLL("user32").PostThreadMessageW(self._id, 0x0012, 0, 0)  # WM_QUIT
        self._thread.join(2)

    def _run(self):
        user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32")
        procedure = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user.SetWindowsHookExW.argtypes = [ctypes.c_int, procedure, wintypes.HINSTANCE, wintypes.DWORD]
        user.SetWindowsHookExW.restype = wintypes.HHOOK
        user.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user.CallNextHookEx.restype = ctypes.c_ssize_t
        user.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        user.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        kernel.GetModuleHandleW.argtypes, kernel.GetModuleHandleW.restype = [wintypes.LPCWSTR], wintypes.HMODULE
        kernel.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
        kernel.GetCurrentThread.restype = wintypes.HANDLE

        @procedure
        def handle(code, message, pointer):
            if code == 0:
                event = ctypes.cast(pointer, ctypes.POINTER(_Event))[0]
                if self._rule.handle(event.code, message, event.tag):
                    return 1
            return user.CallNextHookEx(None, code, message, pointer)

        def install():
            hook = user.SetWindowsHookExW(13, handle, kernel.GetModuleHandleW(None), 0)
            if not hook:
                raise ctypes.WinError(ctypes.get_last_error())
            return hook

        kernel.SetThreadPriority(kernel.GetCurrentThread(), 2)
        self._id = kernel.GetCurrentThreadId()
        try:
            hook = install()
        except OSError as error:
            self._error = error
            return
        finally:
            self._ready.set()
        user.SetTimer(None, 0, _RENEW_MS, None)
        message = wintypes.MSG()
        while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == 0x0113 and not self._rule.is_held:  # WM_TIMER
                try:
                    newer = install()
                except OSError:
                    continue
                user.UnhookWindowsHookEx(hook)
                hook = newer
        user.UnhookWindowsHookEx(hook)

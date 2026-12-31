"""The few things this program needs from Windows itself."""

import ctypes
from ctypes import wintypes
import os
import struct
import threading
import time

import talk_key


def _kernel():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, arguments in {
        "CreateMutexW": [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR],
        "CreateEventW": [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR],
        "CreateJobObjectW": [ctypes.c_void_p, wintypes.LPCWSTR],
    }.items():
        getattr(kernel, name).argtypes, getattr(kernel, name).restype = arguments, wintypes.HANDLE
    kernel.SetEvent.argtypes = kernel.ReleaseMutex.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    return kernel


class OnlyOne:
    """Voice belongs to one conversation. The newest one asks the one before to leave, and gets it.

    `take` and `wait_until_asked` must run on the same thread, because a mutex belongs to a thread.
    """

    def __init__(self, name="joro-voice"):
        self._kernel = _kernel()
        self._mutex = self._kernel.CreateMutexW(None, False, f"Local\\{name}-owner")
        self._leave = self._kernel.CreateEventW(None, False, False, f"Local\\{name}-leave")

    def _has(self, handle, milliseconds):
        return self._kernel.WaitForSingleObject(handle, milliseconds) in (0, 0x80)  # 0x80: the owner died

    def take(self, seconds=6):
        if not self._has(self._mutex, 0):
            self._kernel.SetEvent(self._leave)
            if not self._has(self._mutex, int(seconds * 1000)):
                raise OSError("another conversation has voice and does not let go of it")
        self._has(self._leave, 0)  # a request that came too late for the one before is not for us

    def is_asked(self, seconds):
        return self._has(self._leave, int(seconds * 1000))

    def leave(self):
        self._kernel.ReleaseMutex(self._mutex)


class _Limits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION; only the flags are used."""

    _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD), ("min_set", ctypes.c_size_t),
                ("max_set", ctypes.c_size_t), ("processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


def end_with_us(process):
    """Ends this child process when we end, however that happens. Keep the answer until then."""
    kernel = _kernel()
    job = kernel.CreateJobObjectW(None, None)
    limits = _Limits(flags=0x2000)  # KILL_ON_JOB_CLOSE
    if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) or \
            not kernel.AssignProcessToJobObject(job, int(process._handle)):
        raise ctypes.WinError(ctypes.get_last_error())
    return job


def listener_of(port):
    """The process id that listens on 127.0.0.1 at this port, or None."""
    table = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    size = wintypes.DWORD(0)
    table(None, ctypes.byref(size), False, 2, 3, 0)  # AF_INET, TCP_TABLE_OWNER_PID_LISTENER
    data = ctypes.create_string_buffer(size.value + 4096)
    size.value = len(data)
    if table(data, ctypes.byref(size), False, 2, 3, 0):
        return None
    for row in range(struct.unpack_from("<I", data)[0]):
        _, address, local, _, _, owner = struct.unpack_from("<6I", data, 4 + row * 24)
        if ((local & 0xFF) << 8 | local >> 8 & 0xFF) == port and address in (0x0100007F, 0):
            return owner
    return None


# ---- Caps Lock ---------------------------------------------------------------------------------
class _KeyInput(ctypes.Structure):
    """INPUT with its KEYBDINPUT: that begins at byte 8, and the whole is as large as the mouse form."""

    _fields_ = [("type", wintypes.DWORD), ("gap", wintypes.DWORD), ("code", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("tag", ctypes.c_size_t), ("padding", ctypes.c_byte * 8)]


def are_capitals_on():
    """The light of Caps Lock. A thread sees key states only as fresh as its own last message, so ask a new one."""
    found = []

    def ask():
        user = ctypes.WinDLL("user32")
        user.GetKeyState.restype = ctypes.c_short
        user.PeekMessageW(ctypes.byref(wintypes.MSG()), None, 0, 0, 0)
        found.append(bool(user.GetKeyState(0x14) & 1))
    thread = threading.Thread(target=ask)
    thread.start()
    thread.join()
    return found[0]


def send_key(code, is_up, tag):
    user = ctypes.WinDLL("user32", use_last_error=True)
    event = _KeyInput(type=1, code=code, scan=user.MapVirtualKeyW(code, 0), flags=2 if is_up else 0, tag=tag)
    user.SendInput(1, ctypes.byref(event), ctypes.sizeof(event))


def is_down(code):
    return bool(ctypes.WinDLL("user32").GetAsyncKeyState(code) & 0x8000)


def let_another_come_forward():
    """He pressed a key to see a window, so the next program may bring one to the front.

    Windows gives that right to whoever sent the last input. A mouse move of no distance is
    enough, and no listener ever sees it.
    """
    _send_the_last_input()
    ctypes.WinDLL("user32").AllowSetForegroundWindow(wintypes.DWORD(0xFFFFFFFF))


def _send_the_last_input():
    event = (ctypes.c_byte * ctypes.sizeof(_KeyInput))()   # INPUT_MOUSE is 0, and so is its distance
    event[20] = 1                                          # dwFlags: MOUSEEVENTF_MOVE
    ctypes.WinDLL("user32").SendInput(1, event, ctypes.sizeof(event))


# ---- the keyboard, from one window to another ----------------------------------------------------
_ALT, _NO_KEY = 0x12, 0xE8       # Windows gives this second code to no key


def in_front():
    """The window he works in, or None."""
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = wintypes.HWND
    return user.GetForegroundWindow()


def hide_alt_from_the_app():
    """An app that sees Alt go down and up with nothing between opens its menu, and it does not see the
    caught talk key. So it gets a key that means nothing, with the Bridge's own mark: no hand pressed it."""
    if is_down(_ALT):
        for is_up in (False, True):
            send_key(_NO_KEY, is_up, talk_key.BRIDGE_TAG)


def bring_forward(window, pump, seconds=0.3):
    """Gives our own window the keyboard. False when Windows did not do it in time."""
    _send_the_last_input()
    ctypes.WinDLL("user32").SetForegroundWindow(wintypes.HWND(window))
    end = time.monotonic() + seconds
    while in_front() != window:
        if time.monotonic() > end:
            return False
        pump()
        time.sleep(0.005)
    return True


def give_back(window):
    """Only the window in front may do this. One that is gone or minimized stays so, and Windows chooses."""
    user = ctypes.WinDLL("user32")
    if user.IsWindow(wintypes.HWND(window)) and not user.IsIconic(wintypes.HWND(window)):
        user.SetForegroundWindow(wintypes.HWND(window))


# ---- another program's window --------------------------------------------------------------------
def titled(ending):
    """The visible window whose title ends so, the one furthest to the front, or None."""
    return next((window for window, title in titles() if title.endswith(ending)), None)


def titles():
    """Every visible window with its title, from the front to the back. No program is asked for it, so none can hold us up."""
    user, found = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _):
        title = ctypes.create_unicode_buffer(300)
        if user.IsWindowVisible(wintypes.HWND(window)) and user.InternalGetWindowText(wintypes.HWND(window), title, 300):
            found.append((window, title.value))
        return True
    user.EnumWindows(look, 0)
    return found


def show_in_front(window):
    """He pressed a key to see it, so this is his wish. A minimized one gets its size back."""
    user = ctypes.WinDLL("user32")
    if user.IsIconic(wintypes.HWND(window)):
        user.ShowWindowAsync(wintypes.HWND(window), 9)
    _send_the_last_input()
    user.SetForegroundWindow(wintypes.HWND(window))
    # Above all others also if Windows keeps the keyboard where it is: not moved, not sized, and not waited for.
    user.SetWindowPos(wintypes.HWND(window), None, 0, 0, 0, 0, 0x4003)


# ---- monitors --------------------------------------------------------------------------------
class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("whole", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def use_real_pixels():
    """Every monitor has its own scale. Must run before the first window."""
    user = ctypes.WinDLL("user32")
    user.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    if not user.SetProcessDpiAwarenessContext(-4):  # per monitor, version 2
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)


def monitor(which="primary"):
    """The free area (left, top, right, bottom) and the scale of a monitor, in real pixels."""
    user = ctypes.WinDLL("user32")
    user.GetForegroundWindow.restype = wintypes.HWND
    user.MonitorFromWindow.argtypes, user.MonitorFromWindow.restype = [wintypes.HWND, wintypes.DWORD], wintypes.HMONITOR
    user.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
    window = user.GetForegroundWindow() if which == "front" else None
    handle = user.MonitorFromWindow(window, 1)  # the primary one when there is no window
    info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
    user.GetMonitorInfoW(handle, ctypes.byref(info))
    across, down = wintypes.UINT(96), wintypes.UINT(96)
    ctypes.WinDLL("shcore").GetDpiForMonitor(wintypes.HMONITOR(handle), 0, ctypes.byref(across), ctypes.byref(down))
    work = info.work
    return (work.left, work.top, work.right, work.bottom), across.value / 96


if os.name != "nt":
    raise ImportError("joro-voice needs Windows")

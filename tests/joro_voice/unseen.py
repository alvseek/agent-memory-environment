"""Runs a test program on a Windows desktop of its own that nobody sees.

Its windows, its keyboard focus and its messages stay there: nothing appears on the person's screen and
nothing takes their keys. The other side of that: such a desktop has no window in front, so it cannot show
that Windows hands the keyboard from one app to another. Only box_check.py on the real one can.
"""

import ctypes
from ctypes import wintypes
import msvcrt
import os
import subprocess
import sys
import threading

_kernel, _user = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32", use_last_error=True)
_user.CreateDesktopW.restype = wintypes.HANDLE
_user.CreateDesktopW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
_user.CloseDesktop.argtypes = [wintypes.HANDLE]
_user.GetThreadDesktop.restype = wintypes.HANDLE
_user.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
for _name in ("WaitForSingleObject", "TerminateProcess", "CloseHandle", "GetExitCodeProcess"):
    getattr(_kernel, _name).argtypes = [wintypes.HANDLE] + {"WaitForSingleObject": [wintypes.DWORD], "TerminateProcess": [wintypes.UINT],
                                                            "GetExitCodeProcess": [ctypes.c_void_p]}.get(_name, [])


class _Startup(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("reserved", wintypes.LPWSTR), ("desktop", wintypes.LPWSTR), ("title", wintypes.LPWSTR), ("place", wintypes.DWORD * 7),
                ("flags", wintypes.DWORD), ("show", wintypes.WORD), ("more", wintypes.WORD), ("more_data", ctypes.c_void_p),
                ("input", wintypes.HANDLE), ("output", wintypes.HANDLE), ("error", wintypes.HANDLE)]


class _Process(ctypes.Structure):
    _fields_ = [("process", wintypes.HANDLE), ("thread", wintypes.HANDLE), ("id", wintypes.DWORD), ("thread_id", wintypes.DWORD)]


def name_of_desktop():
    """The desktop of the calling thread."""
    found = ctypes.create_unicode_buffer(256)
    _user.GetUserObjectInformationW(_user.GetThreadDesktop(_kernel.GetCurrentThreadId()), 2, found, ctypes.sizeof(found), None)
    return found.value


def check():
    """Every program that plays with keys or focus calls this first."""
    if not name_of_desktop().startswith("joro-unseen"):
        raise RuntimeError("this test would run on the person's own desktop")


def run(arguments, output, environment=os.environ, seconds=40):
    """Runs Python with these arguments there, its output in this file, and answers its exit code."""
    name = f"joro-unseen-{os.getpid()}-{threading.get_ident()}"
    desktop = _user.CreateDesktopW(name, None, None, 0, 0x10000000, None)
    if not desktop:
        raise ctypes.WinError(ctypes.get_last_error())
    made = _Process()
    try:
        with open(output, "wb") as file, open(os.devnull, "rb") as nothing:
            for each in (file, nothing):
                os.set_inheritable(each.fileno(), True)
                os.set_handle_inheritable(msvcrt.get_osfhandle(each.fileno()), True)
            written, read = (msvcrt.get_osfhandle(each.fileno()) for each in (file, nothing))
            startup = _Startup(size=ctypes.sizeof(_Startup), desktop=name, flags=0x100, input=read, output=written, error=written)
            command = ctypes.create_unicode_buffer(subprocess.list2cmdline([sys.executable, "-B", *map(str, arguments)]))
            variables = ctypes.create_unicode_buffer("".join(f"{key}={value}\0" for key, value in sorted(environment.items(), key=lambda each: each[0].upper())) + "\0")
            # CREATE_UNICODE_ENVIRONMENT, CREATE_NO_WINDOW
            if not _kernel.CreateProcessW(sys.executable, command, None, None, True, 0x400 | 0x08000000, variables, None, ctypes.byref(startup), ctypes.byref(made)):
                raise ctypes.WinError(ctypes.get_last_error())
        if _kernel.WaitForSingleObject(made.process, int(seconds * 1000)):
            _kernel.TerminateProcess(made.process, 99)
            _kernel.WaitForSingleObject(made.process, 5000)
        code = wintypes.DWORD()
        _kernel.GetExitCodeProcess(made.process, ctypes.byref(code))
        return code.value
    finally:
        for handle in (made.thread, made.process):
            if handle:
                _kernel.CloseHandle(handle)
        _user.CloseDesktop(desktop)

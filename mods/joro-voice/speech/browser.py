"""The window of the talk page: one of its own in the person's browser, brought forward when it is there already."""

import os
from pathlib import Path
import subprocess
import webbrowser
import winreg

import windows

ENDING = " · Joro"           # of the page's title, and so of its window's
_OWN_WINDOW = {"chrome.exe", "msedge.exe", "brave.exe", "vivaldi.exe"}     # they know --app
_CHOICE = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"
_EDGE = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"


def _value(root, key, name=""):
    try:
        with winreg.OpenKey(root, key) as opened:
            return str(winreg.QueryValueEx(opened, name)[0])
    except OSError:
        return ""


def program():
    """The browser that he uses, if it can show a window without tabs, or else Edge, which every Windows has."""
    chosen = _value(winreg.HKEY_CURRENT_USER, _CHOICE, "ProgId")
    command = _value(winreg.HKEY_CLASSES_ROOT, rf"{chosen}\shell\open\command") if chosen else ""
    path = command.split('"')[1] if command.startswith('"') and command.count('"') > 1 else command.partition(" ")[0]
    if Path(path).name.lower() not in _OWN_WINDOW:
        path = _value(winreg.HKEY_LOCAL_MACHINE, _EDGE).strip('"')
    return path if path and Path(path).is_file() else ""


def clean(environment):
    """Without what the VS Code extension left in ours, which changes how other programs start."""
    return {name: value for name, value in environment.items() if not name.upper().startswith(("ELECTRON_", "VSCODE_", "CLAUDE", "NODE_OPTIONS"))}


def raise_window():
    """Whether the page has a window of its own, which is in front then."""
    window = windows.titled(ENDING)
    if window:
        windows.show_in_front(window)
    return bool(window)


def open_window(address):
    windows.let_another_come_forward()
    browser = program()
    if browser:
        subprocess.Popen([browser, f"--app={address}"], env=clean(os.environ), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    elif not webbrowser.open(address):
        raise OSError("no browser was found")


def open_file(path):
    """A page that another program wrote, with what Windows uses for it."""
    windows.let_another_come_forward()
    os.startfile(os.path.normpath(path))

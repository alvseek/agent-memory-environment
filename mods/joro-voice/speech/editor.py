"""Opens the conversation for reading: a web page in the browser, anything else in VS Code when it is there."""

import os
import subprocess

import windows


def command_for(program, path, environment):
    """The call, and an environment without what the extension left in ours: with ELECTRON_RUN_AS_NODE,
    for one, VS Code would start as a mere script engine.
    """
    return [program, "--reuse-window", path], {
        name: value for name, value in environment.items()
        if not name.upper().startswith(("ELECTRON_", "VSCODE_", "CLAUDE", "NODE_OPTIONS"))}


def open_file(program, path):
    """`program` is VS Code's own, which would show the source of a web page. Without it, and for those, Windows chooses."""
    path = os.path.normpath(path)
    windows.let_another_come_forward()
    if not program or path.lower().endswith((".html", ".htm")):
        os.startfile(path)
        return
    command, environment = command_for(program, path, os.environ)
    subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.CREATE_NO_WINDOW)


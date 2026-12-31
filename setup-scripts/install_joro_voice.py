"""Install, check or remove joro-voice, Joro's Claude Code mod for talking to a conversation.

    python setup-scripts/install_joro_voice.py [install | status | uninstall]

It copies the mod to the install folder and changes one Claude setting, after a backup:

  env.CLAUDE_CODE_PLUGIN_DIRS   the mod's folder is added to the list

Beside the mod it writes, once, two files that belong to the person: mod/config.json, the
settings, and words.txt, the names to recognize. Uninstall also removes the pages that joro-voice
wrote for reading and its short log of why each listening ended. The speech engine is not part of this; it is
built by setup-scripts/build_voice_engine.ps1, and uninstall leaves it where it is.

It uses the Python that runs it, from then on.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install_joro_context import Installer as ContextInstaller  # noqa: E402
from install_joro_context import PLUGIN_DIRS, as_json, digest, read, replace, same_folder, with_mod  # noqa: E402

SOURCE = Path(__file__).resolve().parents[1] / "mods/joro-voice"
FILES = (".claude-plugin/plugin.json", "hooks/hooks.json", "hooks/reading.ts", "hooks/register.ts", "hooks/talk.ts", "README.md",
         *(f"speech/{name}.py" for name in ("agents", "bar", "box", "bridge", "cache", "chime", "connectors", "editor", "engine", "gesture", "journal", "listen", "panel", "progress", "settings", "sound", "talk_key", "talks", "voice", "windows", "words", "workers")))
ENGINE_FILES = ("whisper-server.exe", "whisper.dll", "ggml.dll", "ggml-base.dll", "ggml-cpu.dll", "ggml-vulkan.dll", "ggml-medium.en-q5_0.bin")


def windowless(python):
    """The interpreter that opens no console window, when there is one beside this."""
    beside = Path(python).with_name("pythonw.exe")
    return str(beside if beside.exists() else python)


def vs_code():
    """VS Code's own program, or "" when it is not found."""
    command = shutil.which("code")
    places = [Path(command).resolve().parents[1] / "Code.exe"] if command else []
    places += [Path(os.environ[name]) / "Programs/Microsoft VS Code/Code.exe" if name == "LOCALAPPDATA" else
               Path(os.environ[name]) / "Microsoft VS Code/Code.exe" for name in ("LOCALAPPDATA", "ProgramFiles") if name in os.environ]
    return next((str(place) for place in places if place.exists()), "")


# He adds this to VS Code's own settings, a file with comments that this installer does not touch.
PREVIEW = '"workbench.editorAssociations": { "joro-talk-*.md": "vscode.markdown.preview.editor" }'


def usual_settings(python):
    return {"python": windowless(python), "editor": vs_code(), "talk_key": "capslock", "bridge_url": "http://127.0.0.1:8110", "monitor": "primary",
            "idle_seconds": 12, "reply_seconds": 60, "tap_seconds": 0.35, "tap_silence_seconds": 0}


def without_old_silence(config):
    """Until 2026-12-30 every installation got silence_seconds: 10, which ended a listening after a tap. Now a pause ends
    nothing. Another number than that 10 was his own wish, and goes on under the new name."""
    if "silence_seconds" not in config:
        return config
    wanted = {name: value for name, value in config.items() if name != "silence_seconds"}
    wanted.setdefault("tap_silence_seconds", 0 if config["silence_seconds"] == 10 else config["silence_seconds"])
    return wanted


class Installer(ContextInstaller):
    """Settings, backup and manifest are handled as for joro-context."""

    def __init__(self, settings, folder, python=sys.executable):
        super().__init__(settings, folder)
        self.config, self.words, self.python = self.mod / "config.json", self.folder / "words.txt", python

    def _check_python(self):
        if sys.version_info < (3, 12):
            raise RuntimeError("joro-voice needs Python 3.12 or newer; nothing was installed")

    def install(self):
        self._check_python()
        before, value = self.load()
        previous = self.installed() or {}
        files = {}
        for name in FILES:
            data, target = (SOURCE / name).read_bytes(), self.mod / name
            if target.exists() and target.read_bytes() != data and digest(target.read_bytes()) != previous.get("files", {}).get(name):
                raise RuntimeError(f"{target} was changed by someone else; nothing was installed")
            files[name] = data
        written = previous.get("written", {})
        config = json.loads(self.config.read_text(encoding="utf-8-sig")) if self.config.exists() else usual_settings(self.python)
        if not self.config.exists() or not Path(str(config.get("python"))).exists() or "editor" not in config or "silence_seconds" in config:
            config = without_old_silence(config)
            if not Path(str(config.get("python"))).exists():
                config["python"] = windowless(self.python)
            config.setdefault("editor", vs_code())
            is_ours = not self.config.exists() or written.get("mod/config.json") == digest(self.config.read_bytes())
            replace(self.config, as_json(config))
            if is_ours:
                written["mod/config.json"] = digest(as_json(config))
        if not self.words.exists():
            replace(self.words, (SOURCE / "words.txt").read_bytes())
            written["words.txt"] = digest(self.words.read_bytes())
        for name, data in files.items():
            # What is the same is not written again: a conversation may be using it.
            if not (self.mod / name).exists() or (self.mod / name).read_bytes() != data:
                replace(self.mod / name, data)
        for name in set(previous.get("files", {})) - set(files):  # a file that this version no longer has
            self._remove(self.mod / name, previous["files"][name])
        replace(self.manifest, as_json({"files": {name: digest(data) for name, data in files.items()}, "written": written}))
        updated = json.loads(json.dumps(value))
        with_mod(updated, str(self.mod), True)
        if updated != value:
            self.save(before, updated)
        return {"installed": str(self.mod), "settings_changed": updated != value, "settings": str(self.config), "names": str(self.words),
                "for_the_preview_add_to_vs_code_settings": PREVIEW,
                "engine_missing": self._engine_missing()}

    def _engine_missing(self):
        config = json.loads(self.config.read_text(encoding="utf-8-sig")) if self.config.exists() else {}
        folder = Path(config.get("engine_folder", self.folder / "engine"))
        *programs, usual_model = ENGINE_FILES
        return [name for name in (*programs, config.get("engine_model", usual_model)) if not (folder / name).exists()]

    def status(self):
        _, value = self.load()
        previous = self.installed()
        entries = (read(value, ("env", PLUGIN_DIRS)) or "").split(os.pathsep)
        missing = [name for name in FILES if not (self.mod / name).exists()]
        config = json.loads(self.config.read_text(encoding="utf-8-sig")) if self.config.exists() else None
        report = {
            "installed": previous is not None and not missing,
            "mod_loaded_by_claude": any(entry.strip() and same_folder(entry, str(self.mod)) for entry in entries),
            "missing_files": missing,
            "older_than_source": previous is not None and any(
                previous["files"].get(name) != digest((SOURCE / name).read_bytes()) for name in FILES),
            "python_found": config is not None and Path(str(config.get("python"))).exists(),
            "engine_missing": self._engine_missing(),
            "settings": config,
        }
        report["ok"] = report["installed"] and report["mod_loaded_by_claude"] and report["python_found"] and not report["engine_missing"]
        return report

    @staticmethod
    def _remove(path, expected):
        """Removes a file of ours. False when someone changed it since."""
        if not path.exists():
            return True
        if digest(path.read_bytes()) != expected:
            return False
        path.unlink()
        return True

    def uninstall(self):
        previous = self.installed()
        if previous is None:
            return {"uninstalled": False, "reason": "joro-voice is not installed"}
        before, value = self.load()
        updated = json.loads(json.dumps(value))
        with_mod(updated, str(self.mod), False)
        if updated != value:
            self.save(before, updated)
        ours = {**{f"mod/{name}": expected for name, expected in previous["files"].items()}, **previous["written"]}
        preserved = [str(self.folder / name) for name, expected in ours.items() if not self._remove(self.folder / name, expected)]
        pages = self.folder / "reading"
        for page in pages.glob("joro-talk-*.md"):  # copies of what is in the conversations
            page.unlink()
        if pages.exists() and not any(pages.iterdir()):
            pages.rmdir()
        (self.folder / "listening.log").unlink(missing_ok=True)  # why each listening ended; no words
        for folder in sorted((path for path in [self.mod, *self.mod.rglob("*")] if path.is_dir()), reverse=True):
            if folder.name == "__pycache__":  # Python's own, made from our files
                for path in folder.iterdir():
                    path.unlink()
            if not any(folder.iterdir()):
                folder.rmdir()
        self.manifest.unlink()
        return {"uninstalled": True, "changed_files_kept": preserved, "backups": str(self.folder / "backups"),
                "engine_kept": str(self.folder / "engine") if (self.folder / "engine").exists() else None}


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", default="install", choices=("install", "status", "uninstall"))
    parser.add_argument("--settings", default=Path.home() / ".claude/settings.json", help="Claude's user settings file")
    parser.add_argument("--folder", default=Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Joro/voice",
                        help="where the mod is installed")
    options = parser.parse_args(arguments)
    report = getattr(Installer(options.settings, options.folder), options.action)()
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())

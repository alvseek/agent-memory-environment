"""Install, check or remove joro-context, Joro's Claude Code mod for long conversations.

    python setup-scripts/install_joro_context.py [install | status | uninstall]

It copies the mod to the install folder and changes only these Claude settings,
all in one write, after a backup:

  env.CLAUDE_CODE_PLUGIN_DIRS          the mod's folder is added to the list
  env.DISABLE_AUTO_COMPACT             removed
  autoCompactEnabled                   true
  env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE  85, the level of the backstop
  env.CLAUDE_CODE_AUTO_COMPACT_WINDOW  1000000, so that 85 means 85% of the model's own window
  hooks.PreCompact                     the guard: no automatic compaction without the mod

Uninstall puts back what was there before, except where someone changed it since.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import uuid

SOURCE = Path(__file__).resolve().parents[1] / "mods/joro-context"
FILES = (".claude-plugin/plugin.json", "hooks/hooks.json", "hooks/allow.ts", "hooks/register.ts", "hooks/rule.ts",
         "hooks/sources.ts", "hooks/words.ts", "guard/precompact.json", "guard/refuse.sh", "README.md")
LIMITS = {"trim_at_percent": 70, "keep_percent": 50}
PLUGIN_DIRS = "CLAUDE_CODE_PLUGIN_DIRS"
# Settings with one value: where, and what it becomes. None removes it.
VALUES = {
    ("env", "DISABLE_AUTO_COMPACT"): None,
    ("env", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"): "85",
    ("env", "CLAUDE_CODE_AUTO_COMPACT_WINDOW"): "1000000",
    ("autoCompactEnabled",): True,
}
BACKSTOP_KEYS = {path[-1] for path in VALUES}
# What an installation wrote before its manifest said so, where that differs from today.
WRITTEN_BEFORE = {("env", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"): "90"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def as_json(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def read(settings, path):
    """The value at a path, or None when it is not set."""
    for key in path:
        if not isinstance(settings, dict) or key not in settings:
            return None
        settings = settings[key]
    return settings


def write(settings, path, value):
    """Set a value, or remove it when None, with any group that this leaves empty."""
    if len(path) == 1:
        settings.pop(path[0], None) if value is None else settings.__setitem__(path[0], value)
        return
    group = settings.setdefault(path[0], {})
    write(group, path[1:], value)
    if not group:
        del settings[path[0]]


def same_folder(one, other):
    return os.path.normcase(os.path.normpath(one.strip())) == os.path.normcase(os.path.normpath(other))


def with_mod(settings, folder, wanted):
    """Add the mod's folder to the plugin-folder list or take it out; other entries stay as they are."""
    current = read(settings, ("env", PLUGIN_DIRS)) or ""
    present = [entry for entry in current.split(os.pathsep) if entry.strip()]
    if wanted and any(same_folder(entry, folder) for entry in present):
        return
    entries = [entry for entry in present if not same_folder(entry, folder)] + ([folder] if wanted else [])
    if entries != present:
        write(settings, ("env", PLUGIN_DIRS), os.pathsep.join(entries) or None)


def with_guard(settings, guard, wanted):
    groups = read(settings, ("hooks", "PreCompact")) or []
    if wanted and guard in groups:
        return
    kept = [group for group in groups if group != guard]
    if kept != groups or wanted:
        write(settings, ("hooks", "PreCompact"), ([guard, *kept] if wanted else kept) or None)


def guard_for(mod):
    """The guard, which finds its script in the mod's folder. Without the script it still refuses."""
    guard = json.loads((SOURCE / "guard/precompact.json").read_text(encoding="utf-8"))
    place = Path(mod).as_posix().replace("'", "'\\''")  # it stands in single quotes there
    for hook in guard["hooks"]:
        hook["command"] = hook["command"].replace("MOD_FOLDER", place)
    return guard


class Installer:
    def __init__(self, settings, folder):
        self.settings = Path(settings)
        self.folder = Path(folder)
        self.mod = self.folder / "mod"
        self.manifest = self.folder / "manifest.json"

    def load(self):
        before = self.settings.read_bytes() if self.settings.exists() else None
        value = json.loads(before.decode("utf-8-sig")) if before is not None else {}
        if not isinstance(value, dict) or not all(isinstance(value.get(key, {}), dict) for key in ("env", "hooks")):
            raise ValueError(f"{self.settings} is not a settings file this installer understands; nothing was changed")
        return before, value

    def save(self, before, value):
        """Write the settings once, unless someone else wrote them meanwhile."""
        if before is not None:
            replace(self.folder / "backups" / f"claude-settings-{uuid.uuid4().hex}.json", before)
        if (self.settings.read_bytes() if self.settings.exists() else None) != before:
            raise RuntimeError(f"{self.settings} changed while this ran; nothing was written to it. Run it again.")
        replace(self.settings, as_json(value))

    def installed(self):
        return json.loads(self.manifest.read_text(encoding="utf-8")) if self.manifest.exists() else None

    def install(self):
        before, value = self.load()
        previous = self.installed()
        guard = guard_for(self.mod)
        # The first install knows what was there before; a repeat must not forget it.
        original = previous["original"] if previous else [[list(path), read(value, path)] for path in VALUES]
        files = {}
        for name in FILES:
            data, target = (SOURCE / name).read_bytes(), self.mod / name
            if target.exists() and target.read_bytes() != data and \
                    digest(target.read_bytes()) != (previous or {}).get("files", {}).get(name):
                raise RuntimeError(f"{target} was changed by someone else; nothing was installed")
            files[name] = data
        for name, data in files.items():
            replace(self.mod / name, data)
        config = self.mod / "config.json"  # the limits belong to the person: written once, then left alone
        if not config.exists():
            replace(config, as_json(LIMITS))
        replace(self.manifest, as_json({"files": {name: digest(data) for name, data in files.items()},
                                        "guard": guard, "original": original,
                                        "written": [[list(path), wanted] for path, wanted in VALUES.items()]}))
        updated = json.loads(json.dumps(value))
        if previous:
            with_guard(updated, previous["guard"], previous["guard"] == guard)
        with_guard(updated, guard, True)
        for path, wanted in VALUES.items():
            write(updated, path, wanted)
        with_mod(updated, str(self.mod), True)
        if updated != value:
            self.save(before, updated)
        return {"installed": str(self.mod), "settings_changed": updated != value, "limits": str(config)}

    def status(self):
        _, value = self.load()
        previous = self.installed()
        entries = (read(value, ("env", PLUGIN_DIRS)) or "").split(os.pathsep)
        missing = [name for name in FILES if not (self.mod / name).exists()]
        report = {
            "installed": previous is not None and not missing,
            "mod_loaded_by_claude": any(entry.strip() and same_folder(entry, str(self.mod)) for entry in entries),
            "guard_present": previous is not None and previous["guard"] in (read(value, ("hooks", "PreCompact")) or []),
            "settings": {".".join(path): read(value, path) == wanted for path, wanted in VALUES.items()},
            "missing_files": missing,
            "older_than_source": previous is not None and any(
                previous["files"].get(name) != digest((SOURCE / name).read_bytes()) for name in FILES),
            "limits": json.loads((self.mod / "config.json").read_text(encoding="utf-8"))
            if (self.mod / "config.json").exists() else None,
            "set_in_this_environment": sorted(key for key in BACKSTOP_KEYS if key in os.environ),
        }
        report["ok"] = report["installed"] and report["mod_loaded_by_claude"] and report["guard_present"] and \
            all(report["settings"].values())
        return report

    def uninstall(self):
        previous = self.installed()
        if previous is None:
            return {"uninstalled": False, "reason": "joro-context is not installed"}
        before, value = self.load()
        updated = json.loads(json.dumps(value))
        with_mod(updated, str(self.mod), False)
        # An older installation may have written other values than this version would.
        written = {tuple(path): wanted for path, wanted in previous["written"]} if "written" in previous \
            else {**VALUES, **WRITTEN_BEFORE}
        kept = []
        for path, original in previous["original"]:
            if read(updated, path) == written.get(tuple(path)):
                write(updated, path, original)
            else:
                kept.append(".".join(path))
        with_guard(updated, previous["guard"], False)
        if updated != value:
            self.save(before, updated)
        preserved = []
        for name, expected in {**previous["files"], "config.json": digest(as_json(LIMITS))}.items():
            path = self.mod / name
            if not path.exists():
                continue
            if digest(path.read_bytes()) == expected:
                path.unlink()
            else:
                preserved.append(str(path))
        for folder in sorted((p for p in self.mod.rglob("*") if p.is_dir()), reverse=True):
            if not any(folder.iterdir()):
                folder.rmdir()
        if self.mod.exists() and not any(self.mod.iterdir()):
            self.mod.rmdir()
        self.manifest.unlink()
        return {"uninstalled": True, "settings_changed_by_someone_else_and_kept": kept, "changed_files_kept": preserved,
                "backups": str(self.folder / "backups")}


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", default="install", choices=("install", "status", "uninstall"))
    parser.add_argument("--settings", default=Path.home() / ".claude/settings.json", help="Claude's user settings file")
    parser.add_argument("--folder", default=Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Joro/context",
                        help="where the mod is installed")
    options = parser.parse_args(arguments)
    report = getattr(Installer(options.settings, options.folder), options.action)()
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())

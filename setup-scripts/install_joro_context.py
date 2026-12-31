"""Install, check or remove joro-context, Joro's Claude Code mod for long conversations.

    python setup-scripts/install_joro_context.py [install | status | uninstall]
    python setup-scripts/install_joro_context.py --trim-at 60 --keep 30

It copies the mod to the install folder and changes only these Claude settings,
all in one write, after a backup:

  env.CLAUDE_CODE_PLUGIN_DIRS          the mod's folder is added to the list
  env.DISABLE_AUTO_COMPACT             removed
  autoCompactEnabled                   true
  env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE  60, the size at which a conversation is trimmed
  env.CLAUDE_CODE_AUTO_COMPACT_WINDOW  1000000, so that the level is a part of the model's own window
  hooks.PreCompact                     the guard: no automatic compaction without the mod

--trim-at sets that level, and --keep what a trim leaves, in config.json. Both are
the person's own once installed: an update without them keeps both. An older
version held it as trim_at_percent in config.json, beside a second, higher level
in the settings; an update moves a changed one to the settings and removes it there.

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
FILES = (".claude-plugin/plugin.json", "hooks/hooks.json", "hooks/allow.ts", "hooks/register.ts", "hooks/renew.ts", "hooks/rule.ts",
         "hooks/sources.ts", "hooks/words.ts", "guard/precompact.json", "guard/refuse.sh", "README.md")
LIMITS = {"keep_percent": 30}  # as KEEP in hooks/rule.ts
PLUGIN_DIRS = "CLAUDE_CODE_PLUGIN_DIRS"
# Settings with one value: where, and what it becomes. None removes it.
VALUES = {
    ("env", "DISABLE_AUTO_COMPACT"): None,
    ("env", "CLAUDE_CODE_AUTO_COMPACT_WINDOW"): "1000000",
    ("autoCompactEnabled",): True,
}
# The size at which a conversation is trimmed. Claude reads it, and nothing else holds it.
LEVEL, USUAL_LEVEL = ("env", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"), "60"
KEYS = {path[-1] for path in (*VALUES, LEVEL)}
# Older versions: what config.json named the level, the usual values there, and what stood
# in the settings before the manifest said what was written.
OLD_NAME, OLD_USUAL, OLD_KEEP, OLD_WRITTEN = "trim_at_percent", 70, 50, "90"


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


def as_percent(value):
    """The number in a setting, or None when it is no percentage."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if 0 < number < 100 else None


def written_by(manifest):
    """The values that an installation wrote."""
    if "written" in manifest:
        return {tuple(path): wanted for path, wanted in manifest["written"]}
    return {**VALUES, LEVEL: OLD_WRITTEN}


def limits_for(settings, manifest, config, trim_at=None, keep=None):
    """The level and the config.json that an installation leaves: what is asked for now, else the person's own, else the usual."""
    config = dict(config if config is not None else LIMITS)
    old, current = as_percent(config.pop(OLD_NAME, None)), read(settings, LEVEL)
    if old == OLD_USUAL and config.get("keep_percent", OLD_KEEP) == OLD_KEEP:  # nobody chose these
        old = None
        config.update(LIMITS)
    is_theirs = manifest is not None and current is not None and \
        (manifest.get("one_level", False) or current != written_by(manifest).get(LEVEL))
    level = f"{trim_at:g}" if trim_at is not None else f"{old:g}" if old is not None else current if is_theirs else USUAL_LEVEL
    if keep is not None:
        config["keep_percent"] = int(keep) if keep == int(keep) else keep
    if not is_useful(level, config):
        raise ValueError(f"a trim at {level}% that keeps {config.get('keep_percent')}% cannot work; nothing was changed. "
                         "Name both with --trim-at and --keep.")
    return level, config


def is_useful(level, config):
    level, keep = as_percent(level), as_percent((config or {}).get("keep_percent", LIMITS["keep_percent"]))
    return level is not None and keep is not None and level > keep


class Installer:
    def __init__(self, settings, folder):
        self.settings = Path(settings)
        self.folder = Path(folder)
        self.mod = self.folder / "mod"
        self.manifest = self.folder / "manifest.json"
        self.config = self.mod / "config.json"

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

    def limits(self):
        return json.loads(self.config.read_text(encoding="utf-8-sig")) if self.config.exists() else None

    def install(self, trim_at=None, keep=None):
        before, value = self.load()
        previous, limits = self.installed(), self.limits()
        (level, config), current = limits_for(value, previous, limits, trim_at, keep), read(value, LEVEL)
        # A level that the person set is not one that this wrote, so uninstall leaves it alone.
        written = written_by(previous).get(LEVEL) if previous and trim_at is None and level == current else level
        guard = guard_for(self.mod)
        # The first install knows what was there before; a repeat must not forget it.
        original = previous["original"] if previous else [[list(path), read(value, path)] for path in (*VALUES, LEVEL)]
        files = {}
        for name in FILES:
            data, target = (SOURCE / name).read_bytes(), self.mod / name
            if target.exists() and target.read_bytes() != data and \
                    digest(target.read_bytes()) != (previous or {}).get("files", {}).get(name):
                raise RuntimeError(f"{target} was changed by someone else; nothing was installed")
            files[name] = data
        earlier = {path: path.read_bytes() if path.exists() else None for path in (*(self.mod / name for name in files), self.manifest)}
        for name, data in files.items():
            replace(self.mod / name, data)
        replace(self.manifest, as_json({"files": {name: digest(data) for name, data in files.items()},
                                        "guard": guard, "original": original, "one_level": True,
                                        "written": [[list(path), wanted] for path, wanted in {**VALUES, LEVEL: written}.items()]}))
        updated = json.loads(json.dumps(value))
        if previous:
            with_guard(updated, previous["guard"], previous["guard"] == guard)
        with_guard(updated, guard, True)
        for path, wanted in {**VALUES, LEVEL: level}.items():
            write(updated, path, wanted)
        with_mod(updated, str(self.mod), True)
        if updated != value:
            try:
                self.save(before, updated)
            except Exception:  # the next run must find what this one found
                for path, data in earlier.items():
                    path.unlink() if data is None else replace(path, data)
                raise
        if config != limits:
            replace(self.config, as_json(config))
        return {"installed": str(self.mod), "settings_changed": updated != value, "trims_at_percent": level, "limits": config}

    def status(self):
        _, value = self.load()
        previous = self.installed()
        entries = (read(value, ("env", PLUGIN_DIRS)) or "").split(os.pathsep)
        missing = [name for name in FILES if not (self.mod / name).exists()]
        level, limits = as_percent(read(value, LEVEL)), self.limits()
        report = {
            "installed": previous is not None and not missing,
            "mod_loaded_by_claude": any(entry.strip() and same_folder(entry, str(self.mod)) for entry in entries),
            "guard_present": previous is not None and previous["guard"] in (read(value, ("hooks", "PreCompact")) or []),
            "settings": {".".join(path): read(value, path) == wanted for path, wanted in VALUES.items()},
            "trims_at_percent": level,
            "missing_files": missing,
            "older_than_source": previous is not None and any(
                previous["files"].get(name) != digest((SOURCE / name).read_bytes()) for name in FILES),
            "limits": limits,
            "set_in_this_environment": sorted(key for key in KEYS if key in os.environ),
        }
        report["ok"] = report["installed"] and report["mod_loaded_by_claude"] and report["guard_present"] and \
            all(report["settings"].values()) and \
            is_useful(level, limits)
        return report

    def uninstall(self):
        previous = self.installed()
        if previous is None:
            return {"uninstalled": False, "reason": "joro-context is not installed"}
        before, value = self.load()
        updated = json.loads(json.dumps(value))
        with_mod(updated, str(self.mod), False)
        written = written_by(previous)  # an older installation may have written other values than this version would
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
        if self.config.exists() and self.limits() in (LIMITS, {OLD_NAME: OLD_USUAL, "keep_percent": OLD_KEEP}):
            self.config.unlink()  # nobody changed it
        elif self.config.exists():
            preserved.append(str(self.config))
        for name, expected in previous["files"].items():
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
    parser.add_argument("--trim-at", type=float, help="with install: the size at which a conversation is trimmed, in percent")
    parser.add_argument("--keep", type=float, help="with install: what a trim leaves, in percent")
    options = parser.parse_args(arguments)
    limits = {name: each for name, each in (("trim_at", options.trim_at), ("keep", options.keep)) if each is not None}
    if limits and options.action != "install":
        parser.error("--trim-at and --keep belong to install")
    report = getattr(Installer(options.settings, options.folder), options.action)(**limits)
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())

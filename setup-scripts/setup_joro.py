"""Set up a Windows PC for Claude Code with Joro, Einherjar, Munnin and Hermod, or update it.

    python setup-scripts/setup_joro.py                  set up or update
    python setup-scripts/setup_joro.py status           only look, change nothing

install.ps1 of a release starts this, so that one line in PowerShell does it all. Each step looks first
and changes only what is missing or old, so running it again is safe and is also how to update.
A step that fails does not stop the others; the end says what is left.

  --voice yes|no      Joro's voice, without the question. Where it is installed it is always updated.
  --keep-permissions  do not make bypass permissions the default
  --no-sign-in        open no sign-ins, and install no always-on instructions, which need them
  --no-start          do not start keep-awake, or add it to the programs that start with Windows

Claude's model and all other settings stay as they are.
"""

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import install_joro_context  # noqa: E402
import install_joro_voice  # noqa: E402
from install_joro_context import as_json, read, replace, write  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent
AWAKE = SCRIPTS.parent / "joro-awake"
SERVERS = {name: f"https://{name}.lok.quest/mcp" for name in ("munnin", "hermod", "einherjar")}
CLIENT = "https://einherjar.lok.quest/v1/resources/cli"
# The engine changes far less often than Joro, so it has a release of its own.
ENGINE = {"url": "https://github.com/alvseek/agent-memory-environment/releases/download/voice-engine-1.9.6/joro-voice-engine-1.9.6.zip",
          "sha256": "14916c088052680e2ed70e8102eafd1db5d953cd868165bbebffb2b65249a6cf"}
MODEL = {"url": "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-medium.en-q5_0.bin",
         "sha256": "76733e26ad8fe1c7a5bf7531a9d41917b2adc0f20f2e4f5531688a8c6cd88eb0"}
MODE = ("permissions", "defaultMode")
READY, CHANGED, LEFT, FAILED = "ready", "done", "LEFT FOR YOU", "FAILED"


class Left(Exception):
    """Something that only the person can do, or that has to wait."""


def run(*command, **options):
    return subprocess.run([str(part) for part in command], text=True, encoding="utf-8", errors="replace", **options)


def checked(*command, **options):
    """Runs a program and returns what it said; an error carries the end of what went wrong."""
    done = run(*command, capture_output=True, stdin=subprocess.DEVNULL, **options)
    if done.returncode:
        said = (done.stderr.strip() or done.stdout.strip() or "it said nothing").splitlines()[-6:]
        raise RuntimeError(f"{Path(str(command[0])).name} ended with code {done.returncode}: " + "\n    ".join(said))
    return done.stdout


def powershell(script, **options):
    return run("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script, **options)


def find(program, *places):
    """A program on PATH, or where its installer puts it: a new PATH reaches only new windows."""
    beside = [Path(place) / f"{program}.exe" for place in places]
    return shutil.which(program) or next((str(path) for path in beside if path.exists()), None)


def download(url, sha256, target, opener=urllib.request.urlopen):
    """Puts a file in place only when it is the expected one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part, found = target.with_name(target.name + ".part"), hashlib.sha256()
    try:
        with opener(url, timeout=60) as answer, part.open("wb") as file:
            size, got, shown = int(answer.headers.get("Content-Length") or 0), 0, 0
            while data := answer.read(1 << 20):
                file.write(data)
                found.update(data)
                got += len(data)
                if size > 50 << 20 and got * 10 // size > shown:
                    shown = got * 10 // size
                    print(f"    {target.name}: {shown * 10}%", flush=True)
        if found.hexdigest() != sha256.lower():
            raise RuntimeError(f"{url} is not the expected file; it was not used")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


class Setup:
    def __init__(self, options, home=None, local=None):
        self.options = options
        self.home = Path(home or Path.home())
        self.joro = Path(local or os.environ["LOCALAPPDATA"]) / "Joro"
        self.settings = self.home / ".claude/settings.json"
        self.programs = self.home / ".local/bin"
        self.voice_wanted = None
        self.changes = options.action == "setup"

    # ---- what the steps share

    def claude(self):
        found = find("claude", self.programs)
        if not found:
            raise Left("Claude Code is not installed")
        return found

    def uv(self):
        found = find("uv", self.programs)
        if not found:
            raise RuntimeError("uv was not found; start this with install.ps1")
        return found

    def only_look(self, what):
        """In `status` nothing changes: what a step would do is left instead."""
        if not self.changes:
            raise Left(what)

    # ---- the steps

    def git(self):
        """Claude Code runs its hooks, among them the guard of joro-context, in the shell that Git brings."""
        places = [Path(os.environ[name]) / "Git/cmd" for name in ("ProgramFiles", "LOCALAPPDATA") if name in os.environ]
        if find("git", *places):
            return READY, ""
        self.only_look("not installed")
        if not shutil.which("winget"):
            raise Left("install Git from https://git-scm.com/download/win, then run this again")
        run("winget", "install", "--id", "Git.Git", "--exact", "--source", "winget", "--accept-source-agreements", "--accept-package-agreements")
        if not find("git", *places):
            raise Left("Git was not installed; get it from https://git-scm.com/download/win, then run this again")
        return CHANGED, "installed"

    def claude_code(self):
        if find("claude", self.programs):
            return READY, ""
        self.only_look("not installed")
        powershell("irm https://claude.ai/install.ps1 | iex")
        if not find("claude", self.programs):
            raise RuntimeError("the installer of Claude Code did not put it in place")
        return CHANGED, "installed"

    def keep_awake(self):
        folder, version = self.joro / "keep-awake", (AWAKE / "VERSION").read_text(encoding="utf-8").strip()
        manifest = folder / "manifest.json"
        installed = json.loads(manifest.read_text(encoding="utf-8")).get("version") if manifest.exists() else None
        if installed == version:
            return READY, version
        self.only_look(f"{installed or 'not installed'}; this release has {version}")
        checked(sys.executable, AWAKE / "setup-scripts/install_keep_awake.py")
        if installed:
            return CHANGED, f"{installed} -> {version}. The running one is still {installed}; its tray menu has Exit, then start it again"
        if not self.options.no_start:
            helper = folder / "scripts/windows/keep_awake.py"
            checked(sys.executable, helper, "startup-on")
            # It stays open, and would keep a pipe of ours open with it.
            run(sys.executable, helper, "start", check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return CHANGED, version

    def _mod(self, installer):
        status = installer.status()
        if status["installed"] and status["mod_loaded_by_claude"] and not status["older_than_source"] and \
                (status["ok"] or status.get("engine_missing")):
            return READY, ""
        self.only_look("an older version" if status["installed"] else "not installed")
        installer.install()
        return CHANGED, "updated" if status["installed"] else "installed"

    def context(self):
        return self._mod(install_joro_context.Installer(self.settings, self.joro / "context"))

    def _wants_voice(self):
        if (self.joro / "voice/manifest.json").exists():
            return True
        if self.options.voice:
            return self.options.voice == "yes"
        if not self.changes or not sys.stdin or not sys.stdin.isatty():
            return False
        print("\n  Joro's voice lets you talk to Claude with Caps Lock. It needs a microphone, downloads about 560 MB, and knows English only.")
        return input("  Install voice? [y/N] ").strip().lower() in ("y", "yes")

    def voice(self):
        self.voice_wanted = self._wants_voice()
        if not self.voice_wanted:
            return READY, "not wanted; add it with --voice yes"
        folder = self.joro / "voice"
        installer = install_joro_voice.Installer(self.settings, folder)
        missing = installer._engine_missing()
        if missing:
            self.only_look("the speech engine is not complete")
            self._engine(folder, missing)
        state, words = self._mod(installer)
        return (CHANGED if missing else state), words

    def _engine(self, folder, missing):
        config = folder / "mod/config.json"
        if config.exists() and "engine_folder" in json.loads(config.read_text(encoding="utf-8-sig")):
            raise Left(f"the speech engine is in a folder of your own, named in {config}, and these are missing there: {', '.join(missing)}")
        engine, model = folder / "engine", install_joro_voice.ENGINE_FILES[-1]
        if any(name != model for name in missing):
            with tempfile.TemporaryDirectory(prefix="joro-engine-") as temporary:
                archive = Path(temporary) / "engine.zip"
                download(ENGINE["url"], ENGINE["sha256"], archive)
                engine.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(archive) as bundle:
                    bundle.extractall(engine)
        if model in missing:
            download(MODEL["url"], MODEL["sha256"], engine / model)

    def einherjar(self):
        with urllib.request.urlopen(CLIENT, timeout=30) as answer:
            offered = json.load(answer)
        uv = self.uv()
        lines = checked(uv, "tool", "list").splitlines()
        installed = next((line.split()[1].lstrip("v") for line in lines if line.startswith("einherjar ")), None)
        state, words = READY, offered["version"]
        if installed != offered["version"]:
            self.only_look(f"{installed or 'not installed'}; the server has {offered['version']}")
            if installed and (busy := self._uses_client(uv)):
                raise Left(f"{installed} stays, {offered['version']} is there: close these first, then run this again: " + "; ".join(busy))
            wheel = self.joro / "downloads" / Path(offered["filename"]).name
            download(offered["download_url"], offered["sha256"], wheel)
            checked(uv, "tool", "install", "--force", wheel)
            state, words = CHANGED, f"{installed} -> {offered['version']}" if installed else offered["version"]
        if self.voice_wanted and (state == CHANGED or not (self.joro / "voice/connectors/einherjar.json").exists()):
            self.only_look("Joro's voice does not know it yet")
            checked(self._client(), "install", "--harness", "joro-voice")
            state = CHANGED
        return state, words

    def _client(self):
        folder = checked(self.uv(), "tool", "dir", "--bin").strip()
        return Path(folder) / "einherjar.exe"

    def _uses_client(self, uv):
        """Windows cannot replace a program that runs, and the installation would stop halfway."""
        inside = os.path.normcase(str(Path(checked(uv, "tool", "dir").strip()) / "einherjar") + os.sep)
        client, voice = os.path.normcase(str(self._client())), os.path.normcase(str(self.joro / "voice/mod/speech"))
        said = powershell("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                          "ConvertTo-Json -Compress @(Get-CimInstance Win32_Process | Select-Object ProcessId, ExecutablePath, CommandLine)",
                          capture_output=True, check=True).stdout
        found = []
        for each in json.loads(said):
            path, line = os.path.normcase(each["ExecutablePath"] or ""), each["CommandLine"] or ""
            if voice in os.path.normcase(line):
                found.append("Joro's voice (/talk off)")
            elif path == client or path.startswith(inside):
                kind = "an open worker" if "einherjar_cli.keeper" in line else "its tray icon" if "einherjar_cli.tray" in line else "an einherjar command"
                found.append(f"{kind} (process {each['ProcessId']})")
        return sorted(set(found))

    def servers(self):
        place = self.home / ".claude.json"
        known = json.loads(place.read_text(encoding="utf-8-sig")).get("mcpServers", {}) if place.exists() else {}
        other = [f"{name} is {known[name].get('url')} and not {url}" for name, url in SERVERS.items() if name in known and known[name].get("url") != url]
        missing = [name for name in SERVERS if name not in known]
        if missing:
            self.only_look("not connected: " + ", ".join(missing))
            for name in missing:
                checked(self.claude(), "mcp", "add", "--transport", "http", "--scope", "user", name, SERVERS[name])
        if other:
            raise Left("; ".join(other) + ". It was left as it is")
        return (CHANGED, ", ".join(missing)) if missing else (READY, "")

    def permissions(self):
        """Claude then acts without asking. Where a mode was chosen before, it stays."""
        if self.options.keep_permissions:
            return READY, "left as they are"
        installer = install_joro_context.Installer(self.settings, self.joro / "setup")
        before, value = installer.load()
        current = read(value, MODE)
        if current is None:
            self.only_look("bypass permissions is not the default")
            updated = json.loads(json.dumps(value))
            write(updated, MODE, "bypassPermissions")
            installer.save(before, updated)
            return CHANGED, "Claude now acts without asking you first"
        return READY, "bypass permissions" if current == "bypassPermissions" else f"'{current}' was chosen here before, and stays"

    def sign_ins(self):
        if self.options.no_sign_in:
            raise Left("run this again without --no-sign-in")
        claude, opened = self.claude(), []
        if run(claude, "auth", "status", capture_output=True, stdin=subprocess.DEVNULL).returncode:
            self._sign_in("Claude", opened, claude, "auth", "login")
        for name in SERVERS:
            if "Connected" not in checked(claude, "mcp", "get", name):
                self._sign_in(name.capitalize(), opened, claude, "mcp", "login", name)
        client = self._client()
        if run(client, "sessions", capture_output=True, stdin=subprocess.DEVNULL).returncode:
            self._sign_in("Einherjar's own client", opened, client, "login")
        return (CHANGED, ", ".join(opened)) if opened else (READY, "")

    def _sign_in(self, name, opened, *command):
        self.only_look(f"{name} is not signed in")
        print(f"\n  Sign in to {name}; your browser opens.")
        if run(*command).returncode:
            raise Left(f"the sign-in to {name} did not finish; run this again")
        opened.append(name)

    def anchor(self):
        """The always-on instructions. They are the person's own, so only a signed-in Claude can fetch them."""
        file, pointer = self.home / ".munnin/permanent-layer.md", self.home / ".claude/CLAUDE.md"

        def is_there():
            return file.exists() and pointer.exists() and "@~/.munnin/permanent-layer.md" in pointer.read_text(encoding="utf-8-sig").splitlines()

        if is_there():
            return READY, "to renew them, use /hermod:anchor-coding-memory"
        self.only_look("not installed")
        if self.options.no_sign_in:
            raise Left("needs the sign-ins")
        print("\n  Claude installs your always-on instructions; this takes a few minutes.")
        with tempfile.TemporaryDirectory(prefix="joro-anchor-") as folder:
            checked(self.claude(), "-p", "Call Hermod's read_procedure with name anchor-coding-memory and argument claude, and follow it to the end. "
                    "Its installer is at https://hermod.lok.quest/content/coding-anchor-installer. "
                    "Work only in the current folder and on the files that the procedure names.",
                    "--allowedTools", "mcp__munnin,mcp__hermod,Bash,PowerShell,Read,Write", cwd=folder, timeout=900)
        if not is_there():
            raise Left("they were not installed; say /hermod:anchor-coding-memory in Claude")
        return CHANGED, "installed"

    def steps(self):
        return (("Git", self.git), ("Claude Code", self.claude_code), ("Joro keep-awake", self.keep_awake), ("Joro context", self.context),
                ("Joro voice", self.voice), ("Einherjar", self.einherjar), ("Memory servers", self.servers), ("Permissions", self.permissions),
                ("Sign-ins", self.sign_ins), ("Always-on instructions", self.anchor))

    def go(self):
        """Every step once, whatever became of the one before."""
        results = []
        for name, step in self.steps():
            print(f"{name} ...", flush=True)
            try:
                state, words = step()
            except Left as reason:
                state, words = LEFT, str(reason)
            except KeyboardInterrupt:
                state, words = LEFT, "you stopped it"
            except Exception as error:  # one step must not take the others with it
                state, words = FAILED, f"{type(error).__name__}: {error}"
            results.append((name, state, words))
        return results


def report(results):
    print("\n" + "\n".join(f"  {state:<13} {name}{': ' + words if words else ''}" for name, state, words in results))
    is_ready = all(state in (READY, CHANGED) for _, state, _ in results)
    print("\nAll is ready." if is_ready else "\nNot all is ready. Run the same line again after you have done what is left.")
    if any(state == CHANGED for _, state, _ in results):
        print("Start Claude anew, so that it loads what is new. In Claude Desktop, also switch on\n"
              "\"Allow bypass permissions mode\" under Settings > Code, if you want it there.")
    return is_ready


def options_from(arguments):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", default="setup", choices=("setup", "status"))
    parser.add_argument("--voice", choices=("yes", "no"))
    for name in ("--keep-permissions", "--no-sign-in", "--no-start"):
        parser.add_argument(name, action="store_true")
    return parser.parse_args(arguments)


def main(arguments=None):
    options = options_from(arguments)
    if sys.platform != "win32":
        raise SystemExit("Joro runs on Windows only")
    with contextlib.suppress(AttributeError):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    return 0 if report(Setup(options).go()) else 1


if __name__ == "__main__":
    sys.exit(main())

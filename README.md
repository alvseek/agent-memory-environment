# Joro — Agent Environment

Joro sets up the host an agent works on. Its first capability is **Joro Awake**, a small local Windows keep-awake helper for Claude Code and OpenCode, with a status tray icon and bounded diagnostic log — no MCP server or power-plan edits.

Joro Awake is its own MIT-licensed product repository, [alvseek/joro-awake](https://github.com/alvseek/joro-awake), included here as the `joro-awake/` submodule. This repository owns distribution and the rest of the environment; it keeps no second copy of the implementation.

[BRYES](https://github.com/alvseek/BRYES), the computer-use agent that sees and operates a screen, is included the same way as the `BRYES/` submodule.

[joro-context](mods/joro-context/README.md) is a Claude Code mod that lets one conversation go on for days: it trims the oldest part and saves it to Munnin, and keeps the awakening, or renews it after a wrap-up. It lives in this repository, under `mods/`.

[joro-voice](mods/joro-voice/README.md) is a Claude Code mod to talk to a conversation from any app: hold Caps Lock and speak, or tap it, speak and tap again. A small bar shows who has the PC and the latest reply. Speech is recognized on this PC. It also lives under `mods/`.

## Set up a PC

One line in PowerShell sets up a Windows PC for Claude Code, and the same line updates it later:

```powershell
irm https://github.com/alvseek/agent-memory-environment/releases/latest/download/install.ps1 | iex
```

It installs what is missing of Git, uv, Python and Claude Code, then Joro and Einherjar, connects the memory servers Munnin, Hermod and Einherjar, opens the sign-ins that are still needed, and has Claude install the always-on instructions. At the end it lists each part as ready, done, left for you or failed. Running it again changes only what is missing or old.

- **It makes bypass permissions the default:** Claude then acts without asking you first. A mode that you chose before stays, and `--keep-permissions` leaves all as it is. Claude Desktop also needs its own switch, "Allow bypass permissions mode" under Settings > Code.
- **Voice is asked for,** because it needs a microphone and downloads about 560 MB.
- **Joro keep-awake starts, and starts with Windows,** when it is installed for the first time.
- **Claude's model and all other settings stay as they are.**
- **Einherjar is not replaced while a worker is open or voice runs.** The setup says what to close.

With options, for example only to look (all of them stand at the top of [setup_joro.py](setup-scripts/setup_joro.py)):

```powershell
& ([scriptblock]::Create((irm https://github.com/alvseek/agent-memory-environment/releases/latest/download/install.ps1))) status
```

The rest of this page is for working on Joro, or for installing one part of it by hand.

## Get the checkout

```powershell
git clone --recurse-submodules https://github.com/alvseek/agent-memory-environment.git
```

If the submodule is missing in an existing checkout: `git submodule update --init --recursive`.

## Install and use

Requires Windows, Python 3.12+ and the clients you want to integrate. From this checkout:

```powershell
python setup-scripts/install_keep_awake.py
python "$env:LOCALAPPDATA/Joro/keep-awake/scripts/windows/keep_awake.py" start
python "$env:LOCALAPPDATA/Joro/keep-awake/scripts/windows/keep_awake.py" status
python "$env:LOCALAPPDATA/Joro/keep-awake/scripts/windows/keep_awake.py" stop
```

`setup-scripts/install_keep_awake.py` is a forwarding wrapper: the installer and every file it copies come from the `joro-awake/` submodule. Installation copies the helper locally, creates a private `.venv` with pystray and Pillow for the tray, switches on Joro's Claude Code mod (through `CLAUDE_CODE_PLUGIN_DIRS` in `~/.claude/settings.json`, replacing the hooks earlier versions added), installs the OpenCode plugin, and installs a `joro-keep-awake` skill for both clients. The first installation needs internet access to download the tray dependencies. It preserves unrelated Claude settings and hooks and does not edit OpenCode's JSONC configuration. Installation does not start the helper or enable sign-in startup. Claude Code coverage needs a version that loads mods.

Start monitoring before beginning fresh work. Start a new Claude session after installing so the mod loads. OpenCode discovers the global local plugin automatically; existing in-flight jobs are not retroactively discovered by this first version.

Starting Joro also starts its tray indicator. Zzz means monitoring is idle and sleep is allowed; the eye means a native keep-awake request is active; a warning means monitoring stopped, failed, or cannot confidently read activity. Hover for the reason and active client names. An open client window alone does not mean awake. Windows may initially put the icon in the tray overflow.

`stop` stops monitoring but leaves a warning icon. Use the tray's **Exit**, or the `exit` command, to stop monitoring and remove the icon together. If helper shutdown fails, the tray stays visible with a warning. Repeated starts do not create duplicate icons.

To enable launch at future Windows sign-ins, use `startup-on`; this does not start the helper immediately. Use `startup-off` to remove that entry. Manual start/stop remains available either way. After updating, use `exit` followed by `start` to reload both processes. To uninstall, close active clients and run the installed `setup-scripts/install_keep_awake.py` with `--uninstall` from a separate PowerShell window. It refuses while work is active; modified files, backups, runtime state, logs and the private Python environment are preserved rather than deleted broadly.

The full product documentation, limits and third-party notices live in [joro-awake/README.md](joro-awake/README.md).

To install joro-context, which needs only Python and Claude Code, see [its README](mods/joro-context/README.md#install). joro-voice also needs its speech engine built once; see [its README](mods/joro-voice/README.md#install).

## How it works

| Piece | Job |
|---|---|
| [Windows helper](joro-awake/scripts/windows/keep_awake.py) | Tracks live process-owned activity files and requests that Windows remain awake while any covered work remains. Dead process identities are cleaned up. |
| [Tray observer](joro-awake/scripts/windows/joro_watcher/tray.py) | Separately observes the helper's report so its icon survives helper failure. |
| [Event log](joro-awake/scripts/windows/joro_watcher/event_log.py) | Serializes writers and rotation into `~/.joro/keep-awake.log`; up to five files of 1 MiB each, including the current file. Records lifecycle, state changes, errors with tracebacks, unclean ends, the exit codes the helper and tray see in each other, and stalls, not prompts, tool contents or credentials; native crashes leave stack dumps in `~/.joro/crash-helper.log` and `crash-tray.log`. |
| [Claude Code mod](joro-awake/integrations/claude/joro-keep-awake/hooks/register.ts) | Claims at each turn start. Releases when a turn ends and its last accepted Stop listed no background task or scheduled wakeup and no subagent is live, or when an interrupted turn started no background work, or at session end. Permission prompts and Stop-hook continuations stay protected. |
| [OpenCode plugin](joro-awake/integrations/opencode/index.js) | Tracks new model/compaction work and managed shells. Permission/form waits suspend that foreground contribution without releasing independently running shells. |
| [Local procedure](joro-awake/procedures/keep-awake.md) | Gives agents install, manual controls, startup and uninstall commands. |

The helper and tray are separate processes; closing a client does not close either. Activity files are atomic local records, not a database or network service. Independent work items cannot release one another. `power_requested` means the native API request was issued—not that every client path or power condition has been proven.

## Package a release

**Joro as a whole,** which is what the line above downloads. Raise `VERSION`, then:

```powershell
python setup-scripts/build_joro_release.py
```

This writes `joro-<version>.zip`, `install.ps1` and `SHA256SUMS` to `dist/v<version>/`. All three belong into the GitHub release `v<version>`. The script knows the checksum of its archive, so files of different builds do not work together. The line for users takes the latest release, and GitHub does not count a pre-release as that. To try a release before it is published, serve that folder locally and set `JORO_RELEASE_FROM` to its address.

**The speech engine** has a release of its own, not marked as the latest, because it rarely changes:

```powershell
powershell -ExecutionPolicy Bypass -File setup-scripts/build_voice_engine.ps1 -Release <new folder>
python setup-scripts/build_joro_release.py --engine <that folder>
```

`-Release` matters: an engine built without it uses all that this PC's processor can, and crashes on others. The checksum that the second line prints goes into `ENGINE` in `setup_joro.py`, with the address of the release.

**Joro Awake alone,** for its own repository:

```powershell
python setup-scripts/build_joro_awake_package.py
```

This writes the ignored `dist/joro-awake-<version>.zip` and `dist/SHA256SUMS` from the pinned `joro-awake/` submodule. Packaging uses an explicit file allowlist — never a whole-tree zip — and validates that every file the installer copies is present. The archive carries the source, portable focused tests, README, MIT license and verbatim third-party notices; it does not bundle the downloaded tray dependencies or the submodule's Git data. No download endpoint is served from this repository yet.

## Development

```powershell
python -m unittest discover -s joro-awake/tests -p "test_keep_awake*.py" -v
python -m unittest discover -s tests -p "test_*.py" -v
```

The product suite covers activity ownership, stale notifications, dead/reused processes, tray decisions, log retention and installer preservation, using temporary directories only. The environment suite checks the package builds, the setup of a PC, the installers of joro-context and joro-voice, and joro-voice's speech program with made-up keys and sound. Neither changes installed state. The live tests of the mods run only when asked for, because they cost model tokens; see the README of [joro-context](mods/joro-context/README.md#development) and [joro-voice](mods/joro-voice/README.md#development).

## Limits

- **Modern Standby battery protection is not endurance-verified.** Do not claim that the watcher guarantees battery or locked-screen operation.
- Only work observed after the adapters load is covered; detached descendants are not discovered automatically. Investigate a monitoring error rather than treating it as protection.
- Explicit sleep, lid-close and critical-battery actions are not overridden. There is no display hold or sleep/hibernate-timeout override.
- Tray menu interaction, tooltip rendering, Explorer restart, future sign-in startup and uninstall remain unverified on this release.

## Ownership

Joro manages the host, Infra manages deployed services, Hermod manages repository workflows, and Munnin owns memory contents. Read/output limits, completion sounds, model setup and anchor installation remain separate, later work in the [Council plan](plans/2026-11-11-joro-host-agent-setup/core-plan.md).

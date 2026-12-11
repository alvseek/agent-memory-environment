# Claude Code mod release — QA Checklist

**Source**: [plans/archive/2026-12-11-joro-claude-mod-release.md](../../plans/archive/2026-12-11-joro-claude-mod-release.md)
**Purpose**: Confirm that an open Claude Code session no longer holds Joro awake after its work ends, and that nothing the change touched now releases too early or fails silently.
**Apps under test**: the Joro Claude Code mod (`joro-awake/integrations/claude/joro-keep-awake/`), the helper's Claude event handling, and the installer's Claude settings edits. Not touched: the OpenCode plugin, the tray, power requests, startup.

## Terminology & state model (read first)

- **Claim**: a file in `%LOCALAPPDATA%\Joro\keep-awake-state\claims\` with `client: claude`, a `producer`, the session id as `work`, and the current `prompt`. Any live claim keeps the PC awake. Producer `mod` comes from this change; producer `hooks` comes from sessions opened before the upgrade.
- **Turn**: one run of Claude's main loop, from `turn.start` to `turn.complete`. Background-task results and scheduled wakeups start new turns of their own.
- **Release rule**: at a main-loop `turn.complete` the mod releases only if the prompt still matches and either the turn's last accepted Stop listed no background task, no scheduled wakeup and no live subagent, or the turn was interrupted or errored without a known background launch.

Read claims with:

```powershell
Get-ChildItem "$env:LOCALAPPDATA\Joro\keep-awake-state\claims\*.json" | ForEach-Object { Get-Content $_ -Raw | ConvertFrom-Json } | Select-Object producer, pid, work, prompt
```

**Key invariants** (each is a thing to *disprove*):
- An open Claude Code tab that has finished replying holds no `mod` claim.
- A claim is never absent while that session still has a running background task, a pending scheduled wakeup or a live subagent.
- A release for an older prompt never removes a newer prompt's claim.
- Installing or uninstalling never removes or alters a Claude setting, hook or plugin folder that Joro did not add.
- When the mod cannot reach the helper, the failure is visible somewhere, not silently "no keep-awake".

## Happy path — single end-to-end scenario (run this first)

1. Close every Claude Code tab opened before the upgrade, so no `hooks` claim remains. Confirm with the command above. → [Upgrade](#upgrade-and-uninstall)
2. Open one new Claude Code tab and send `say hi`. While it replies, one `mod` claim exists; within a second of the reply ending it is gone. → [Release timing](#release-timing)
3. Ask it to run `sleep 40` in the background and stop. The claim stays after the reply, stays for the 40 s, changes `prompt` when the wake turn starts, and is gone after that turn's reply. → [Outstanding work](#outstanding-work)
4. Ask it to run `ping -n 60 127.0.0.1` in the foreground and press Esc a few seconds in. The claim is gone within a second. → [Interruption](#interruption)
5. With all tabs idle, the tray shows Zzz (or yellow Zzz for other apps), not the eye. → manual, UI-bound

## Automated coverage

| Checklist item | Automated test | Still manual |
|---|---|---|
| Release decision for finish, running task, cron, absent lists, another prompt's Stop, live/unreadable subagent, missing prompt, aborted, error | `integrations/claude/joro-keep-awake/hooks/rule.test.ts` (run `claude plugin test` with a mod-capable binary) | Whether `register.ts` feeds `settle()` the right facts in the right order: a rewired hook (e.g. snapshot taken on a blocked Stop, state not reset at `turn.start`) leaves these tests green. All of Release timing, Outstanding work and Interruption. |
| A late settle cannot clear a newer prompt; session end clears; old hook events are ignored | `tests/test_keep_awake.py` (`test_claude_turn_settles_only_for_its_own_prompt`, `test_claude_session_end_clears_its_claim`, `test_old_claude_hook_events_are_ignored`) | That the mod sends the prompt id the claim was made with (`$.session.info().promptId` at both ends). |
| Settings migration keeps user hooks and plugin folders, de-duplicates, uninstall removes only Joro's entry, backup written | `tests/test_keep_awake_installer.py` | A real `install()` and `--uninstall` against a real profile (venv, pip, file ownership). |
| Mod files ship in the installer list and the release ZIP | `tests/test_keep_awake_installer.py::test_mod_files_are_installed`, parent `tests/test_joro_awake_package.py` | — |

## Checks

### Release timing
- [ ] **Manual:** after a plain reply, the session's `mod` claim is gone within 2 s, and stays gone while the tab is left open for 5 minutes.
- [ ] **Manual:** a reply that ran several foreground tools (Read, Bash) releases only after the final answer, not after a tool call.
- [ ] **Manual, UI-bound:** a permission prompt left unanswered for over a minute keeps the claim; approving it and finishing releases.
- [ ] **Manual:** if a settings Stop hook blocks the stop (Alvi's own `Stop` hook, or a temporary one that blocks once), the claim stays through the continuation and is released once, after it. The probe only measured a block issued by a mod.

### Outstanding work
- [ ] **Manual:** a background subagent (Agent with `run_in_background`) still running when the reply ends keeps the claim until the session's last turn after it finishes.
- [ ] **Manual:** `ScheduleWakeup` (or `/loop` without an interval) keeps the claim during the wait; the wake turn claims again; a final reply with nothing scheduled releases.
- [ ] **Manual:** a recurring session cron keeps the claim for as long as it is scheduled; deleting it and finishing a turn releases.
- [ ] **Manual:** a `Monitor` or `Workflow` started in a turn that is then interrupted with Esc keeps the claim until a later turn ends cleanly.

### Interruption
- [ ] **Manual:** Esc during model thinking (no tool) releases within 2 s.
- [ ] **Manual:** Esc in a turn that had started a background `sleep` keeps the claim; the sleep's wake turn and its clean finish release.
- [ ] **Manual:** after Esc on a foreground command, note whether any child process of that command survives (`Get-Process`); Joro does not track it, so a survivor is a documented limit, not a failure.

### Session boundaries
- [ ] **Manual:** `/clear` mid-claim releases the old session's claim; the next prompt claims under the new session id.
- [ ] **Manual:** closing a tab with a live claim removes it (session end or dead-owner cleanup), and two open tabs release independently.
- [ ] **Manual:** reloading the VS Code window while a tab is mid-turn leaves no claim behind for the dead `claude.exe` within a few seconds.

### Silent failure
- [ ] **Manual:** temporarily rename the installed mod's `config.json`, start a new tab and send a prompt: confirm no claim appears and record where, if anywhere, the failure is visible (transcript line, debug log, Joro log). Restore the file.
- [ ] **Manual:** with a Claude Code build that cannot load mods (for example the 2.1.175 CLI on PATH), confirm no claim appears and no error is logged, matching the documented "no keep-awake" limit.
- [ ] **Manual:** in a new tab, `/plugin` (or the transcript's load line) shows `joro-keep-awake` loaded from `%LOCALAPPDATA%\Joro\keep-awake\integrations\claude\joro-keep-awake`.

### Upgrade and uninstall
- [ ] **Manual:** on a profile still holding the former four Joro hooks plus user hooks and a user `CLAUDE_CODE_PLUGIN_DIRS` entry, install: Joro hooks gone, user hooks and entry kept, Joro's folder appended, one backup in `%LOCALAPPDATA%\Joro\keep-awake\backups\`.
- [ ] **Manual:** tabs opened before the upgrade keep their `hooks` claims until closed; after closing them none remain.
- [ ] **Manual:** `--uninstall` with no active work removes Joro's folder from `CLAUDE_CODE_PLUGIN_DIRS` (and the key when it was the only entry), deletes the mod files it owns, and leaves user hooks untouched; a new tab then loads no Joro mod.

## Result

*Not yet run. `/run-qa-test --checklist` writes this section — see its Run record.*

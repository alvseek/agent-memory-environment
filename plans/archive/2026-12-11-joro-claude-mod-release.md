# Quick Wizard Plan: Joro releases Claude Code keep-awake when the turn really ends

## Plan State
- **Source Protocol**: `/quick-wizard --save`
- **Approval**: APPROVED
- **Confirmation**: 2026-12-11, Alvi: "approved. let's /hermod:implement plan by yourself." — implemented by the session agent, not delegated. Integration coverage: unit tests plus the gated step-5 live check; the QA bench cannot drive a Claude tab.

- **Archived**: 2026-12-11, at Alvi's request after Joro Awake 0.2.0 shipped (joro-awake `cdbd5eb`, tag `v0.2.0`, preview pre-release; parent pin `1fb3cb2`) and was installed on this laptop from the public ZIP. The full QA checklist will be run after Alvi has used the release in real work.

To resume: load the source protocol and this entire plan, inspect approval and the Execution Log, and continue with the next unfinished step only when its gates are cleared.

## Inherited Context

**From the parent plan**
- **Parent plan**: None — not a sub-plan. Follows the [11-20 signal audit](../2026-11-20-joro-claude-completion-signals.md) and the [11-23 interface review](../2026-11-23-joro-claude-host-completion.md), whose verdict ("reopen if a supported source makes background and queued work visible alongside settled foreground completion for the same turn") this plan answers.
- **Assigned scope**: None
- **Inherited decisions**: None
- **Contracts / pushed-down items**: None

**From pre-planning discussion**
- **Discussion**: Pre-planning discussion, 2026-12-11, in a Claude Code 2.1.332 VS Code session.
- **Agreed scope**: Build the Claude Code side of Joro on an in-process mod so the claim is released when a turn has really ended, not when the tab closes.
- **Settled decisions**:
  - Measure before building → done with a metadata-only probe mod; results below → Alvi chose "Measure first".
  - A pending scheduled wakeup (`ScheduleWakeup`, `CronCreate`, `/loop`) keeps the PC awake → Settled → "walk away while work runs" includes a loop waiting for its next check.
  - Plan through Quick Wizard → Settled.
  - The installer switches the mod on through `~/.claude/settings.json` (env `CLAUDE_CODE_PLUGIN_DIRS`) → Settled → no Claude CLI needed; the CLI on PATH is 2.1.175 and cannot load mods.
  - Mod only: the installer removes Joro's old Claude hooks → Settled → in VS Code the hooks hold the claim until the tab closes, so Alvi does not want the old mechanism kept. Accepted cost: Claude Code versions without mod support get no keep-awake.
- **Considered and rejected**:
  - `claude plugin install` from a local marketplace → needs a mod-capable CLI the installer would have to locate.
  - Keep hooks beside the mod → Alvi: the old mechanism keeps Joro stuck awake, so it is not worth keeping.

### Probe evidence (2026-12-11, VS Code extension 2.1.332, one sample per case)

Probe events are one JSON file per event under `~/.joro/claude-mod-probe/<session>/`, metadata only.

| Case | Observed | Consequence |
|---|---|---|
| 1 Normal finish | `classic.Stop` (not blocked, empty task and cron lists) then `turn.complete` 49 ms later, same prompt id | Release |
| 2 Background shell | Stop listed `{type: shell, status: running}`; `turn.complete` 55 ms later; shell exit woke the session 37 s later as a new turn, prompt origin `task-notification` | Hold on a non-empty list; re-claim on `turn.start` |
| 4 Blocked Stop | Blocked Stop produced no `turn.complete`; continuation stayed in the same `turnId`; `turn.complete` fired once, 29 ms after the final accepted Stop (`stop_hook_active: true`) | `turn.complete` never lands mid-continuation |
| 5 Scheduled wakeup | Stop listed `session_crons: [{recurring: false}]`; wake 82 s later as a new turn, origin `scheduled-trigger` | Hold on a non-empty cron list |
| 3 Esc-cancel | `session.stop` → Bash call settled as error → `turn.complete` with `reason: aborted` 41 ms after Esc, no Stop. A `sleep` started with `&` inside the cancelled command was still alive 6 s later | Release on aborted; Joro does not chase leftovers of a command the person cancelled |

Not measured: a block coming from a settings Stop hook rather than the mod; an aborted turn while an earlier background shell still runs; the parent-process chain of a mod's `$.process.run` child.

## Objective
Replace Joro's Claude Code settings hooks with a Joro mod that claims keep-awake when a main-loop turn starts and releases it when the turn ends with no background work, pending wakeup or running subagent left, so the PC can sleep after Claude really finishes instead of when the tab closes.

## Specification
- **Required behavior**:
  - On every main-loop `turn.start` (typed prompt, background-task wake, scheduled wake), publish an active Claude claim for the session with the current prompt id.
  - On a main-loop `turn.complete`, release that session's claim only if the turn's prompt id still matches the claim's and either the turn was aborted with no background launch outstanding, or its final Stop reported empty `background_tasks`, empty `session_crons`, and no running or waiting subagent. Otherwise keep the claim.
  - Missing, unreadable or absent lists keep the claim (absent ≠ empty).
  - `session.end` releases the session's claim; dead-owner cleanup in the helper is unchanged.
  - Subagent turns (`agentId` set) never claim or release on their own.
  - The installer copies the mod, writes its config, adds the mod folder to `CLAUDE_CODE_PLUGIN_DIRS` in `~/.claude/settings.json` (merging with any existing value), and removes Joro's previously installed hook entries. Uninstall reverses both and preserves anything not Joro's.
- **Constraints**: The mod records no prompt text, commands, answers or task output. A failing mod hook never blocks or delays Claude (pass-through `.catch`). Settings edits keep the existing backup and concurrent-edit check. The OpenCode path is untouched.
- **Out of scope**: Store/MSIX packaging, a public release or version bump, battery behavior, Claude versions without mod support (no keep-awake there, accepted).

## Confirmed Decisions

| # | Decision | Chosen | Reason |
|---|----------|--------|--------|
| 1 | Where the release rule lives | In the mod: it keeps the last Stop snapshot per prompt id and decides at `turn.complete`; the helper only gets "active" or "settled" | Only the mod sees Stop lists and turn completion in one process, in order (cases 1, 4) |
| 2 | Helper contract | `keep_awake.py hook` accepts mod events `JoroTurnStart` (active), `JoroTurnSettled` (inactive, prompt-checked) and `JoroSessionEnd`; old hook event names are dropped | One writer per claim (rule 530bb965); reuses the existing prompt-match guard against a late release clearing a newer prompt |
| 3 | Claim identity | Unchanged shape: client `claude`, owner `claude.exe` PID + birth, producer `mod`, work = session id | Dead-owner cleanup keeps working; a new producer name makes any leftover old `hooks` claim distinguishable |
| 4 | How the mod reaches the helper | `$.process.run([python, helper, "hook"], { stdin })` with paths read from an installer-written `config.json` in the mod folder | Mirrors the OpenCode plugin's `config.json`; the mod does not guess paths (rule 3f7a1c85) |
| 5 | Aborted turn with earlier background launch | Hold if this turn launched a background tool call, or the previous Stop listed running tasks, until a later turn ends with empty lists | No Stop on abort (case 3), so the mod falls back to what it saw; conservative on unknown |
| 6 | Recurring crons | Hold, as for one-shot wakeups | Settled preference; a long `/loop` keeps the PC awake while it lives |

## Success Criteria
- [x] Mod, helper and installer changes implemented as specified
- [x] Unit tests written and passing: helper event handling, installer settings merge/removal and migration from the hook install, mod decision logic via `claude plugin test` on the bundled 2.1.332 binary
- [ ] Live check on this laptop, in a new Claude Code session with the installed mod: normal finish releases; background shell holds then releases; Esc releases; tray goes idle accordingly — the three claim behaviors passed; the tray going idle was not observed, because pre-upgrade `hooks` claims from open tabs still hold the eye
- [x] Probe mod and probe output removed
- [x] README and `procedures/keep-awake.md` describe the mod, the version requirement and the dropped hooks
- [x] Static quality review completed (Step 7 — delegated to `/analyze-code-quality`)
- [x] QA Handoff completed (Step 8 — checklist built, or auto-skipped with reason recorded)

## Execution Steps
1. **Mod**: create `joro-awake/integrations/claude/joro-keep-awake/` (`.claude-plugin/plugin.json`, `hooks/hooks.json`, `hooks/register.ts`, `hooks/*.test.ts`) implementing the claim/release rule and decisions 1, 4, 5 → `claude plugin validate` and `claude plugin test` with the bundled 2.1.332 binary pass.
2. **Helper**: change `claude_hook` in `scripts/windows/keep_awake.py` to the mod events (decision 2, producer `mod`) → unit tests for start, matching release, non-matching release ignored, session end.
3. **Installer** (crosses: filesystem, `~/.claude/settings.json`): copy the mod and write its `config.json`; merge `CLAUDE_CODE_PLUGIN_DIRS`; remove the manifest's old `hook_command` entries; record ownership in the manifest; uninstall reverses → unit tests on a temp home covering fresh install, upgrade from a hook install, an existing user value in the env var, and uninstall.
4. **Docs**: update `README.md` and `procedures/keep-awake.md` (install, what releases Claude, mod-capable Claude Code required) → read-through.
5. **Install and live check** (crosses: Windows processes, Claude Code host) — **gate: ask Alvi before installing over the running Joro and before he opens the new session**: install, `exit` + `start`, open a new Claude Code tab, run normal finish, background shell and Esc; watch the claim file and `status` → results recorded here. Also confirm the mod's helper call resolves the `claude.exe` owner.
6. **Clean up**: remove the probe mod folder and `~/.joro/claude-mod-probe/` → both absent.

## Execution Log
**Execution Protocol for AI**: Load this entire plan at the start and after compaction. Check approval and pending STOP gates, then read the next unfinished execution step. Implement in order, verify its success criteria, and update its entry below before moving on. This file is the only execution tracker; a second log or a summary of the steps loses the detail they carry. Record actual results, not intentions.

- [x] **Step 1: Mod**
  - **Implementation**: `joro-awake/integrations/claude/joro-keep-awake/` — `.claude-plugin/plugin.json` (MIT, author), `hooks/hooks.json`, `hooks/register.ts` (turn.start → `JoroTurnStart`; tool.call notes background launches (`run_in_background` or `Monitor`); classic.Stop keeps the last non-blocked snapshot; turn.complete → `settle()` → `JoroTurnSettled`; session.end → `JoroSessionEnd`; every hook passes through on failure; helper calls are awaited so an abandoned dispatch cannot drop them), `hooks/rule.ts` (pure decision), `hooks/rule.test.ts`. Paths come from an installer-written `config.json` in the mod folder; without it the mod does nothing. Non-`answer` reasons (`aborted`, `error`, `refusal`) use the no-Stop fallback.
  - **Verification / result**: bundled 2.1.332 `claude plugin validate` — module loads, 5 hooks, both gating hooks have `.catch`; only an informational "hosts not declared" note (the mod reaches no network host). `claude plugin test` — 9/9 rule tests pass (finish, running task, cron, absent lists, other prompt's Stop, live/unreadable subagent, missing prompt, aborted with/without background, error).
  - **Blockers / agreed deferrals**: Owner resolution from a mod-spawned process is checked by a one-shot added to the dev probe; read at step 5.
- [x] **Step 2: Helper**
  - **Implementation**: `scripts/windows/keep_awake.py` `claude_hook` accepts only `JoroTurnStart` (active), `JoroTurnSettled` (inactive, prompt-checked) and `JoroSessionEnd` (inactive, unconditional), producer `mod`; old hook event names are ignored. Tests: `test_keep_awake.py` replaces the two hook-event tests with settle-own-prompt (old, missing and matching prompt), session end, and old-events-ignored; `test_keep_awake_lifecycle.py` publisher-failure test now sends `JoroTurnStart`.
  - **Verification / result**: `python -m unittest discover -s tests -p "test_keep_awake*.py"` → 118 passed. Negative control: with `check_prompt` forced off, the settle test failed; restored and re-diffed.
  - **Blockers / agreed deferrals**: none
- [x] **Step 3: Installer**
  - **Implementation**: `joro-awake/setup-scripts/install_keep_awake.py` — mod files added to `FILES`; installer writes `config.json` (same python/helper paths as OpenCode's) into the installed mod folder; `hooks()` reduced to `remove_hooks()` (only removes Joro's former hook command, keeps user callbacks in mixed groups); new `plugin_dirs()` adds/removes the mod folder in `env.CLAUDE_CODE_PLUGIN_DIRS` with `os.pathsep`, keeping user entries, de-duplicating case-insensitively, refusing non-object `env` or non-string value; `edit_settings(old_command, old_dir, new_dir)` applies both with the existing backup and concurrent-edit check; manifest records `claude_mod` instead of `hook_command`; uninstall uses `.get` for both, so old and new manifests uninstall. Parent `setup-scripts/build_joro_awake_package.py` allowlist gains the five mod files (incl. its test), the sibling caller of the same file list. Tests rewritten in `tests/test_keep_awake_installer.py`: upgrade from the former four-hook install, user hooks kept, mixed group, user `CLAUDE_CODE_PLUGIN_DIRS` entries kept, repeat install/moved folder, uninstall, bad env shapes, real-file `edit_settings` upgrade with backup and uninstall, mod files present.
  - **Verification / result**: 123 Joro tests pass; parent `tests/` package test passes. Full `install()` was not run here (it builds a venv and calls pip); covered at step 5.
  - **Blockers / agreed deferrals**: After upgrade, claims the old hooks already wrote (producer `hooks`) for still-open tabs stay until those tabs close or their owner exits; the mod writes producer `mod`. Expected, reported at step 5.
- [x] **Step 4: Docs**
  - **Implementation**: `joro-awake/README.md` — requirements (mod-capable Claude Code; older versions get no keep-awake), install paragraph (mod switched on via `CLAUDE_CODE_PLUGIN_DIRS`, old hooks removed, backup kept), a Claude behavior paragraph after the post-install note, a How-it-works row for the mod, installer row, Limits rewritten (measured scope, conservative fallback, Esc leftovers, recurring crons). `joro-awake/procedures/keep-awake.md` — install note and Claude protection paragraph. Parent `README.md` — install paragraph and the How-it-works row (was "Claude hooks"), sibling doc of the same behavior.
  - **Verification / result**: grep for "idle notification", "Claude hooks", "idle_prompt" across the three docs finds only the intended "removes the Claude Code hooks earlier versions added" sentence.
  - **Blockers / agreed deferrals**: none
- [x] **Step 5: Install and live check**
  - **Implementation**: Alvi approved ("yep"). Owner check first: a one-shot in the dev probe ran `claude_owner()` through `$.process.run` from this session's mod — the child's parent was this session's `claude.exe` (82036) and resolved as owner in 181 ms. Installed with `C:/Python313/python.exe setup-scripts/install_keep_awake.py` (the interpreter the previous install used), then `exit` + `start` (helper 71852, tray 76392, direct launch).
  - **Verification / result**:
    - Before install, `status` showed 5 active Claude claims, one per open tab, all producer `hooks` — the defect this plan fixes.
    - Settings: Joro's four hook entries removed; Alvi's own `SessionStart` and `Stop` hooks kept; `env.CLAUDE_CODE_PLUGIN_DIRS` = installed mod folder; every other setting byte-identical after removing those two keys. Manifest holds `claude_mod`, no `hook_command`; installed mod has `plugin.json`, `hooks.json`, `register.ts`, `rule.ts`, `config.json` (python + helper paths).
    - Live, new VS Code tabs on 2.1.332, a claim-file watcher polling every 0.25 s (local times):
      - A, normal reply (session a988b623): `mod` claim appeared 10:39:24, gone 10:39:32 at turn end.
      - B, background `sleep 40` (fd772dd5): appeared 13:41:00; first Stop 13:41:10 kept it; task-notification wake 13:41:44 re-claimed under the new prompt (13:41:45); gone 13:41:51 at the wake turn's Stop.
      - C, foreground `ping -n 60` then Esc (77241c56): ping started 13:41:13, Esc 13:41:18, claim gone 13:41:19; no PING.EXE left afterwards.
      - Unrelated live work (f80c0ffb, lsgi-unreal worktree-1, mid-turn with tool calls at 13:42) held its `mod` claim, as it should.
    - No `publisher_error` since install.
  - **Blockers / agreed deferrals**: Old `hooks` claims from tabs opened before install remain until those tabs close (expected). Unexplained: the old claim for eead3cc7 (pid 62764, opened 2026-12-10) shows file mtime 13:39:54 with unchanged content (same prompt 8f40fad9 as at 10:3x); the installed helper ignores old hook events, and no writer was identified. Not investigated further; it does not affect mod claims.
- [x] **Step 6: Clean up**
  - **Implementation**: Stopped the claim watcher; deleted the dev probe mod (`~/.claude/dev-mods/<session>/joro-probe`) and `~/.joro/claude-mod-probe/` (285 event files, case-3 markers, block flag, watcher script and log) plus two temp copies.
  - **Verification / result**: the session's dev-mods folder is empty; `~/.joro` holds only Joro's own logs.
  - **Blockers / agreed deferrals**: none

## Quality Review
- **Scope**: matches the Execution Log and `git status --short` in both repos, no discrepancy. joro-awake: `integrations/claude/joro-keep-awake/**` (new), `scripts/windows/keep_awake.py`, `setup-scripts/install_keep_awake.py`, `tests/test_keep_awake.py`, `tests/test_keep_awake_installer.py`, `tests/test_keep_awake_lifecycle.py`, `README.md`, `procedures/keep-awake.md`. Parent: `README.md`, `setup-scripts/build_joro_awake_package.py`, this plan, and the `joro-awake` gitlink (uncommitted submodule changes).
- **Quality Standard**: None — freeform analysis.
- **Findings**:

  | # | Severity | File:Line | Issue | Fix Options |
  |---|----------|-----------|-------|-------------|
  | 1 | Low | `integrations/claude/joro-keep-awake/hooks/register.ts` (tool.call hook) | The interrupted-turn fallback recognizes background work only by `run_in_background === true` or the `Monitor` tool. A `Workflow` call starts background work without that field, so a turn that starts one and is then interrupted releases at once; the workflow's later wake turn claims again, so the gap is the workflow's running time. Answered turns are unaffected: their Stop lists every task kind. | A) Also count `Workflow` and name the limit in the rule's comment B) Leave as is and note it in README Limits |

  Dimensions checked: error handling (every hook passes through on failure, helper failures are logged by the helper, settings edits keep backup and concurrent-edit refusal), security (only event names and ids cross to the helper; no prompt/tool content), cleanup (no debug output, dead hook-adding branch removed), consistency (claim identity, retries and manifest ownership reuse existing helpers). UI-state and UX dimensions do not apply.
- **Fixed**: Alvi replied "proceed" (default A). Finding 1: `register.ts` counts `Monitor` and `Workflow` via a `BACKGROUND_TOOLS` set, with a comment that only interrupted turns rely on it. Re-validated (5 hooks, both gating hooks caught), 9/9 rule tests, installer tests pass; reinstalled and the installed `register.ts` byte-matches source. Takes effect in newly started Claude Code sessions.

## QA Handoff
- **Scope**: Claude Code mod, helper Claude event handling, installer Claude settings edits, package allowlist. OpenCode, tray, power requests and startup untouched.
- **QA instrument**: Set up (map + bench).
- **Integration coverage**: NONE via `/integration-test` — the bench is the exploratory self-smoke rig and cannot drive a Claude tab; confirmed at approval. Boundary coverage came from unit tests on temp homes plus the step-5 live check.
- **Checklist**: [qa/checklists/claude-mod-release.md](../../qa/checklists/claude-mod-release.md), added to the checklists map.
- **Coverage split**: 4 automated rows (rule tests, helper tests, installer tests, package test) / 20 manual checks plus the 5-step happy path, of which the permission-prompt and tray items are UI-bound.
- **Runtime verification**: Partial. The happy path's cases A, B and C were observed live during step 5 (see the log); the checklist has not been run as a QA pass. Next action: `/run-qa-test --checklist qa/checklists/claude-mod-release.md`.

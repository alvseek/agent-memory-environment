# QA Checklists Map — Joro

> Last scan: 2026-11-14; crash-log row added 2026-11-16. Scanned the root README, plans and docs/scripts/tests/procedures trees.

**Category status**: exists-documented
**Owner**: /generate-qa-checklist

## Found

| Material | Location | Grade | Notes |
|---|---|---|---|
| Tray and logs | [tray-and-logs.md](tray-and-logs.md) | exists-documented | Risk-derived checks; not yet run or signed off. |
| Source preview extraction | [joro-awake-source-preview.md](joro-awake-source-preview.md) | exists-documented | Package and forwarding evidence separate from native install/uninstall sign-off. |
| Crash log | [crash-log.md](crash-log.md) | exists-documented | Risk-derived checks; happy path seen once during the build, not run as a QA pass or signed off. |
| OpenCode shell handoff | [opencode-shell-handoff.md](opencode-shell-handoff.md#result) | exists-documented | Screen-off handoff and final release verified on AC; concurrent installed request limits attribution. |
| Claude Code mod release | [claude-mod-release.md](claude-mod-release.md) | exists-documented | Risk-derived checks for the turn-end release rule, outstanding work, interruption, silent failure and settings migration; happy path seen during the build, not run as a QA pass. |

## Gaps

- Original watcher has no signed-off feature checklist; its minimal scope was closed separately by Alvi.

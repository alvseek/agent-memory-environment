# joro-context

A Claude Code mod that lets one conversation go on for days. When the conversation gets long, its oldest part is saved to Munnin, and only then removed. The awakening is never removed.

The saving is done by a fork: a background copy of the conversation, with everything the agent knows. You can go on talking meanwhile.

## What happens

| When | What it does |
|---|---|
| Every message | Tells the agent its reply number. Every tenth also carries the instruction to recall the reasoning rules. |
| A reply ends at 70% of the window or more | Starts a fork that saves the older part to Munnin with `update-episodic`. Once Munnin has taken it and no reply is running, that part is replaced by a short note that names the episode. About 50% stays. |
| The save fails, or the fork crashes or skips it | Removes nothing, says so, and tries again after your next message, typed or spoken through joro-voice. |
| A wrap-up has just finished | Starts no save and removes nothing, because the wrap-up saved it all. It goes by the calls: the wrap-up procedure was loaded and an episode saved after it. Your next message ends this. A part that still waits in a file is saved all the same. |
| You type `/compact` | Does the same save and trim. Below 50% it trims about half of the conversation. Text after `/compact` is not used. |
| Claude wants to compact by itself, near 85% | Writes the older part to a file, checks the file, starts a fork that still holds that part, and trims. The job goes on. If that fork fails, another one saves the part from the file when the job ends. |
| No fork can be started | Asks the agent in the conversation itself, in a turn of its own. |
| A session ends before that save | The file stays. The next conversation of the same agent in the same project saves it. Another agent only gets a notice. |

**Workers of Einherjar's.** Einherjar sets `EINHERJAR_WORKER` to the kind of worker. Only an `ask` worker saves, as the agent it is. In any other the mod does nothing, also when it awakened an agent, and Claude compacts by itself.

It works only in conversations where Munnin's `awaken` succeeded. In any other, nothing is compacted automatically, and `/compact` is Claude's own.

What always stays:

- Everything up to the end of the turn with Munnin's first successful `awaken`.
- Every other turn with a successful Munnin `awaken` or Hermod `awaken_coder`, whole, wherever it stands. So a coding half that comes later stays, and so does a second agent. What lies between such turns can still be trimmed.
- If one of those turns was interrupted, your next message continues it and stays too, until a turn ends normally.
- The request being worked on, and a tool call together with its result.

A failed awakening call protects nothing. Hermod's `awaken_coder` alone does not start the mod, because the save needs Munnin.

## The note that a trim leaves

It stands where the removed part was, and each trim replaces it with a new one. It names:

- **The checkpoints:** which Munnin episode holds which dates.
- **What was removed:** files the agent read, wrote or edited, and MCP calls with their arguments. The agent is told to read a source again before relying on it, and never to repeat a call that changes something. A call is marked `[only reads]` when the client said so, never because of its name.

The mod builds the list from the removed rows. How it decides:

- A source that is still in the conversation is not named. For a file, that takes a later read or write of the whole file; an edit, or a read of one part, does not hold its content. The same goes for an awakening turn, unless something newer about the source was removed.
- Failed calls are left out. An entry stays through later trims and a resume, until the source was read again and that read is still there.
- It names the 60 newest sources and says how many older ones are not shown. By estimate, 60 files take about 3,000 tokens and 60 long calls at most about 7,000, so less than 1% of a 1M window. Paths are shown whole, because a shortened path cannot be read again; an argument is cut at 80 characters and all arguments of a call at 240.
- Credentials that the client finds in arguments are masked, and so are values whose name says password, secret, token or the like.

## What a checkpoint holds

An ordinary episode entry, with two more rows: the session id, and **To file**, a list of lessons and facts worth keeping, each marked with its kind, such as `[knowledge]` or `[project-context <repository>]`. Nothing on the list is filed yet; that is for the wrap-up at the end. An episode with something on its list has the tag `to-file`.

So that a request to save is expected, one short note about joro-context is added next to the awakening.

## What it may do without asking

You approve the saves by installing the mod, so a save does not stop to ask for each Munnin tool. This holds only for a call that comes from a save that the mod started and that is still running: its fork, or its own turn in the conversation when no fork could be started. The mod knows them by the client's agent id, not by a text.

| Munnin tool | Allowed for |
|---|---|
| `read_procedure`, `read_resource` | `update-episodic` and `episodic-entry-template` |
| `list_memories` | An agent that awakened in this conversation, or no agent named |
| `create_episode` | An agent that awakened in this conversation |
| `get_memory`, `prepend_episode_entry` | The episode of the last checkpoint, or one that this save listed or created itself |
| `edit_memory_metadata` | The same episodes, and only their tags |

A save may also use `Read`, `Write` and `Edit` on the mod's own files of its own conversation: the ones listed under [Files it keeps](#files-it-keeps), by their direct path. A path with `..`, a link that leads elsewhere, and another conversation's files still ask. Outside a save, the agent may read a raw part that is not in Munnin yet. Everything else asks as usual: other tools in the fork, the same tools in the conversation, and other subagents.

The mod only answers a plain permission question. If you have a rule that denies a tool or wants to be asked, or a hook that decides, yours wins; the save then fails or waits, and nothing is removed. Einherjar starts its workers with a rule of its own that asks about every use of a file tool. For the files above the mod answers that question too, unless your settings, the project's or an administrator's also hold an ask rule on a file tool.

## Install

```powershell
python setup-scripts/install_joro_context.py            # install or update
python setup-scripts/install_joro_context.py status
python setup-scripts/install_joro_context.py uninstall  # puts the earlier settings back
```

The mod is copied to `%LOCALAPPDATA%\Joro\context\mod`. The settings it changes in `~/.claude/settings.json` are listed at the top of [the installer](../../setup-scripts/install_joro_context.py); a backup is kept each time. Open conversations use it after a restart.

**The guard.** Automatic compaction has to be on for the backstop to work. A `PreCompact` hook refuses it whenever this mod did not answer first, so Claude's own summary never replaces the awakening. It lets a worker pass that may not save.

## Limits

Edit `config.json` in the installed mod folder; new sessions use it.

| Name | Usual | Meaning |
|---|---|---|
| `trim_at_percent` | 70 | A reply that ends at this size leads to a save and a trim |
| `keep_percent` | 50 | What a trim aims to leave |
| `data_folder` | `~/.joro/context` | Where the files below are kept |

The backstop's level is `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` in Claude's settings. The installer sets it to 85; keep `trim_at_percent` below it.

## Files it keeps

Under `~/.joro/context/<session id>/`, readable by your Windows account alone:

| File | Holds |
|---|---|
| `state.json` | Session id, reply number, measured size, and where the last save ended. No conversation text. For other Joro tools. |
| `memory.json` | What the mod needs after a resume, including messages that arrived during a job and the list of removed sources |
| `part-N.json`, `part-N.md` | A part cut in the middle of a job, whole and shortened. Removed once it is in Munnin. |
| `trims.log` | What became of each emergency trim; see below. No conversation text. |

## Why was an emergency trim refused?

Each time Claude asks for one, `trims.log` in the session's folder gets a line. The last 200 or so are kept. To read the newest ones of all sessions:

```powershell
Get-ChildItem "$HOME\.joro\context\*\trims.log" | Sort-Object LastWriteTime | Select-Object -Last 1 | Get-Content -Tail 20
```

```text
{"at":"2026-01-05T09:12:31.204Z","result":"trimmed","by":"mod","tokens":834112,"ms":251}
{"at":"2026-01-05T11:40:02.518Z","result":"refused","by":"mod","tokens":835090,"ms":64,"why":"no safe cut"}
{"at":"2026-01-05T11:41:17Z","result":"refused","by":"guard","tokens":841377,"why":"the mod did not answer, although it worked in this session before"}
```

| `by` | Meaning |
|---|---|
| `mod` | The mod answered. `why` is `small enough`, `no safe cut`, that no agent awakened, that Claude asked ahead of time, or an error in its own words, such as a file that could not be written. `ms` is how long it took. |
| `guard` | The mod gave no answer at all, most likely because it was not loaded. The guard refused, so that Claude's own summary does not replace the conversation. |
| `client` | `not taken`: the mod had answered the trim before this one, and Claude Code left the conversation as it was. |

`tokens` is the size after Claude's last answer, or `null` when that is not known. No line at all means that Claude did not ask, that the log could not be written, or that Claude Code ended before the mod did. A mod that hangs is replaced by Claude Code after 20 seconds and then gets its line. Agents in the background are not noted, nor are trims that follow a normal save.

## Known limits

- Images, and files that a message attached with `@`, are not in the raw file of a backstop trim.
- With two agents in one conversation, the mod treats the first as the owner when it looks for unsaved parts of earlier conversations.
- A turn that awakens and then does a long job is protected whole, job included. Awaken in a message of its own.
- A failed request counts as an interruption when the client says "API Error" or "You've hit your ... limit". After another kind of failure, a next message that awakens nothing itself is not protected.
- The list of removed sources knows Claude's own file tools and MCP calls. A file that was only shown by a shell command or a search is not on it.
- The rule is for a Munnin server that is named `munnin` in Claude's settings.
- When no fork can be started, a message you type during the checkpoint turn joins that turn, and the same Munnin calls are allowed for it.
- A save may add to any episode that it listed, not only to the one that fits best.
- In plan mode the client does not let a mod allow a call that writes, so a save cannot succeed there.
- A forked conversation starts its own count.
- Every step of a fork reads the whole conversation from the prompt cache. A checkpoint took four or five steps in the tests.
- If a conversation closes while a fork is saving, the save is started again later, and Munnin may then hold it twice.
- The first message after a trim writes most of what was kept to the prompt cache again.

## Development

```powershell
claude plugin validate mods/joro-context
claude plugin test mods/joro-context
python -m unittest tests.test_joro_context_installer
$env:JORO_LIVE = "1"; python -m unittest tests.test_joro_context_live -v   # real sessions, costs tokens
```

`hooks/rule.ts` decides when and where to cut, `hooks/sources.ts` what a cut took away, and `hooks/allow.ts` which calls a save may make; none has side effects. `hooks/words.ts` holds every text the mod writes. `hooks/register.ts` connects them to Claude Code. The live tests use a fake Munnin and a fake Hermod and never touch the real ones. No tool is allowed in advance there: the client asks as in the VS Code extension, and a scenario fails when a save has to ask.

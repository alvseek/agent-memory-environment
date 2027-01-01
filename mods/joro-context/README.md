# joro-context

A Claude Code mod that lets one conversation go on for days. When the conversation gets long, its oldest part goes to a file, is removed from the conversation, and is saved to Munnin in the background. The agent's own awakening is never removed; after a wrap-up it is replaced by a fresh one.

The saving is done by a fork: a background copy of the conversation, with everything the agent knows. It is started just before the part is removed, so it still sees all of it. You can go on talking meanwhile.

## What happens

| When | What it does |
|---|---|
| Every message | Tells the agent its reply number. Every tenth also carries the instruction to recall the reasoning rules. |
| Claude wants to compact, at 60% | There is no other trigger. It comes before one of Claude's requests: at the start of a reply, or in the middle of a job. The mod writes the older part to a file, checks the file, removes the part, which leaves about 30%, and starts a fork that saves it to Munnin with `update-episodic`. The job goes on. A short note stands where the part was. |
| Claude wants to compact while a procedure saves the memory of the conversation | The trim waits until that turn ends, because the procedure needs to see all of it. At 80% it comes all the same. See [below](#while-a-wrap-up-runs). |
| You type `/compact` | The same, at once. Below 30% it trims about half of the conversation. Text after `/compact` is not used. |
| The save fails, or the fork crashes or skips it | The file stays. When no reply is running, also after Esc or an error, another fork saves the part from the file. If that fails too, the mod says so and tries again after each of your messages, typed or spoken through joro-voice. |
| The trim is refused, for example because the file cannot be written | Nothing is removed. Claude asks again before its next request, and when the reply ends, the mod asks once more with a `/compact` of its own. If Claude Code did not take a trim, the same one is offered again, without a second save. |
| Too little could go | Nothing is removed, and no renewal is claimed. See [below](#when-too-little-could-go). |
| A wrap-up has just finished | The mod does not ask for a refused trim, because the wrap-up saved it all. It goes by the calls: the wrap-up procedure was loaded and an episode saved after it. Your next message ends this. A part that still waits in a file is saved all the same. |
| No fork can be started | Asks the agent in the conversation itself to save from the file, in a turn of its own, after a reply that ended normally. |
| A session ends before that save | The file stays. The next conversation of the same agent in the same project saves it. Another agent only gets a notice. |

### When too little could go

A trim aims at `keep_percent`. When it could take out less than a quarter of what that needs, for example because a long job stands in the turn of the awakening, it is refused. A trim has a price: the next request writes all that stays to the prompt cache again. And after three trims within a few steps Claude Code ends the turn with "Autocompact is thrashing". A refusal costs no tokens and does not count as one of the three.

Claude Code asks again before each request; a mod cannot stop that. Each step adds something that can go, so a later request brings a trim that helps. Above 95% of the window a twentieth is enough, because there is no time left to wait. The memory servers are asked for a fresh awakening at most once in five minutes meanwhile.

### While a wrap-up runs

A trim in the middle of a wrap-up would save the same part twice, and its "To file" list would come too late for the step that files such lists. So it waits for `project-wrap-up`, `wrap-up`, `update-project-memory` and `update-memory`, from the moment one of them is loaded: through a server's `read_procedure`, as a skill, or as a command. A file of that name, or the words in a message, do not count.

- It waits until the turn ends. If the turn ends with a question to you before it has saved an episode, your answer goes on with it. The mod takes it for a question when the last line ends with a question mark; after any other end, the next message brings the trim. A turn that a background task or a plugin began in between changes nothing.
- After Esc or an error it does not wait any longer.
- When it is over, the mod asks for no trim of its own. Your next message brings it. Only a trim that was refused for another reason, such as a file that could not be written, is asked for once more after Esc or an error.
- A `/compact` that you type never waits.
- That a procedure was loaded only to read it cannot be told. The trim then waits too, until that turn ends, and longer when the turn ends with a question: as long as each of your turns ends with one, and never beyond 80%.

### After a wrap-up

The next trim looks whether one of these procedures has saved an episode in the conversation, and takes its last save as a boundary:

- What stands before that save is not saved again; it is only removed. What came after it is saved as usual. When nothing did, no file is written and no fork starts.
- The note says when the wrap-up saved, and in which episode, and that the next one covers only what came after it. The next wrap-up replaces that line.

**The awakening is renewed.** It is older than the wrap-up, so its newest episode, next steps and lists are out of date. The same trim calls Munnin's `awaken` and Hermod's `awaken_coder` again, every different call that this agent made, with the same arguments, and puts the answers where the old ones stood. This takes no turn of the agent's and no question to you.

- **What goes:** the old answers and everything else in the turns that awakened this agent, such as files it read or a first job that began in the same message. The wrap-up has saved that.
- **What stays:** your own messages of those turns, and the awakening of an agent that you added.
- **All or nothing:** if one call fails, is refused, is not whole, or takes longer than 10 seconds, the old awakening stays whole, the trim goes on without it, and the next trim tries again. The same when the fresh one would leave too little to take out, or when the turn of the old one is not found. The note then says that the awakening may be out of date.
- **The largest answer:** both together may hold what a trim leaves, about 750,000 characters with a window of 1M and `keep_percent` 30, or as much as the old awakening took. One answer may have 4 MiB.
- **When not:** without a wrap-up; when the agent awakened again by itself after it; and when an agent that you added awakened in the same message.

`"renew_awakening": false` in `config.json` switches the renewal off. The boundary and the line in the note stay.

With several agents in one conversation, it has to be certain which one saved: by the agent that the call names, or Munnin's answer to it. If it is not, the trim goes on as if there had been no wrap-up, nothing is renewed, and `trims.log` says so. An answer that Claude Code put into a file is read from there. An agent that was [only read](#whose-awakening-stays) does not count.

**Workers of Einherjar's.** Einherjar sets `EINHERJAR_WORKER` to the kind of worker. Only an `ask` worker saves, as the agent it is. In any other the mod does nothing, also when it awakened an agent, and Claude compacts by itself.

It works only in conversations where Munnin's `awaken` succeeded. In any other, nothing is compacted automatically, and `/compact` is Claude's own.

What stays, unless [a wrap-up](#after-a-wrap-up) came after it:

- Everything up to the end of the turn with Munnin's first successful `awaken`. A command such as `/awaken-coder` begins a turn like a message does; one that Claude Code answers itself, such as `/compact`, begins none.
- Every other turn with a successful Munnin `awaken` or Hermod `awaken_coder` of the conversation's own agent, or of one that you added, whole, wherever it stands. So a coding half that comes later stays. What lies between such turns can still be trimmed.
- If one of those turns was interrupted, your next message continues it and stays too, until a turn ends normally.
- The request being worked on, your last message, and a tool call together with its result.

<a id="whose-awakening-stays"></a>**Whose awakening stays.** The conversation belongs to the agent that Munnin's `awaken` brought first. When that agent looks into another one's memory by itself, with `awaken` or `awaken_coder`, that is ordinary text: it goes when it is old, also out of the turn of the own awakening, and the note names it as a source to read again.

An agent that you add stays as well. That takes your own words, before the call: a message or a command that speaks of awakening and names the agent, also one typed during a job, or the message before when you only wrote "continue" or answered a question. It is remembered for the later trims. "Where is aquazone?" adds nobody.

When it cannot be told, the awakening stays, and `trims.log` says so in `others`: you spoke of awakening without a name that fits, you named the agent and Munnin's `awaken` came although you did not speak of awakening, or your words may have gone with an earlier trim.

A failed awakening call protects nothing. Hermod's `awaken_coder` alone does not start the mod, because the save needs Munnin.

## The note that a trim leaves

It stands where the removed part was, and each trim replaces it with a new one. It names:

- **The checkpoints:** which Munnin episode holds which dates, or which file holds a part until it is saved.
- **The last wrap-up:** see [above](#after-a-wrap-up).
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

The calls that renew an awakening are the ones you allowed the first time, with the same arguments, so they are not asked about; a rule or a hook of your own that denies or asks still wins.

You approve the saves by installing the mod, so a save does not stop to ask for each Munnin tool. This holds only for a call that comes from a save that the mod started and that is still running: its fork, or its own turn in the conversation when no fork could be started. The mod knows them by the client's agent id, not by a text.

| Munnin tool | Allowed for |
|---|---|
| `read_procedure`, `read_resource` | `update-episodic` and `episodic-entry-template` |
| `list_memories` | An agent that awakened in this conversation, or no agent named |
| `create_episode` | An agent that awakened in this conversation |
| `get_memory`, `prepend_episode_entry` | The episode of the last checkpoint, or one that this save listed or created itself |
| `edit_memory_metadata` | The same episodes, and only their tags |

A save may also use `Read`, `Write` and `Edit` on the mod's own files of its own conversation: the ones listed under [Files it keeps](#files-it-keeps), by their direct path. A path with `..`, a link that leads elsewhere, and another conversation's files still ask. Outside a save, the agent may read a raw part that is not in Munnin yet. Everything else asks as usual: other tools in the fork, the same tools in the conversation, and other subagents.

The mod only answers a plain permission question. If you have a rule that denies a tool or wants to be asked, or a hook that decides, yours wins; the save then fails or waits, and the file stays. Einherjar starts its workers with a rule of its own that asks about every use of a file tool. For the files above the mod answers that question too, unless your settings, the project's or an administrator's also hold an ask rule on a file tool.

## Install

```powershell
python setup-scripts/install_joro_context.py            # install or update
python setup-scripts/install_joro_context.py status
python setup-scripts/install_joro_context.py uninstall  # puts the earlier settings back
```

The mod is copied to `%LOCALAPPDATA%\Joro\context\mod`. The settings it changes in `~/.claude/settings.json` are listed at the top of [the installer](../../setup-scripts/install_joro_context.py); a backup is kept each time. Open conversations use it after a restart.

To set the limits with it: `python setup-scripts/install_joro_context.py --trim-at 60 --keep 30`. An update without them keeps what you have. It also moves over from the version that had two levels: a `trim_at_percent` that you had changed becomes the one level, and goes out of `config.json`.

**The guard.** Automatic compaction has to be on, because it is the trigger. A `PreCompact` hook refuses it whenever this mod did not answer first, so Claude's own summary never replaces the awakening. It lets a worker pass that may not save.

## Limits

| What | Usual | Where |
|---|---|---|
| The size at which a conversation is trimmed | 60 | `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` in Claude's settings, and nowhere else |
| `keep_percent`: what a trim aims to leave | 30 | `config.json` in the installed mod folder |
| `wait_until_percent`: how far a conversation may grow while a wrap-up runs; counted like the first one | 80 | `config.json`, only when you want another value |
| `renew_awakening`: whether a trim after a wrap-up renews the awakening | `true` | `config.json`, only to switch it off with `false` |
| `data_folder`: where the files below are kept | `~/.joro/context` | `config.json` |

Set the first two with the installer, as above; it refuses a pair that cannot work. An open conversation can take a new trim level at once, because Claude Code reads its settings again; `keep_percent` counts after a restart.

Claude Code counts the trim level from the window minus 20,000 tokens, and `keep_percent` counts from the whole window. With a window of 1M, 60 means a trim at 588,000 tokens and 30 means that about 300,000 stay. Every request reads the whole conversation from the cache, so smaller limits cost less per request, and a trim costs more often. `keep_percent` has to leave room for the system text and the awakening, which never go: with a small window or a long awakening, choose both higher.

## Files it keeps

Under `~/.joro/context/<session id>/`, readable by your Windows account alone:

| File | Holds |
|---|---|
| `state.json` | Session id, reply number, measured size, and where the last save ended. No conversation text. For other Joro tools. |
| `memory.json` | What the mod needs after a resume, including messages that arrived during a job and the list of removed sources |
| `part-N.json`, `part-N.md` | A part that was removed, whole and shortened. Removed once it is in Munnin. |
| `trims.log` | What became of each trim; see below. No conversation text. |

## Why was a trim refused?

Each time a trim is asked for, `trims.log` in the session's folder gets a line. The last 200 or so are kept. To read the newest ones of all sessions:

```powershell
Get-ChildItem "$HOME\.joro\context\*\trims.log" | Sort-Object LastWriteTime | Select-Object -Last 1 | Get-Content -Tail 20
```

```text
{"at":"2026-01-05T09:12:31.204Z","result":"trimmed","by":"mod","tokens":589112,"ms":251}
{"at":"2026-01-05T11:40:02.518Z","result":"refused","by":"mod","tokens":590090,"ms":64,"why":"part-2.json could not be written whole: EBUSY"}
{"at":"2026-01-05T11:40:30.102Z","result":"trimmed","by":"mod","asked":"mod","tokens":590871,"ms":240}
{"at":"2026-01-05T11:41:17Z","result":"refused","by":"guard","tokens":596377,"why":"the mod did not answer, although it worked in this session before"}
```

| `by` | Meaning |
|---|---|
| `mod` | The mod answered. `why` is `small enough`, `no safe cut`, `too little could go`, `waits, because a procedure is saving the memory of this conversation`, that no agent awakened, that Claude asked ahead of time, or an error in its own words, such as a file that could not be written. `ms` is how long it took. |
| `guard` | The mod gave no answer at all, most likely because it was not loaded. The guard refused, so that Claude's own summary does not replace the conversation. |
| `client` | `not taken`: the mod had answered the trim before this one, and Claude Code left the conversation as it was. |

`asked` is there when it was not Claude that asked: `user` for your `/compact`, `mod` for the mod's own after a reply. `awakening` is there after a wrap-up: `renewed`, or `kept:` and why. `wrapUp` is there when something looked like a wrap-up and was not taken for one: `not recognised:` and why, for example because an episode was saved without such a procedure. `others` names agents whose awakening stays because it is not certain whether you asked for it. `tokens` is the size after Claude's last answer, or `null` when that is not known. No line at all means that nobody asked, that the log could not be written, or that Claude Code ended before the mod did. A mod that hangs is replaced by Claude Code after 20 seconds and then gets its line. Agents in the background are not noted.

## What does a conversation cost?

```powershell
python scripts/conversation_cost.py <session id>                      # one conversation, its beginning is enough
python scripts/conversation_cost.py --from 2026-12-28 --to 2026-12-29 --trimmed
python scripts/conversation_cost.py <session id> --what-if 80/35 60/30
```

It reads the transcripts that Claude Code keeps anyway and shows what they would cost if paid per token: for each stretch between two trims, per request, for the forks that saved, and for each trim by itself. `--what-if` calculates other limits from what that conversation measured. It prints numbers, never a text. The prices stand with their date and address in [claude_prices.json](../../scripts/claude_prices.json); a model that is not there is shown without a price.

## Known limits

- A conversation that is above its level already when you ask for a wrap-up in your own words is trimmed at once, because no procedure is loaded yet. As a command, the wrap-up is known from the start, and the trim waits.
- Images, and files that a message attached with `@`, are not in the file of a part. The fork that starts with the trim still sees them, so they are lost only when that save fails and the part is saved from its file.
- With two agents in one conversation, the mod treats the first as the owner when it looks for unsaved parts of earlier conversations.
- A turn that awakens and then does a long job is protected whole, job included, until a wrap-up has saved it. Awaken in a message of its own.
- A failed request counts as an interruption when the client says "API Error" or "You've hit your ... limit". After another kind of failure, a next message that awakens nothing itself is not protected.
- The list of removed sources knows Claude's own file tools and MCP calls. A file that was only shown by a shell command or a search is not on it.
- The rule is for a Munnin server that is named `munnin` in Claude's settings, and a Hermod server named `hermod`.
- Without a trim nothing is renewed: a conversation that stays below its level keeps its old awakening.
- When no fork can be started, a message you type during the checkpoint turn joins that turn, and the same Munnin calls are allowed for it. If that turn is removed later, it is saved whole, so the part that it read from its file may reach Munnin twice.
- A save may add to any episode that it listed, not only to the one that fits best.
- In plan mode the client does not let a mod allow a call that writes, so a save cannot succeed there.
- Claude Code does not show a mod the text that a command stands for, only the row that names it. The mod goes by the form of that row: one that the agent answers begins with `<command-message>`, one that Claude Code answers itself with `<command-name>`. Another form in a later version has to be added.
- A forked conversation starts its own count.
- Every step of a fork reads the whole conversation from the prompt cache. A checkpoint took four or five steps in the tests.
- The dates of a part that was cut in the middle of a job end at the time of the trim, not of its last step.
- If a conversation closes while a fork or the conversation itself is saving, the save is started again later, and Munnin may then hold it twice.
- The first message after a trim writes most of what was kept to the prompt cache again.

## Development

```powershell
claude plugin validate mods/joro-context
claude plugin test mods/joro-context
python -m unittest tests.test_joro_context_guard tests.test_joro_context_installer tests.test_conversation_cost
$env:JORO_LIVE = "1"; python -m unittest tests.test_joro_context_live -v   # real sessions, costs tokens
```

`hooks/rule.ts` decides when and where to cut, `hooks/renew.ts` what a fresh awakening replaces, `hooks/sources.ts` what a cut took away, and `hooks/allow.ts` which calls a save may make; none has side effects. `hooks/words.ts` holds every text the mod writes. `hooks/register.ts` connects them to Claude Code. The live tests use a fake Munnin and a fake Hermod and never touch the real ones. No tool is allowed in advance there: the client asks as in the VS Code extension, and a scenario fails when a save has to ask.

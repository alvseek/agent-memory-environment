# joro-voice

A Claude Code mod to talk to a conversation, or type to it, while you work in another app. Hold Caps Lock, speak, let go; or tap it, speak, and tap again. Alt + Caps Lock opens a small box to type in. A small bar at the top right shows who has the PC, what you said and the latest reply. Windows only.

Speech is recognized on this PC. Nothing you say leaves it as sound, and no sound is written to disk; the recognized text goes to your conversation like typed text. A conversation is written to a file only if you open it [for reading](#reading-the-whole-reply).

## Use

Type `/talk` in the conversation that should hear you. `/talk` again, or `/talk off`, ends it; `/talk status` tells. Nothing starts before that. Only one conversation has voice: switching it on in another one moves it there.

| You do | What happens |
|---|---|
| Hold Caps Lock, speak, let go | The text is sent about a second after you let go. For short commands, or with other people in the room. |
| Tap it, speak, tap again | The same, with your hand free meanwhile. For longer talk. |
| The same with Shift | The words go into a box below the bar, where you [can change them](#changing-the-words-before-they-are-sent). Enter sends them. |
| Ctrl + Caps Lock | Opens the conversation for reading. |
| Alt + Caps Lock | Opens a box below the bar [to type in](#typing-instead-of-speaking). |
| Caps Lock + Space | Stops the reply, like saying "stop" alone, [without a word](#stopping-with-the-key). |
| Say "cancel" | What you said before it is dropped. |
| Say "stop" | The running command and the reply end. Background work and Einherjar's workers go on. The Bridge halts too if an agent has reserved the PC, or if that is not known. |
| Say "stop everything" | The same, and the background commands and agents of this conversation end too. The Bridge always halts, and every other agent that the bar knows of is interrupted, such as Einherjar's workers; they stay open. |
| Say "yes" or "no" while the bar asks "Did you mean to take over?" | Answers the Bridge: you take over, or the agent goes on. It is not sent to the conversation. |

Your words appear in the bar while you speak.

**Whom you talk to** stands at the right end of the bar's first line: the agent of this conversation, once one has awakened in it. At the left stands who has the PC, which is another matter. How to talk to another agent: [below](#talking-to-another-agent).

**The time before the name** tells how old that agent's prompt cache is: `30m Admiral`. It is orange once the cache's lifetime is over; your next message then has to be read in anew, which costs more of your usage.

- **It counts from the last request,** because the lifetime does. That is when Claude began the last step of its reply, so after a long answer it does not begin at zero. Every request counts, also in a turn that a background task began.
- **Nothing stands there** in the first minute, while a reply runs, and when the time is not known. When there is no room beside the words about the PC, minutes are left out first, then the whole time.
- **The lifetime is the one that Claude Code reports** for the last request: an hour, or five minutes. For other agents it is the one in `cache_minutes`, and so an assumption; for a platform that is not named there, nothing turns orange.
- **With another agent** it is known from the first request that goes out while you are with it. Before that, nothing stands there.
- **The dot shows none of it,** and the time opens nothing. You see it when the bar is open, so also as soon as you press the key, before you speak.

**Another agent's question.** When this agent brings you a question of another one, such as a worker of Einherjar's, the bar shows it in pink until it is answered. Answer in the conversation, by voice or typed; the agent passes it on.

### Speaking while Claude works

Your words join the running reply when its running step ends, and that can take minutes. Until then the bar says "Received, not yet with Claude. Waits for the running step to end". The line goes away when they are in the conversation. That is all the client tells; whether Claude has read them shows only in its answer.

- **The reply ends first:** your words begin a new one.
- **You say "stop":** they still go in, but the reply ends, so no answer comes. The bar says so. Claude sees them with your next message.
- **You press Stop in Claude's panel:** the client drops waiting words. They come back to the bar as "Not sent". From then on it takes no spoken words until you type something there; after that, a tap sends yours.
- **The conversation is compacted or trimmed:** they arrive as usual.
- **Claude closes while they wait:** they are lost with it.

### The key

- A press shorter than 0.35 seconds is a tap, a longer one a hold. Recording begins at the press either way, so no word is lost while that is still open.
- While voice is on, Caps Lock never switches capitals or its light, and no app sees it. If capitals are on when voice starts, they are switched off first. When voice ends, also by a crash, the key works as usual.

- Shift counts at the first press or at the last one, or at any moment while you hold the key, and you may let go of it at once. Ctrl, Shift and Alt themselves reach the app in front as usual; only Caps Lock is caught, and a Space pressed while you hold it.

### Stopping with the key

Hold Caps Lock and tap Space. That does what "stop" does when it is all you say, from any app: it ends the reply of the one you are with, here or [at another agent](#talking-to-another-agent), and the command that runs for it. The bar says "Stopped.". However long you hold the two, it stops once; another tap of Space stops again. If you press any other key meanwhile, except Shift, Ctrl and Alt, Space is an ordinary key until you press Caps Lock again.

- **Space first** works too: hold it, then press Caps Lock. The app in front, or the text box if it is open, has got that Space already. With Caps Lock first it gets nothing. Any other Space is typed as usual.
- **What you said while you held Caps Lock** is not sent. It waits in the bar as "Not sent", [as after the half hour](#after-a-tap). If you said nothing, nothing stays.
- **While it listens after a tap,** holding Caps Lock ends that listening as always, and with Space your words wait as "Not sent". With Space first it goes on listening. So that Space can still come, the words of a second tap are sent when you let go.
- **With Shift, Ctrl or Alt** it stops as well. Ctrl and Alt with Caps Lock have then opened the page or the box already, unless Space came first.
- **The text box** stays as it is, with your words in it. So do words marked "Not sent". A message that you had sent is not taken back: if it is still being written down, it begins a new reply.
- **When no reply runs,** there is nothing to end. The bar says "Stopped." all the same, and the Bridge halts as after a spoken "stop".

### After a tap

- **Pauses:** think as long as you like. It listens until you tap again, and everything you said arrives as one message. The bar stays open meanwhile, with its blue edge and "Listening until you tap again".
- **Half an hour** after the first tap the listening ends by itself. Nothing is sent then. The bar keeps your words, marked "Not sent".
    - **Tap** to send them, or tap with Shift to change them in the box first.
    - **Hold** and speak to add to them; letting go sends both together. Hold and say "cancel" to drop them.
    - After five minutes they move to the chat as a notice, so that a later tap does not send old words by surprise.
- **Commands** work without another tap: "stop" and "stop everything" act after you pause for 0.6 seconds. After "stop" or "cancel" alone, three seconds of silence end the listening. If you go on speaking instead, it is ordinary text again.
- **A short sound,** two soft knocks, tells you that listening ended and you did not end it: at that limit, after a stuck key, or when the microphone or the engine failed. The words are kept as "Not sent". There is no sound when you end it.
- **If you want a pause to end it,** set `tap_silence_seconds`. The words are then kept as after the half hour, with the same sound.

What you said is sent, or cancelled by you, or shown as "Not sent". When voice ends before that, or the engine fails, or "stop" came after it in the same breath, it goes to the chat as a notice, which the agent does not read. Only a crash of the speech program can lose words.

"Stop" and "cancel" count only as a sentence of their own. "Don't stop the server" and "click on cancel" are ordinary text. What follows them in the same breath is sent: "Stop. Use the other file."

A very short press, silence or noise sends nothing.

### Changing the words before they are sent

With Shift, the words go into the box below the bar, the same one that Alt + Caps Lock opens. It opens with them and has the keyboard, the cursor behind the last word. Change what you like, then press Enter to send, or Esc to close it and keep them for later.

- **What stands in the box already** stays, and the new words come after it. If it is open, they go in there.
- **Nothing is sent before you press Enter,** and "stop" is a word like any other there: it stops something only when it is all that stands in the box and you press Enter. To stop at once, say it without Shift. "Cancel" still drops what you said.
- **They count as typed:** they carry no `[spoken]`, and go to the one you are with, as all that you type there. A "yes" answers only the question that stood there when you began.

### Typing instead of speaking

Alt + Caps Lock opens a text box below the bar, over whatever app you are in. Type, press Enter, and you are back in that app; the answer comes in the bar.

- **Enter** sends, **Shift + Enter** makes a new line. The box grows up to ten lines and then scrolls.
- **Esc,** the same key again, or a click into another window closes it. Your words stay in it for the next time, and the bar says so. They are kept only while voice is on: when it ends, they go to the chat as a notice, which the agent does not read.
- **"stop", "stop everything" and "cancel"** do the same as spoken, when they are all you typed. Spoken words that wait as "Not sent" go on waiting, except after "cancel".
- **The message is your typed text** and carries no `[spoken]`. If the conversation does not take it, it comes back into the box and the bar says why. Claude's own commands, such as `/compact`, work only in Claude's text box.
- **An agent that controls the PC** pauses when you type, as after any key you press. It goes on when you say so.

You can speak while the box is open, and Caps Lock alone, held or tapped, works as ever.

### Talking to another agent

There are several ways, and each needs a connector that can do it, see [How it works](#how-it-works):

| Way | For example |
|---|---|
| Say it, or type it in the box at the bar, as all you say | "Talk to the architect", "Switch to Unreal", "Let me speak with Unreal"; "Back to Admiral" or "Back home" |
| Ask the agent at home | "Let me talk to the one who builds the text box." The bar then says who switched you |
| Ask the agent that you are with, only to bring you back | "Okay, bring me back to Admiral, nothing to report." It needs a connector that can do it |
| The command, in the chat or in the box | `/talk --switch claude aa75`, `/talk --switch claude` for a list of all, `/talk --switch home` |

A name counts by whole words of it: "architect" finds "Software Architect". When several match, the bar lists them with numbers; say or type one. A name that fits nobody is never guessed: the bar tells who is open, and your words stay with you, not sent. Three words or more that fit nobody, or a name with something behind it, are no name but a message: "Talk to the architect about it". A sentence such as "Switch to dark mode" or "Tell the architect to switch to Unreal" is a message like any other.

While you are there, its name stands in violet in the first line, and everything is about that agent: your words, "stop", the reply, the line that tells how it goes on, and the page that Ctrl + Caps Lock opens.

- **It is at work:** the bar asks "Say wait or interrupt". Wait: your words go in when it has finished. Interrupt: they go in at once, and what it did ends. If it finishes before you choose, they go in then. "Cancel" drops them.
- **It asks for permission:** the question stands in pink with "yes or no?". Any word that agrees or refuses answers it, such as yes, go, proceed, allow, okay, or no, don't, deny. It has to be all you say. A longer sentence approves nothing and goes to the agent. Your answer counts only for the question that stood there when you began to speak or to type. That holds also when the words had to wait: a "yes" that you send with a later tap, or that lay in the closed box, never answers something newer. The bar then says so, and you say it again.
- **You see all of what you allow.** The question is shown whole, however tall the bar gets, and what cannot be seen gets a sign: a blank at the end of a line is `␣`, and others appear by their number, such as `<202E>`. A tab inside a line looks like four blanks, so a change from one to the other cannot be seen. If it is taller than the screen, or the connector says that something is missing in it, the bar tells you, and only a no counts. For a yes, read it with Ctrl + Caps Lock, then go back home and say it there.
- **When you leave,** the agent writes a short note, and home gets it: what was decided, what is open, and which of its instructions you changed. It goes in as written by that agent, not by you. When none comes, home reads "They talked, no note came". When you said nothing there, home hears nothing.
- **The agent brings you back** when you ask it to in your own words. The bar shows the last thing it said. With "nothing to report" nobody writes a note, and home reads only that you talked and that there is nothing to report. If you go on speaking or typing before it has finished, you stay. The exact "Back to Admiral" needs no agent, so it also works while one is busy or hangs.
- **"Keep it between you"** is a word to the bar, and the agent does not hear it. "private" stands beside the name, no note is asked for, and home reads only that you talked and keep it to yourselves. It holds for this talk; "not private any more" takes it back.
- **At home something happens:** the last line tells "Admiral has a new reply" when a reply is finished, or "Admiral asks you something" while a permission question waits in Claude's panel.
- **It closes:** you are at home again, and the bar says so. Words that did not get in come back to you, also when you had left it already, and never go to somebody else.

### While you wait for the answer

One line between your message and the reply tells how the reply goes on, with the time since it began. Its spot stays free when there is nothing to tell, so that the reply below it does not move. The ring beside it turns only while something is known to go on.

| The bar says | What is known |
|---|---|
| "Received, not yet with Claude" | Your message waits for the running step to end; see below. It stands here instead of what Claude does meanwhile |
| "Your message is in the conversation. Waiting for Claude" | It is in, a request is on its way, and nothing came back yet |
| "Claude thinks", "Claude writes", "Claude runs Bash" | Pieces of the answer arrive, or a tool runs |
| Yellow: "No sign for 0:20" | Nothing arrived for 15 seconds or more. Long thinking usually sends something every second or two; a dead line and a slow server look the same until the client gives up on the request |
| Yellow: "No internet, or Claude is overloaded. Trying again (4)" | A request failed. The client tries up to ten times and does not tell the mod why |
| Yellow: "Bash waits. Look at Claude's panel" | Claude called a tool that did not start within 3 seconds, most often because it asks for your permission |
| Green: "The reply is complete" | The turn is over. What Claude says between two tools does not end it. The line fades out after five seconds and leaves its spot empty |
| "Stopped", or red "Ended with an error" | No more is coming. It stays until the bar shrinks to the dot, or your next message |

While a message that you sent from here is being answered, the bar stays open. For one that you typed in Claude's own panel it shows the same, but shrinks as usual.

### Reading the whole reply

The bar shows the first paragraph of the latest reply, with its bold words in bold. Claude is asked to begin with one or two short sentences that carry the answer, and to write the complete reply after them. When there is more, the bar says so.

Ctrl + Caps Lock opens the conversation as a page, in a window of its own in your browser (Chrome, Edge, Brave or Vivaldi; with another one, Edge). The newest exchange stands at the bottom: first what you said or typed, then the complete reply, with tables, code and Mermaid diagrams. What you say or type always begins a new exchange, also in the middle of a reply, and what Claude writes after it stands below it.

- **New text appears by itself,** a reply paragraph by paragraph while Claude still writes it. A code block, a table or a diagram comes when it is complete.
- **At the bottom the page follows.** Further up, what you read stays in its place, and a button tells that there is something new below.
- **The tools that Claude used** are folded into one line, such as "Used 3 tools: Bash, Read". A click shows the commands. Their results are not there.
- **Words on their way:** spoken words that still wait are there at once, marked "waiting, not yet with Claude". Words that you typed in Claude's panel during a reply appear when they go in, because the client tells of them only then.
- **Pressing the key again** brings the same window forward, and leaves it where you had scrolled to. There is one window for all conversations: it changes to another one only when you press the key there.
- **At the top right stands "Live"** while voice is on in this conversation. Otherwise it says that it is not live and why; the page still shows what is stored, and goes on by itself, within a few seconds, when voice is back.

A `/compact` or a trim by joro-context takes nothing from the page. After a restart the client itself gives back only what lies after the last trim, so what is stored is kept, and what is newer is added. From the start of a conversation, the mod keeps its last exchanges in memory, also while voice is off, so that `/talk` finds them.

The page of another agent looks the same, in the same window, with its name in violet. It also shows what others told that agent, such as its task, and the question that it asks you, whole. You answer at the bar. When you leave, the page keeps the conversation and says that it is not live; when you are there again, it goes on. A connector that cannot do this writes a page of its own, which opens with the program that Windows uses for such a file.

**What is on disk:** one file for each conversation in which you pressed Ctrl + Caps Lock, `%LOCALAPPDATA%\Joro\voice\reading\joro-talk-<id>.js`, with the last 200 exchanges and the commands of the tools, but not their results. Credentials that the client finds in them are masked, and so are values whose name says password, secret, token or the like; a command can still hold what you would not show to others. The file lies in your Windows profile, so other accounts cannot read it, except administrators; any program of yours can. Files not changed for 14 days are removed when voice starts anywhere, and uninstall removes all. If you delete one, it comes back only when you press the key again. Until 2026-12-31 the page was Markdown for VS Code; such a file is taken over the next time voice is on in its conversation. Claude Code keeps its own transcripts of every conversation in any case.

## The bar

| Dot | Words beside it | Meaning |
|---|---|---|
| Green | "Bridge connected - no agent using it" | No agent has reserved the mouse and keyboard |
| Yellow | "Bridge connected - agent preparing" | An agent has reserved them and has not used them yet |
| Red | "Bridge used - " and the title of the task | The agent has begun to use them. It stays red until the task ends. A title of more than 80 characters is cut |
| Pink | "Bridge connected - waiting for your answer." and what it is about | The agent goes on only after your word: you or an agent stopped the Bridge, you took over, or it asks "Did you mean to take over?" |
| Grey, crossed out | "The Bridge is not running" | |

Yellow needs a Bridge that reports the first input. With an older one the dot turns red as soon as an agent reserves.

A blue edge means that it listens, and the line beside it says until when: "while you hold" or "until you tap again". A yellow edge means that words are not sent.

It shrinks to the dot when nothing changed for 12 seconds and nothing waits for you. A new reply keeps it open for a minute, so that you can read to the end; what else the bar shows then stays with it. When you begin to speak, that minute is over and the 12 seconds count again. It never takes the focus, clicks go through it, and it is not in screen pictures. An app that owns the screen exclusively, as some games do, covers it; use borderless window mode there.

After the Bridge was halted it refuses input until the agent resumes it on your word, so the dot stays pink until then.

## Install

[The setup of a PC](../../README.md#set-up-a-pc) installs voice with an engine that is already built. From a checkout, by hand:

```powershell
powershell -ExecutionPolicy Bypass -File setup-scripts/build_voice_engine.ps1   # once: the speech engine
python setup-scripts/install_joro_voice.py                                      # install or update
python setup-scripts/install_joro_voice.py status
python setup-scripts/install_joro_voice.py uninstall
```

Open conversations know `/talk` after a restart. The mod is copied to `%LOCALAPPDATA%\Joro\voice\mod`, and that folder is added to `CLAUDE_CODE_PLUGIN_DIRS` in `~/.claude/settings.json`, with a backup. Uninstall leaves the engine, and settings or names you edited.

**The engine** is whisper.cpp 1.9.6 with Vulkan and the model medium.en q5, which knows [English only](#other-languages), in `%LOCALAPPDATA%\Joro\voice\engine`. There is no official Windows build with Vulkan, so the script builds it. It pins the source commit and the hash of each download, and replaces an existing engine only after the new one recognized a sample. Other models in that folder are kept.

**An engine from before 2026-12-30** has only the older model, large-v3-turbo q5. Get the new one before you update the mod; nothing is built, and voice may stay on:

```powershell
powershell -ExecutionPolicy Bypass -File setup-scripts/build_voice_engine.ps1 -ModelOnly
```

**Back to the older model:** add `"engine_model": "ggml-large-v3-turbo-q5_0.bin"` to `config.json` in the installed mod folder, and switch voice off and on. Without that line it is medium.en again.

## Names

Edit `%LOCALAPPDATA%\Joro\voice\words.txt`; the next press uses it.

```text
Unreal
Hermod: her mod
Munnin: Munin, Monin
```

Every name is given to the engine as a hint. What stands after the colon is replaced by the name, exactly and as whole words: "her mod" becomes Hermod, "her model" stays. So list nothing that could stand in an ordinary sentence.

## Other languages

Speak English. The engine cannot recognize another language, and it does not notice when it hears one: it writes down fluent English sentences that nobody said.

It knows English only on purpose. The older model, large-v3-turbo, knows a hundred languages, and being told "English" is no more than advice to it: with an accent it sometimes wrote an English sentence down in Indonesian, translated. Measured on 2026-12-30, with the names in `words.txt` as the hint:

| Came out in another language | large-v3-turbo q5 | medium.en q5 |
|---|---|---|
| English with an Indonesian or Malay accent, 85 pieces of 2.5 seconds | 1 | 0 |
| Indonesian speech, 14 recordings | 12 | 1 |

An accent is still harder than none: twelve such speakers reading 69 words each gave 46 wrong words of 828, against 44 with the older model. Single words of another language in an English sentence were not measured.

## Settings

`config.json` in the installed mod folder. Switch voice off and on after a change.

| Name | Usual | Meaning |
|---|---|---|
| `talk_key` | `capslock` | Also `ctrlleft`, `ctrlright`, `shiftleft`, `shiftright`, `altleft`, `altright`, `f1` to `f24`. Set `BRYES_TALK_KEY` for the Bridge to the same word, or it takes each sentence for your hand on the keyboard. |
| `tap_seconds` | 0.35 | A shorter press is a tap |
| `tap_silence_seconds` | 0 | Without a voice, until a listening after a tap ends. 0: a pause never ends it |
| `end_sound` | `true` | The sound when listening ends and you did not end it |
| `unsent_seconds` | 300 | Until words that wait in the bar go to the chat |
| `bridge_url` | `http://127.0.0.1:8110` | Only an address on this PC |
| `monitor` | `primary` | `front`: the monitor with the window you work in |
| `idle_seconds` | 12 | Without a change, until the bar shrinks |
| `reply_seconds` | 60 | That a new reply keeps the bar open, unless you speak |
| `cache_minutes` | `{"claude": 60}` | How long a prompt cache lives after a request, by platform. Used where the agent's program does not tell it |
| `longest_seconds` | 180 | A key held longer is taken to be stuck: the words are kept, not sent |
| `longest_tap_seconds` | 1800 | The same limit after a tap |
| `python` | the one that installed it | Runs the speech program |
| `engine_model` | `ggml-medium.en-q5_0.bin` | The model, a file in the engine's folder |
| `engine_folder`, `words_file`, `journal_file` | beside the mod | Only if you moved them |
| `allow_unattended` | not set | `true` lets voice start where the client says that nobody is at the session |

## How it works

`/talk` makes the mod start the speech program as its own child process, and the two talk over its input and output. The program catches the key, records, asks the engine and draws the bar. If it ends for whatever reason, the key works normally again, the bar is gone and the engine ends with it. For Caps Lock it catches the press, its repeats and the release, so Windows never learns of them, and the same for a Space pressed while Caps Lock is held. When Space came first, it catches only the repeats.

- **Long speech** is recognized in pieces of at most 14.5 seconds. A piece ends in the middle of a pause. Where there is none, two pieces overlap by 2.5 seconds, and their texts are joined inside the stretch where they agree.
- **A pause is not recognized.** Four seconds after your last word, what you said becomes a finished piece, and the next one begins shortly before your next word. While you think, the engine does nothing. Loud typing, clicking or knocking close to the microphone can still wake it, and then it may write down a "You".
- **While you speak** the engine looks at the sound so far about once a second. If you paused before letting go, the last look already is the final text.
- **Silence**: Whisper writes "you", "Thank you" or a name from the hint when it hears noise, and is sure of it. So the program itself checks for a voice, by pitch, before it asks the engine.
- **A lone short word** gets a second look with a hint that names the commands and the words that sound like them, because a "stop" whose beginning is lost can come out as "then". Only a command can come of it. It adds up to a second to such a word. With it, three synthetic voices under hard conditions and a hundred real people gave no "stop", "stop everything" or "cancel" that the engine missed. The price: 14 of 228 other synthetic short words became a "stop", most of them "stock", "shop" and "stopped", but none of 190 from real people.
- **A quick "stop"** often has a vowel that changes too fast for a sure pitch. So a short sound that is only perhaps a voice goes to the engine too, while there are no words yet, and nothing but "stop", "stop everything" or "cancel" counts. Of 411 recordings of real people saying "stop", the check for a voice dropped 64; 61 of these now count. None of 480 single noises, such as a key, a click, a knock, a cough or a breath, became a command this way, and no other word of real people did. Synthetic words whose beginning was cut off did: "stopped" three times and "top" twice.
- **Stop** goes to the conversation at once. Beside that, the program asks the Bridge whether a task has the PC, and halts it if so; a slow Bridge delays nothing. In the conversation, the running tool is answered with "Stopped by the user" and then the turn is ended; ending only the turn would leave the command running.
- **The text box** is a window of its own, because the bar never takes the keyboard. Windows lets a program come to the front only after input of its own, so it first sends a mouse move of no distance. It gives the keyboard back when you let go of Enter or Esc: a held key repeats, and the app would get the rest. The app has seen Alt go down, and would open its menu if nothing came before Alt goes up; so it gets a key code that belongs to no key.
- **The bar** is drawn with Windows' own functions. Tk activates its first window by itself, and that took the keyboard from the app in front.
- **Waiting** is known from the client's answer to the mod's own call: it comes at the moment the words enter the conversation, and it is a refusal when they are dropped. Words without an answer after 0.4 seconds are shown as waiting.
- **How the reply goes on** is read from the client's own events: a turn begins and ends, a request goes out, pieces of the answer arrive, a tool begins. A failed request leaves a notice without a reason. Signs of life go to the bar once a second at most, and only the ring is painted again between them.
- **The age of the prompt cache** comes from the client, which tells after each request when the cache runs out and how long it lives. After a restart it tells nothing until the next request. So the mod keeps the last one of each conversation in its own store in Claude's folder, also while voice is off: a time and a lifetime, under the conversation's id. Those older than 14 days go when voice starts. For another agent, voice notes the time when its connector tells that a request went out.
- **Other agents** come from connectors: programs that announced themselves in `%LOCALAPPDATA%\Joro\voice\connectors`, one small file each. They are started with voice, talk over input and output, and end with it. joro-voice knows only the agreement with them, [agent-connector.yaml](../../tests/joro_voice/agent-connector.yaml), and no product behind it. Until Einherjar brings a connector of its own, `speech/workers.py` does its part from inside, with the same messages. A connector can take its place; when that connector ends, or does not carry out a "stop everything", the part inside does it again.
- **The page** is a file, `page/talk.html`, that reads the stored conversation from another one. While voice is on, the program tells it over a WebSocket on 127.0.0.1 what is new, at the moment it is there; with 200 exchanges on the page, new text was painted after 20 to 25 ms, at most about 100 (2026-12-31). The port and a secret are new each time voice starts and stand in `reading/live.js`; only while the page has no connection, it looks there every two seconds. Text of agents is Markdown without HTML, and no picture is loaded. The browser is told to run only scripts that are files of this PC and to let the page reach nothing but that connection.
- **After a trim** the client puts every row that was kept into the conversation again: first a boundary row, then these. A real reply comes only from a model request, and none runs meanwhile. So from the boundary until the next request, replies are old ones and go neither to the bar nor to the page. No texts are compared for that.
- **Spoken text** is sent as your own words and begins with `[spoken]`, so that the agent asks about an odd sentence instead of guessing.

**Why a listening ended** is written to `%LOCALAPPDATA%\Joro\voice\listening.log`, one line each, and a second one when Space came after the tap that ended it: the time, the reason (such as `tap`, `let go`, `stop key`, `command`, `limit`, `stuck key` or `microphone failed`), whether the words were sent or kept, how long it lasted, and the seconds since your last word. No words and no sound. It keeps the last few hundred lines, stays on this PC, and uninstall removes it.

## What another program on this PC could do

| Way in | What stops it | What remains |
|---|---|---|
| The engine's port | It listens on 127.0.0.1, on a free port, and answers only under a random path. Before sound is sent, the program checks that the port belongs to the engine it started. | A program under your own account can read the path from the engine's command line. It could then use the engine, swap its model or slow it down. It cannot read your sound or your words there. |
| The page for reading | Your Windows profile keeps other accounts out. | A program under your account can read it, and change it: do not take its text for Claude's word if you do not trust what runs on your PC. |
| The page's connection | It listens on 127.0.0.1, on a free port that is new each time, and answers only to the secret, to its own address, and to a page that is a file. A web site is refused, and gets no permission to ask. It only shows: what a page sends is thrown away, so nobody can make Joro do anything through it. | A program under your account can read the secret from `live.js`, and then the conversation, as it can from the file itself. |
| Commands to the conversation | Nothing listens for them: only the child process can send. | A program under your account that can change the installed files, `config.json` included, can change what runs. The same is true of Claude's own settings. |
| The connectors | Only what lies in that folder of your profile is started, and only an .exe named by its full path, without a shell. | A program under your account can put a file there, and voice starts what it names. The same is true of the installed files. |
| The key | A program can send Caps Lock, and so open the microphone, after a tap for up to half an hour. The bar shows that it listens. | It would need to be heard as well to say something. Sound from a loudspeaker is heard like a voice. |
| The Bridge's address | Only this PC is accepted. | A program that takes the Bridge's port first can show wrong colours and ignore a stop. The stop of the reply does not depend on it. |

## Known limits

- The age of the prompt cache tells when its lifetime is over, not whether the cache is used: a trim, another model or other tools make the next request read anew as well. A background copy that reads the same cache may renew it unseen, and then it is younger than the bar says.
- "Private" binds joro-voice only. The agent remembers the talk and may tell of it when home asks, and its transcript holds it.
- What a yes allows is what the connector writes. joro-voice cannot check whether that is all of it.
- When the window is reloaded while you are with another agent, home may not hear of that talk.
- "Switch to" with a capital letter behind it, as in "Switch to French", is taken for a name while other agents can be reached. The bar then says that nobody is called so, and a tap sends the words as they are.
- The names of open agents are a hint for the speech engine. In our measurement with synthetic voices they made names certain and took nothing from other sentences or from "stop". A name that sounds exactly like an ordinary word can still take its place, so give agents names of their own.
- A "yes" to somebody in the room, while it listens and an agent asks, answers that agent.
- The microphone opens when you press the key, never before. Wait for "Listening", or the first word can be lost.
- Windows does not show keys to other programs while a window running as administrator is in front. The talk key does nothing there, and that window gets it: Caps Lock switches capitals there.
- Pressing Ctrl, Shift, Alt or Space is a key press by hand for the Bridge, also when Joro catches the Space, which knows only the talk key itself, and so is what you type in the box. If an agent is using the PC, any of these pauses it. When the bar asks "Did you mean to take over?", say no; typing it is a hand on the keyboard again.
- When Windows does not tell Joro that you let go of Caps Lock, because a secure screen or a window running as administrator came up, a Space within the next 2 seconds still stops the reply and does not reach the app. If Space, Ctrl, Shift or Alt was the last thing pressed while Joro still took Caps Lock to be held, that lasts longer: until you press any other key or Caps Lock.
- Over a game that owns the screen exclusively the text box is not for use: the game may minimize, or cover it. Use borderless window mode.
- On a keyboard whose right Alt is AltGr, use the left one: Windows takes the other for Ctrl + Alt, and that opens the page.
- What the client does with waiting words was measured with Claude Code 2.1.357, and the reasons it gives are recognized by their wording. With another wording the words still come back, only the advice is missing.
- When a typed and a spoken message wait together, the client may let the typed one in first and give the spoken one a reply of its own.
- `/clear` ends voice, and the page says so. Type `/talk` again; the page changes to the new conversation when you press the key.
- When a request fails in the middle of a reply, the paragraphs that were already on the page go, and the reply begins anew.
- "Stop everything" ends what this conversation started through Claude Code, and interrupts the agents that connectors know, which stay open. Any other agent or program that runs on its own goes on; the Bridge is halted for it as well.
- Voices from a loudspeaker or another person count as yours while it listens. After a tap that can be for a long time: they are written down with your words, and a "stop" from them counts.
- If you forget the second tap, it goes on listening for up to half an hour. The bar shows it all the time.
- After voice has ended, press Caps Lock once if capitals should be on.
- The dot is green for an agent that uses the Bridge without reserving it.
- The engine uses the graphics chip for up to a second at a time while you speak, which a game can feel.
- While the mod is installed, web fetches and searches do not move to the background by themselves, and MCP tools show no live output. The client does this whenever a mod can stop a tool.

## Development

```powershell
claude plugin validate mods/joro-voice
claude plugin test mods/joro-voice
python -m unittest tests.test_joro_voice_speech tests.test_joro_voice_bar_drawing tests.test_joro_voice_box tests.test_joro_voice_talks tests.test_joro_voice_connectors tests.test_joro_voice_installer
python -m unittest tests.test_joro_voice_page                              # the page in a headless Chrome; needs Playwright, and shows nothing
python -m unittest tests.test_joro_voice_progress                          # real sessions against a made-up API, cost nothing
$env:JORO_LIVE = "1"; python -m unittest tests.test_joro_voice_live -v     # real sessions, costs tokens

# With the real engine and synthetic speech; none of these opens the microphone or catches a key
powershell -File tests/joro_voice/make_speech.ps1 -Folder $env:TEMP\joro-speech
python tests/joro_voice/measure.py $env:TEMP\joro-speech
$env:JORO_VOICE_WAV = "$env:TEMP\joro-speech"; python -m unittest tests.test_joro_voice_whole -v
# To try another engine folder or model first: JORO_VOICE_ENGINE, JORO_VOICE_MODEL
python tests/joro_voice/measure_hint.py $env:TEMP\joro-hint                  # what agents' names in the hint do; about 8 minutes
python tests/joro_voice/bar_picture.py bar.png 1.75 "**Done**. It works."   # draws the bar into a file and shows nothing
python tests/joro_voice/box_check.py                                       # opens the text box ten times and takes the keyboard meanwhile
python tests/joro_voice/bar_check.py                                       # shows the bar for a second; do not switch windows meanwhile
```

| Part | Does |
|---|---|
| `speech/gesture.py` | Hold and tap: when a listening begins and ends |
| `hooks/register.ts`, `hooks/talk.ts`, `hooks/reading.ts` | The mod; the messages and texts, and the conversation for reading, both without side effects |
| `hooks/old-page.ts` | Takes over a page from before 2026-12-31; not needed any more from 2027-01-15 on |
| `page/` | The page that shows a conversation, with [markdown-it](https://github.com/markdown-it/markdown-it) 15.3.0 and [Mermaid](https://github.com/mermaid-js/mermaid) 13.0.0, both MIT, unchanged. Its colors are GitHub Primer's |
| `speech/pages.py`, `speech/live.py`, `speech/browser.py` | The conversations in their files and on the page; the connection to it; its window |
| `speech/said.py` | The conversation with another agent, put together from what its connector tells |
| `speech/voice.py` | The program: connects the parts, and describes the messages |
| `speech/listen.py`, `speech/words.py` | When to ask the engine, and where to cut; what the words mean |
| `speech/sound.py`, `speech/talk_key.py` | Microphone and voice check; the key |
| `speech/chime.py`, `speech/journal.py` | The sound at an end that was not yours; why each listening ended |
| `speech/talks.py` | Whom he is with, and what goes back and forth there |
| `speech/agents.py`, `speech/connectors.py`, `speech/workers.py` | Whom he can see, the programs that lead to them, and Einherjar's workers until it has a connector |
| `speech/progress.py` | What is known about the running reply, in words |
| `speech/cache.py` | How old a prompt cache is, and whether its lifetime is over |
| `speech/box.py` | The text box at the bar, and handing the keyboard over and back |
| `speech/engine.py`, `speech/bridge.py`, `speech/bar.py`, `speech/panel.py`, `speech/windows.py` | The engine's process, the Bridge, the bar and its window, and other calls to Windows |

It needs Python 3.12 or newer and no packages: Windows itself records, catches the key and shows the bar.

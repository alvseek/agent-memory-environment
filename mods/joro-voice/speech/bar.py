"""The bar: who has the PC, his last sentence, the latest reply. It shrinks to a dot when idle.

It never takes the focus, clicks pass through it, and it is not in screen pictures.
"""

import itertools
import math
import re
import time

import bridge
import progress

SAID_MOST, REPLY_MOST = 150, 700
WHOLE_MOST = 20_000                  # signs; more fit on no screen
BOX_ROOM = 290                       # below the bar for the text box, at its tallest
MARGIN, WIDTH, DOT = 12, 420, 26     # at a scale of 100%
COLOURS = {"green": "#3fb950", "red": "#f85149", "yellow": "#e3b341", "grey": "#8b949e", "pink": "#ff6db3"}
_LISTENING = "#58a6ff"
_DOTS, _STEP = 8, 0.125   # of the ring that turns, and seconds for each step
_BACK, _TEXT, _FAINT = "#161b22", "#f0f6fc", "#a5afba"
_COLD = "#ff8c37"         # the age of a prompt cache whose lifetime is over
_WIDEST_AGE = "9h 59m"
_WORDS_LEAST = 90         # at a scale of 100%, for the words about the PC: the age is left out before that, and then a long name is cut
_AWAY = "#d2a8ff"         # the name of an agent that is not the one at home
_RING = "#58a6ff", "#3f77b5", "#2c5078", "#24384f"


def place(work, scale, width, height):
    """The top left corner, for the top right of a monitor's free area."""
    left, top, right, _ = work
    margin = round(MARGIN * scale)
    return max(left, right - width - margin), top + margin


def _tidy(letters):
    """Letters with their weight as parts: no space at the ends, and one between words, also where the weight changes."""
    kept = []
    for letter, is_bold in letters:
        if not letter.isspace():
            kept.append((letter, is_bold))
        elif kept and kept[-1][0] != " ":
            kept.append((" ", is_bold))
    if kept and kept[-1][0] == " ":
        kept.pop()
    return tuple(("".join(letter for letter, _ in part), is_bold) for is_bold, part in itertools.groupby(kept, key=lambda each: each[1]))


def _letters(parts):
    return [(letter, is_bold) for text, is_bold in parts for letter in text]


def words_of(parts):
    return "".join(text for text, _ in parts)


def parts_of(text):
    """Markdown as one line of plain words, in parts: each is a text and whether it is bold."""
    text = re.sub(r"```.*?(```|$)", " (code) ", text, flags=re.S)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(?m)^\s*(?:#+|[-*+]|>)\s+", "", text)
    text = re.sub(r"`[^`]*`", lambda code: code[0].replace("**", ""), text)  # asterisks in code make nothing bold
    pieces, letters, is_bold = text.split("**"), [], False
    ends = [at for at, piece in enumerate(pieces[:-1]) if piece and not piece[-1].isspace()]  # a mark here can end a bold part
    for at, piece in enumerate(pieces):
        letters += _letters([(piece.replace("`", ""), is_bold)])
        if is_bold:
            is_bold = at not in ends
        else:  # a mark begins one when it stands close to its words and another one ends it
            is_bold = bool(ends) and ends[-1] > at and not pieces[at + 1][:1].isspace() and pieces[at + 1] != ""
    return _tidy(letters)


def shortened(parts, most):
    """Cut after the Markdown is read, so a cut inside a bold part leaves no asterisks and stays bold."""
    letters = _letters(parts)
    if len(letters) <= most:
        return parts
    cut = _tidy(letters[:most - 1])
    return *cut[:-1], (cut[-1][0] + "…", cut[-1][1])


def _between(first, second, part):
    """The colour that lies this far, from 0 to 1, on the way from one to the other."""
    both = [[int(each[at:at + 2], 16) for at in (1, 3, 5)] for each in (first, second)]
    return "#" + "".join(f"{round(a + (b - a) * part):02x}" for a, b in zip(*both, strict=True))


class View:
    """What the bar shows. Knows nothing of windows."""

    def __init__(self, idle_seconds=12, read_key="", reply_seconds=60, write_key=""):
        self._idle, self._read_key, self._reply_seconds, self._write_key = idle_seconds, read_key, reply_seconds, write_key
        self._changed = 0.0
        self._reply_until = 0.0  # he may still be reading it
        self.control, self.said, self.reply, self.note = None, "", "", ""
        self.agent = ""          # whom he talks to
        self.cache = None        # how old its prompt cache is: a cache.Cache, or None when nobody knows
        self.is_away = False     # that is not the conversation where he typed /talk
        self.who = "Claude"      # the same, for the status
        self.choices = ()        # agents of which he has to choose one
        self.held = ""           # his words wait for his choice, because the agent is at work
        self.news = ""           # what happened at home meanwhile
        self.is_private = False  # what they say there stays between them
        self.question = ""       # another agent waits for his answer
        self.instead = ""        # what stands there when the question is too tall for the screen
        self.seen = ""           # the question that the window has drawn whole; it alone writes this
        self.listening = None    # "pressed", "hold" or "tap": see gesture.py
        self.is_open = False     # the microphone delivers sound
        self.to_box = False      # the words go into the box at the bar
        self.unsent = ""         # words that wait for a tap
        self.work = progress.Progress()
        self.is_writing = False  # the text box is open
        self.has_draft = False   # it is closed, and there are words in it
        self.waiting = 0         # sentences that are sent and not in the conversation yet

    def change(self, now, **values):
        before, reply, was_listening = self._shown(), self.reply, self.listening
        for name, value in values.items():
            setattr(self, name, value)
        if self._shown() != before:
            self._changed = now
        if self.reply != reply:
            self._reply_until = now + self._reply_seconds
        if self.listening and not was_listening:
            self._reply_until = 0.0  # he goes on, so he has read it

    def worked(self, now, message):
        """News of the reply. Only its end counts as a change: signs of life come every second."""
        was_running = self.work.is_running
        self.work.told(now, message)
        if was_running and not self.work.is_running and self.work.is_his:
            self._changed = now

    @property
    def read_key(self):
        return self._read_key

    def has_seen(self):
        """Whether all that is asked now has stood in the bar."""
        return bool(self.question) and self.seen == self.question

    def ring(self, now):
        """Which dot of the ring is bright: it turns while something is known to go on. None: it stands still."""
        return int(now / _STEP) % _DOTS if self.work.is_well(now) else None

    def pace(self, now):
        """Seconds until the bar is worth another look: often only while something in it moves."""
        if self.is_small(now):
            return 0.25
        return 0.05 if 0 < self.work.faded(now) < 1 else _STEP if self.ring(now) is not None else 0.25

    def _shown(self):
        return bridge.describe(self.control), self.agent, self.is_away, self.is_private, self.instead, self.choices, self.held, self.news, self.said, self.reply, self.note, self.question, self.listening, self.is_open, self.to_box, self.unsent, self.waiting, self.is_writing, self.has_draft

    def age(self, wall):
        """Of the prompt cache, in words, and whether it is cold. Nothing while a reply runs: each of its requests makes it new.
        It is no change of the bar, so it opens nothing and keeps nothing open."""
        return (self.cache.age(wall), self.cache.is_cold(wall)) if self.cache and not self.work.is_running else ("", False)

    def is_small(self, now):
        is_asking = bool(self.control) and self.control.get("state") == "checking_with_user"
        is_awaited = self.work.is_running and self.work.is_his
        return not self.listening and not is_awaited and not self.is_writing and not self.unsent and not self.waiting and not self.question and not self.choices and not self.held and not is_asking \
            and now - self._changed > self._idle and now >= self._reply_until

    def listening_line(self):
        """In plain words, because the key's own light stays off."""
        if self.listening:
            if not self.is_open:
                return "Wait: the microphone opens"
            if self.to_box:
                return {"pressed": "Listening, for the text box", "hold": "Listening while you hold. Let go to put it into the text box",
                        "tap": "Listening until you tap again. That puts it into the text box"}[self.listening]
            return {"pressed": "Listening", "hold": "Listening while you hold. Let go to send",
                    "tap": "Listening until you tap again. That sends it"}[self.listening]
        return "Not sent. Tap to send, or hold to add more or to say cancel" if self.unsent else ""

    def draft_line(self):
        return f"You typed something and did not send it. {self._write_key} opens it" if self.has_draft and not self.is_writing else ""

    def waiting_line(self):
        """Only what is known. When they are in, this goes away; whether Claude read them, nobody can say."""
        if not self.waiting:
            return ""
        if self.is_away:
            return f"Not yet with {self.who}. Waits until it has finished" if self.waiting == 1 else f"{self.waiting} messages not yet with {self.who}"
        what = "Received" if self.waiting == 1 else f"{self.waiting} messages received"
        return f"{what}, not yet with Claude. Waits for the running step to end" if self.waiting == 1 else f"{what}, not yet with Claude"

    def status_line(self, now):
        """One line for all of it: his words that wait stand in the place of what the agent does meanwhile."""
        return self.held or self.waiting_line() or self.work.line(now)

    def said_line(self):
        text = " ".join(f"{self.unsent} {self.said if self.listening or not self.unsent else ''}".split())
        return text if len(text) <= SAID_MOST else "…" + text[-SAID_MOST + 1:].lstrip()

    def _first_paragraph(self):
        """The first line that is words, in parts, and whether there is anything else."""
        words = re.sub(r"(?ms)^\s*(`{3,}|~{3,}).*?(^\s*\1|\Z)", "", self.reply)
        first = next((parts for parts in map(parts_of, words.splitlines()) if re.search(r"\w", words_of(parts))), ())
        return first, len(self.reply.strip().splitlines()) > 1

    def reply_parts(self):
        """Whole, unless it would fill the screen."""
        return shortened(self._first_paragraph()[0], REPLY_MOST)

    def more_line(self):
        first, has_more = self._first_paragraph()
        return f"There is more. Read it with {self._read_key}" if has_more or len(words_of(first)) > REPLY_MOST else ""


class Window:
    """Draws a View. Belongs to the thread that makes it, which must call `draw` often."""

    def __init__(self, view, clock, which="primary", wall=time.time):
        import windows
        windows.use_real_pixels()
        import panel
        self._panel, self._windows, self._view, self._clock, self._which, self._wall = panel, windows, view, clock, which, wall
        self._window, self._drawn, self._ring = panel.Panel(_BACK), None, None
        self._height, self._made = 0, None
        self.handle = self._window.handle

    def draw(self):
        self._window.pump()
        view = self._view
        work, scale = self._windows.monitor(self._which)
        now = self._clock()
        is_small = view.is_small(now)
        if is_small:
            view.work.forget_end()
        state = (work, scale, is_small, view._shown(), None if is_small else (view.status_line(now), view.work.is_well(now), self._colour_of_status(now), view.age(self._wall())))
        if state == self._drawn:
            if self._ring and view.ring(now) is not None:
                area, make = self._ring
                self._window.change(area, make(view.ring(now)))     # nothing else is laid out or painted again
            return
        self._drawn = state
        width, height, shapes = self._layout(scale, is_small, now, work[3] - work[1] - 2 * round(MARGIN * scale))
        self._window.show(*place(work, scale, width, height), width, height, shapes)
        self._height = height

    def below(self):
        """Where the text box goes: left, top and width, and the monitor's free area and scale."""
        work, scale = self._windows.monitor(self._which)
        width = round(WIDTH * scale)
        left, top = place(work, scale, width, self._height)
        return left, top + self._height + round(4 * scale), width, work, scale

    def _layout(self, scale, is_small, now=0.0, room=None):
        """`room`: how tall it may be. A question goes before all else: rather the reply and his own words are left out.
        When it has no room even then, the bar says so, and what it asks counts as not seen."""
        view = self._view
        if view.is_writing and room:
            room -= round(BOX_ROOM * scale)
        for question in (view.question, view.instead or "Something is asked that is too long for the bar."):
            for left_out in ((), ("reply",), ("reply", "said")):
                if len(question) <= WHOLE_MOST:
                    made = self._laid(scale, is_small, now, question, left_out)
                    if is_small or not question or not room or made[1] <= room:
                        view.seen = "" if is_small else question if question == view.question else ""
                        return made
        view.seen = ""
        return made

    def _question(self, text, width, size):
        """Kept, because the bar is drawn anew every second and a long question takes a while."""
        key = text, width, size
        if not self._made or self._made[0] != key:
            self._made = key, *self._window.whole(0, 0, width, text, COLOURS["pink"], size, True)
        return self._made[1:]

    def _whom(self, most, size):
        """The name of the one he is with and its width. A task may stand for a name, so it is cut where it is too wide."""
        name, private = self._view.agent, " · private" if self._view.is_private else ""
        whom, kept = name + private, len(name)
        while name and (wide := self._window.wide(whom, size, True)) > most and kept > 1:
            kept -= 1
            whom = name[:kept].rstrip() + "…" + private
        return (whom, wide) if name else ("", 0)

    def _laid(self, scale, is_small, now, question, left_out):
        view, panel = self._view, self._panel
        self._ring = None

        def unit(size):
            return round(size * scale)
        colour, who = bridge.describe(view.control)
        dot, edge = unit(DOT), unit(7)
        shapes = [panel.Box(edge, edge, dot - edge, dot - edge, COLOURS[colour], is_round=True)]
        if colour == "grey":  # told apart by its shape as well
            shapes.append(panel.Line(edge, edge, dot - edge, dot - edge, _TEXT, unit(2)))
        if is_small:
            return dot, dot, shapes
        width = unit(WIDTH)
        signal = _LISTENING if view.listening else COLOURS["yellow"]
        top = unit(4)
        # Who has the PC stands with the dot, that means the same. Whom he is with is another matter, at the other end.
        whom, name = self._whom(width - dot - 2 * unit(12) - unit(_WORDS_LEAST), unit(13))
        if name:
            shapes += self._window.flow(width - unit(12) - name, top, name, ((whom, True),), _AWAY if view.is_away else _TEXT, unit(13))[0]
        room = width - dot - unit(12) - (name + unit(12) if name else 0)
        # The place of the age is kept as soon as there is a cache, so that these words never move when it comes or grows.
        gap = unit(6 if name else 12)
        kept = self._window.wide(_WIDEST_AGE, unit(13), False) + gap if view.cache else 0
        if room - kept < unit(_WORDS_LEAST):
            kept = 0
        # A long word of a task's title goes on in the next line, instead of being cut off at the name.
        made, tall = self._window.whole(dot, top, room - kept, who, COLOURS[colour], unit(13), True)
        shapes += made
        # Left of the name, which keeps its place.
        age, is_cold = view.age(self._wall())
        if age and kept:
            wide = self._window.wide(age, unit(13), False)
            right = width - unit(12) - (name + unit(6) if name else 0)
            shapes += self._window.flow(right - wide, top, wide, ((age, False),), _COLD if is_cold else _FAINT, unit(13))[0]
        top += tall + unit(4)
        for text, fill, size, weight in (*(((each, _AWAY if number else _TEXT, 13, False) for number, each in enumerate(("Which one? Say or type its number", *view.choices)))
                                           if view.choices else ()), (question, COLOURS["pink"], 15, "question"), (view.listening_line(), signal, 14, False),
                                         (view.note, COLOURS["yellow"], 13, False), ("" if "said" in left_out else view.said_line(), _TEXT, 15, False),
                                         (view.draft_line(), COLOURS["yellow"], 13, False),
                                         (view.status_line(now), self._colour_of_status(now), 13, "status"),
                                         (() if "reply" in left_out else view.reply_parts(), _FAINT, 14, None),
                                         ("" if "reply" in left_out else view.more_line(), _LISTENING, 13, False),
                                         (view.news, _TEXT, 13, False)):
            if text and weight == "question":
                made, tall = self._question(text, width - dot - unit(12), unit(size))
                shapes += [panel.Text(shape.left + dot, shape.top + top, shape.width, shape.text, fill, shape.size, True) for shape in made]
                top += tall + unit(4)
            elif text:
                parts = text if weight is None else ((text, weight is True),)
                made, tall = self._window.flow(dot, top, width - dot - unit(12), parts, fill, unit(size))
                if weight == "status" and view.work.is_running:
                    shapes += self._ring_at(dot // 2, top + unit(13) * 2 // 3, unit, view.ring(now))
                shapes += made
                top += tall + unit(4)
            elif weight == "status" and view.reply and "reply" not in left_out:
                # Its spot stays, so that the reply below never moves when the status comes or goes.
                top += self._window.flow(dot, 0, width, (("The status", False),), fill, unit(size))[1] + unit(4)
        height = top + unit(4)
        if view.listening or view.unsent:
            shapes.append(panel.Box(0, 0, unit(4), height, signal))
        return width, height, shapes

    def _colour_of_status(self, now):
        work = self._view.work
        if self._view.waiting or self._view.held:
            return COLOURS["yellow"]
        if work.is_running:
            return _LISTENING if work.is_well(now) else COLOURS["yellow"]
        colour = {"answer": COLOURS["green"], "error": COLOURS["red"]}.get(work.state, COLOURS["yellow"])
        return _between(colour, _BACK, work.faded(now))

    def _ring_at(self, across, down, unit, bright):
        """Eight dots in a ring, one bright and the ones behind it fading. All yellow when it stands still."""
        panel, far, near = self._panel, unit(6), max(1, unit(1.5))

        def make(bright):
            shapes = []
            for number in range(_DOTS):
                angle = 2 * math.pi * number / _DOTS
                x, y = across + round(far * math.sin(angle)), down - round(far * math.cos(angle))
                colour = COLOURS["yellow"] if bright is None else _RING[min((bright - number) % _DOTS, len(_RING) - 1)]
                shapes.append(panel.Box(x - near, y - near, x + near, y + near, colour, is_round=True))
            return shapes
        edge = far + near + 1
        self._ring = (across - edge, down - edge, across + edge, down + edge), make
        return make(bright)

    def close(self):
        self._window.close()

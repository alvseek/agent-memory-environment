"""From sound to words while the key is held, and to one final meaning after it is let go."""

from collections import deque
from dataclasses import dataclass
import threading
import time

import sound
import words

LONGEST = int(14.5 * sound.RATE)     # one piece; the engine hears 15.36 seconds at once
_SHORTEST = 4 * sound.RATE           # a piece is not cut shorter than this
_WORTH_CUTTING = 8 * sound.RATE      # speech up to this length stays whole
_OVERLAP = int(2.5 * sound.RATE)
_QUICK = (2 * sound.RATE, 6 * sound.RATE)  # for a look this long the engine's quick mode is good; on less it repeats words
_LOOK_MOST = 2.5                     # seconds that the engine may take for a look
_LOOK_EVERY = int(0.7 * sound.RATE)  # new sound between two looks
_BREATH = 0.25                       # seconds of silence after which a look may be the final text
_SHORT = 1.5                         # seconds of sound that can be one short command
STOP_REST = 0.6                      # seconds of silence after "stop" before it acts
_SETTLED = 4.0                       # seconds without a voice after which what was said is a finished piece
_AFTER_VOICE = int(0.6 * sound.RATE)  # a last "s" or "t" is not a voice
_BEFORE_VOICE = sound.RATE           # this much stays before the next voice when a pause is skipped
_WORTH_SKIPPING = 3 * sound.RATE
# What Whisper writes when it hears next to nothing.
_INVENTED = {"you", "thank you", "thanks", "thanks for watching", "thank you for watching", "bye", "amen", "so", "uh", "oh", "hmm", "i"}
_FEW_VOICED = 12
_TRIES = 3                           # for one listening, before the engine counts as broken
_WEIGHT = {None: 0, "reply": 1, "everything": 2}


class Cancelled(Exception):
    """The engine was told to drop this request."""


class Failed(OSError):
    """The engine gave up on a listening. `text` is what was recognized until then."""

    def __init__(self, why, text):
        super().__init__(why)
        self.text = text


@dataclass(frozen=True)
class Cut:
    end: int
    next_start: int
    is_overlap: bool


def next_cut(take, start):
    """Where the piece that begins at `start` ends, or None while it may grow."""
    if len(take.pcm) // 2 - start < _WORTH_CUTTING:
        return None
    pauses = [(last - first, (first + last) // 2) for first, last in take.pauses(start)]
    fitting = [pause for pause in pauses if start + _SHORTEST <= pause[1] <= start + LONGEST]
    if fitting:
        middle = max(fitting)[1]
        return Cut(middle, middle, False)
    if len(take.pcm) // 2 - start <= LONGEST:
        return None
    return Cut(start + LONGEST, start + LONGEST - _OVERLAP, True)


class _Hold:
    def __init__(self):
        self.take = sound.Take()
        self.is_over = self.is_for_box = False                 # for the box: "stop" is a word like any other
        self.start, self.text, self.is_overlap = 0, "", False  # the pieces that are finished
        self.is_first = True                                   # no words before the piece that is spoken now
        self.looked, self.last_text = 0, None                  # the last look, and its text if it may be final
        self.stop, self.stops = None, 0                        # what was stopped already, and how often
        self.is_command = False                                # "stop" or "cancel", and nothing after it
        self.command_end = 0                                   # the sample where a command ended that had no sure voice
        self.failures = 0
        self.heard_at = time.monotonic()


class Listener:
    """`press`, `hear` and `release` come from the key and the microphone and return at once.
    One thread asks the engine. `on_live(text)`, `on_stop(scope)`, `on_result(meaning or error)` and
    `on_fail()`, when the engine gives up while he still speaks, are called on that thread. Every
    `press` leads to one result, in the same order.
    """

    def __init__(self, engine, get_words, on_live, on_stop, on_result, on_fail=lambda: None):
        self._engine, self._get_words = engine, get_words
        self._on_live, self._on_stop, self._on_result, self._on_fail = on_live, on_stop, on_result, on_fail
        self._holds, self._news, self._is_closed = deque(), threading.Condition(threading.RLock()), False
        self._is_looking = self._is_mid_word = False
        self._thread = threading.Thread(target=self._run, name="listener", daemon=True)
        self._thread.start()

    def press(self):
        with self._news:
            self._holds.append(_Hold())
            return self._holds[-1].take

    def hear(self, data):
        with self._news:
            if self._holds and not self._holds[-1].is_over:
                self._holds[-1].take.add(data)
                self._holds[-1].heard_at = time.monotonic()
                if self._is_mid_word and self._holds[-1] is self._holds[0] and self._holds[0].take.rest() >= _BREATH:
                    self._is_mid_word = False
                    self._engine.cancel()  # a look with the whole word is due now
                self._news.notify_all()

    def silence(self):
        """Seconds without a voice, also when no sound arrives at all, and whether a command is all there is."""
        with self._news:
            if not self._holds:
                return 0.0, False
            hold = self._holds[-1]
            quiet = min(hold.take.silence(), hold.take.seconds - hold.command_end / sound.RATE)
            return quiet + time.monotonic() - hold.heard_at, hold.is_command

    def since_voice(self):
        """Seconds since the last voice, or None when there was none."""
        with self._news:
            return None if not self._holds or not self._holds[-1].take.last_voice else self.silence()[0]

    def write(self, is_for_box):
        """Whether what he says now goes into the box, as far as anybody knows yet."""
        with self._news:
            if self._holds and not self._holds[-1].is_over:
                self._holds[-1].is_for_box = is_for_box

    def release(self, is_wanted=True):
        """`is_wanted=False` drops what was said."""
        with self._news:
            if not self._holds or self._holds[-1].is_over:
                return
            hold = self._holds[-1]
            hold.is_over = True
            if not is_wanted:
                hold.take, hold.text, hold.last_text = sound.Take(), "", None
            # A look that cannot be the final text only delays it.
            if self._is_looking and hold is self._holds[0] and not self._may_be_final(hold):
                self._engine.cancel()
            self._news.notify_all()

    def close(self):
        with self._news:
            self._is_closed = True
            self._engine.cancel()
            self._news.notify_all()
        self._thread.join(5)

    @staticmethod
    def _may_be_final(hold):
        return hold.looked >= hold.take.last_sound

    def _run(self):
        while True:
            with self._news:
                self._news.wait_for(lambda: self._is_closed or (self._holds and self._next(self._holds[0])))
                if self._is_closed:
                    return
                hold = self._holds[0]
                step = self._next(hold)
            try:
                result = step(hold)
            except Cancelled:
                continue
            except Exception as error:  # the engine is another program; whatever happened, the next press must work
                hold.failures += 1
                if hold.failures < _TRIES:
                    time.sleep(0.2)
                    continue  # the engine starts again by itself
                self._on_fail()
                with self._news:
                    self._news.wait_for(lambda: hold.is_over or self._is_closed)
                result = Failed(str(error), self._whole(hold, hold.last_text or ""))
            if result is not None:
                with self._news:
                    self._holds.popleft()
                self._on_result(result)

    def _next(self, hold):
        """The next step for this hold, or None while there is nothing to do."""
        take = hold.take
        if not take.has_speech():
            return self._finish if hold.is_over else self._perhaps(hold)
        self._skip_pause(hold)
        if next_cut(take, hold.start):
            return self._piece
        if hold.is_over:
            return self._finish
        if self._is_a_stop(hold):
            return self._act_on_stop
        if take.voiced_from(hold.start) < sound.MIN_VOICED:
            return self._perhaps(hold)  # a click or a fan during a pause: the engine would invent words for it
        if take.silence() >= _SETTLED:
            return self._settle
        fresh = take.last_sound - hold.looked
        if fresh > 0 and (take.rest() >= _BREATH or take.last_sound - take.sound_after(hold.looked) >= _LOOK_EVERY):
            return self._look
        return None

    def _perhaps(self, hold):
        """The next step while there is no sure voice: a short sound can still be a "stop"."""
        if self._is_a_stop(hold):
            return self._act_on_stop
        return self._look_for_command if hold.take.rest() >= _BREATH and self._may_be_command(hold) else None

    @staticmethod
    def _may_be_command(hold):
        """Only while there are no words yet, so that a sound in a pause between them costs nothing."""
        return hold.is_first and hold.take.last_sound > hold.looked and hold.take.short_sound(hold.start) is not None

    @staticmethod
    def _skip_pause(hold):
        """The next piece begins shortly before the next voice, however long he thinks. Nothing of a pause is recognized."""
        begin = hold.take.next_voice(hold.start) - _BEFORE_VOICE
        if begin >= hold.start + _WORTH_SKIPPING:
            hold.start, hold.is_overlap = begin, False

    # ---- steps, on the listener's thread ---------------------------------------------------
    def _ask(self, hold, end, is_quick=False, seconds=30):
        return self._engine.recognize(bytes(hold.take.pcm[hold.start * 2:end * 2]), self._get_words().hint, is_quick, seconds).strip()

    @staticmethod
    def _meaning(hold, text, is_last_alone=False):
        return words.interpret(text, is_last_alone, hold.is_for_box and not hold.stop)      # a stop that acted before Shift came stays one

    def _whole(self, hold, text):
        return self._get_words().correct(words.join(hold.text, text, hold.is_overlap))

    @staticmethod
    def _believed(hold, end, text):
        """The text of the piece that is spoken now, unless the engine invented it."""
        is_little = hold.take.voiced_from(hold.start, end) < _FEW_VOICED
        return "" if is_little and text.strip(" .,!?\u2026").lower() in _INVENTED else text

    def _piece(self, hold):
        with self._news:
            cut = next_cut(hold.take, hold.start)
            is_spoken = cut is not None and hold.take.voiced_from(hold.start, cut.end) >= sound.MIN_VOICED
        if cut is None:  # new sound has changed what counts as a pause
            return
        text = self._ask(hold, cut.end) if is_spoken else ""
        with self._news:
            text = self._believed(hold, cut.end, text)
            hold.is_first = hold.is_first and not text
            hold.text = words.join(hold.text, text, hold.is_overlap)
            hold.start, hold.is_overlap, hold.last_text = cut.next_start, cut.is_overlap, None
            hold.looked = min(hold.looked, cut.next_start)
            hold.is_command = hold.is_command and not text
        self._on_live(self._get_words().correct(hold.text))

    def _settle(self, hold):
        """He has paused for long, so what he said until then is a piece of its own. Most often its text is known already."""
        with self._news:
            end = min(len(hold.take.pcm) // 2, hold.take.last_voice + _AFTER_VOICE)
            text = hold.last_text if hold.looked >= hold.take.last_voice else None
        if text is None:
            text = self._checked(hold, end, self._ask(hold, end))
        with self._news:
            text = self._believed(hold, end, text)
            hold.is_first = hold.is_first and not text
            hold.text = words.join(hold.text, text, hold.is_overlap)
            hold.start, hold.is_overlap, hold.last_text, hold.looked = end, False, None, max(hold.looked, end)
        self._on_live(self._get_words().correct(hold.text))

    def _look(self, hold):
        with self._news:
            end = len(hold.take.pcm) // 2
            is_breath = hold.take.rest() >= _BREATH
            hold.looked, hold.last_text, self._is_looking = (end if is_breath else hold.take.last_sound - 1), None, True
            self._is_mid_word = not is_breath
        try:
            is_quick = not is_breath and _QUICK[0] <= end - hold.start <= _QUICK[1]
            text = self._ask(hold, end, is_quick, _LOOK_MOST)
        except TimeoutError:
            raise Cancelled from None
        finally:
            with self._news:
                self._is_looking = self._is_mid_word = False
        if is_breath:
            text = self._checked(hold, end, text)
        with self._news:
            if is_breath:
                hold.last_text = text
            meaning = self._meaning(hold, self._whole(hold, text), hold.take.is_last_alone())
            hold.is_command = (meaning.stop is not None or meaning.is_cancelled) and not meaning.text
        self._on_live(self._whole(hold, text))

    def _look_for_command(self, hold):
        """Asks about a short sound that is only perhaps a voice. Nothing but a command counts: from noise the engine
        invents words, but no "stop" or "cancel" came from it in the measurements."""
        with self._news:
            begin, end = hold.take.short_sound(hold.start), len(hold.take.pcm) // 2
            if begin is None:  # new sound has changed what it is
                return
            last = hold.take.last_sound
            hold.looked, hold.last_text, self._is_looking = end, None, True
            pcm = bytes(hold.take.pcm[begin * 2:min(end, last + sound.RATE) * 2])
        try:
            text = self._get_words().correct(self._engine.recognize(pcm, self._get_words().hint, False, _LOOK_MOST).strip())
        except TimeoutError:
            return
        finally:
            with self._news:
                self._is_looking = False
        meaning = words.interpret(text)
        if meaning.text or not (meaning.stop or meaning.is_cancelled):
            return
        with self._news:
            is_command = not self._meaning(hold, text).text
            hold.last_text, hold.is_command, hold.command_end = text, is_command, last
        self._on_live(text)

    def _checked(self, hold, end, text):
        """A lone short word gets a second look, because a "stop" must not be missed."""
        with self._news:
            first, last = hold.take.sound_after(hold.start), min(hold.take.last_sound, end)
            seconds = (last - first) / sound.RATE
        if not hold.is_first or seconds > _SHORT or not words.needs_second_look(text):
            return text
        margin = sound.RATE // 5
        pcm = bytes(hold.take.pcm[max(0, first - margin) * 2:min(end, last + margin) * 2])
        try:
            second = self._engine.recognize(pcm, words.SECOND_HINT, False, _LOOK_MOST)
        except (Cancelled, TimeoutError):
            return text  # a tap came, or the engine repeats itself: the first look stands
        return words.second_choice(text, second, seconds)

    def _is_a_stop(self, hold):
        """The last words were "stop", nothing followed, and he has paused since."""
        if not hold.last_text or hold.take.last_sound > hold.looked or hold.take.rest() < STOP_REST:
            return False
        meaning = self._meaning(hold, self._whole(hold, hold.last_text))
        return self._new_stop(hold, meaning) is not None and not meaning.text

    @staticmethod
    def _new_stop(hold, meaning):
        """What he stopped since the last time, or None."""
        if _WEIGHT[meaning.stop] > _WEIGHT[hold.stop]:
            return meaning.stop
        return meaning.last_stop if meaning.stops > hold.stops else None

    def _act_on_stop(self, hold, meaning=None):
        meaning = meaning or self._meaning(hold, self._whole(hold, hold.last_text))
        scope = self._new_stop(hold, meaning)
        if scope:
            hold.stop, hold.stops = max(hold.stop, meaning.stop, key=_WEIGHT.get), max(hold.stops, meaning.stops)
            self._on_stop(scope)

    def _finish(self, hold):
        take = hold.take
        if not take.has_speech() or take.voiced_from(hold.start) < sound.MIN_VOICED:
            if self._may_be_command(hold):
                self._look_for_command(hold)
            text = hold.last_text or ""
        elif hold.last_text is not None and self._may_be_final(hold):
            text = hold.last_text
        else:
            end = len(take.pcm) // 2
            text = self._checked(hold, end, self._ask(hold, end))
        text = self._whole(hold, self._believed(hold, None, text))
        meaning = self._meaning(hold, text, take.is_last_alone())
        self._act_on_stop(hold, meaning)
        return meaning

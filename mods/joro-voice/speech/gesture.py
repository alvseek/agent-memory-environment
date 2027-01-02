"""Hold and tap on one key: when a listening begins, when it ends, and whether its words are sent.

Recording always begins at the press, because nobody knows yet whether it will be a tap. A press
shorter than `tap_seconds` listens on until the next press; a longer one ends when it is let go.

A listening ends for one of four purposes: "send"; "edit", which puts the words into the box at
the bar instead, when Shift was held at its first or its last press, or pressed during a hold; "keep", which shows the words but does
not send them; and "drop", for the sound of a press that only sent what was kept.

Space, while the key is held, stops the reply. What he said in this press, or until this press ended it, is then kept.

After a tap, a pause does not end it: he may think as long as he likes.
"""

AFTER_COMMAND = 3.0  # seconds of silence that are enough after "stop" or "cancel"

# Why a listening ended. These are his own doing; a spoken command is as well.
TAP, LET_GO, FOR_KEPT, COMMAND, STOP = "tap", "let go", "tap for words that were not sent", "command", "stop key"
# These are not, so he must hear of them.
SILENCE, LIMIT, STUCK, MICROPHONE, ENGINE = "silence", "limit", "stuck key", "microphone failed", "engine failed"
NOT_HIS = {SILENCE, LIMIT, STUCK, MICROPHONE, ENGINE}
_STUCK = "The talk key was held very long and may be stuck. Nothing was sent."


class Gesture:
    """`listening` has start(), end(purpose, why), keep(), which keeps what the last end would
    send, and silence(), which answers the seconds without a voice and whether a spoken command is all there is. `down` and `up` get the time of the key event, and
    `to_box` says that Shift was held.
    """

    def __init__(self, listening, options, has_unsent, send_unsent):
        self._listening, self._options = listening, options
        self._has_unsent, self._send_unsent = has_unsent, send_unsent
        self._since = 0.0
        self.mode = None  # "pressed" while it may still be a tap, then "hold" or "tap"
        self.to_box = False
        self.is_ending = False  # the press that ended a listening is not over, and Space may still come

    def _end(self, purpose, why):
        self.mode = None
        self._listening.end(purpose, why)

    def _done(self, why):
        self._end("edit" if self.to_box else "send", why)

    def down(self, at, to_box=False):
        self.is_ending = False
        if self.mode is None:
            self.mode, self._since, self.to_box = "pressed", at, to_box
            self._listening.start()
        elif self.mode == "tap":
            self.to_box = self.to_box or to_box
            self._done(TAP)
            self.is_ending, self._since = True, at
        else:
            self._end("keep", STUCK)  # the release was lost, so nobody knows when he let go

    def shift(self):
        """Shift went down while the key was held."""
        if self.mode in ("pressed", "hold"):
            self.to_box = True

    def stop(self):
        """Space came while the key was held. A listening that goes on after a tap is none of its business."""
        if self.mode in ("pressed", "hold"):
            self._end("keep", STOP)
        elif self.is_ending:
            self.is_ending = False
            self._listening.keep()

    def up(self, at):
        self.is_ending = False
        if self.mode not in ("pressed", "hold"):
            return  # the release of a press that ended a listening
        if at - self._since >= self._options.tap_seconds:
            self._done(LET_GO)
        elif self._has_unsent():
            self._end("drop", FOR_KEPT)
            self._send_unsent(self.to_box)
        else:
            self.mode = "tap"

    def tick(self, now):
        """Regularly. Answers what the person should know, if anything."""
        lasted = now - self._since
        if self.mode == "pressed" and lasted >= self._options.tap_seconds:
            self.mode = "hold"
        if self.mode == "hold" and lasted > self._options.longest_seconds:
            self._end("keep", STUCK)
            return _STUCK
        if self.is_ending and lasted > self._options.longest_seconds:
            self.is_ending = False
            self._listening.keep()
            return _STUCK
        if self.mode == "tap":
            seconds, is_command = self._listening.silence()
            enough = self._options.tap_silence_seconds
            if is_command and seconds >= min(AFTER_COMMAND, enough or AFTER_COMMAND):
                self._end("keep", COMMAND)
            elif 0 < enough <= seconds:
                self._end("keep", SILENCE)
            elif lasted > self._options.longest_tap_seconds:
                self._end("keep", LIMIT)
                return f"Listening ended after {round(self._options.longest_tap_seconds / 60)} minutes, its limit. Nothing was sent."
        return None

    def fail(self, why):
        """The microphone or the engine gave up."""
        if self.mode is not None:
            self._end("keep", why)

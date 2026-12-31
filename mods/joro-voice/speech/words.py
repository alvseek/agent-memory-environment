"""What the words mean: names to correct, "stop", "cancel", and joining pieces of long speech."""

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
import re

HINT_MOST = 600  # characters; the engine reads about 200 tokens of a hint

_POLITE = r"(?:(?:please|okay|ok|hey|now|no|just)\W+)*"
_AFTER = r"(?:\W+(?:please|now|it|that|this))*"
_STOP = re.compile(rf"{_POLITE}stop(?:\W+stop)*{_AFTER}", re.I)
_EVERYTHING = re.compile(rf"{_POLITE}stop\W+(?:everything|all){_AFTER}", re.I)
_REST_OF_IT = re.compile(rf"(?:everything|all){_AFTER}", re.I)
_CANCEL = re.compile(rf"{_POLITE}cancel(?:\W+cancel)*{_AFTER}", re.I)
_LAST_CANCEL = re.compile(rf"[,;:\u2013\u2014-]\s*{_POLITE}cancel{_AFTER}\W*$", re.I)
_BARE_LAST_CANCEL = re.compile(r"\bcancel\W*$", re.I)
# After one of these the sentence goes on, whatever stop the engine put there.
_GOES_ON = re.compile(r"\b(?:don['\u2019]?t|not|never|can['\u2019]?t|cannot|won['\u2019]?t|didn['\u2019]?t|doesn['\u2019]?t|"
                      r"shouldn['\u2019]?t|mustn['\u2019]?t|to|the|a|and|or)\W*$", re.I)
_YES = re.compile(r"(?:yes|yeah|yep)(?:\W+(?:please|i do|i did|i am))?", re.I)
_NO = re.compile(r"(?:no|nope)(?:\W+(?:sorry|thanks|thank you|go on|i did not|i didn['\u2019]?t))?", re.I)


@dataclass(frozen=True)
class Meaning:
    """What to do after he let go: stop first, then send the text if there is any."""

    text: str = ""
    stop: str | None = None  # "reply" or "everything"
    is_cancelled: bool = False
    # More about the way there, for those who need it.
    stops: int = field(default=0, compare=False)                 # how often he said stop
    last_stop: str | None = field(default=None, compare=False)   # what the last one meant
    has_cancel: bool = field(default=False, compare=False)
    dropped: str = field(default="", compare=False)              # what stood before a stop


def _is(pattern, sentence):
    return pattern.fullmatch(sentence.strip(" \t\n.,!?\u2026\"'")) is not None


def _sentences(text):
    found = []
    for part in re.findall(r".+?(?:[.!?\u2026]+(?=\s|$)|$)", text.strip(), re.S):
        if found and _GOES_ON.search(found[-1]) and not _is(_CANCEL, part):
            found[-1] += part
        elif part.strip():
            found.append(part)
    return found


def interpret(text, is_last_alone=False, is_for_box=False):
    """Reads the sentences in order. "Stop" and "cancel" count only as a sentence of their own,
    and both drop what was said before them. `is_last_alone`: the last word came after a pause.
    `is_for_box`: he wants to change the words before he sends them, so "stop" is one of them, and only "cancel" counts.
    """
    kept, dropped, stop, last_stop, stops, is_cancelled, has_cancel = [], [], None, None, 0, False, False
    for sentence in _sentences(text):
        is_rest = last_stop == "reply" and not kept and not is_cancelled and _is(_REST_OF_IT, sentence)
        if not is_for_box and (is_rest or _is(_EVERYTHING, sentence) or _is(_STOP, sentence)):
            last_stop = "reply" if _is(_STOP, sentence) else "everything"
            stop = "everything" if "everything" in (stop, last_stop) else "reply"
            stops += not is_rest
            dropped += kept
            kept, is_cancelled = [], False
        elif _is(_CANCEL, sentence) or _LAST_CANCEL.search(sentence):
            kept, dropped, is_cancelled, has_cancel = [], [], True, True
        else:
            kept.append(sentence)
            is_cancelled = False
    if kept and is_last_alone and _BARE_LAST_CANCEL.search(kept[-1]):
        kept, dropped, is_cancelled, has_cancel = [], [], True, True
    return Meaning("".join(kept).strip(), stop, is_cancelled, stops, last_stop, has_cancel, "".join(dropped).strip())


def command(text):
    """What a typed text means when it is nothing but a command: "reply" or "everything" to stop, "cancel", or None."""
    return "everything" if _is(_EVERYTHING, text) else "reply" if _is(_STOP, text) else "cancel" if _is(_CANCEL, text) else None


# ---- short answers to what the bar asks. Each counts only when it is all he said ---------------------------------
_SOFT = r"(?:\W+(?:please|thanks|thank you|then|now|it|that|this|with it|with that))*"
_AGREES = (r"(?:yes|yeah|yep|yup|sure|ok|okay|alright|all right|fine|of course|absolutely|certainly|definitely|go ahead|go for it|go on|go|proceed|continue|"
           r"allow|allowed|approve|approved|confirm|confirmed|accept|accepted|agreed|permitted|granted|do it|do that|do so|you may|you can|please do|please)")
_REFUSES = (r"(?:no way|not now|not yet|no|nope|nah|never|deny|denied|refuse|refused|reject|rejected|decline|declined|forbidden|disallow|"
            r"(?:please )?(?:do not|don['\u2019]?t)(?: (?:do|allow|approve|proceed|go|continue|accept|run))?)")
_AGREE = re.compile(rf"(?:{_AGREES}{_SOFT}\W+)*{_AGREES}{_SOFT}", re.I)
_REFUSE = re.compile(rf"(?:{_REFUSES}{_SOFT}\W+)*{_REFUSES}{_SOFT}", re.I)
_ASKS = (r"(?:(?:can|could|may) (?:i|you)(?: please)?|let me|let(?:'|\u2019)?s|i(?: want|(?: would|(?:'|\u2019)d) like| need)(?: you)? to|i(?:'|\u2019)d like to|i wanna)?\W*")
_TALK_TO = re.compile(rf"{_POLITE}{_ASKS}(?:(?P<sure>(?:talk|speak|chat) (?:to|with)|(?:connect|put) me (?:through )?(?:to|with))|"
                      r"(?P<me>switch me(?: back| over)?|(?:take|bring) me(?: back)?) to|(?:switch(?: back| over)?|(?:go |come )?back|return) to) (?P<who>.+)", re.I)
_BACK_HOME = re.compile(rf"{_POLITE}{_ASKS}(?:(?:go|come|switch|take me|bring me) )?back home{_AFTER}", re.I)
_ARTICLE = re.compile(r"^(?:the|my|our|agent)\s+(?:agent\s+)?", re.I)
_NOBODY = re.compile(r"(?:me|you|ya|u|y'all|him|her|it|them|us|this|that|these|those|someone|somebody|anyone|anybody|everyone|everybody)\b.*|sleep|bed|work", re.I)
_PRIVATE = re.compile(rf"{_POLITE}(?:(?:let['\u2019]?s )?keep (?:it|this|that|all of this) (?:just |only )?(?:between (?:you|us|you and me|the two of us|ourselves)|private|secret)|"
                      rf"(?:it|this|that) (?:stays|is) (?:just |only )?between us){_AFTER}", re.I)
_NOT_PRIVATE = re.compile(rf"{_POLITE}(?:(?:it|this|that)(?:['\u2019]s| is) )?(?:not|no longer) (?:private|secret)(?: any ?more)?{_AFTER}", re.I)
_NUMBER = re.compile(r"(?:(?:the|number|no)\W+)*(\w+)(?:\W+(?:one|please))?", re.I)
_NUMBERS = {word: number for number, words in enumerate(("one won first 1st", "two too to second 2nd", "three third 3rd", "four for fourth 4th", "five fifth 5th",
                                                         "six sixth 6th", "seven seventh 7th", "eight ate eighth 8th", "nine ninth 9th"), 1) for word in words.split()}
_WAIT = re.compile(rf"{_POLITE}(?:wait|later|afterwards|when (?:it|he|she)(?: is|['\u2019]s) (?:done|finished|ready)){_AFTER}", re.I)
_INTERRUPT = re.compile(rf"{_POLITE}interrupt{_AFTER}", re.I)


def talk_command(text):
    """What stands after /talk --switch, or "" for another /talk, which has nothing to do here. None: it is no such command."""
    found = re.fullmatch(r"/talk\b(?:\s+--switch\b)?\s*(.*)", text.strip(), re.I | re.S)
    return None if not found else found.group(1) if "--switch" in text else ""


def verdict(text):
    """True for any word that agrees, False for any that refuses, None for everything else, also for both together."""
    return True if _is(_AGREE, text) else False if _is(_REFUSE, text) else None


def keeps_private(text):
    """True: this talk is to stay between him and the agent. False: no longer. None: he says something else."""
    return False if _is(_NOT_PRIVATE, text) else True if _is(_PRIVATE, text) else None


def wants_agent(text):
    """Whom he wants to talk to, when that is all he says: the name, and whether these words can hardly mean anything else.
    "Switch to dark mode" has the same form, so whoever asks has to know who is there. None: no such wish."""
    sentence = text.strip(" \t\n.,!?\u2026\"'")
    found = _TALK_TO.fullmatch(sentence) or _BACK_HOME.fullmatch(sentence)
    if not found or "\n" in sentence:
        return None
    who = re.sub(r"\W+(?:please|now|again|instead)$", "", " ".join((found.groupdict().get("who") or "home").split()), flags=re.I)
    name = _ARTICLE.sub("", who)
    if not name or len(name.split()) > 4 or _NOBODY.fullmatch(who) or re.search(r"[,.;:!?]\s", who):     # "to Admiral, nothing to report"
        return None
    said = found.groupdict()
    # "Bring me to the point" is no wish, "bring me back to the inventory" is one.
    is_me = bool(said.get("me")) and (name == who or not re.fullmatch(r"(?:take|bring) me", said["me"], re.I))
    is_sure = bool(said.get("sure")) or is_me or name == who and any(word[:1].isupper() for word in name.split())   # as a name is written
    return name, is_sure


def number(text):
    """The number of a list's line, or None."""
    found = _NUMBER.fullmatch(text.strip(" \t\n.,!?\u2026\"'"))
    word = found.group(1).lower() if found else ""
    return _NUMBERS.get(word) or (int(word) if word.isdecimal() and 0 < int(word) < 100 else None)


def choice(text):
    """What to do with words for an agent at work: "after" its turn, or "interrupt" it. Or None."""
    return "after" if _is(_WAIT, text) else "interrupt" if _is(_INTERRUPT, text) else None


# ---- a second look at one short word ---------------------------------------------------------
# Whisper guesses at a lone short word: a "stop" whose beginning is lost becomes "then" or "job".
# Its server knows no list of allowed words, but it leans towards the words of its hint.
SECOND_HINT = "He says one word: stop, cancel, then, top, shop, step, yes, no or okay."
# Answers that are common on their own and were never a mistaken "stop" in the measurements.
_CLEAR = re.compile(r"(?:yes|yeah|yep|no|nope|ok|okay|thanks|thank you)", re.I)


def needs_second_look(text):
    """Whether this whole utterance is one or two words that could be a misheard command."""
    meaning = interpret(text)
    return bool(meaning.text) and len(text.split()) <= 2 and not _is(_CLEAR, text)


def second_choice(first, second, seconds):
    """The first text, or the command that the second look found in the same `seconds` of sound."""
    meaning = interpret(second)
    if meaning.text or not (meaning.stop or meaning.is_cancelled):
        return first
    return first if meaning.stop == "everything" and seconds < EVERYTHING_LASTS else second


EVERYTHING_LASTS = 0.5  # seconds; nobody says "stop everything" faster


def yes_or_no(text):
    return True if _is(_YES, text) else False if _is(_NO, text) else None


class Words:
    """The names he uses. Corrections replace exactly what is listed and nothing similar."""

    def __init__(self, entries):
        self._entries = entries
        self._meant = {self._key(heard): name for name, others in entries for heard in others}
        listed = sorted(self._meant, key=len, reverse=True)
        self._pattern = re.compile(
            r"(?<!\w)(?:" + "|".join(r"[\s-]+".join(map(re.escape, heard.split())) for heard in listed) + r")(?!\w)", re.I) if listed else None
        names = []
        for name, _ in entries:
            if name not in names and len(", ".join([*names, name])) < HINT_MOST:
                names.append(name)
        self.hint = ", ".join(names) + "." if names else ""

    def with_names(self, names):
        """The same list, and these names in the hint behind it, as far as there is room."""
        more = Words(self._entries)
        for name in names:
            both = f"{more.hint[:-1]}, {name}." if more.hint else f"{name}."
            if name.casefold() not in (each.casefold() for each in more.hint[:-1].split(", ")) and len(both) <= HINT_MOST:
                more.hint = both
        return more

    @staticmethod
    def _key(heard):
        return " ".join(re.split(r"[\s-]+", heard.lower().strip()))

    def correct(self, text):
        if not self._pattern:
            return text
        return self._pattern.sub(lambda found: self._meant[self._key(found.group())], text)


def parse(text):
    entries = []
    for line in text.lstrip("\ufeff").splitlines():
        name, _, others = line.partition(":")
        if name.strip() and not name.lstrip().startswith("#"):
            entries.append((name.strip(), [heard.strip() for heard in others.split(",") if heard.strip()]))
    return Words(entries)


class WordFile:
    """The list in its file, read again whenever the file has changed."""

    def __init__(self, path):
        self._path, self._seen, self._words = Path(path), None, parse("")

    def read(self):
        try:
            seen = self._path.stat().st_mtime_ns
            if seen != self._seen:
                self._words, self._seen = parse(self._path.read_text(encoding="utf-8")), seen
        except (OSError, UnicodeError):
            pass  # keep the last good list, also while an editor is saving it
        return self._words


def _plain(word):
    return re.sub(r"\W+", "", word).lower()


def join(before, after, is_overlap=True):
    """Joins the texts of two pieces. With an overlap, both hold the words around the seam, and the
    words at the very edge may be cut in half: so it changes over inside the stretch both agree on.
    """
    if not before or not after:
        return before or after
    if is_overlap:
        first, second = before.split(), after.split()
        tail, head = first[-14:], second[:14]
        same = SequenceMatcher(None, [_plain(w) for w in tail], [_plain(w) for w in head], autojunk=False).find_longest_match()
        # One equal word proves little, unless it stands at the seam itself.
        if same.size >= 2 or (same.size == 1 and same.b <= 1 and same.a >= len(tail) - 2):
            return " ".join(first[:len(first) - len(tail) + same.a] + second[same.b:])
    return f"{before} {after}"

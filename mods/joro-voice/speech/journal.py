"""Why each listening ended, for a question that comes up later. Never what was said, and no sound.

One JSON object a line: when it ended, why, what became of the words, how many seconds it lasted, and
how many seconds before its end the last voice was heard, or null when there was none.
"""

from datetime import datetime
import json
from pathlib import Path

_MOST_BYTES, _KEPT = 100_000, 300    # some 700 lines, and how many stay when it is shortened


class Journal:
    """A file that cannot be written is no reason to disturb him."""

    def __init__(self, path, now=lambda: datetime.now().astimezone()):
        self._path, self._now = Path(path), now

    def ended(self, why, purpose, lasted, since_voice):
        line = json.dumps({"at": self._now().isoformat(timespec="seconds"), "why": why, "words": purpose, "lasted": round(lasted, 1),
                           "since_voice": None if since_voice is None else round(since_voice, 1)})
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            if self._path.exists() and self._path.stat().st_size > _MOST_BYTES:
                shorter = self._path.with_suffix(".tmp")
                shorter.write_text("\n".join(self._path.read_text(encoding="utf-8").splitlines()[-_KEPT:]) + "\n", encoding="utf-8")
                shorter.replace(self._path)
            with self._path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
        except (OSError, UnicodeError):
            pass

"""How old an agent's prompt cache is, and whether its lifetime is over. Knows no platform and no window.

What counts is when the last request went out and not when its answer came, because the lifetime begins there. The time
is that of the wall clock: a cache also grows old while the PC sleeps.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Cache:
    at: float                        # seconds of the wall clock
    lifetime: float | None = None    # seconds; None: nobody knows it, so nothing is claimed about warm or cold

    def is_cold(self, now):
        return self.lifetime is not None and now - self.at >= self.lifetime

    def ages(self, now):
        """The age in words, the most exact first and shorter ones after it. None in the first minute."""
        minutes = int((now - self.at) // 60)
        hours = minutes // 60
        if minutes < 1:
            return ()
        if hours < 1:
            return (f"{minutes}m",)
        if hours < 10 and minutes % 60:
            return f"{hours}h {minutes % 60}m", f"{hours}h"
        return (f"{hours}h",) if hours < 48 else (f"{hours // 24}d",)

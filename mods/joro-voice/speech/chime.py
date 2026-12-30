"""A short, quiet sound: listening has ended, and he did not end it himself.

It is two soft knocks made of noise and not a tone: a tone repeats itself as a voice does, and a
listening that starts right after it would take it for one.
"""

import array
import io
import random
import threading
import wave
import winsound

import sound

_LOUDEST = 5000              # of 32767
_KNOCK, _GAP = 0.07, 0.09    # seconds


def _knock(chance):
    level, samples = 0.0, []
    count = int(_KNOCK * sound.RATE)
    for number in range(count):
        level += 0.45 * (chance.uniform(-1, 1) - level)  # without the sharpest part of the noise
        samples.append(level * min(1, number / 40) * (1 - number / count) ** 2)
    return samples


def samples():
    chance = random.Random(7)  # the same sound each time
    whole = _knock(chance) + [0.0] * int(_GAP * sound.RATE) + _knock(chance)
    most = max(map(abs, whole))
    return array.array("h", (int(each / most * _LOUDEST) for each in whole))


def _wave_file():
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sound.RATE)
        out.writeframes(samples().tobytes())
    return file.getvalue()


def _play():
    try:
        winsound.PlaySound(_wave_file(), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
    except RuntimeError:
        pass  # no loudspeaker; the bar says it as well


def play():
    """Returns at once."""
    threading.Thread(target=_play, name="chime", daemon=True).start()

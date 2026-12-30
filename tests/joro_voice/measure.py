"""Runs the whole path from sound to final text with the real engine and synthetic speech.

    python tests/joro_voice/measure.py <folder with wav files> [name ...]

JORO_VOICE_ENGINE and JORO_VOICE_MODEL name another folder and model file than the installed ones.
The sound is fed at the speed of a real voice, without microphone, key or window. Prints for
each file the time from letting go to the final text.
"""

import os
from pathlib import Path
import sys
import time
import wave

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "mods/joro-voice/speech"))
import engine as speech_engine  # noqa: E402
import listen  # noqa: E402
import settings  # noqa: E402
import sound  # noqa: E402
import words  # noqa: E402

STEP = sound.BUFFER


def read(path):
    with wave.open(str(path)) as file:
        assert (file.getframerate(), file.getnchannels(), file.getsampwidth()) == (sound.RATE, 1, 2), path
        return file.readframes(file.getnframes())


def speak(listener, pcm):
    """Feeds sound as the microphone would."""
    listener.press()
    begin = time.perf_counter()
    for number, at in enumerate(range(0, len(pcm), STEP), 1):
        listener.hear(pcm[at:at + STEP])
        time.sleep(max(0, begin + number * STEP / 2 / sound.RATE - time.perf_counter()))
    released = time.perf_counter()
    listener.release()
    return begin, released


class Lab:
    def __init__(self):
        self.engine = speech_engine.Engine(os.environ.get("JORO_VOICE_ENGINE") or settings.Settings().engine_folder,
                                           os.environ.get("JORO_VOICE_MODEL") or speech_engine.MODEL)
        self.live, self.stops, self.results = [], [], []
        known = words.parse((REPO / "mods/joro-voice/words.txt").read_text(encoding="utf-8"))
        self.listener = listen.Listener(self.engine, lambda: known, lambda text: self.live.append((time.perf_counter(), text)),
                                        lambda scope: self.stops.append((time.perf_counter(), scope)),
                                        lambda result: self.results.append((time.perf_counter(), result)))

    def say(self, pcm):
        """(result, seconds from letting go to the text, first live text, stop) of one press."""
        for each in (self.live, self.stops, self.results):
            each.clear()
        begin, released = speak(self.listener, pcm)
        while not self.results:
            time.sleep(0.005)
        at, result = self.results[0]
        return {"result": result, "after": at - released, "first_live": self.live[0][0] - begin if self.live else None,
                "stop_after": self.stops[0][0] - released if self.stops else None, "live": [text for _, text in self.live]}

    def close(self):
        self.engine.close()
        self.listener.close()


def main():
    folder, wanted = Path(sys.argv[1]), sys.argv[2:]
    lab = Lab()
    try:
        begin = time.perf_counter()
        lab.engine.start()
        print(f"engine loaded in {time.perf_counter() - begin:.1f} s")
        for path in sorted(folder.glob("*.wav")):
            if wanted and path.stem not in wanted:
                continue
            told = lab.say(read(path))
            times = "  ".join(f"{name} {told[name]:.2f} s" for name in ("after", "first_live", "stop_after") if told[name] is not None)
            print(f"{path.stem}: {times}\n    {told['result']}")
    finally:
        lab.close()


if __name__ == "__main__":
    main()

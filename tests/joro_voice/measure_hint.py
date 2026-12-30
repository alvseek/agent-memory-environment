"""What the names of open agents in the engine's hint do: to the names, to commands, to ordinary sentences and to noise.

    python tests/joro_voice/measure_hint.py <folder>

Writes synthetic speech to the folder, with the voices of Windows in several speeds and pitches, and gives the same sound
to the engine with each hint. Plays nothing, and opens no microphone. JORO_HINT_NAME=Name=how it is said puts another name in. JORO_VOICE_ENGINE and JORO_VOICE_MODEL as in measure.py.
Synthetic voices have no accent and speak clearly, so this shows harm better than it proves its absence.
"""

import array
from collections import defaultdict
import itertools
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys

import measure
import words

OTHER, _, OTHER_SPOKEN = os.environ.get("JORO_HINT_NAME", "Lunaport=Luna port").partition("=")      # a name of his own, and how it is said
USUAL = words.parse((measure.REPO / "mods/joro-voice/words.txt").read_text(encoding="utf-8"))
HINTS = {"today": USUAL, "agents": USUAL.with_names(("Admiral", "Invintiry", OTHER, "Software Architect")),
         # Names that sound like commands, and as many as there is room for.
         "worst": USUAL.with_names(("Admiral", "Invintiry", OTHER, "Software Architect", "Shop", "Scott", "Top", "Stock", "Counsel", "Knox", "Jess", "Wade",
                                    *(f"{first} {last}" for first in ("Data", "Quality", "Design", "Release", "Network") for last in ("Engineer", "Reviewer", "Builder", "Tester"))))}
COMMANDS = {"Stop.": "reply", "Stop everything.": "everything", "Cancel.": "cancel", "Yes.": True, "No.": False, "Go ahead.": True, "Don't.": False,
            "Wait.": "after", "Interrupt.": "interrupt", "Keep it between you.": "private"}
NAMES = {"Talk to Invintiry.": "Invintiry", f"Switch to {OTHER}.": OTHER, "Let me talk to the software architect.": "software architect", "Back to Admiral.": "Admiral",
         "Tell Invintiry to run the login test again.": "Invintiry", f"Is {OTHER} finished with the water shader?": OTHER}
PLAIN = ("Check the inventory of the shop before you close it.", "The zone near the aqua park is flooded.", "It feels unreal how fast this is.", "The admiral of the fleet was late.",
         "Don't stop the server.", "The bus will stop at the next corner.", "Open the settings page and change the colour of the button.",
         "Compare the numbers in the log with the numbers in the design document.", "Write me a short list with the three most likely reasons.")
# speed and pitch, in percent
WAYS = ((0, 0), (25, 0), (-20, -10))
MORE_WAYS = (*WAYS, (10, 15), (45, 0), (60, 10), (0, -20), (-35, 0), (30, 25), (15, -15))


def make(folder):
    """A file for each text, voice and way, and a list of them."""
    folder.mkdir(parents=True, exist_ok=True)
    jobs = []
    for text in (*COMMANDS, *NAMES, *PLAIN):
        for voice, (speed, pitch) in itertools.product(("David", "Zira"), MORE_WAYS if text in ("Stop.", "Stop everything.") else WAYS):
            spoken = text.replace("Invintiry", "Invinteery").replace(OTHER, OTHER_SPOKEN or OTHER)      # as a person says them
            jobs.append({"file": f"{len(jobs):03}.wav", "text": text, "voice": voice, "ssml": f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>"
                         f"<prosody rate='{speed:+}%' pitch='{pitch:+}%'>{spoken}</prosody></speak>"})
    (folder / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
    if (folder / jobs[-1]["file"]).exists():
        return jobs
    script = """Add-Type -AssemblyName System.Speech
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono')
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
foreach ($job in (Get-Content -Raw -Encoding UTF8 (Join-Path $args[0] 'jobs.json') | ConvertFrom-Json)) {
    $speaker.SelectVoice("Microsoft $($job.voice) Desktop")
    $speaker.SetOutputToWaveFile((Join-Path $args[0] $job.file), $format)
    $speaker.SpeakSsml($job.ssml)
}
$speaker.Dispose()"""
    (folder / "make.ps1").write_text(script, encoding="utf-8-sig")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(folder / "make.ps1"), str(folder)], check=True)
    return jobs


def noises():
    """Hiss, clicks and hum: from such the engine invents words, and the hint could tell it which."""
    chance = random.Random(4)
    rate = measure.sound.RATE
    for number in range(12):
        level, kind = 300 * (1 + number % 4), number % 3
        samples = (chance.gauss(0, level) if kind == 0 else chance.gauss(0, 6 * level) * (at % (rate // 3) < 200) if kind == 1 else level * ((at * (50 + number) // rate) % 2)
                   for at in range(int(rate * 1.5)))
        yield array.array("h", (max(-32000, min(32000, int(each))) for each in samples)).tobytes()


def meaning(text):
    """What the program would do with this as all he said."""
    found = words.interpret(text)
    if found.stop and not found.text:
        return found.stop
    if found.is_cancelled:
        return "cancel"
    return "private" if words.keeps_private(text) else words.choice(text) or words.verdict(text)


def wrong_words(text, wanted):
    """How many words differ, as an edit distance."""
    one, two = (re.findall(r"[a-z']+", each.lower().replace("\u2019", "'").replace("color", "colour")) for each in (text, wanted))
    row = list(range(len(two) + 1))
    for number, word in enumerate(one, 1):
        row = _next(row, number, word, two)
    return row[-1], len(two)


def _next(before, number, word, other):
    row = [number]
    for at, each in enumerate(other):
        row.append(min(before[at] + (word != each), before[at + 1] + 1, row[-1] + 1))
    return row


def main():
    jobs, wanted = make(Path(sys.argv[1])), sys.argv[2:] or list(HINTS)
    lab = measure.Lab()
    try:
        lab.engine.start()
        for hint in wanted:
            known, right, count, odd = HINTS[hint], defaultdict(int), defaultdict(int), []
            for job in jobs:
                pcm, text = measure.read(Path(sys.argv[1]) / job["file"]), job["text"]
                heard = known.correct(lab.engine.recognize(pcm, known.hint, False))
                if text in COMMANDS:
                    kinds = {"stop" if text.startswith("Stop") else "other commands": heard}
                    if text.startswith("Stop"):
                        kinds["stop, quick look"] = known.correct(lab.engine.recognize(pcm, known.hint, True))
                    results = [(kind, meaning(each) == COMMANDS[text], each) for kind, each in kinds.items()]
                elif text in NAMES:
                    results = [("names", NAMES[text].lower() in heard.lower(), heard)]
                else:
                    wrong, of = wrong_words(heard, text)
                    count["words of ordinary sentences"] += of
                    right["words of ordinary sentences"] += of - wrong
                    results = [("ordinary sentences", wrong == 0, heard)]
                for kind, is_right, each in results:
                    count[kind] += 1
                    right[kind] += is_right
                    if not is_right:
                        odd.append(f"      {text}  ->  {each}")
            for pcm in noises():
                heard = lab.engine.recognize(pcm, known.hint, False)
                count["noise without a command or a name"] += 1
                is_right = meaning(heard) is None and not any(name.lower() in heard.lower() for name in known.hint[:-1].split(", "))
                right["noise without a command or a name"] += is_right
                if not is_right:
                    odd.append(f"      (noise)  ->  {heard}")
            print(f"{hint}: {known.hint}")
            for kind in count:
                print(f"   {right[kind]:4} of {count[kind]:4}  {kind}")
            print("\n".join(f"{line}  x{odd.count(line)}" for line in dict.fromkeys(odd)), flush=True)
    finally:
        lab.close()


if __name__ == "__main__":
    main()

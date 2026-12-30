"""The person's settings: config.json in the installed mod's folder."""

from dataclasses import dataclass, fields
import json
import os
from pathlib import Path

import bridge
import engine

_HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Joro/voice"


@dataclass(frozen=True)
class Settings:
    talk_key: str = "capslock"
    bridge_url: str = bridge.USUAL
    engine_folder: str = str(_HOME / "engine")
    engine_model: str = engine.MODEL  # a file in that folder
    words_file: str = str(_HOME / "words.txt")
    editor: str = ""                 # VS Code's program; empty: what Windows opens .md files with
    monitor: str = "primary"         # or "front": the one with the window he works in
    idle_seconds: float = 12         # until the bar shrinks to a dot
    reply_seconds: float = 60        # that a new reply keeps the bar open, unless he speaks
    tap_seconds: float = 0.35        # a shorter press is a tap, a longer one a hold
    tap_silence_seconds: float = 0   # without a voice, until a listening after a tap ends; 0: a pause never ends it
    end_sound: bool = True           # when listening ends and he did not end it himself
    unsent_seconds: float = 300      # that words wait in the bar, until they go to the chat as a notice
    longest_seconds: float = 180     # a key held longer is taken to be stuck
    longest_tap_seconds: float = 1800
    journal_file: str = str(_HOME / "listening.log")  # why each listening ended, without any words

_MAY_BE_ZERO = {"tap_silence_seconds"}


def load(path):
    path = Path(path)
    given = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    values = {}
    for field in fields(Settings):
        if field.name not in given:
            continue
        value = given[field.name]
        if isinstance(field.default, bool):
            is_good = isinstance(value, bool)
        elif isinstance(field.default, str):
            is_good = isinstance(value, str)
        else:
            is_good = isinstance(value, (int, float)) and not isinstance(value, bool) and (value > 0 or value == 0 and field.name in _MAY_BE_ZERO)
        if not is_good:
            raise ValueError(f"{field.name}: {value!r} cannot be used in {path}")
        values[field.name] = value
    if values.get("monitor", "primary") not in ("primary", "front"):
        raise ValueError(f'monitor: use "primary" or "front" in {path}')
    return Settings(**values)

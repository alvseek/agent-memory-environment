"""The person's settings: config.json in the installed mod's folder."""

from dataclasses import MISSING, dataclass, field, fields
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
    # How long a prompt cache lives after a request, for each platform; used where the agent's program does not tell it.
    cache_minutes: dict = field(default_factory=lambda: {"claude": 60})
    journal_file: str = str(_HOME / "listening.log")  # why each listening ended, without any words

_MAY_BE_ZERO = {"tap_silence_seconds"}


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def load(path):
    path = Path(path)
    given = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    values = {}
    for each in fields(Settings):
        if each.name not in given:
            continue
        value, usual = given[each.name], each.default if each.default is not MISSING else each.default_factory()
        if isinstance(usual, bool):
            is_good = isinstance(value, bool)
        elif isinstance(usual, str):
            is_good = isinstance(value, str)
        elif isinstance(usual, dict):
            is_good = isinstance(value, dict) and all(_is_number(number) and number > 0 for number in value.values())
        else:
            is_good = _is_number(value) and (value > 0 or value == 0 and each.name in _MAY_BE_ZERO)
        if not is_good:
            raise ValueError(f"{each.name}: {value!r} cannot be used in {path}")
        values[each.name] = {**usual, **value} if isinstance(usual, dict) else value     # what he does not name stays as usual
    if values.get("monitor", "primary") not in ("primary", "front"):
        raise ValueError(f'monitor: use "primary" or "front" in {path}')
    return Settings(**values)

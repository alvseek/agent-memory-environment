"""Programs that announced themselves as a way to other agents."""

import os
from pathlib import Path

VARIABLE = "JORO_VOICE_CONNECTORS"


def usual_folder():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Joro/voice/connectors"


def folder():
    """Where the announcements lie. Another one only for tests: what lies in the usual one is started."""
    named = os.environ.get(VARIABLE, "").strip()
    return Path(named) if named else usual_folder()

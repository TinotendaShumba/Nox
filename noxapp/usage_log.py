"""A tiny log of the last thing you did through Nox (app opened, search, video), for the daily briefing."""

import json
import os
import time

from .config import APP_DIR

PATH = APP_DIR / "nox_usage.json"


def _load():
    try:
        return json.loads(open(str(PATH), encoding="utf-8").read())
    except Exception:
        return {}


def note(kind, text):
    if not text:
        return
    data = _load()
    data[kind] = {"text": str(text)[:120], "t": time.time()}
    tmp = str(PATH) + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, str(PATH))
    except OSError:
        pass


def last():
    """The most recent thing, as (kind, text, when) or None."""
    data = _load()
    if not data:
        return None
    kind = max(data, key=lambda k: data[k].get("t", 0))
    return kind, data[kind].get("text", ""), data[kind].get("t", 0)

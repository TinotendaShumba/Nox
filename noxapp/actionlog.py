"""A record of what Nox did on your PC (nox_actions.log), so "what did you just do?" has an answer."""

import json
import time

from .config import APP_DIR

PATH = APP_DIR / "nox_actions.log"


def log(kind, text):
    try:
        with open(str(PATH), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "kind": kind, "text": str(text)[:300]}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def recent(n=8):
    try:
        lines = open(str(PATH), encoding="utf-8").read().splitlines()[-n:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def describe(entry):
    # Entries written before redaction still hold the text itself, so it is never shown.
    text = "typed text (hidden)" if entry.get("kind") == "typed" else entry["text"]
    return "%s  %s" % (time.strftime("%I:%M %p", time.localtime(entry["t"])).lstrip("0"), text)

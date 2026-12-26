"""Remembers where you stopped in each video (nox_resume.json next to nox.py)."""

import json
import os
import threading
import time

from .config import APP_DIR

RESUME_PATH = APP_DIR / "nox_resume.json"
KEEP = 200
_lock = threading.Lock()
_data = None


def _load():
    global _data
    if _data is None:
        try:
            _data = json.loads(RESUME_PATH.read_text(encoding="utf-8"))
            if not isinstance(_data, dict):
                _data = {}
        except Exception:
            _data = {}
    return _data


def _save():
    tmp = str(RESUME_PATH) + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_data, f)
        os.replace(tmp, str(RESUME_PATH))
    except Exception as exc:
        print("[Nox] could not save resume points:", exc)


def get(key):
    """Seconds to start from, or 0 (not started, nearly finished, or too early to matter)."""
    with _lock:
        entry = _load().get(str(key))
    if not entry:
        return 0
    pos, dur = float(entry.get("pos", 0)), float(entry.get("dur", 0))
    if pos < 10 or (dur and pos > dur - 15):
        return 0
    return int(pos)


def save(key, pos, dur):
    if not key:
        return
    with _lock:
        data = _load()
        data[str(key)] = {"pos": round(float(pos), 1), "dur": round(float(dur or 0), 1), "t": int(time.time())}
        if len(data) > KEEP:
            for k, _ in sorted(data.items(), key=lambda kv: kv[1].get("t", 0))[:len(data) - KEEP]:
                data.pop(k, None)
        _save()


def clear(key):
    with _lock:
        if _load().pop(str(key), None) is not None:
            _save()

"""Favourite pictures and videos, kept in nox_favourites.json next to nox.py."""

import json
import os
import threading
import time

from .config import APP_DIR

FAV_PATH = APP_DIR / "nox_favourites.json"
KEEP = ("kind", "title", "thumb", "full", "page", "credit", "extra")

_lock = threading.Lock()
_items = None          # newest first


def item_key(item):
    return str(item.get("page") or item.get("full") or item.get("thumb") or "")


def _load_locked():
    global _items
    if _items is None:
        try:
            data = json.loads(FAV_PATH.read_text(encoding="utf-8"))
            _items = [d for d in data if isinstance(d, dict) and item_key(d)]
        except Exception:
            _items = []
    return _items


def _save_locked():
    tmp = str(FAV_PATH) + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_items, f, indent=2, ensure_ascii=False)
        os.replace(tmp, str(FAV_PATH))
    except Exception as exc:
        print("[Nox] could not save favourites:", exc)


def load():
    with _lock:
        return [dict(i) for i in _load_locked()]


def count():
    with _lock:
        return len(_load_locked())


def is_favourite(item):
    key = item_key(item)
    with _lock:
        return bool(key) and any(item_key(i) == key for i in _load_locked())


def add(item):
    """True if it was added, False if it was already a favourite."""
    key = item_key(item)
    if not key:
        return False
    with _lock:
        items = _load_locked()
        if any(item_key(i) == key for i in items):
            return False
        entry = {k: item.get(k) for k in KEEP if item.get(k) is not None}
        entry.setdefault("kind", "image")
        entry["added"] = int(time.time())
        items.insert(0, entry)
        _save_locked()
        return True


def remove(item):
    """True if it was removed, False if it wasn't a favourite."""
    key = item_key(item)
    with _lock:
        items = _load_locked()
        keep = [i for i in items if item_key(i) != key]
        if len(keep) == len(items):
            return False
        items[:] = keep
        _save_locked()
        return True


def toggle(item):
    """Flip it. Returns True if it is now a favourite."""
    if is_favourite(item):
        remove(item)
        return False
    add(item)
    return True

"""A small on-disk cache of thumbnails, so results and favourites show up instantly the next time."""

import hashlib
import os
import threading

from .config import APP_DIR

CACHE_DIR = APP_DIR / "cache" / "thumbs"
MAX_BYTES = 150 * 1024 * 1024
_lock = threading.Lock()


def _name(url):
    return hashlib.sha1(str(url).encode("utf-8")).hexdigest() + ".bin"


def get(url):
    if not url:
        return None
    path = CACHE_DIR / _name(url)
    try:
        data = path.read_bytes()
        os.utime(str(path), None)       # remember that it was used recently
        return data or None
    except OSError:
        return None


def put(url, data):
    if not url or not data:
        return
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = CACHE_DIR / _name(url)
        tmp = str(path) + ".tmp"
        with _lock:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, str(path))
    except OSError as exc:
        print("[Nox] thumbnail cache write failed:", exc)


def prune(keep_urls=()):
    """Keep the cache under MAX_BYTES by deleting the least recently used files (never the ones in keep_urls)."""
    try:
        keep = {_name(u) for u in keep_urls if u}
        files = []
        total = 0
        for entry in os.scandir(str(CACHE_DIR)):
            if entry.is_file() and entry.name.endswith(".bin"):
                st = entry.stat()
                files.append((st.st_mtime, st.st_size, entry.path, entry.name))
                total += st.st_size
        if total <= MAX_BYTES:
            return 0
        removed = 0
        for _mtime, size, path, name in sorted(files):
            if total <= MAX_BYTES * 0.8:
                break
            if name in keep:
                continue
            try:
                os.remove(path)
                total -= size
                removed += 1
            except OSError:
                pass
        return removed
    except OSError:
        return 0

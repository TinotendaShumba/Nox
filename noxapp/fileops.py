"""File actions with a safety net: everything that moves or creates things returns what's needed to undo it."""

import os
import shutil
import sys
import zipfile
from pathlib import Path

from . import folders
from .files import TYPES

HOME = Path.home()
FOLDERS = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "pictures": "Pictures",
           "videos": "Videos", "music": "Music", "home": ""}
SORT_FOLDERS = [("Pictures", "picture"), ("Videos", "video"), ("Music", "music"), ("Documents", "document"),
                ("Spreadsheets", "excel"), ("Presentations", "powerpoint"), ("Archives", "archive")]


def known_folder(name, home=None):
    home = home or HOME
    key = str(name).lower().strip()
    key = key[3:] if key.startswith("my ") else key
    key = key[4:] if key.startswith("the ") else key
    key = key.replace(" folder", "").strip()
    if key == "home":
        return home
    if key in FOLDERS:
        return folders.known(key) if home is HOME else home / FOLDERS[key]
    return None


def find_subfolder(name, home=None):
    """A folder called <name>, looked for one level below Desktop, Documents, Downloads, Pictures."""
    home = home or HOME
    want = str(name).lower().strip()
    for base in ("desktop", "documents", "downloads", "pictures", "videos", "music"):
        d = folders.known(base) if home is HOME else home / base.capitalize()
        if d is not None and d.is_dir():
            for child in d.iterdir():
                if child.is_dir() and child.name.lower() == want:
                    return child
    return None


def safe_name(name):
    return "".join(c for c in str(name).strip() if c not in '\\/:*?"<>|').strip(". ")


def unique_path(path):
    path = Path(path)
    if not path.exists():
        return path
    for i in range(2, 500):
        cand = path.with_name("%s (%d)%s" % (path.stem, i, path.suffix))
        if not cand.exists():
            return cand
    raise OSError("too many files with that name")


def newest_file(folder):
    best, best_t = None, -1
    try:
        for entry in os.scandir(str(folder)):
            if entry.is_file() and not entry.name.startswith(".") and not entry.name.lower().endswith((".tmp", ".crdownload", ".part")):
                t = entry.stat().st_mtime
                if t > best_t:
                    best, best_t = Path(entry.path), t
    except OSError:
        pass
    return best


def make_folder(name, parent):
    """Returns (path, created_new)."""
    path = Path(parent) / safe_name(name)
    existed = path.exists()
    path.mkdir(parents=True, exist_ok=True)
    return path, not existed


def move(src, dest_dir):
    """Returns (new_path, undo_pairs) where undo_pairs = [(current, original)]."""
    src = Path(src)
    dest = unique_path(Path(dest_dir) / src.name)
    Path(dest_dir).mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    return dest, [(str(dest), str(src))]


def rename(src, new_name):
    src = Path(src)
    new_name = safe_name(new_name)
    if "." not in new_name and src.suffix:
        new_name += src.suffix                           # "rename it to budget" keeps .xlsx
    dest = unique_path(src.with_name(new_name))
    src.rename(dest)
    return dest, [(str(dest), str(src))]


def zip_path(src):
    """Zips a file or folder next to itself. Returns the zip's path."""
    src = Path(src)
    out = unique_path(src.with_suffix(".zip") if src.is_file() else src.parent / (src.name + ".zip"))
    with zipfile.ZipFile(str(out), "w", zipfile.ZIP_DEFLATED) as z:
        if src.is_file():
            z.write(str(src), src.name)
        else:
            for root, _dirs, files in os.walk(str(src)):
                for f in files:
                    full = os.path.join(root, f)
                    z.write(full, os.path.relpath(full, str(src.parent)))
    return out


def plan_organize(folder, min_age_seconds=0):
    """What "organize my downloads" would do: [(file, destination folder)]. Only loose files, never folders."""
    import time
    plan = []
    now = time.time()
    for entry in os.scandir(str(folder)):
        if not entry.is_file() or entry.name.startswith(".") or entry.name.lower().endswith((".tmp", ".crdownload", ".part", ".ini")):
            continue
        if now - entry.stat().st_mtime < min_age_seconds:
            continue
        ext = os.path.splitext(entry.name)[1].lower()
        for dest, kind in SORT_FOLDERS:
            if ext in TYPES[kind]:
                plan.append((Path(entry.path), Path(folder) / dest))
                break
    return plan


def to_recycle_bin(path):
    """Sends a file or folder to the Recycle Bin (so it can be restored). Windows only."""
    if sys.platform != "win32":
        raise OSError("the Recycle Bin is Windows only")
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    op = SHFILEOPSTRUCTW()
    op.wFunc = 3                                         # FO_DELETE
    op.pFrom = os.path.abspath(str(path)) + "\0"
    op.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400         # allow undo (bin), no prompts, silent, no error UI
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) != 0 or op.fAnyOperationsAborted:
        raise OSError("couldn't move it to the Recycle Bin")

"""Finding your own files by name, type and date: "find my report from yesterday", "open my last downloaded PDF"."""

import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

TYPES = {
    "pdf": [".pdf"], "word": [".doc", ".docx"], "excel": [".xls", ".xlsx", ".csv"], "spreadsheet": [".xls", ".xlsx", ".csv"],
    "powerpoint": [".ppt", ".pptx"], "presentation": [".ppt", ".pptx"], "slides": [".ppt", ".pptx"],
    "document": [".doc", ".docx", ".pdf", ".txt", ".odt", ".rtf"], "text": [".txt", ".md"],
    "picture": [".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"], "photo": [".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"],
    "image": [".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"], "screenshot": [".png", ".jpg", ".jpeg"],
    "video": [".mp4", ".mkv", ".mov", ".avi", ".webm"], "song": [".mp3", ".wav", ".flac", ".m4a"],
    "music": [".mp3", ".wav", ".flac", ".m4a"], "audio": [".mp3", ".wav", ".flac", ".m4a"],
    "zip": [".zip", ".rar", ".7z"], "archive": [".zip", ".rar", ".7z"],
}
FOLDER_WORDS = {"downloads": "Downloads", "download": "Downloads", "documents": "Documents", "desktop": "Desktop",
                "pictures": "Pictures", "videos": "Videos", "music": "Music"}
SKIP_DIRS = {"node_modules", ".git", "appdata", "__pycache__", "venv", ".venv", "site-packages", "$recycle.bin"}
STOP = {"find", "search", "look", "for", "locate", "open", "show", "me", "my", "the", "a", "an", "file", "files", "that",
        "from", "in", "on", "i", "have", "named", "called", "about", "with", "last", "latest", "newest", "most",
        "recent", "recently", "downloaded", "download", "saved", "made", "created", "edited", "modified", "where",
        "is", "was", "document", "documents", "folder", "please", "and", "of", "one", "wrote", "write", "written", "got",
        "did", "had", "some", "any"}


def midnight(dt):
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


def parse_time(t, now=None):
    """(since, until, matched words) from phrases like "yesterday", "last week", "3 days ago"."""
    now = now or datetime.now()
    today = midnight(now)
    if re.search(r"\byesterday\b", t):
        return today - timedelta(days=1), today, "yesterday"
    if re.search(r"\b(?:today|this morning)\b", t):
        return today, None, "today"
    m = re.search(r"\b(\d+) days? ago\b", t)
    if m:
        d = today - timedelta(days=int(m.group(1)))
        return d, d + timedelta(days=1), m.group(0)
    if re.search(r"\blast week\b", t):
        return now - timedelta(days=7), None, "last week"
    if re.search(r"\bthis week\b", t):
        return today - timedelta(days=today.weekday()), None, "this week"
    if re.search(r"\blast month\b", t):
        return now - timedelta(days=30), None, "last month"
    if re.search(r"\b(?:recent|recently)\b", t):
        return now - timedelta(days=7), None, "recent"
    return None, None, ""


def parse_request(t, now=None):
    """Turns a sentence into a search: name words, extensions, a time window, a folder, and whether to open the newest."""
    t = t.lower().strip()
    since, until, tw = parse_time(t, now)
    exts, folder = [], None
    words = re.findall(r"[a-z0-9']+", t)
    name_words = []
    for w in words:
        base = w[:-1] if w.endswith("s") and w[:-1] in TYPES else w
        if base in TYPES:
            exts = exts or TYPES[base]
            if base in ("document", "text"):
                continue
            if base in ("picture", "photo", "image", "video", "song", "music", "audio", "screenshot", "zip", "archive",
                        "pdf", "word", "excel", "spreadsheet", "powerpoint", "presentation", "slides"):
                continue
        if w in FOLDER_WORDS and w not in ("videos",):
            folder = FOLDER_WORDS[w]
        if w in STOP or w in (tw or "").split() or w.isdigit() or w in ("yesterday", "today", "morning", "week", "month",
                                                                         "days", "ago", "this", "last"):
            continue
        name_words.append(w)
    newest = bool(re.search(r"\b(?:last|latest|newest|most recent)\b", t))
    if "downloaded" in t and not folder:
        folder = "Downloads"
    return {"words": [w for w in name_words if w not in FOLDER_WORDS], "exts": exts, "since": since, "until": until,
            "folder": folder, "newest": newest}


def looks_like_file_request(t):
    """Only treat a sentence as a file search when it clearly is one (so picture searches still go to the hub)."""
    if re.search(r"\b(?:of|about)\b", t) and re.search(r"\b(?:pictures?|photos?|images?|videos?|pics)\b", t):
        return False
    if not re.match(r"(?:find|search for|look for|locate|open|show|where(?:'s| is)|pull up)\b", t):
        return False
    has_type = any(re.search(r"\b%ss?\b" % k, t) for k in TYPES)
    has_when = bool(parse_time(t)[2])
    has_file_word = bool(re.search(r"\b(?:files?|folder|downloaded|document|report|essay|notes|assignment|homework|invoice|resume|cv)\b", t))
    if re.search(r"\b(?:last|latest|newest|most recent) downloaded\b", t):
        return True
    return (has_type and (has_when or has_file_word or "my" in t.split() or "last" in t)) or (has_when and has_file_word) \
        or bool(re.search(r"\b(?:files?|folder)\b", t) and re.search(r"\b(?:named|called)\b", t))


def default_folders(extra=()):
    from . import folders
    out = [Path(p) for p in extra if p]
    for name in ("downloads", "documents", "desktop", "pictures", "videos", "music"):
        out.append(folders.known(name))
    seen, unique = set(), []
    for p in out:
        if p.exists() and str(p) not in seen:
            seen.add(str(p))
            unique.append(p)
    return unique


def search(req, folders=None, limit=8, budget=4.0, depth=4):
    """Returns the best matches, newest first: [{"path", "name", "mtime", "size"}]."""
    if folders is None:
        folders = default_folders()
    if req.get("folder"):
        only = [f for f in folders if f.name.lower() == req["folder"].lower()]
        folders = only or folders
    deadline = time.time() + budget
    since = req["since"].timestamp() if req.get("since") else None
    until = req["until"].timestamp() if req.get("until") else None
    exts = tuple(req.get("exts") or ())
    words = req.get("words") or []
    found = []
    for base in folders:
        base_depth = len(Path(base).parts)
        for root, dirs, files in os.walk(str(base)):
            if time.time() > deadline:
                break
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith(".")]
            if len(Path(root).parts) - base_depth >= depth:
                dirs[:] = []
            for name in files:
                low = name.lower()
                if name.startswith(".") or low.endswith((".tmp", ".ini", ".lnk", ".crdownload", ".part")):
                    continue
                if exts and not low.endswith(exts):
                    continue
                stem = os.path.splitext(low)[0].replace("_", " ").replace("-", " ")
                if words and not all(w in stem for w in words):
                    continue
                path = os.path.join(root, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if since is not None and st.st_mtime < since:
                    continue
                if until is not None and st.st_mtime >= until:
                    continue
                found.append({"path": path, "name": name, "mtime": st.st_mtime, "size": st.st_size})
    found.sort(key=lambda f: f["mtime"], reverse=True)
    return found[:limit]


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def when_text(mtime):
    d = datetime.fromtimestamp(mtime)
    today = midnight(datetime.now())
    if d >= today:
        return "today " + d.strftime("%I:%M %p").lstrip("0")
    if d >= today - timedelta(days=1):
        return "yesterday " + d.strftime("%I:%M %p").lstrip("0")
    return d.strftime("%b %d, %Y").replace(" 0", " ")

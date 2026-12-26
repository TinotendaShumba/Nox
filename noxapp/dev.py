"""Developer helpers: find your projects, open them in VS Code or a terminal, run git."""

import difflib
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

from .config import APP_DIR, conf
from .system import NO_WINDOW, find_exe


def project_roots():
    roots = [Path(p) for p in (conf("dev", "roots") or [])]
    roots.append(APP_DIR.parent)                      # the folder Nox itself lives in (e.g. D:\DEV)
    seen, out = set(), []
    for r in roots:
        if r.is_dir() and str(r) not in seen:
            seen.add(str(r))
            out.append(r)
    return out


def list_projects():
    """{name: path}: your explicit "projects" setting plus every folder directly inside the project roots."""
    found = {}
    for root in project_roots():
        try:
            for child in sorted(root.iterdir()):
                if child.is_dir() and not child.name.startswith((".", "_")) and child.name.lower() not in ("node_modules", "__pycache__"):
                    found[child.name] = child
        except OSError:
            pass
    for name, path in (conf("dev", "projects") or {}).items():
        if Path(path).is_dir():
            found[name] = Path(path)
    return found


def _compact(s):
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def find_project(name):
    projects = list_projects()
    want = _compact(name)
    if not want:
        return None
    for n, p in projects.items():
        if _compact(n) == want:
            return n, p
    for n, p in projects.items():
        if want in _compact(n) or _compact(n) in want:
            return n, p
    close = difflib.get_close_matches(want, [_compact(n) for n in projects], n=1, cutoff=0.72)
    if close:
        for n, p in projects.items():
            if _compact(n) == close[0]:
                return n, p
    return None


def is_repo(path):
    return (Path(path) / ".git").exists()


def run_git(path, args, timeout=25):
    """Returns (ok, text)."""
    exe = find_exe("git")
    if not exe:
        return False, "git isn't installed (or isn't on your PATH)"
    try:
        r = subprocess.run([exe, "-C", str(path)] + list(args), capture_output=True, text=True, timeout=timeout,
                           creationflags=NO_WINDOW, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return False, "git took too long"
    out = (r.stdout or "").strip() or (r.stderr or "").strip()
    return r.returncode == 0, out


def open_in_code(path):
    exe = find_exe("code")
    if not exe:
        return False
    subprocess.Popen([exe, str(path)], shell=False, creationflags=NO_WINDOW)
    return True


def open_terminal(path):
    wt = find_exe("wt")
    if wt:
        subprocess.Popen([wt, "-d", str(path)])
        return True
    if sys.platform == "win32":
        subprocess.Popen(["cmd", "/k"], cwd=str(path), creationflags=0x00000010)      # CREATE_NEW_CONSOLE
        return True
    return False


def ollama_running(timeout=2):
    try:
        urllib.request.urlopen("http://localhost:11434", timeout=timeout).read()
        return True
    except Exception:
        return False


def start_ollama():
    exe = find_exe("ollama")
    if not exe:
        return False
    subprocess.Popen([exe, "serve"], creationflags=NO_WINDOW | 0x00000008 if sys.platform == "win32" else 0)
    return True

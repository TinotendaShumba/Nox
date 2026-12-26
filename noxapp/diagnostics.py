"""Self-test: checks everything Nox depends on and says exactly how to fix what's missing."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request

from . import config as _cfg
from .config import APP_DIR, conf

OK, WARN, FAIL = "ok", "warn", "fail"
ICON = {OK: "\u2713", WARN: "!", FAIL: "\u2717"}


class Check:
    def __init__(self, status, title, detail="", fix=""):
        self.status, self.title, self.detail, self.fix = status, title, detail, fix


def have(module):
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def version_of(dist):
    try:
        from importlib.metadata import version
        return version(dist)
    except Exception:
        return ""


def registry_has(path, root="HKCR"):
    if sys.platform != "win32":
        return False
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(getattr(winreg, "HKEY_CLASSES_ROOT"), path))
        return True
    except OSError:
        return False


def probe(url, timeout=4):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "NoxDesktopCompanion/1.7"})
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True                                       # the server answered: it's reachable
    except Exception:
        return False


def ollama_models():
    try:
        host = str(conf("brain", "host") or "http://localhost:11434").rstrip("/")
        with urllib.request.urlopen(host + "/api/tags", timeout=3) as r:
            return [m.get("name", "") for m in json.loads(r.read().decode()).get("models", [])]
    except Exception:
        return None


# ---------------------------------------------------------------- the checks
def check_python():
    out = [Check(OK, "Python %s" % sys.version.split()[0], "PyQt6 %s" % (version_of("PyQt6") or "?"))]
    out.append(Check(OK if have("PyQt6.QtMultimedia") else FAIL, "Video support (Qt Multimedia)",
                     fix="pip install --upgrade PyQt6"))
    out.append(Check(OK if have("PyQt6.QtWebEngineWidgets") else WARN, "YouTube embed fallback (WebEngine)",
                     "optional: only used if a video can't be streamed or downloaded", "pip install PyQt6-WebEngine"))
    return out


def check_ollama():
    models = ollama_models()
    if models is None:
        return [Check(FAIL, "Ollama isn't running", "chat, the clipboard actions, screen reading and the hanzi explainer need it",
                      "Start the Ollama app, or say \"start Ollama\"")]
    out = [Check(OK, "Ollama is running", "%d model%s installed" % (len(models), "" if len(models) == 1 else "s"))]
    short = {m.split(":")[0] + ":" + (m.split(":")[1] if ":" in m else "latest") for m in models}
    for role, model, needed in (("chat model", conf("brain", "model") or "llama3.2:3b", True),
                                ("vision model (screen reading)", conf("vision", "model") or "gemma3:4b", False)):
        base = model if ":" in model else model + ":latest"
        found = base in short or model in models
        out.append(Check(OK if found else (FAIL if needed else WARN), "%s: %s" % (role, model),
                         "installed" if found else "not installed", "" if found else "ollama pull " + model))
    return out


def check_audio():
    out = []
    for mod, pip, why in (("faster_whisper", "faster-whisper", "listening (push-to-talk and the wake word)"),
                          ("sounddevice", "sounddevice", "the microphone")):
        out.append(Check(OK if have(mod) else FAIL, "%s installed" % pip, why, "" if have(mod) else "pip install " + pip))
    if have("sounddevice"):
        try:
            import sounddevice as sd
            mics = [d for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]
            out.append(Check(OK if mics else FAIL, "Microphone found" if mics else "No microphone found",
                             mics[0]["name"] if mics else "", "" if mics else "Plug one in, and check Windows Settings > Sound > Input"))
        except Exception as exc:
            out.append(Check(WARN, "Couldn't list microphones", str(exc)[:80]))
    voices = list((APP_DIR / "voices").glob("*.onnx")) if (APP_DIR / "voices").exists() else []
    out.append(Check(OK if voices else WARN, "Her voice (Piper)", "%d voice file%s" % (len(voices), "" if len(voices) == 1 else "s")
                     if voices else "it downloads the first time she speaks", "" if voices else "just talk to her once, with internet on"))
    if have("pyttsx3"):
        try:
            import pyttsx3
            names = " ".join((getattr(v, "name", "") + getattr(v, "id", "")).lower() for v in pyttsx3.init().getProperty("voices"))
            zh = any(k in names for k in ("zh", "chinese", "huihui", "yaoyao", "kangkang"))
            out.append(Check(OK if zh else WARN, "Chinese voice" if zh else "No Chinese voice", "used by the study helper" if zh else
                             "she can't say Chinese aloud", "" if zh else "Windows Settings > Time & language > Speech > add Chinese"))
        except Exception:
            out.append(Check(WARN, "Couldn't check for a Chinese voice"))
    else:
        out.append(Check(WARN, "pyttsx3 not installed", "needed for Chinese speech", "pip install pyttsx3"))
    return out


def check_video():
    out = []
    ytdlp = have("yt_dlp")
    out.append(Check(OK if ytdlp else FAIL, "yt-dlp %s" % (version_of("yt-dlp") or ""), "finds the video streams",
                     "" if ytdlp else "pip install -U \"yt-dlp[default]\""))
    if ytdlp:
        out.append(Check(OK if have("yt_dlp_ejs") else WARN, "yt-dlp-ejs component", "", "" if have("yt_dlp_ejs") else
                         "pip install -U \"yt-dlp[default]\""))
        js = shutil.which("deno") or shutil.which("node") or shutil.which("bun")
        out.append(Check(OK if js else FAIL, "JavaScript runtime for YouTube" if js else "No JavaScript runtime (Deno)",
                         os.path.basename(js) if js else "most YouTube videos won't resolve without it",
                         "" if js else "winget install --id=DenoLand.Deno   (then open a new terminal)"))
    return out


def check_screens_and_folders():
    out = []
    if sys.platform == "win32":
        from . import winctl
        mons = winctl.monitors()
        out.append(Check(OK if mons else WARN, "%d screen%s" % (len(mons), "" if len(mons) == 1 else "s"),
                         " + ".join("%dx%d%s" % (m["rect"][2] - m["rect"][0], m["rect"][3] - m["rect"][1],
                                                 " (main)" if m["primary"] else "") for m in mons)))
    from . import folders
    for name in ("desktop", "documents", "downloads"):
        path = folders.known(name)
        good = path is not None and path.exists() and os.access(str(path), os.W_OK)
        out.append(Check(OK if good else FAIL, "%s folder" % name.capitalize(), str(path), "" if good else "Windows can't find or write to it"))
    out.append(Check(OK if os.access(str(APP_DIR), os.W_OK) else FAIL, "Nox can save its settings", str(APP_DIR)))
    return out


def check_apps():
    out = []
    from .system import find_exe
    for label, ok, fix in (("Spotify", bool(shutil.which("spotify")) or registry_has("spotify"), "Install Spotify (the desktop app)"),
                           ("Discord", registry_has("discord"), "Install Discord (the desktop app)"),
                           ("Steam", registry_has("steam"), "Install Steam"),
                           ("Microsoft Word", bool(find_exe("winword")), "Add \"word\" to apps in nox_config.json"),
                           ("VS Code", bool(shutil.which("code")), "In VS Code: Ctrl+Shift+P > Shell Command: Install 'code' command in PATH"),
                           ("git", bool(shutil.which("git")), "winget install --id=Git.Git"),
                           ("Windows Terminal", bool(shutil.which("wt")), "")):
        out.append(Check(OK if ok else WARN, label + (" found" if ok else " not found"), "" if ok else "optional", "" if ok else fix))
    return out


def check_screensaver():
    if sys.platform != "win32":
        return []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as k:
            scr = winreg.QueryValueEx(k, "SCRNSAVE.EXE")[0]
        return [Check(OK, "Screen saver is set", os.path.basename(scr))]
    except OSError:
        return [Check(WARN, "No screen saver is set", "\"I'm leaving\" has nothing to start",
                      "Windows Settings > Personalization > Lock screen > Screen saver")]


def check_config():
    out = []
    try:
        json.loads(_cfg.CONFIG_PATH.read_text(encoding="utf-8"))
        out.append(Check(OK, "nox_config.json is valid"))
    except FileNotFoundError:
        out.append(Check(OK, "Using default settings", "no nox_config.json yet"))
    except ValueError as exc:
        out.append(Check(FAIL, "nox_config.json has a typo", str(exc)[:70], "Fix the JSON, or delete the file to start fresh"))
    out.append(Check(OK if conf("briefing", "city") else WARN, "City for the weather" if conf("briefing", "city") else "No city set",
                     str(conf("briefing", "city") or "the briefing has no weather"), "" if conf("briefing", "city") else "Say: set my city to ..."))
    log = APP_DIR / "nox_errors.log"
    if log.exists():
        lines = [x for x in log.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()][-3:]
        if lines:
            out.append(Check(WARN, "Recent errors in nox_errors.log", " | ".join(x[:70] for x in lines)))
    return out


def check_gpu():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return [Check(WARN, "No NVIDIA GPU tools found", "the models run on the CPU (slower)")]
    try:
        r = subprocess.run([exe, "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader"], capture_output=True,
                           text=True, timeout=6)
        line = (r.stdout or "").strip().splitlines()[0]
        return [Check(OK, "GPU: " + line.split(",")[0].strip(), "VRAM used/total:" + ",".join(line.split(",")[1:]))]
    except Exception:
        return [Check(WARN, "Couldn't read the GPU")]


def check_internet():
    targets = {"YouTube": "https://www.youtube.com", "Hugging Face (speech models)": "https://huggingface.co",
               "Wiktionary": "https://en.wiktionary.org", "Open-Meteo (weather)": "https://api.open-meteo.com"}
    results = {}

    def go(name, url):
        results[name] = probe(url)
    threads = [threading.Thread(target=go, args=(n, u), daemon=True) for n, u in targets.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join(7)
    out = []
    for name in targets:
        good = results.get(name)
        out.append(Check(OK if good else WARN, "%s reachable" % name if good else "Can't reach %s" % name, "",
                         "" if good else "check your internet, VPN or proxy"))
    return out


SECTIONS = [("Python and Qt", check_python), ("Local AI", check_ollama), ("Voice and microphone", check_audio),
            ("Videos", check_video), ("Screens and folders", check_screens_and_folders), ("Apps", check_apps),
            ("Screen saver", check_screensaver), ("Settings", check_config), ("Hardware", check_gpu), ("Internet", check_internet)]


def run_all():
    report = []
    for title, fn in SECTIONS:
        try:
            checks = fn()
        except Exception as exc:
            checks = [Check(WARN, "This check crashed", str(exc)[:80])]
        report.append((title, checks))
    return report


def format_report(report):
    lines = []
    for title, checks in report:
        if not checks:
            continue
        lines.append("== %s ==" % title)
        for c in checks:
            lines.append("%s %s%s" % (ICON[c.status], c.title, ("  -  " + c.detail) if c.detail else ""))
            if c.fix and c.status != OK:
                lines.append("      fix: " + c.fix)
        lines.append("")
    return "\n".join(lines).strip()


def summary(report):
    flat = [c for _t, cs in report for c in cs]
    fails = [c for c in flat if c.status == FAIL]
    warns = [c for c in flat if c.status == WARN]
    return len([c for c in flat if c.status == OK]), fails, warns

"""Settings: nox_config.json, saved state, start-with-Windows, and the name Nox calls you."""

import json
import os
import sys
from pathlib import Path

from .phrases import vary


# ---------------------------------------------------------------- config + saved state
APP_DIR = Path(__file__).resolve().parent.parent      # the folder that holds nox.py
ENTRY_SCRIPT = APP_DIR / "nox.py"


CONFIG_PATH = APP_DIR / "nox_config.json"


STATE_PATH = APP_DIR / "nox_state.json"


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


DEFAULT_APPS = {
    "vs code": {"run": "code", "aliases": ["vscode", "visual studio code", "code"], "process": "Code.exe"},
    "word": {"run": "winword", "aliases": ["microsoft word", "ms word", "doc"], "process": "WINWORD.EXE"},
    "chrome": {"run": "chrome", "aliases": ["google chrome", "browser"], "process": "chrome.exe"},
    "edge": {"run": "msedge", "aliases": ["microsoft edge"], "process": "msedge.exe"},
    "spotify": {"run": "spotify:", "aliases": ["music"], "process": "Spotify.exe"},
    "notepad": {"run": "notepad", "aliases": [], "process": "notepad.exe"},
    "calculator": {"run": "calc", "aliases": ["calc"], "process": "CalculatorApp.exe"},
    "file explorer": {"run": "explorer", "aliases": ["explorer", "files", "my files"]},
    "terminal": {"run": "wt", "aliases": ["windows terminal", "command prompt", "cmd", "powershell"],
                 "process": "WindowsTerminal.exe"},
    "gemini": {"run": "https://gemini.google.com", "aliases": []},
    "claude": {"run": "https://claude.ai", "aliases": []},
    "youtube": {"run": "https://www.youtube.com", "aliases": ["you tube"]},
    "gmail": {"run": "https://mail.google.com", "aliases": ["email", "mail"]},
}


DEFAULT_VOICE = {"enabled": True, "push_to_talk_key": "right ctrl", "model": "small.en", "language": "en",
                 "device": "cpu", "compute_type": "int8", "unload_after": 300, "chime": True}


DEFAULT_HUB = {"pexels_key": "", "youtube_key": "", "video_player": "browser", "results": 12,
               "close_after": "sends",        # sends / always / never: when the hub closes by itself
               "player": "auto"}              # auto / off: play videos in Nox's own player (off = browser)
from .routines import DEFAULT_ROUTINES  # noqa: E402

DEFAULT_PLAYER = {"volume": 70, "autoplay": True, "max_height": 720, "mini_on_top": True}
DEFAULT_EXTRA = {
    "vision": {"model": "gemma3:4b", "max_width": 1280},            # reads your screen (ollama pull gemma3:4b)
    "clipboard": {"model": ""},                                      # empty = the chat model
    "briefing": {"city": "", "units": "c"},                          # say: set my city to ...
    "study": {"speak_chinese": True},
    "nudges": {"enabled": True, "minutes": 50},                      # a break reminder after this long in one app
    "pomodoro": {"focus": 25, "short_break": 5, "long_break": 15, "cycles": 4},
    "outfits": {"auto": False},                                      # say: auto outfit
    "reactions": {"chatter": False},
    "wake": {"enabled": False, "model": "tiny.en", "allow_bare": False, "during_video": False},
    "files": {"folders": []},                                        # extra folders to search
    "screensaver": {"command": [], "delay": 1.6},                    # [executable, arg, ...]; [] = Windows default
    "dev": {"roots": [], "projects": {}},                            # folders that hold your projects
    "routines": DEFAULT_ROUTINES,                                    # "game mode", "dinner time", ... edit or add your own
}   # sends / always / never: when the hub closes by itself


DEFAULT_CONFIG = {
    "_help": ("Edit this file to teach Nox new apps. 'run' is a command on your PATH (code), a full path "
              "(use forward slashes: C:/Program Files/App/app.exe), a web address, or a link like spotify:. "
              "'aliases' are other names you can say. 'process' (optional) lets her close the app. "
              "'screensaver.command' is an executable plus arguments array, e.g. [\"C:/Tools/saver.exe\", \"--quiet\"]. "
              "Add \"confirm\": true to make her ask before opening something. Say 'reload settings' to apply. "
              "'brain' is her chat mode through Ollama: run 'ollama pull llama3.2:3b' (smarter) or llama3.2:1b (faster)."),
    "_help_voice_and_hub": ("voice: hold push_to_talk_key (right ctrl, f8..f12, etc.), speak, let go. "
                            "model is Whisper size (tiny.en, base.en, small.en); device can be cpu or cuda. "
                            "hub: pictures work via Wikimedia Commons or pexels_key. "
                            "Videos need youtube_key or: pip install yt-dlp."),
    "title": "Young Master",
    "sleep_after": 180,
    "brain": {"enabled": True, "model": "llama3.2:3b", "host": "http://localhost:11434",
              "keep_alive": "5m", "max_tokens": 100, "intent_fallback": True},
    "voice": DEFAULT_VOICE,
    "hub": DEFAULT_HUB,
    "player": DEFAULT_PLAYER,
    "apps": DEFAULT_APPS,
    **DEFAULT_EXTRA,
}


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        if CONFIG_PATH.exists():
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(user, dict):
                missing = [k for k in DEFAULT_CONFIG if k not in user]
                if missing:
                    for k in missing:
                        user[k] = DEFAULT_CONFIG[k]
                    CONFIG_PATH.write_text(json.dumps(user, indent=2), encoding="utf-8")
                cfg.update(user)
        else:
            CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
    except Exception as exc:
        print("[Nox] problem reading nox_config.json (using defaults):", exc)
    return cfg


def read_state():
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_state(data):
    try:
        tmp = Path(str(STATE_PATH) + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(STATE_PATH))
    except Exception as exc:
        print("[Nox] could not save settings:", exc)


def autostart_command():
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    return '"%s" "%s"' % (pyw if pyw.exists() else py, ENTRY_SCRIPT)


def autostart_enabled():
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, "Nox")
        return True
    except OSError:
        return False


def set_autostart(on):
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if on:
                winreg.SetValueEx(key, "Nox", 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, "Nox")
                except FileNotFoundError:
                    pass
        return True
    except OSError as exc:
        print("[Nox] could not change start-with-Windows:", exc)
        return False


CONFIG = load_config()


def conf(section, key):
    value = (CONFIG.get(section) or {}).get(key)
    if value is None:
        value = (DEFAULT_CONFIG.get(section) or {}).get(key)
    return value


# ---------------------------------------------------------------- system helpers, memory, looks
NOTES_PATH = APP_DIR / "nox_notes.txt"


MEMORY_PATH = APP_DIR / "nox_memory.json"


# ---------------------------------------------------------------- settings
USER_TITLE = str(CONFIG.get("title") or "Young Master")


SLEEP_AFTER = float(CONFIG.get("sleep_after", 180))


def line(template):
    return vary(template).replace("{t}", USER_TITLE)


def reload_settings():
    """Re-read nox_config.json in place, so every module sees the new values."""
    global USER_TITLE, SLEEP_AFTER
    fresh = load_config()
    CONFIG.clear()
    CONFIG.update(fresh)
    USER_TITLE = str(CONFIG.get("title") or "Young Master")
    SLEEP_AFTER = float(CONFIG.get("sleep_after", 180))
    return CONFIG


def set_title(name):
    """Change what Nox calls you and save it to nox_config.json."""
    global USER_TITLE
    USER_TITLE = name
    CONFIG["title"] = name
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else dict(CONFIG)
        data["title"] = name
        CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception as exc:
        print("[Nox] could not save your nickname:", exc)


def set_value(section, key, value):
    """Change one setting (e.g. "wake", "enabled", True): saved to nox_config.json and used straight away."""
    CONFIG.setdefault(section, {})
    if not isinstance(CONFIG[section], dict):
        CONFIG[section] = {}
    CONFIG[section][key] = value
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
        if not isinstance(data.get(section), dict):
            data[section] = {}
        data[section][key] = value
        CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return True
    except Exception as exc:
        print("[Nox] could not save the setting:", exc)
        return False


def del_value(section, key):
    """Remove one setting (e.g. a routine) from nox_config.json and from memory."""
    (CONFIG.get(section) or {}).pop(key, None)
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        (data.get(section) or {}).pop(key, None)
        CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return True
    except Exception as exc:
        print("[Nox] could not remove the setting:", exc)
        return False

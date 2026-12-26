"""Typing and key presses for dictation and "press enter": Unicode typing, hotkeys and scrolling (Windows)."""

import ctypes
import sys
import time

IS_WIN = sys.platform == "win32"

VK = {"enter": 0x0D, "return": 0x0D, "tab": 0x09, "escape": 0x1B, "backspace": 0x08, "delete": 0x2E, "space": 0x20,
      "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23, "page up": 0x21,
      "page down": 0x22, "control": 0x11, "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "windows": 0x5B, "win": 0x5B,
      "plus": 0xBB, "minus": 0xBD, "equals": 0xBB}
VK.update({"f%d" % i: 0x6F + i for i in range(1, 13)})

# what you say -> the keys to press
PHRASES = {
    "select all": ("ctrl", "a"), "copy": ("ctrl", "c"), "cut": ("ctrl", "x"), "save": ("ctrl", "s"),
    "new tab": ("ctrl", "t"), "close tab": ("ctrl", "w"), "next tab": ("ctrl", "tab"),
    "previous tab": ("ctrl", "shift", "tab"), "reopen tab": ("ctrl", "shift", "t"), "refresh": ("f5",),
    "go back": ("alt", "left"), "go forward": ("alt", "right"), "find": ("ctrl", "f"), "zoom in": ("ctrl", "plus"),
    "zoom out": ("ctrl", "minus"), "new window": ("ctrl", "n"), "print": ("ctrl", "p"), "switch window": ("alt", "tab"),
    "task view": ("windows", "tab"), "screenshot tool": ("windows", "shift", "s"), "emoji": ("windows", "."),
    "address bar": ("ctrl", "l"), "fullscreen": ("f11",),
}


def vk_for(name):
    n = name.lower()
    if n in VK:
        return VK[n]
    if len(n) == 1 and n.isalnum():
        return ord(n.upper())
    if n == ".":
        return 0xBE
    raise ValueError("unknown key: " + name)


def keys_from_words(text):
    """"control shift t" -> ["ctrl", "shift", "t"]; None when a word isn't a key."""
    words = text.replace("+", " ").split()
    out, i = [], 0
    while i < len(words):
        if i + 1 < len(words) and words[i] + " " + words[i + 1] in VK:
            out.append(words[i] + " " + words[i + 1])
            i += 2
            continue
        w = {"control": "ctrl", "windows": "win", "escape": "escape", "return": "enter"}.get(words[i], words[i])
        try:
            vk_for(w)
        except ValueError:
            return None
        out.append(w)
        i += 1
    return out or None


def hotkey(*names):
    """Press keys together (e.g. "ctrl", "c")."""
    if not IS_WIN:
        return False
    user32 = ctypes.windll.user32
    codes = [vk_for(n) for n in names]
    for c in codes:
        user32.keybd_event(c, 0, 0, 0)
        time.sleep(0.02)
    for c in reversed(codes):
        user32.keybd_event(c, 0, 2, 0)
        time.sleep(0.02)
    return True


def scroll(amount):
    """Positive scrolls up, negative scrolls down (120 = one notch)."""
    if IS_WIN:
        ctypes.windll.user32.mouse_event(0x0800, 0, 0, int(amount), 0)
        return True
    return False


# ---- typing any text, including Chinese, with SendInput
if IS_WIN:
    from ctypes import wintypes

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def type_text(text):
    """Type text into whatever window has focus. Returns how many characters were sent."""
    if not IS_WIN or not text:
        return 0
    units = []
    for ch in text:
        data = ch.encode("utf-16-le")
        units += [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    inputs = []
    for u in units:
        for flags in (0x0004, 0x0004 | 0x0002):                    # KEYEVENTF_UNICODE, then key up
            i = _INPUT()
            i.type = 1
            i.ki = _KEYBDINPUT(0, u, flags, 0, 0)
            inputs.append(i)
    arr = (_INPUT * len(inputs))(*inputs)
    ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))
    return len(text)


def backspace(n):
    if IS_WIN:
        u = ctypes.windll.user32
        for _ in range(min(int(n), 400)):
            u.keybd_event(0x08, 0, 0, 0)
            u.keybd_event(0x08, 0, 2, 0)
        return True
    return False

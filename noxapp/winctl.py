"""Window control on Windows: monitors, snapping, moving between screens, minimising, closing."""

import ctypes
import os
import sys
import time
from ctypes import wintypes

IS_WIN = sys.platform == "win32"
SIDES = ("left", "right", "top", "bottom", "topleft", "topright", "bottomleft", "bottomright", "center", "full")


# ---------------------------------------------------------------- pure geometry (easy to test)
def snap_rect(work, side):
    """work = (left, top, right, bottom) of a monitor's usable area. Returns the rectangle for a snap position."""
    l, t, r, b = work
    w, h = r - l, b - t
    hw, hh = w // 2, h // 2
    return {
        "left": (l, t, l + hw, b), "right": (l + hw, t, r, b), "top": (l, t, r, t + hh), "bottom": (l, t + hh, r, b),
        "topleft": (l, t, l + hw, t + hh), "topright": (l + hw, t, r, t + hh),
        "bottomleft": (l, t + hh, l + hw, b), "bottomright": (l + hw, t + hh, r, b),
        "center": (l + int(w * 0.2), t + int(h * 0.1), r - int(w * 0.2), b - int(h * 0.1)), "full": (l, t, r, b),
    }[side]


def monitor_for(rect, monitors):
    """The monitor that holds the centre of a window rectangle (or the main one)."""
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    for m in monitors:
        l, t, r, b = m["rect"]
        if l <= cx < r and t <= cy < b:
            return m
    return next((m for m in monitors if m["primary"]), monitors[0] if monitors else None)


def pick_monitor(monitors, number):
    """1 = the main screen, 2 = the next one to the side, and so on."""
    if not monitors:
        return None
    ordered = [m for m in monitors if m["primary"]] + [m for m in monitors if not m["primary"]]
    return ordered[min(max(number, 1), len(ordered)) - 1]


# ---------------------------------------------------------------- Windows calls
def monitors():
    """[{"rect", "work", "primary"}] in physical pixels, ordered left to right."""
    if not IS_WIN:
        return []

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]
    found = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                              wintypes.LPARAM)

    def cb(hmon, _hdc, _rect, _param):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(info))
        m, w = info.rcMonitor, info.rcWork
        found.append({"rect": (m.left, m.top, m.right, m.bottom), "work": (w.left, w.top, w.right, w.bottom),
                      "primary": bool(info.dwFlags & 1)})
        return True
    ctypes.windll.user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return sorted(found, key=lambda m: (m["rect"][0], m["rect"][1]))


def _process_name(pid):
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    size = ctypes.c_ulong(260)
    buf = ctypes.create_unicode_buffer(260)
    ok = kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, buf, ctypes.byref(size))
    kernel32.CloseHandle(ctypes.c_void_p(handle))
    return os.path.basename(buf.value).lower() if ok else ""


def windows():
    """Visible top-level windows with a title, top of the stack first: [{"hwnd", "title", "proc", "pid"}]."""
    if not IS_WIN:
        return []
    user32 = ctypes.windll.user32
    out = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _param):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        out.append({"hwnd": hwnd, "title": buf.value, "pid": pid.value, "proc": _process_name(pid.value)})
        return True
    user32.EnumWindows(proc(cb), 0)
    return [w for w in out if w["title"] not in ("Program Manager", "Windows Input Experience", "Settings")
            or w["proc"] not in ("explorer.exe", "textinputhost.exe")]


def find_by_process(proc_name):
    name = proc_name.lower()
    return next((w for w in windows() if w["proc"] == name), None)


def find_by_title(text):
    text = text.lower()
    return next((w for w in windows() if text in w["title"].lower()), None)


def active_window(skip_pid=None):
    """The window you're working in (skipping Nox's own windows)."""
    for w in windows():
        if w["pid"] != skip_pid and w["proc"] not in ("explorer.exe",):
            return w
    return None


def get_rect(hwnd):
    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def place(hwnd, rect, then_maximize=False):
    user32 = ctypes.windll.user32
    user32.ShowWindow(hwnd, 9)                                   # restore, so it can be moved
    l, t, r, b = rect
    user32.SetWindowPos(hwnd, 0, l, t, r - l, b - t, 0x0004 | 0x0010 | 0x0040)   # no z-order change, no activate, show
    if then_maximize:
        user32.ShowWindow(hwnd, 3)


def snap(hwnd, side, monitor=None):
    mons = monitors()
    mon = monitor or monitor_for(get_rect(hwnd), mons)
    if mon is None:
        return False
    if side == "full":
        place(hwnd, mon["work"], then_maximize=True)
    else:
        place(hwnd, snap_rect(mon["work"], side))
    return True


def to_monitor(hwnd, number, mode="keep"):
    """Move a window to screen number 1, 2, ...; mode: keep its size ratio, or maximize."""
    mons = monitors()
    target = pick_monitor(mons, number)
    if target is None:
        return False
    if mode == "maximize" or mode == "full":
        place(hwnd, target["work"], then_maximize=True)
        return True
    src = monitor_for(get_rect(hwnd), mons)
    l, t, r, b = get_rect(hwnd)
    sl, st, sr, sb = src["work"]
    tl, tt, tr, tb = target["work"]
    sw, sh, tw, th = max(1, sr - sl), max(1, sb - st), tr - tl, tb - tt
    rect = (tl + int((l - sl) * tw / sw), tt + int((t - st) * th / sh), tl + int((r - sl) * tw / sw),
            tt + int((b - st) * th / sh))
    place(hwnd, rect)
    return True


def minimize(hwnd):
    ctypes.windll.user32.ShowWindow(hwnd, 6)


def maximize(hwnd):
    ctypes.windll.user32.ShowWindow(hwnd, 3)


def restore(hwnd):
    ctypes.windll.user32.ShowWindow(hwnd, 9)


def close(hwnd):
    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)         # WM_CLOSE: the app can still ask "save changes?"


def focus(hwnd):
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    me = kernel32.GetCurrentThreadId()
    if fg_thread and fg_thread != me:
        user32.AttachThreadInput(me, fg_thread, True)
    user32.SetForegroundWindow(hwnd)
    if fg_thread and fg_thread != me:
        user32.AttachThreadInput(me, fg_thread, False)


def show_desktop():
    u = ctypes.windll.user32
    u.keybd_event(0x5B, 0, 0, 0)
    u.keybd_event(0x44, 0, 0, 0)
    u.keybd_event(0x44, 0, 2, 0)
    u.keybd_event(0x5B, 0, 2, 0)


def wait_for(proc_name, timeout=15.0):
    """Wait for an app's window to appear. Run this on a worker thread."""
    end = time.time() + timeout
    while time.time() < end:
        w = find_by_process(proc_name)
        if w:
            return w
        time.sleep(0.4)
    return None


# Spotify shows "Artist - Song" in its window title while playing, and just "Spotify ..." when paused
def spotify_state():
    """("playing", "Artist - Song"), ("paused", ""), or (None, "") when Spotify isn't open."""
    w = find_by_process("spotify.exe")
    if not w:
        return None, ""
    title = w["title"]
    if title.lower().startswith("spotify") or " - " not in title:
        return "paused", ""
    return "playing", title

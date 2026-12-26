"""Talking to the operating system: battery, CPU, processes, media keys, volume, brightness, finding and focusing windows, audio sensing."""

import ctypes
import os
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime

from .config import APP_DIR
from .util import clamp


NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def battery_info():
    try:
        import psutil
        b = psutil.sensors_battery()
        if b is None:
            return None
        left = None if (b.secsleft is None or b.secsleft < 0) else int(b.secsleft // 60)
        return int(b.percent), bool(b.power_plugged), left
    except Exception:
        pass
    if sys.platform == "win32":
        class PowerStatus(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                        ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
        s = PowerStatus()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            if s.BatteryFlag == 128 or s.BatteryLifePercent == 255:
                return None
            left = None if s.BatteryLifeTime == 0xFFFFFFFF else int(s.BatteryLifeTime // 60)
            return int(s.BatteryLifePercent), s.ACLineStatus == 1, left
    return None


def cpu_ram():
    try:
        import psutil
        vm = psutil.virtual_memory()
        return psutil.cpu_percent(interval=0.3), (vm.total - vm.available) / 1e9, vm.total / 1e9
    except Exception:
        pass
    if sys.platform == "win32":
        class MemStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]

        class FileTime(ctypes.Structure):
            _fields_ = [("lo", ctypes.c_ulong), ("hi", ctypes.c_ulong)]

        def sample():
            idle, kern, user = FileTime(), FileTime(), FileTime()
            ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
            return tuple((f.hi << 32) | f.lo for f in (idle, kern, user))
        m = MemStatus()
        m.dwLength = ctypes.sizeof(MemStatus)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        i1, k1, u1 = sample()
        time.sleep(0.25)
        i2, k2, u2 = sample()
        busy_total = (k2 - k1) + (u2 - u1)
        cpu = 100.0 * (1 - (i2 - i1) / busy_total) if busy_total > 0 else None
        return cpu, (m.ullTotalPhys - m.ullAvailPhys) / 1e9, m.ullTotalPhys / 1e9
    return None


def is_process_running(proc_name):
    if sys.platform != "win32" or not proc_name:
        return False
    try:
        out = subprocess.check_output(["tasklist", "/FI", f"IMAGENAME eq {proc_name}"],
                                      text=True, creationflags=NO_WINDOW, stderr=subprocess.DEVNULL)
        return proc_name.lower() in out.lower()
    except Exception:
        return False


MEDIA_KEYS = {"playpause": 0xB3, "next": 0xB0, "prev": 0xB1, "volup": 0xAF, "voldown": 0xAE, "mute": 0xAD}


def press_key(name, times=1):
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    for _ in range(times):
        user32.keybd_event(MEDIA_KEYS[name], 0, 0, 0)
        user32.keybd_event(MEDIA_KEYS[name], 0, 2, 0)
        time.sleep(0.004)
    return True


def log_error(msg):
    try:
        with open(APP_DIR / "nox_errors.log", "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass
    print("[Nox]", msg)


def find_exe(run):
    """Find a program even when it is not on PATH (Word is the classic case):
    PATH, then the Windows 'App Paths' registry, then the usual Office folders."""
    name = str(run).strip().strip('"')
    if not name:
        return None
    exe = shutil.which(name) or shutil.which(name + ".exe")
    if exe:
        return exe
    if os.path.isfile(name):
        return name
    if sys.platform != "win32":
        return None
    base = name if name.lower().endswith(".exe") else name + ".exe"
    try:
        import winreg
        sub = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\%s" % base
        for hive, flag in ((winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, 0),
                           (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY)):
            try:
                with winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | flag) as key:
                    path = os.path.expandvars(str(winreg.QueryValueEx(key, None)[0]).strip('"'))
                    if os.path.isfile(path):
                        return path
            except OSError:
                continue
    except Exception:
        pass
    if base.lower() == "winword.exe":
        roots = [os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
        for root in roots:
            for rel in (r"Microsoft Office\root\Office16", r"Microsoft Office\Office16",
                        r"Microsoft Office\root\Office15", r"Microsoft Office\Office15",
                        r"Microsoft Office\Office14"):
                cand = os.path.join(root, rel, "WINWORD.EXE")
                if os.path.isfile(cand):
                    return cand
    return None


def focus_process_window(proc_name):
    """Bring the first visible window of a process (e.g. WINWORD.EXE) to the front."""
    if sys.platform != "win32" or not proc_name:
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    found = []
    cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def enum_cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindowTextLengthW(hwnd) == 0:
            return True
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if handle:
            size = ctypes.c_ulong(260)
            buf = ctypes.create_unicode_buffer(260)
            if (kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, buf, ctypes.byref(size))
                    and buf.value.lower().endswith(proc_name.lower())):
                found.append(hwnd)
            kernel32.CloseHandle(ctypes.c_void_p(handle))
        return True

    user32.EnumWindows(cb_type(enum_cb), 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    # attach to the current foreground thread so Windows lets us take focus
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    me = kernel32.GetCurrentThreadId()
    if fg_thread and fg_thread != me:
        user32.AttachThreadInput(me, fg_thread, True)
    user32.SetForegroundWindow(hwnd)
    if fg_thread and fg_thread != me:
        user32.AttachThreadInput(me, fg_thread, False)
    return True


def send_ctrl_combo(vk):
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    user32.keybd_event(0x11, 0, 0, 0)
    time.sleep(0.03)
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.03)
    user32.keybd_event(vk, 0, 2, 0)
    user32.keybd_event(0x11, 0, 2, 0)
    return True


def focus_and_play_spotify():
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    target_hwnd = []
    cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def enum_cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if handle:
            size = ctypes.c_ulong(260)
            buf = ctypes.create_unicode_buffer(260)
            if (kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, buf, ctypes.byref(size))
                    and buf.value.lower().endswith("spotify.exe")):
                target_hwnd.append(hwnd)
            kernel32.CloseHandle(ctypes.c_void_p(handle))
        return True

    user32.EnumWindows(cb_type(enum_cb), 0)
    if target_hwnd:
        hwnd = target_hwnd[0]
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
        user32.keybd_event(0x20, 0, 0, 0)
        user32.keybd_event(0x20, 0, 2, 0)
        return True
    return press_key("playpause")


def set_volume_percent(pct):
    pct = int(clamp(pct, 0, 100))
    ok = press_key("voldown", 50)
    return press_key("volup", pct // 2) and ok


def run_powershell(script, timeout=10):
    result = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True,
                            text=True, timeout=timeout, creationflags=NO_WINDOW)
    return result.returncode, result.stdout.strip()


def get_brightness():
    if sys.platform != "win32":
        return None
    try:
        code, out = run_powershell("(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness).CurrentBrightness")
        return int(out.splitlines()[0]) if code == 0 and out else None
    except Exception:
        return None


def set_brightness(pct):
    if sys.platform != "win32":
        return False
    try:
        pct = int(clamp(pct, 0, 100))
        code, _ = run_powershell("(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
                                 ".WmiSetBrightness(1,%d)" % pct)
        return code == 0
    except Exception:
        return False


class MusicSensor:
    def __init__(self, enabled=True):
        self.enabled = bool(enabled) and sys.platform == "win32"
        self.mode = None
        self.meter = None
        self.loud_since = None
        self.quiet_since = None
        self.playing = False
        self.peak = 0.0
        if self.enabled:
            self._setup()

    def _setup(self):
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
            device = AudioUtilities.GetSpeakers()
            raw = getattr(device, "_dev", device)
            iface = raw.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
            self.meter = cast(iface, POINTER(IAudioMeterInformation))
            self.mode = "meter"
        except Exception:
            self.mode = "spotify"

    def _spotify_playing(self):
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        kernel32.OpenProcess.restype = ctypes.c_void_p
        found = []
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd, _):
            if not user32.IsWindowVisible(hwnd):
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if " - " not in buf.value:
                return True
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = kernel32.OpenProcess(0x1000, False, pid.value)
            if handle:
                size = ctypes.c_ulong(260)
                name = ctypes.create_unicode_buffer(260)
                if (kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, name, ctypes.byref(size))
                        and name.value.lower().endswith("spotify.exe")):
                    found.append(buf.value)
                kernel32.CloseHandle(ctypes.c_void_p(handle))
            return True

        user32.EnumWindows(callback_type(callback), 0)
        return bool(found)

    def poll(self):
        if not self.enabled:
            self.playing = False
            self.peak = 0.0
            return False
        now = time.perf_counter()
        try:
            if self.mode == "meter" and self.meter is not None:
                val = float(self.meter.GetPeakValue())
                self.peak = val
                loud = val > 0.015
            else:
                loud = self._spotify_playing()
                self.peak = 0.45 if loud else 0.0
        except Exception:
            self.mode = "spotify"
            loud = self._spotify_playing()
            self.peak = 0.45 if loud else 0.0
        if loud:
            self.quiet_since = None
            self.loud_since = self.loud_since or now
            if now - self.loud_since > 0.8:
                self.playing = True
        else:
            self.loud_since = None
            self.quiet_since = self.quiet_since or now
            if now - self.quiet_since > 2.2:
                self.playing = False
        return self.playing


def foreground_process():
    """The program file name of the window you are using right now (e.g. "chrome.exe"), or ""."""
    if sys.platform != "win32":
        return ""
    try:
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        kernel32.OpenProcess.restype = ctypes.c_void_p
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return ""
        size = ctypes.c_ulong(260)
        buf = ctypes.create_unicode_buffer(260)
        ok = kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, buf, ctypes.byref(size))
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return os.path.basename(buf.value).lower() if ok else ""
    except Exception:
        return ""


def screensaver_command_args(command):
    """Return a safe argv for a configured screen saver, [] for Windows default, or None if invalid.

    Version 1.7 stored a command line string. Accept only straightforward executable/argument
    strings for compatibility; shell operators and expansion syntax are rejected, never run.
    """
    if command is None or command == "" or command == []:
        return []
    if isinstance(command, (list, tuple)):
        if not command or any(not isinstance(arg, str) for arg in command):
            return None
        if not command[0].strip() or any(arg == "" for arg in command):
            return None
        return list(command)
    if not isinstance(command, str) or not command.strip():
        return None
    # These characters have shell meaning on Windows or Unix. Reject legacy strings that
    # could depend on shell composition, expansion, redirection, or control flow.
    if any(char in command for char in "|&;<>()$`%^\r\n"):
        return None
    # A path-like executable containing spaces must be quoted in the legacy form;
    # otherwise its executable/argument boundary cannot be inferred safely.
    first = command.lstrip()[:1]
    if first not in ('"', "'"):
        head = command.strip().split(None, 1)[0]
        if (("/" in head or "\\" in head) and not head.lower().endswith((".exe", ".com", ".bat", ".cmd"))
                and len(command.strip().split(None, 1)) > 1):
            return None
    try:
        lexer = shlex.shlex(command, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        lexer.escape = ""
        args = list(lexer)
    except ValueError:
        return None
    if not args or not args[0] or any(not arg for arg in args):
        return None
    return args


def start_screensaver(command=None):
    """Start the configured screen saver with argv, or Windows' default when empty."""
    if sys.platform != "win32":
        return False
    try:
        args = screensaver_command_args(command)
        if args is None:
            return False
        if args:
            subprocess.Popen(args, shell=False, creationflags=NO_WINDOW)
            return True
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetDesktopWindow.restype = wintypes.HWND
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW(user32.GetDesktopWindow(), 0x0112, 0xF140, 0)      # WM_SYSCOMMAND, SC_SCREENSAVE
        return True
    except Exception as exc:
        log_error("could not start the screen saver: %s" % exc)
        return False

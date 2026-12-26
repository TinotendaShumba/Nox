"""System controls: sleep, timed shutdown, dark mode, settings pages, recycle bin, network info."""

import ctypes
import socket
import subprocess
import sys
import urllib.request

IS_WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WIN else 0

SETTINGS = {
    "wifi": "ms-settings:network-wifi", "wi-fi": "ms-settings:network-wifi", "network": "ms-settings:network",
    "bluetooth": "ms-settings:bluetooth", "display": "ms-settings:display", "sound": "ms-settings:sound",
    "battery": "ms-settings:batterysaver", "apps": "ms-settings:appsfeatures", "windows update": "ms-settings:windowsupdate",
    "update": "ms-settings:windowsupdate", "notifications": "ms-settings:notifications", "night light": "ms-settings:nightlight",
    "storage": "ms-settings:storagesense", "default apps": "ms-settings:defaultapps", "startup": "ms-settings:startupapps",
    "personalization": "ms-settings:personalization", "background": "ms-settings:personalization-background",
    "colors": "ms-settings:colors", "privacy": "ms-settings:privacy", "keyboard": "ms-settings:typing",
    "mouse": "ms-settings:mousetouchpad", "language": "ms-settings:regionlanguage", "time": "ms-settings:dateandtime",
    "microphone": "ms-settings:privacy-microphone", "camera": "ms-settings:privacy-webcam", "vpn": "ms-settings:network-vpn",
    "power": "ms-settings:powersleep", "settings": "ms-settings:",
}


def shutdown_command(kind, seconds=30):
    """The command line for shutdown / restart / abort (testable without running it)."""
    if kind == "abort":
        return ["shutdown", "/a"]
    return ["shutdown", "/s" if kind == "shutdown" else "/r", "/t", str(int(seconds))]


def run(cmd):
    if not IS_WIN:
        return False
    return subprocess.run(cmd, creationflags=NO_WINDOW, capture_output=True).returncode == 0


def sleep_pc():
    return run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])


def open_settings(name):
    uri = SETTINGS.get(name.lower().strip())
    if not uri or not IS_WIN:
        return False
    import os
    os.startfile(uri)
    return True


def dark_mode():
    """True when Windows apps use the dark theme."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
        return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0


def set_dark_mode(dark):
    import winreg
    value = 0 if dark else 1
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", 0,
                        winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, value)
        winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, value)
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 2, 1000, None)   # tell running apps
    return True


def empty_recycle_bin():
    """Empties the Recycle Bin. (Windows also reports an 'error' when it was already empty; that counts as done.)"""
    if not IS_WIN:
        return False
    ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7)      # no confirmation, no progress window, no sound
    return True


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return ""


def public_ip(timeout=6):
    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=timeout) as r:
            return r.read().decode().strip()
    except Exception:
        return ""

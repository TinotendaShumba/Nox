"""Where your Desktop, Documents, Downloads ... really are. OneDrive often moves them away from C:\\Users\\you\\Desktop."""

import sys
from pathlib import Path

NAMES = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "pictures": "Pictures",
         "videos": "Videos", "music": "Music"}
IDS = {"desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
       "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
       "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}", "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}"}


def windows_path(name):
    """Ask Windows (SHGetKnownFolderPath) for the folder's real location, or None."""
    if sys.platform != "win32" or name not in IDS:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]
        guid = GUID()
        ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(IDS[name]), ctypes.byref(guid))
        buf = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(buf)) != 0:
            return None
        path = buf.value
        ctypes.windll.ole32.CoTaskMemFree(buf)
        return Path(path) if path else None
    except Exception as exc:
        print("[Nox] could not ask Windows for the %s folder: %s" % (name, exc))
        return None


def known(name):
    """The real folder for desktop / documents / downloads / pictures / videos / music (or None for other names)."""
    key = str(name).lower()
    if key not in NAMES:
        return None
    return windows_path(key) or (Path.home() / NAMES[key])

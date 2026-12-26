"""
Nox v1.7 - a tiny shadow sprite that lives in the corner of your desktop.

Install:  pip install PyQt6 piper-tts
          (optional fallback voice: pip install pyttsx3)
Run:      python nox.py          (on Windows, "pythonw nox.py" hides the console window)

The code lives in the noxapp/ folder; this file just starts it.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from noxapp.main import main

if __name__ == "__main__":
    main()

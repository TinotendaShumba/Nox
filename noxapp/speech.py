"""Nox's voice: Piper (with pyttsx3 as a fallback), pitch shifting and lip-sync envelopes."""

import array
import importlib.util
import math
import os
import subprocess
import sys
import tempfile
import threading
import wave

from PyQt6.QtCore import QObject, pyqtSignal

from .config import APP_DIR
from .constants import PITCH, VOICE, VOICES
from .downloads import fetch_file


try:
    import pyttsx3
    HAVE_TTS = True
except Exception:
    HAVE_TTS = False


HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/"


VOICE_DIR = APP_DIR / "voices"


def voice_urls(key):
    lang_region, name, quality = key.split("-")
    family = lang_region.split("_")[0]
    base = "%s%s/%s/%s/%s/%s" % (HF_BASE, family, lang_region, name, quality, key)
    return base + ".onnx", base + ".onnx.json"


def voice_title(key):
    for label, k in VOICES:
        if k == key:
            return "Voice: " + label.split(" - ")[0]
    return "Voice: " + key


def ensure_voice(key, say=None):
    VOICE_DIR.mkdir(exist_ok=True)
    model = VOICE_DIR / (key + ".onnx")
    config = VOICE_DIR / (key + ".onnx.json")
    if model.exists() and config.exists():
        return model
    for url, dest in zip(voice_urls(key), (model, config)):
        if dest.exists():
            continue
        # only the big .onnx file gets a progress card; the tiny .json just downloads
        fetch_file(url, dest, voice_title(key) if dest == model else None)
    return model


def shift_pitch(src, dst, factor):
    with wave.open(src, "rb") as r:
        params = r.getparams()
        frames = r.readframes(r.getnframes())
    with wave.open(dst, "wb") as w:
        w.setnchannels(params.nchannels)
        w.setsampwidth(params.sampwidth)
        w.setframerate(int(params.framerate * factor))
        w.writeframes(frames)


def read_envelope(path, fps=50):
    with wave.open(path, "rb") as r:
        rate, count = r.getframerate(), r.getnframes()
        channels, width = r.getnchannels(), r.getsampwidth()
        raw = r.readframes(count)
    duration = count / float(rate)
    if width != 2:
        return [], duration
    samples = array.array("h")
    samples.frombytes(raw)
    if sys.byteorder == "big":
        samples.byteswap()
    if channels > 1:
        samples = samples[::channels]
    win = max(1, int(rate / fps))
    levels = []
    for i in range(0, len(samples), win):
        chunk = samples[i:i + win:3]
        levels.append(math.sqrt(sum(x * x for x in chunk) / max(1, len(chunk))))
    ref = max(max(levels) * 0.65 if levels else 1.0, 1.0)
    env = [min(1.0, v / ref) for v in levels]
    return [(env[max(0, i - 1)] + 2 * env[i] + env[min(len(env) - 1, i + 1)]) / 4.0
            for i in range(len(env))], duration


def play_wav(path):
    if sys.platform == "win32":
        import winsound
        winsound.PlaySound(path, winsound.SND_FILENAME)
    elif sys.platform == "darwin":
        subprocess.run(["afplay", path])
    else:
        subprocess.run(["aplay", "-q", path])


# ---------------------------------------------------------------- voice
class Speaker(QObject):
    started = pyqtSignal(object, float)
    finished = pyqtSignal()
    status = pyqtSignal(str)

    def __init__(self, voice_key=None, pitch=None):
        super().__init__()
        self.voice_key = voice_key or VOICE
        self.pitch = PITCH if pitch is None else pitch
        self._voices = {}
        self._failed = set()
        self._lock = threading.Lock()
        self._warned = False
        self.has_piper = importlib.util.find_spec("piper") is not None
        if self.has_piper:
            threading.Thread(target=self._preload, daemon=True).start()

    def _preload(self):
        try:
            self._load(self.voice_key)
        except Exception as exc:
            print("[Nox] could not prepare the voice:", exc)

    def _load(self, key):
        with self._lock:
            if key not in self._voices:
                from piper import PiperVoice
                model = ensure_voice(key, self.status.emit)
                self._voices[key] = PiperVoice.load(str(model))
            return self._voices[key]

    def speak(self, text):
        threading.Thread(target=self._run, args=(text,), daemon=True).start()

    def stop(self):
        if sys.platform == "win32":
            try:
                import winsound
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass

    def _synth(self, text):
        voice = self._load(self.voice_key)
        tmp = tempfile.gettempdir()
        raw = os.path.join(tmp, "nox_raw_%d.wav" % os.getpid())
        out = os.path.join(tmp, "nox_say_%d.wav" % os.getpid())
        with wave.open(raw, "wb") as wf:
            if hasattr(voice, "synthesize_wav"):
                voice.synthesize_wav(text, wf)
            else:
                voice.synthesize(text, wf)
        shift_pitch(raw, out, self.pitch)
        os.remove(raw)
        return out

    def _run(self, text):
        estimate = len(text) / 15.0 + 0.5
        wav = None
        if self.has_piper and self.voice_key not in self._failed:
            try:
                wav = self._synth(text)
            except Exception as exc:
                self._failed.add(self.voice_key)
                print("[Nox] Piper problem:", exc)
        elif not self.has_piper and not self._warned:
            self._warned = True
            print("[Nox] Optional: pip install piper-tts")

        if wav:
            try:
                env, duration = read_envelope(wav)
                self.started.emit(env, duration)
                play_wav(wav)
            except Exception as exc:
                print("[Nox] playback problem:", exc)
            finally:
                try:
                    os.remove(wav)
                except OSError:
                    pass
        elif HAVE_TTS:
            self.started.emit(None, estimate)
            self._pyttsx3(text)
        else:
            self.started.emit(None, estimate)
        self.finished.emit()

    def _pyttsx3(self, text):
        try:
            try:
                import pythoncom
                pythoncom.CoInitialize()
            except Exception:
                pass
            engine = pyttsx3.init()
            engine.setProperty("rate", 175)
            for v in engine.getProperty("voices"):
                if any(k in v.name.lower() for k in ("zira", "female", "aria", "jenny")):
                    engine.setProperty("voice", v.id)
                    break
            engine.say(text)
            engine.runAndWait()
        except Exception as exc:
            print("[Nox] fallback voice problem:", exc)

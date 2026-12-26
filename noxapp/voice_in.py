"""Push-to-talk recording and Whisper transcription."""

import importlib.util
import os
import re
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from .config import conf
from .downloads import MANAGER, prefetch_hf


# ---------------------------------------------------------------- voice input
PTT_KEYS = {"right ctrl": 0xA3, "right alt": 0xA5, "right shift": 0xA1, "f8": 0x77, "f9": 0x78, "f10": 0x79,
            "f11": 0x7A, "f12": 0x7B, "scroll lock": 0x91, "pause": 0x13, "insert": 0x2D}


JUNK_TRANSCRIPTS = {"you", "thank you", "thanks", "thanks for watching", "bye", "the end", "you you", "so",
                    "okay", "ok", "uh", "um", "hmm", "mm", "oh"}


def fix_name(text):
    text = re.sub(r"\b(?:knox|nocks|knocks|noks|nocs)\b", "nox", text, flags=re.I)
    text = re.sub(r"\b(?:spot if i|spot ify|spotifire|spotifi)\b", "spotify", text, flags=re.I)
    return text


def clean_transcript(text):
    return fix_name(re.sub(r"\s+", " ", text or "").strip())


def is_junk_transcript(text):
    t = re.sub(r"[^\w\s']", "", (text or "").lower()).strip()
    return not t or t in JUNK_TRANSCRIPTS


class Recorder:
    RATE = 16000

    def __init__(self):
        self.stream = None
        self.frames = []
        self.level = 0.0
        self.peak = 0.0
        self._lock = threading.Lock()

    @staticmethod
    def available():
        return (importlib.util.find_spec("sounddevice") is not None
                and importlib.util.find_spec("numpy") is not None)

    def start(self):
        import sounddevice as sd
        self.frames = []
        self.level = 0.0
        self.peak = 0.0
        self.stream = sd.InputStream(samplerate=self.RATE, channels=1, dtype="int16", blocksize=800,
                                     callback=self._callback)
        self.stream.start()

    def _callback(self, indata, frames, time_info, status):
        import numpy as np
        block = indata[:, 0] if getattr(indata, "ndim", 1) > 1 else indata
        self.level = float(np.sqrt(np.mean(block.astype(np.float32) ** 2))) / 32768.0
        self.peak = max(self.peak, self.level)
        with self._lock:
            self.frames.append(block.copy())

    def stop(self):
        import numpy as np
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        with self._lock:
            frames, self.frames = self.frames, []
        if not frames:
            return None
        return np.concatenate(frames).astype(np.float32) / 32768.0


class Transcriber(QObject):
    heard = pyqtSignal(str)
    failed = pyqtSignal(str)
    status = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.model = None
        self.on_cpu = False
        self.last_used = 0.0
        self.busy = False
        self._lock = threading.Lock()

    @staticmethod
    def available():
        return importlib.util.find_spec("faster_whisper") is not None

    def _has_local_cache(self, name):
        hf_home = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface"))
        hub_dir = hf_home / "hub"
        if not hub_dir.exists():
            return False
        needle = name.lower().replace(".", "-")
        return any(needle in p.name.lower() and (p / "snapshots").exists() for p in hub_dir.iterdir() if p.is_dir())

    def _prefetch(self, name):
        """Download the Whisper model ourselves so the download card can show real progress."""
        repo = name if "/" in name else "Systran/faster-whisper-%s" % name
        try:
            from faster_whisper.utils import _MODELS
            repo = _MODELS.get(name) or repo
        except Exception:
            pass
        try:
            prefetch_hf(repo, "Speech model (%s)" % name,
                        ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"])
            return True
        except Exception as exc:
            print("[Nox] speech model pre-download failed, falling back:", exc)
            return False

    def _load(self, force_cpu=False):
        with self._lock:
            if self.model is not None and not force_cpu:
                return self.model
            from faster_whisper import WhisperModel
            name = str(conf("voice", "model"))
            device = "cpu" if force_cpu else str(conf("voice", "device"))
            compute = "int8" if device == "cpu" else str(conf("voice", "compute_type"))
            cached = self._has_local_cache(name)
            prefetched = False if cached else self._prefetch(name)
            job = None
            if not cached and not prefetched:
                job = MANAGER.begin("Speech model (%s)" % name)   # size unknown: shows a moving bar
            try:
                try:
                    self.model = WhisperModel(name, device=device, compute_type=compute,
                                              local_files_only=cached)
                    self.on_cpu = device == "cpu"
                except Exception as exc:
                    if device == "cpu":
                        raise
                    self.model = WhisperModel(name, device="cpu", compute_type="int8",
                                              local_files_only=cached)
                    self.on_cpu = True
            except BaseException as exc:
                if job:
                    job.finish(False, str(exc))
                raise
            if job:
                job.finish(True)
            return self.model

    def transcribe(self, audio):
        self.busy = True
        threading.Thread(target=self._run, args=(audio,), daemon=True).start()

    def _decode(self, model, audio):
        segments, _info = model.transcribe(
            audio,
            language=(str(conf("voice", "language")) or None),
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
            initial_prompt="Nox, Spotify, VS Code, Chrome, Word, timer, reminder, copy, outfit.",
        )
        return " ".join(s.text.strip() for s in segments).strip()

    def _run(self, audio):
        try:
            model = self._load()
            try:
                text = self._decode(model, audio)
            except Exception:
                if self.on_cpu:
                    raise
                text = self._decode(self._load(force_cpu=True), audio)
            self.last_used = time.perf_counter()
            self.busy = False
            self.heard.emit(text)
        except Exception as exc:
            print("[Nox] speech problem:", exc)
            self.busy = False
            self.failed.emit("error")

    def maybe_unload(self, now):
        keep = float(conf("voice", "unload_after") or 0)
        if self.model is not None and not self.busy and keep > 0 and now - self.last_used > keep:
            self.model = None
            self.on_cpu = False

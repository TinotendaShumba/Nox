"""Wake word: say "Hey Nox" instead of holding a key. Everything runs on your PC; nothing is recorded or sent anywhere.

How it works: the microphone is watched for loudness. When someone speaks, that short phrase is transcribed by a small
speech model, and only if it starts with "hey nox" does Nox start listening. Turn it on with "wake word on".
"""

import difflib
import importlib.util
import queue
import re
import threading
import time
from collections import deque
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from . import config as _cfg
from .config import conf, line
from .downloads import prefetch_hf

ALIASES = {"nox", "knox", "nocks", "knocks", "nocs", "noks", "nauks", "nok", "knocs"}
GREETS = {"hey", "hi", "hello", "okay", "ok", "yo", "hay", "a", "hei", "oh"}


def is_nox(word):
    return word in ALIASES or (len(word) >= 3 and difflib.SequenceMatcher(None, word, "nox").ratio() >= 0.8)


def match_wake(text, allow_bare=False):
    """(matched, what was said after the wake phrase)."""
    words = re.findall(r"[a-z0-9']+", str(text).lower())
    if len(words) >= 2 and words[0] in GREETS and is_nox(words[1]):
        return True, " ".join(words[2:])
    if len(words) >= 3 and words[0] in GREETS and words[1] in GREETS and is_nox(words[2]):
        return True, " ".join(words[3:])
    if allow_bare and words and is_nox(words[0]):
        return True, " ".join(words[1:])
    return False, ""


class Segmenter:
    """Cuts a stream of audio blocks (float32, 16 kHz) into spoken phrases, using loudness only."""

    def __init__(self, rate=16000, min_speech=0.35, max_speech=5.0, silence=0.55):
        self.rate = rate
        self.min_speech, self.max_speech, self.silence = min_speech, max_speech, silence
        self.floor = 0.004
        self.reset()

    def reset(self):
        self.pre = deque(maxlen=3)
        self.buf = []
        self.active = False
        self.loud_run = 0
        self.quiet_for = 0.0
        self.speech_for = 0.0

    def feed(self, block):
        import numpy as np
        dur = len(block) / float(self.rate)
        rms = float(np.sqrt(np.mean(np.square(block)))) if len(block) else 0.0
        loud = rms > max(0.012, self.floor * 3.0)
        if not self.active:
            if not loud:
                self.floor = 0.97 * self.floor + 0.03 * rms         # learn how noisy the room is
                self.loud_run = 0
                self.pre.append(block)
                return None
            self.loud_run += 1
            if self.loud_run >= 2:
                self.active = True
                self.buf = list(self.pre) + [block]
                self.quiet_for, self.speech_for = 0.0, dur * 2
            else:
                self.pre.append(block)
            return None
        self.buf.append(block)
        if loud:
            self.quiet_for = 0.0
            self.speech_for += dur
        else:
            self.quiet_for += dur
        if self.quiet_for >= self.silence or self.speech_for >= self.max_speech:
            audio = np.concatenate(self.buf)
            ok = self.speech_for >= self.min_speech
            self.reset()
            return audio if ok else None
        return None


def _cached(repo):
    snaps = Path.home() / ".cache" / "huggingface" / "hub" / ("models--" + repo.replace("/", "--")) / "snapshots"
    try:
        return snaps.exists() and any(snaps.iterdir())
    except OSError:
        return False


class WakeListener(QObject):
    heard = pyqtSignal(str)            # what came after "hey nox" (may be empty)

    def __init__(self, nox):
        super().__init__()
        self.nox = nox
        self.thread = None
        self.stop_flag = False
        self.model = None

    @staticmethod
    def available():
        return all(importlib.util.find_spec(m) for m in ("sounddevice", "numpy", "faster_whisper"))

    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self):
        if self.running():
            return True
        if not self.available():
            return False
        self.stop_flag = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.stop_flag = True

    def _load_model(self):
        from faster_whisper import WhisperModel
        name = str(conf("wake", "model") or "tiny.en")
        repo = "Systran/faster-whisper-%s" % name
        cached = _cached(repo)
        if not cached:
            try:
                prefetch_hf(repo, "Wake word model", ["config.json", "preprocessor_config.json", "model.bin",
                                                      "tokenizer.json", "vocabulary.*"])
            except Exception as exc:
                print("[Nox] wake word model download failed:", exc)
        self.model = WhisperModel(name, device="cpu", compute_type="int8", local_files_only=_cached(repo))

    def _loop(self):
        try:
            import numpy as np
            import sounddevice as sd
            self._load_model()
            seg = Segmenter()
            blocks = queue.Queue(maxsize=200)

            def callback(indata, frames, time_info, status):
                try:
                    blocks.put_nowait(indata[:, 0].copy())
                except queue.Full:
                    pass
            with sd.InputStream(samplerate=16000, channels=1, dtype="float32", blocksize=1600, callback=callback):
                while not self.stop_flag:
                    try:
                        block = blocks.get(timeout=0.3)
                    except queue.Empty:
                        continue
                    if self.nox.wake_paused():
                        seg.reset()
                        while not blocks.empty():
                            blocks.get_nowait()
                        continue
                    audio = seg.feed(block)
                    if audio is not None:
                        self._check(audio.astype(np.float32))
        except Exception as exc:
            print("[Nox] wake word stopped:", exc)

    def _check(self, audio):
        try:
            segments, _info = self.model.transcribe(audio, language="en", beam_size=1, vad_filter=False,
                                                    condition_on_previous_text=False, initial_prompt="Hey Nox.")
            text = " ".join(s.text.strip() for s in segments).strip()
        except Exception as exc:
            print("[Nox] wake word check failed:", exc)
            return
        ok, rest = match_wake(text, bool(conf("wake", "allow_bare")))
        if ok:
            self.heard.emit(rest)


class WakeMixin:
    """The wake word on the Nox window."""

    def wake_paused(self):
        now = time.perf_counter()
        if self.speaking:
            self.wake_quiet_until = now + 1.2           # don't hear her own voice
            return True
        if self.listening or self.transcribing or not self.mic_on or now < self.wake_quiet_until:
            return True
        if self.player_active() and not conf("wake", "during_video"):
            return True                                  # a playing video would trigger it by accident
        return False

    def start_wake(self):
        if self.wake is None:
            self.wake = WakeListener(self)
            self.wake.heard.connect(self.on_wake)
        return self.wake.start()

    def on_wake(self, rest):
        self.chime()
        if rest and len(rest.split()) >= 1:
            self.heard.show_heard(rest)
            self.on_chat_submit(rest, voice=True)
        else:
            self.listen_now()

    def do_wake(self, on):
        _cfg.set_value("wake", "enabled", bool(on))
        if on:
            if not WakeListener.available():
                self.queue_say(line("I need faster-whisper and sounddevice for that, {t}."), force=True)
                return True
            self.start_wake()
            self.queue_say(line("Wake word on. Just say hey Nox, {t}."), force=True)
        else:
            if self.wake:
                self.wake.stop()
            self.queue_say(line("Wake word off, {t}."), force=True)
        return True

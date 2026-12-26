"""Push-to-talk and the microphone."""

import ctypes
import sys
import threading
import time

from . import config as _cfg
from .config import conf
from .voice_in import Recorder, Transcriber, clean_transcript, is_junk_transcript


class ListeningMixin:
    """Push-to-talk and the microphone."""

    def voice_ready(self):
        return bool(conf("voice", "enabled")) and Recorder.available() and Transcriber.available()

    def set_mic(self, on):
        self.mic_on = bool(on)
        if not on and self.listening:
            self.stop_listening(cancel=True)
        self.save_state()
        return True

    def listen_now(self):
        self.start_listening("auto")
        return True

    def on_mic_down(self):
        self.start_listening("hold")

    def on_mic_up(self):
        if self.listening and self.listen_mode == "hold":
            self.stop_listening()

    def chime(self):
        if conf("voice", "chime") and sys.platform == "win32":
            def beep():
                try:
                    import winsound
                    winsound.Beep(700, 60)
                except Exception:
                    pass
            threading.Thread(target=beep, daemon=True).start()

    def start_listening(self, mode):
        if self.listening or self.transcribing:
            return False
        if not self.mic_on:
            self.notify("Mic off, {t}.".replace("{t}", _cfg.USER_TITLE), 3.0)
            return False
        if not self.voice_ready():
            self.notify("Install: pip install faster-whisper sounddevice", 8.0)
            return False
        if self.speaking:
            self.speaker.stop()
            self.say_queue.clear()
        try:
            self.recorder.start()
        except Exception as exc:
            print("[Nox] microphone problem:", exc)
            self.notify("Mic unavailable, {t}.".replace("{t}", _cfg.USER_TITLE), 6.0)
            return False
        now = time.perf_counter()
        self.listening = True
        self.listen_mode = mode
        self.listen_t0 = now
        self.speech_seen = False
        self.silence_since = None
        self.noise_floor = None
        self.levels = []
        self.last_activity = now
        self.sleep_phase = 0
        self.set_state("listening")
        return True

    def stop_listening(self, cancel=False):
        if not self.listening:
            return
        self.listening = False
        audio = None
        try:
            audio = self.recorder.stop()
        except Exception as exc:
            print("[Nox] microphone problem:", exc)
        self.set_state("listening" if self.chat_visible() else "idle")
        if cancel or audio is None:
            return
        if len(audio) < 0.4 * Recorder.RATE or self.recorder.peak < 0.012:
            self.notify("Nothing heard, {t}.".replace("{t}", _cfg.USER_TITLE), 2.5)
            return
        self.transcribing = True
        self.set_state("thinking")
        self.chime()
        self.stt.transcribe(audio)

    def update_listening(self, now):
        if not self.listening:
            return
        self.levels.append(self.recorder.level)
        elapsed = now - self.listen_t0
        if elapsed < 0.4:
            return
        if self.noise_floor is None:
            quiet = sorted(self.levels)[:max(1, len(self.levels) // 2)]
            self.noise_floor = sum(quiet) / len(quiet)
        level = self.recorder.level
        if level > max(0.012, self.noise_floor * 2.5):
            self.speech_seen = True
            self.silence_since = None
        elif self.speech_seen and self.silence_since is None:
            self.silence_since = now
        if self.listen_mode == "auto":
            if self.speech_seen and self.silence_since and now - self.silence_since > 1.1:
                self.stop_listening()
            elif not self.speech_seen and elapsed > 5.0:
                self.stop_listening()
            elif elapsed > 15.0:
                self.stop_listening()
        elif elapsed > 30.0:
            self.stop_listening()

    def key_is_down(self):
        return bool(ctypes.windll.user32.GetAsyncKeyState(self.ptt_vk) & 0x8000)

    def poll_hotkey(self, now):
        if not self.hotkey_enabled or not self.mic_on:
            return
        if self.key_is_down():
            if self.ptt_since is None:
                self.ptt_since = now
            elif not self.ptt_tried and now - self.ptt_since >= 0.3:
                self.ptt_tried = True
                self.ptt_active = self.start_listening("hold")
        else:
            if self.ptt_active and self.listening and self.listen_mode == "hold":
                self.stop_listening()
            self.ptt_since = None
            self.ptt_tried = False
            self.ptt_active = False

    def on_voice_heard(self, text):
        self.transcribing = False
        if self.state == "thinking" and not self.speaking:
            self.set_state("listening" if self.chat_visible() else "idle")
        text = clean_transcript(text)
        if is_junk_transcript(text):
            self.notify("Unclear, {t}.".replace("{t}", _cfg.USER_TITLE), 2.5)
            return
        self.heard.show_heard(text)
        self.on_chat_submit(text, voice=True)

    def on_voice_failed(self, kind):
        self.transcribing = False
        if self.state == "thinking" and not self.speaking:
            self.set_state("listening" if self.chat_visible() else "idle")
        self.notify("Speech error, {t}.".replace("{t}", _cfg.USER_TITLE), 4.0)

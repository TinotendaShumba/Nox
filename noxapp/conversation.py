"""Talking: speech output, the chat box, confirmations and the Ollama brain glue."""

import sys
import time
from datetime import datetime

from PyQt6.QtCore import QTimer

from .chain import HUB_KINDS, looks_like_command, validate_intent
from .config import line
from .memory import choose_greeting


class ConversationMixin:
    """Talking: speech output, the chat box, confirmations and the Ollama brain glue."""

    def notify(self, text, seconds=4.0):
        now = time.perf_counter()
        self.bubble_text = text
        self.reveal_start = now - 100.0
        self.bubble_until = now + seconds

    def greet(self, startup=False):
        info = self.greet_info if startup else dict(first=False, days_away=None, launches_today=1)
        text = choose_greeting(info, datetime.now(), int(self.memory.stats.get("chats", 0)))
        self.say(line(text), wave=True)

    def say(self, text, wave=False, force=False):
        if self.speaking:
            return
        if self.ann_phase == "sulk" and not force:
            return
        self.leave_peek()
        self.last_activity = time.perf_counter()
        self.sleep_phase = 0
        self.speaking = True
        self.pending = (text, wave)
        if self.voice_on:
            self.set_state("thinking")
            self.speaker.speak(text)
        else:
            est = len(text) / 16.0 + 0.4
            self._on_audio_started(None, est)
            QTimer.singleShot(int((est + 0.3) * 1000), self._on_audio_finished)

    def _on_audio_started(self, env, duration):
        text, wave_hi = self.pending
        now = time.perf_counter()
        self.env = env or None
        self.env_t0 = now + 0.05
        self.bubble_text = text
        self.reveal_start = now
        self.cps = max(10.0, len(text) / max(0.5, duration * 0.9))
        self.min_end = now + duration
        if wave_hi:
            self.wave_until = now + min(duration, 2.5) + 0.2
        self.set_state("talking")

    def _on_audio_finished(self):
        remaining = max(0.0, self.min_end - time.perf_counter())
        QTimer.singleShot(int(remaining * 1000), self._speech_done)

    def _speech_done(self):
        self.speaking = False
        self.env = None
        self.bubble_until = time.perf_counter() + 2.5
        if self.state in ("talking", "thinking"):
            self.set_state("listening" if self.chat_visible() else "idle")

    def set_voice(self, key):
        self.speaker.voice_key = key
        self.voice_on = True
        self.save_state()
        self.say("Voice updated, {t}.")

    def set_pitch(self, factor):
        self.speaker.pitch = factor
        self.voice_on = True
        self.save_state()
        self.say("Pitch updated, {t}.")

    def chat_visible(self):
        return bool(self.chat.isVisible())

    def open_chat(self):
        self.show()
        self.leave_peek()
        self.touch()
        self.chat.show_near()
        if self.state == "idle" and not self.speaking:
            self.set_state("listening")

    def on_chat_closed(self):
        if self.state == "listening" and not self.listening:
            self.set_state("idle")

    def queue_say(self, text, wave=False, force=False):
        self.say_queue.append((text, wave, force))

    def pump_say_queue(self):
        if self.say_queue and not self.speaking and not self.smoke_phase:
            text, wave, force = self.say_queue.pop(0)
            self.say(text, wave=wave, force=force)

    def on_chat_submit(self, text, voice=False):
        if voice and self.dictating and self.handle_dictation(text):
            return
        self.touch()
        text = text.strip()
        if not text:
            return
        self.memory.bump_chat()
        if self.pending_confirm:
            answer = self.cmds.yes_no(text)
            if answer:
                # Approval is by clicking Yes only: speech or typing can cancel, never approve.
                self.queue_say(line("Click Yes to confirm, {t}."), force=True)
                return
            if answer is not None:
                self.answer_confirm(False)
                return
            self.clear_confirm()
        self.apply_reply(self.cmds.handle(text))

    def apply_reply(self, reply):
        if reply.confirm:
            self.pending_confirm = (reply, time.perf_counter() + 20.0)
            self.show_confirm(reply.confirm)
            self.queue_say(line(reply.confirm), force=True)
            return
        self.run_reply(reply)

    def run_reply(self, reply):
        if reply.brain is not None:
            if (self.brain.enabled and self.brain_on and self.brain.intent_enabled and not self.brain_busy
                    and looks_like_command(self.cmds.clean(reply.brain))):
                self.ask_intent(reply)
            else:
                self.ask_brain(reply)
            return
        ok = True
        if reply.action:
            try:
                ok = reply.action() is not False
            except Exception as exc:
                print("[Nox] command failed:", exc)
                ok = False
        if not ok:
            self.queue_say(line(reply.fail or "Failed, {t}."), force=True)
        elif reply.text:
            self.queue_say(line(reply.text), wave=reply.wave, force=True)

    def show_confirm(self, question):
        """Put the question and its buttons on screen, opening the box if needed."""
        self.chat.set_confirm(True)
        set_question = getattr(self.chat, "set_question", None)
        if set_question:
            set_question(question.replace("{t}", "").replace(" ,", "").replace(", ?", "?"))
        visible = getattr(self.chat, "isVisible", None)
        if visible and not visible():
            self.open_chat()

    def answer_confirm(self, yes):
        if not self.pending_confirm:
            return
        reply = self.pending_confirm[0]
        self.clear_confirm()
        if yes:
            self.run_reply(reply)
        else:
            self.queue_say(line("Cancelled, {t}."), force=True)

    def clear_confirm(self):
        self.pending_confirm = None
        self.chat.set_confirm(False)

    def expire_confirm(self, now):
        if self.pending_confirm and now > self.pending_confirm[1]:
            self.clear_confirm()
            self.queue_say(line("Timed out, {t}."), force=True)

    def ask_intent(self, reply):
        """A sentence the rules didn't understand but that sounds like a command: let the model translate it."""
        self.pending_intent = reply
        self.brain_busy = True
        self.set_state("thinking")
        self.brain.translate(reply.brain, len(self.hub.items) if self.hub_active() else 0)

    def on_intent(self, obj, text):
        reply, self.pending_intent = self.pending_intent, None
        self.brain_busy = False
        if self.state == "thinking" and not self.speaking:
            self.set_state("listening" if self.chat_visible() else "idle")
        steps = validate_intent(obj) if obj is not None else None
        if steps:
            if any(s.kind in HUB_KINDS for s in steps) and not self.hub_active():
                self.queue_say(line("Nothing on screen yet, {t}."), force=True)
                return
            self.run_chain(steps)
        elif reply is not None:
            self.ask_brain(reply)

    def ask_brain(self, reply):
        if not (self.brain.enabled and self.brain_on):
            self.queue_say(line(reply.text), force=True)
            return
        if self.brain_busy:
            self.queue_say(line("Thinking, {t}."), force=True)
            return
        self.brain_busy = True
        self.set_state("thinking")
        self.brain.ask(reply.brain)

    def on_brain_reply(self, text):
        self.brain_busy = False
        self.queue_say(text, force=True)

    def on_brain_failed(self, kind):
        self.brain_busy = False
        if self.state == "thinking" and not self.speaking:
            self.set_state("listening" if self.chat_visible() else "idle")
        if kind == "offline":
            self.queue_say(line("Ollama offline, {t}."), force=True)
        elif kind == "model":
            self.notify("Run: ollama pull %s" % self.brain.model, 8.0)
        else:
            self.queue_say(line("Brain error, {t}."), force=True)

    def brain_forget(self):
        self.brain.forget()

    def set_brain_on(self, on):
        self.brain_on = bool(on)
        self.save_state()

    def set_voice_on(self, on):
        self.voice_on = bool(on)
        self.save_state()

    def beep(self):
        if sys.platform == "win32":
            try:
                import winsound
                winsound.MessageBeep()
            except Exception:
                pass

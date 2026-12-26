"""Things Nox can do for you: open apps, paste, timers, notes, reminders, media, screenshots, settings."""

import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QGuiApplication

from . import config as _cfg
from . import usage_log
from .config import CONFIG_PATH, NOTES_PATH, line, load_config, set_autostart, write_state
from .downloads import run_demo_download
from .parsing import fmt_duration
from .system import (
    NO_WINDOW, battery_info, cpu_ram, find_exe, focus_and_play_spotify, focus_process_window,
    get_brightness, is_process_running, log_error, press_key, send_ctrl_combo, set_brightness,
    set_volume_percent,
)
from .util import clamp, fmt_clock_mmss


class ActionsMixin:
    """Things Nox can do for you: open apps, paste, timers, notes, reminders, media, screenshots, settings."""

    def launch(self, key, app, fresh_doc=False):
        run = str(app.get("run", "")).strip()
        if not run:
            return False
        if not fresh_doc:
            usage_log.note("app", key)
        try:
            if run.lower().startswith(("http://", "https://")):
                webbrowser.open(run)
                return True
            if sys.platform == "win32":
                if re.match(r"^[a-z][a-z0-9+.\-]*:(//)?$", run, re.I):
                    os.startfile(run)
                    return True
                if os.path.exists(run) and not run.lower().endswith(".exe"):
                    os.startfile(run)
                    return True
                is_word = (str(app.get("process") or "").lower() == "winword.exe"
                           or os.path.basename(run).lower() in ("winword", "winword.exe"))
                args = ["/w"] if (fresh_doc and is_word) else []
                exe = find_exe(run)
                if exe:
                    subprocess.Popen([exe] + args, creationflags=NO_WINDOW)
                    return True
                try:
                    os.startfile(run)
                    return True
                except OSError as exc:
                    log_error("startfile(%s) failed: %s" % (run, exc))
                if is_word:
                    os.startfile("ms-word:")
                    return True
                log_error("could not find a program for '%s' (run=%s)" % (key, run))
                return False
            exe = shutil.which(run)
            if exe:
                subprocess.Popen([exe])
                return True
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-a", run])
                return True
        except Exception as exc:
            log_error("could not open %s: %s" % (key, exc))
        return False

    def paste_to(self, key=None, app=None, plain=False, done=None):
        """Ctrl+V into the given app (opening it first if needed), or into whatever was last in front.
        plain=True strips the formatting first. done(ok, reason) runs on the UI thread when it has finished."""
        token = self.async_cb(done) if done else 0
        if sys.platform != "win32":
            self.pasted.emit(False, "pasting only works on Windows", token)
            return False
        if done is None and self.hub_visible() and self.hub_should_close("paste"):
            self.hub.close_hub()           # the hub shouldn't cover the app you're pasting into
        if self.chat_visible():
            self.chat.close_box()          # otherwise the chat box would swallow the paste
        if plain:
            clip = QGuiApplication.clipboard()
            mime = clip.mimeData()
            if mime is not None and mime.hasText():
                clip.setText(clip.text())  # text only, no formatting

        def work():
            ok, reason = True, ""
            try:
                proc = (app or {}).get("process")
                name = (key or "the app").title()
                if app:
                    if not (proc and focus_process_window(proc)):
                        if not self.launch(key, app, fresh_doc=True):
                            ok, reason = False, "couldn't open %s" % name
                        else:
                            ok = False
                            for _ in range(40):
                                time.sleep(0.5)
                                if proc and focus_process_window(proc):
                                    ok = True
                                    break
                            if not ok:
                                reason = "%s never came to the front" % name
                            time.sleep(2.0)  # let the blank document finish loading
                            if proc:
                                focus_process_window(proc)
                    time.sleep(0.4)
                else:
                    time.sleep(0.35)
                if ok:
                    send_ctrl_combo(0x56)
                    self._last_paste_proc = proc
            except Exception as exc:
                ok, reason = False, "the paste failed"
                log_error("paste failed: %s" % exc)
            self.pasted.emit(bool(ok), reason, token)
        threading.Thread(target=work, daemon=True).start()
        return True

    def on_pasted(self, ok, reason="", token=0):
        """The paste landed (or failed): play the little ripple + tick, then carry on or say so."""
        now = time.perf_counter()
        self.paste_fx = (now, bool(ok))
        self.paste_fx_until = now + 1.5
        cb = self._async_cbs.pop(token, None) if token else None
        if cb:
            cb(ok, reason)
            return
        if ok:
            self.push_undo([("undo_paste", self._last_paste_proc)])
        self.queue_say(line("Pasted, {t}." if ok else "Couldn't paste, {t}."), force=True)

    def open_url(self, url):
        webbrowser.open(url)
        return True

    def run_system(self, kind):
        if sys.platform != "win32":
            return False
        cmds = {"shutdown": ["shutdown", "/s", "/t", "30"], "restart": ["shutdown", "/r", "/t", "30"],
                "abort": ["shutdown", "/a"], "lock": ["rundll32.exe", "user32.dll,LockWorkStation"]}
        result = subprocess.run(cmds[kind], creationflags=NO_WINDOW)
        return result.returncode == 0

    def close_process(self, name):
        if sys.platform != "win32":
            return False
        result = subprocess.run(["taskkill", "/IM", name], creationflags=NO_WINDOW,
                                capture_output=True)
        return result.returncode == 0

    def start_timer(self, seconds):
        self.timer_seq += 1
        tid = self.timer_seq
        self.timers.append(dict(id=tid, end=time.perf_counter() + seconds, label=fmt_duration(seconds)))
        QTimer.singleShot(int(seconds * 1000), lambda: self._timer_done(tid))

    def _timer_done(self, tid):
        hit = [x for x in self.timers if x["id"] == tid]
        if not hit:
            return
        self.timers.remove(hit[0])
        self.trigger_alert()
        if sys.platform == "win32":
            try:
                import winsound
                winsound.MessageBeep()
            except Exception:
                pass
        self.queue_say("Timer done, {t}.", wave=True, force=True)

    def cancel_timers_say(self):
        n = len(self.timers)
        self.timers = []
        self.queue_say(line("Cleared, {t}." if n else "No timers, {t}."), force=True)

    def timers_say(self):
        now = time.perf_counter()
        parts = [fmt_clock_mmss(max(0.0, x["end"] - now)) for x in self.timers]
        if self.focus:
            parts.append(fmt_clock_mmss(max(0.0, self.focus["end"] - now)))
        if not parts:
            self.queue_say(line("No timers, {t}."), force=True)
            return
        self.queue_say(line(", ".join(parts) + ", {t}."), force=True)

    def on_download_started(self, job):
        self.notify(line("Downloading, {t}."), 3.0)

    def on_download_finished(self, job):
        self.notify(line("Got it, {t}." if job.state == "done" else "Download failed, {t}."), 3.5)

    def demo_download(self):
        run_demo_download()
        return True

    def reload_config(self):
        _cfg.reload_settings()
        self.cmds.refresh(_cfg.CONFIG)
        self.brain.configure(_cfg.CONFIG)

    def save_state(self):
        write_state({"x": int(self.x()), "y": int(self.y()), "scale": self.scale_f,
                     "voice": self.speaker.voice_key, "pitch": self.speaker.pitch,
                     "voice_on": self.voice_on, "brain_on": self.brain_on, "theme": self.theme,
                     "season": self.season_mode, "dance_music": self.sensor.enabled,
                     "mic_on": self.mic_on})

    def set_autostart_pref(self, on):
        if set_autostart(bool(on)):
            self.notify(line("Autostart on, {t}." if on else "Autostart off, {t}."), 3.0)
        else:
            self.notify("Failed, {t}.", 3.0)

    def remember(self, text):
        self.memory.add_fact(text)

    def recall_say(self):
        facts = self.memory.facts_spoken(5)
        if not facts:
            self.queue_say(line("Nothing saved, {t}."), force=True)
        else:
            self.queue_say(line("; ".join(facts) + ", {t}."), force=True)

    def forget_facts(self):
        self.memory.clear_facts()

    def set_nickname(self, name):
        _cfg.set_title(name)

    def add_note(self, text):
        with open(NOTES_PATH, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M"), text))

    def read_notes_say(self):
        try:
            lines = [x.strip() for x in NOTES_PATH.read_text(encoding="utf-8").splitlines() if x.strip()]
        except OSError:
            lines = []
        if not lines:
            self.queue_say(line("No notes, {t}."), force=True)
            return
        last = [re.sub(r"^\[[^\]]*\]\s*", "", x) for x in lines[-3:]]
        self.queue_say(line("; ".join(last) + ", {t}."), force=True)

    def open_notes(self):
        NOTES_PATH.touch(exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(NOTES_PATH))
        else:
            webbrowser.open(NOTES_PATH.as_uri())
        return True

    def clear_notes(self):
        NOTES_PATH.write_text("", encoding="utf-8")

    def add_reminder(self, at_epoch, msg):
        self.memory.add_reminder(at_epoch, msg)

    def list_reminders_say(self):
        rems = self.memory.data["reminders"]
        if not rems:
            self.queue_say(line("No reminders, {t}."), force=True)
            return
        parts = []
        for r in rems[:3]:
            when = datetime.fromtimestamp(r["at"])
            stamp = when.strftime("%I:%M %p").lstrip("0")
            if when.date() != datetime.now().date():
                stamp += " " + when.strftime("%A")
            parts.append("%s %s" % (r.get("msg") or "reminder", stamp))
        self.queue_say(line("; ".join(parts) + ", {t}."), force=True)

    def clear_reminders_say(self):
        n = self.memory.clear_reminders()
        self.queue_say(line("Cleared, {t}." if n else "No reminders, {t}."), force=True)

    def check_reminders(self):
        now = time.time()
        for r in self.memory.pop_due(now):
            late = now - r["at"] > 120
            msg = r.get("msg") or "reminder"
            self.trigger_alert()
            self.beep()
            self.queue_say(line(msg + ", {t}."), wave=not late, force=True)

    def battery_say(self):
        info = battery_info()
        if info is None:
            self.queue_say(line("No battery, {t}."), force=True)
            return
        pct, plugged, left = info
        text = "%d%%" % pct
        if plugged:
            text += " charging"
        elif left:
            text += ", %s left" % fmt_clock_mmss(left * 60)
        self.queue_say(line(text + ", {t}."), force=True)

    def system_status_say(self):
        def work():
            info = cpu_ram()
            if info is None:
                self.queue_say(line("Unavailable, {t}."), force=True)
                return
            cpu, used, total = info
            parts = []
            if cpu is not None:
                parts.append("CPU %d%%" % round(cpu))
            parts.append("RAM %.1f/%.1f GB" % (used, total))
            self.queue_say(line(", ".join(parts) + ", {t}."), force=True)
        threading.Thread(target=work, daemon=True).start()

    def media_key(self, name):
        return press_key(name)

    def play_media_action(self, launch_spotify_if_closed=False):
        if sys.platform != "win32":
            return False
        if launch_spotify_if_closed and not is_process_running("Spotify.exe"):
            sp_app = (self.cmds.apps or {}).get("spotify") or {"run": "spotify:"}
            self.launch("spotify", sp_app)

            def start_when_ready(attempt=0):
                if is_process_running("Spotify.exe") or attempt >= 8:
                    focus_and_play_spotify()
                    QTimer.singleShot(900, lambda: press_key("playpause"))
                else:
                    QTimer.singleShot(500, lambda: start_when_ready(attempt + 1))

            QTimer.singleShot(1400, start_when_ready)
            return True
        return focus_and_play_spotify()

    def volume_step(self, name, steps):
        if sys.platform != "win32":
            return False
        threading.Thread(target=press_key, args=(name, steps), daemon=True).start()
        return True

    def volume_set(self, pct):
        if sys.platform != "win32":
            return False
        threading.Thread(target=set_volume_percent, args=(pct,), daemon=True).start()
        return True

    def brightness_change(self, delta, value):
        if sys.platform != "win32":
            self.queue_say(line("Windows laptops only, {t}."), force=True)
            return True

        def work():
            if value is not None:
                ok, shown = set_brightness(value), value
            else:
                current = get_brightness()
                if current is None:
                    self.queue_say(line("Unavailable, {t}."), force=True)
                    return
                shown = int(clamp(current + delta, 0, 100))
                ok = set_brightness(shown)
            self.queue_say(line("%d%%, {t}." % shown if ok else "Failed, {t}."), force=True)
        threading.Thread(target=work, daemon=True).start()
        return True

    def take_screenshot(self):
        self._chat_was_open = self.chat_visible()
        self.chat.hide()
        self.hide()
        QTimer.singleShot(400, self._grab_screen)

    def _grab_screen(self):
        ok = False
        try:
            pix = QGuiApplication.primaryScreen().grabWindow(0)
            folder = Path.home() / "Pictures" / "Nox Screenshots"
            folder.mkdir(parents=True, exist_ok=True)
            ok = pix.save(str(folder / ("nox_%s.png" % datetime.now().strftime("%Y%m%d_%H%M%S"))))
            QGuiApplication.clipboard().setPixmap(pix)
        except Exception as exc:
            print("[Nox] screenshot problem:", exc)
        self.show()
        if self._chat_was_open:
            self.chat.show_near()
        self.queue_say(line("Saved and copied, {t}." if ok else "Failed, {t}."), force=True)

    def open_config(self):
        load_config()
        if sys.platform == "win32":
            os.startfile(str(CONFIG_PATH))
        else:
            webbrowser.open(CONFIG_PATH.as_uri())

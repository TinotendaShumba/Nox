"""Everyday helpers: the daily briefing and weather, finding files, pomodoro, break nudges and auto outfits."""

import os
import random
import subprocess
import sys
import time

from . import briefing, diagnostics, files, usage_log
from . import config as _cfg
from .config import NOTES_PATH, conf, line
from PyQt6.QtCore import QTimer

from .system import foreground_process, start_screensaver

NUDGES = [
    "You've been in %(app)s for %(n)d minutes, {t}. Maybe stretch your legs?",
    "%(n)d minutes in %(app)s without a break, {t}. Look away from the screen for a moment.",
    "Time for a sip of water, {t}. You've been in %(app)s for %(n)d minutes.",
    "{t}, %(n)d minutes in %(app)s. A short walk would do you good.",
]
FAREWELLS = ["Rest well, {t}.", "See you later, {t}.", "Take care, {t}.", "Have a good break, {t}.",
             "I'll guard the desktop, {t}.", "Until you're back, {t}."]
CHATTER = {"video": "Enjoy the show, {t}.", "code": "Back to the code, {t}.", "chat": "Catching up with friends, {t}?"}
CODE_APPS = ("code.exe", "devenv.exe", "pycharm64.exe", "idea64.exe", "sublime_text.exe", "notepad++.exe")
CHAT_APPS = ("discord.exe", "telegram.exe", "whatsapp.exe", "wechat.exe", "slack.exe")


class HelpersMixin:
    """Briefing, files, pomodoro, nudges, auto outfit."""

    def do_v15(self, name, arg=None):
        handler = getattr(self, "_v15_" + name, None)
        return handler(arg) if handler else False

    # ------------------------------------------------------------ briefing and weather
    def _fetch_weather_async(self, callback):
        city = str(conf("briefing", "city") or "").strip()
        if not city:
            callback(None, None)
            return
        units = str(conf("briefing", "units") or "c")

        def done(ok, payload):
            if ok:
                self.weather_cache = (time.time(), payload)
            callback(payload if ok else None, None if ok else payload)
        self.worker.run(lambda: briefing.fetch_weather(city, units), done)

    def _v15_briefing(self, _arg):
        def ready(weather, error):
            try:
                notes = len([x for x in NOTES_PATH.read_text(encoding="utf-8").splitlines() if x.strip()])
            except OSError:
                notes = 0
            spoken, card = briefing.build(time.time(), weather, self.memory.data["reminders"], notes, usage_log.last(),
                                          _cfg.USER_TITLE)
            if not conf("briefing", "city"):
                card += "\nWeather: say \"set my city to ...\" to add it"
                spoken += " Tell me your city if you'd like the weather."
            elif error is not None:
                card += "\nWeather: couldn't load it (%s)" % error
            self.card.show_text("Your day", card, chip="TODAY")
            self.queue_say(spoken, force=True)
        self._fetch_weather_async(ready)
        return True

    def _v15_weather(self, _arg):
        if not conf("briefing", "city"):
            self.queue_say(line("Tell me your city first, {t}. Say: set my city to, and the name."), force=True)
            return True

        def ready(weather, error):
            if weather:
                text = briefing.weather_sentence(weather)
                self.card.show_text("Weather", text, chip="WEATHER")
                self.queue_say(text, force=True)
            else:
                self.queue_say(line("I couldn't get the weather, {t}."), force=True)
        self._fetch_weather_async(ready)
        return True

    def _v15_city(self, city):
        _cfg.set_value("briefing", "city", city)
        self.weather_cache = None
        self.queue_say(line("Your city is %s now, {t}." % city), force=True)
        return True

    # ------------------------------------------------------------ files
    def files_active(self):
        return bool(self.file_results) and self.card.isVisible() and self.card.stack.currentWidget() is self.card.rows

    def _v15_files(self, text):
        req = files.parse_request(text)
        folders = files.default_folders(conf("files", "folders") or [])
        self.queue_say(line("Looking, {t}."), force=True)

        def done(ok, found):
            if not ok or not found:
                self.queue_say(line("I couldn't find a matching file, {t}."), force=True)
                return
            if req["newest"] or len(found) == 1:
                self._open_file(found[0])
                return
            self.file_results = found
            self.card.show_rows("Files I found", [(f["name"], "%s  \u2022  %s  \u2022  %s" % (
                files.when_text(f["mtime"]), files.human_size(f["size"]), os.path.dirname(f["path"]))) for f in found])
            self.queue_say(line("I found %d files, {t}. Say open the first one." % len(found)), force=True)
        self.worker.run(lambda: files.search(req, folders), done)
        return True

    def _open_file(self, item):
        try:
            if sys.platform == "win32":
                os.startfile(item["path"])
            else:
                subprocess.Popen(["xdg-open", item["path"]])
            usage_log.note("file", item["name"])
            self.last_file = item["path"]
            self.queue_say(line("Opening %s, {t}." % item["name"]), force=True)
        except OSError as exc:
            print("[Nox] could not open the file:", exc)
            self.queue_say(line("I couldn't open that file, {t}."), force=True)

    def _v15_file_open(self, n):
        if not 1 <= n <= len(self.file_results):
            self.queue_say(line("There are only %d files, {t}." % len(self.file_results)), force=True)
            return True
        self.card.rows.setCurrentRow(n - 1)
        self._open_file(self.file_results[n - 1])
        return True

    def _v15_file_reveal(self, _arg):
        row = max(0, self.card.rows.currentRow())
        if self.file_results and sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(self.file_results[row]["path"])])
        return True

    def on_card_row(self, row):
        if self.card.stack.currentWidget() is self.card.rows and 0 <= row < len(self.file_results):
            self._open_file(self.file_results[row])

    # ------------------------------------------------------------ pomodoro
    def _v15_pomodoro(self, _arg):
        self.pomo = {"cycle": 1, "phase": "focus"}
        mins = int(conf("pomodoro", "focus") or 25)
        self.start_focus(mins * 60, "Focus 1/%d" % int(conf("pomodoro", "cycles") or 4))
        self.queue_say(line("Pomodoro started, {t}. %d minutes of focus." % mins), force=True)
        return True

    def _v15_pomodoro_stop(self, _arg):
        if self.pomo:
            self.pomo = None
            self.focus = None
            self.queue_say(line("Pomodoro stopped, {t}."), force=True)
        else:
            self.queue_say(line("No pomodoro is running, {t}."), force=True)
        return True

    def pomodoro_advance(self):
        """A focus or break timer just finished: start whatever comes next."""
        p = self.pomo
        cycles = int(conf("pomodoro", "cycles") or 4)
        if p["phase"] == "focus":
            long_break = p["cycle"] >= cycles
            mins = int(conf("pomodoro", "long_break" if long_break else "short_break") or (15 if long_break else 5))
            p["phase"] = "long" if long_break else "break"
            self.start_focus(mins * 60, "Long break" if long_break else "Break")
            self.queue_say(line("Focus done, {t}. Take a %d minute break." % mins), wave=True, force=True)
        else:
            if p["phase"] == "long":
                self.pomo = None
                self.queue_say(line("That's all four rounds, {t}. Well done."), wave=True, force=True)
                return
            p["cycle"] += 1
            p["phase"] = "focus"
            mins = int(conf("pomodoro", "focus") or 25)
            self.start_focus(mins * 60, "Focus %d/%d" % (p["cycle"], cycles))
            self.queue_say(line("Break over, {t}. Round %d of %d." % (p["cycle"], cycles)), wave=True, force=True)

    # ------------------------------------------------------------ nudges and reactions
    def _v15_nudges_on(self, _arg):
        _cfg.set_value("nudges", "enabled", True)
        self.queue_say(line("I'll nudge you to take breaks, {t}."), force=True)
        return True

    def _v15_nudges_off(self, _arg):
        _cfg.set_value("nudges", "enabled", False)
        self.queue_say(line("No more nudges, {t}."), force=True)
        return True

    def _friendly_app(self, proc):
        for key, app in self.cmds.apps.items():
            if str(app.get("process") or "").lower() == proc:
                return key
        return proc[:-4] if proc.endswith(".exe") else proc

    def watch_activity(self):
        """Called every 30 seconds: remembers how long you've been in one app, and nudges you after a long time."""
        if self.player_active() and getattr(self.player, "backend", None) is not None:
            self.fg_since = time.time()
            return
        proc = foreground_process()
        now = time.time()
        if not proc or proc in ("explorer.exe", "searchhost.exe", "python.exe", "pythonw.exe", "nox.exe"):
            return
        if proc != self.fg_name:
            self.fg_name, self.fg_since, self.fg_nudged = proc, now, False
            if conf("reactions", "chatter") and now - self.last_chatter > 1200:
                kind = ("code" if proc in CODE_APPS else "chat" if proc in CHAT_APPS else None)
                if kind:
                    self.last_chatter = now
                    self.queue_say(line(CHATTER[kind]), force=False)
            return
        minutes = float(conf("nudges", "minutes") or 50)
        if conf("nudges", "enabled") is not False and not self.fg_nudged and now - self.fg_since >= minutes * 60:
            self.fg_nudged = True
            text = random.choice(NUDGES) % {"app": self._friendly_app(proc), "n": int((now - self.fg_since) / 60)}
            self.queue_say(line(text), force=False)

    # ------------------------------------------------------------ auto outfit
    def _v15_auto_outfit_on(self, _arg):
        _cfg.set_value("outfits", "auto", True)
        self.queue_say(line("My outfit will follow the time of day, {t}."), force=True)
        self.update_auto_outfit(speak=True)
        return True

    def _v15_auto_outfit_off(self, _arg):
        _cfg.set_value("outfits", "auto", False)
        self.queue_say(line("I'll keep this outfit, {t}."), force=True)
        return True

    def update_auto_outfit(self, speak=False):
        if not conf("outfits", "auto"):
            return
        kind = None
        cache = self.weather_cache
        if cache and time.time() - cache[0] < 2700:
            kind = cache[1].get("kind")
        elif conf("briefing", "city"):
            self._fetch_weather_async(lambda w, e: self._apply_outfit(w["kind"] if w else None, speak))
            return
        self._apply_outfit(kind, speak)

    def _apply_outfit(self, kind, speak):
        name = briefing.outfit_for(time.localtime().tm_hour, kind)
        if name != self.theme and self.set_theme(name) is not False and speak:
            self.queue_say(line("%s, {t}." % name.capitalize()), force=False)

    # ------------------------------------------------------------ self-test
    def _v15_diagnostics(self, _arg):
        self.card.show_busy("Self-test", "Checking everything... this takes a few seconds.")
        self.queue_say(line("Checking myself, {t}."), force=True)

        def done(ok, report):
            if not ok:
                self.card.show_text("Self-test", "The self-test itself failed: %s" % report, chip="OOPS")
                return
            good, fails, warns = diagnostics.summary(report)
            text = diagnostics.format_report(report)
            self.card.show_text("Self-test: %d ok, %d need attention" % (good, len(fails) + len(warns)), text, chip="TEST")
            if not fails and not warns:
                self.queue_say(line("Everything checks out, {t}."), force=True)
            elif fails:
                self.queue_say(line("%d thing%s need fixing. First: %s. The fixes are on screen, {t}." % (
                    len(fails), "" if len(fails) == 1 else "s", fails[0].title)), force=True)
            else:
                self.queue_say(line("All the important things work, {t}. %d optional thing%s could be better." % (
                    len(warns), "" if len(warns) == 1 else "s")), force=True)
        self.worker.run(diagnostics.run_all, done)
        return True

    # ------------------------------------------------------------ screen saver (Wallpaper Engine)
    def _v15_screensaver(self, _arg):
        if self.player_active():
            self.player_cmd("pause")
        if self.study_state:
            self.study_state = None
            self.card.hide()
        self.queue_say(line(random.choice(FAREWELLS)), force=True)
        delay = float(conf("screensaver", "delay") or 1.6)
        QTimer.singleShot(int(delay * 1000), self._start_saver)
        return True

    def _start_saver(self):
        if not start_screensaver(conf("screensaver", "command")):
            self.queue_say(line("I couldn't start the screen saver, {t}."), force=True)

    # ------------------------------------------------------------ plugins and the wake word, from the grammar
    def _v15_plugins_reload(self, _arg):
        return self.do_plugins("reload")

    def _v15_plugins_list(self, _arg):
        return self.do_plugins("list")

    def _v15_wake_on(self, _arg):
        return self.do_wake(True)

    def _v15_wake_off(self, _arg):
        return self.do_wake(False)

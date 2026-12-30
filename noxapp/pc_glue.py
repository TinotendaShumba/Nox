"""Controlling your PC by voice: windows, keys and dictation, system settings, files, dev tools and routines."""

import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QTimer

from . import actionlog, dev, fileops, routines, sysctl, typer, winctl
from . import config as _cfg
from .commands import Reply
from .config import conf, line
from .pc_phrases import parse_dictation
from .system import press_key, set_volume_percent

ORD_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}


class PCMixin:
    """Voice control of the PC. Anything risky asks first, everything is logged, and most things can be undone."""

    def routines_map(self):
        return _cfg.CONFIG.get("routines") or routines.DEFAULT_ROUTINES

    def do_pc(self, name, arg=None):
        handler = getattr(self, "_pc_" + name, None)
        if handler is None:
            return False
        try:
            return handler(arg)
        except Exception as exc:
            detail = type(exc).__name__ if name == "type" else exc   # may quote what was typed
            print("[Nox] PC action %s failed: %s" % (name, detail))
            actionlog.log("error", "%s: %s" % (name, detail))
            self.queue_say(line("That didn't work, {t}."), force=True)
            return True

    def _ok(self, text="Done, {t}."):
        self.queue_say(line(text), force=True)
        return True

    def _need_windows(self):
        if sys.platform != "win32":
            self.queue_say(line("That only works on Windows, {t}."), force=True)
            return True
        return False

    def _release_focus(self):
        """Let go of the chat box so keys and typing go to the window you were using."""
        if self.chat_visible():
            self.chat.close_box()
            time.sleep(0.2)

    def ask_confirm(self, question, action):
        """Ask yes/no; the action runs only on a yes."""
        self.pending_confirm = (Reply("", action=action), time.perf_counter() + 20)
        self.show_confirm(question)
        self.queue_say(line(question), force=True)

    # ------------------------------------------------------------ windows
    def _window(self, target):
        if target is None:
            return winctl.active_window(skip_pid=os.getpid())
        found = self.cmds.find_app(target)
        if found and found[1].get("process"):
            w = winctl.find_by_process(found[1]["process"])
            if w:
                return w
        return winctl.find_by_title(target)

    def _with_window(self, target, fn, text):
        if self._need_windows():
            return True
        w = self._window(target)
        if not w:
            self.queue_say(line("I can't find %s, {t}." % (("the %s window" % target) if target else "a window")), force=True)
            return True
        fn(w["hwnd"])
        actionlog.log("window", "%s: %s" % (text, w["title"][:60]))
        return self._ok()

    def _pc_snap(self, a):
        return self._with_window(a["target"], lambda h: winctl.snap(h, a["side"]), "snapped to the " + a["side"])

    def _pc_to_monitor(self, a):
        return self._with_window(a["target"], lambda h: winctl.to_monitor(h, a["monitor"]), "moved to screen %d" % a["monitor"])

    def _pc_maximize(self, a):
        return self._with_window(a["target"], winctl.maximize, "maximized")

    def _pc_minimize(self, a):
        return self._with_window(a["target"], winctl.minimize, "minimized")

    def _pc_close_window(self, a):
        return self._with_window(a["target"], winctl.close, "closed")

    def _pc_switch(self, a):
        return self._with_window(a["target"], winctl.focus, "switched to " + a["target"])

    def _pc_show_desktop(self, _a):
        if self._need_windows():
            return True
        winctl.show_desktop()
        actionlog.log("window", "showed the desktop")
        return True

    # ------------------------------------------------------------ keys, typing, dictation
    def _pc_keys(self, keys):
        if self._need_windows():
            return True
        self._release_focus()
        typer.hotkey(*keys)
        actionlog.log("keys", "pressed " + "+".join(keys))
        return True

    def _pc_scroll(self, amount):
        if self._need_windows():
            return True
        self._release_focus()
        typer.scroll(amount * 120)
        return True

    def _pc_type(self, text):
        if self._need_windows():
            return True
        self._release_focus()
        typer.type_text(text)
        actionlog.log("typed", "%d characters" % len(text))
        return True

    def _pc_dictate(self, _a):
        if self._need_windows():
            return True
        self.dictating = True
        self.last_typed = 0
        self.heard.set_understood("Dictating - say \"stop dictating\" when you're done", ok=True, seconds=8)
        self.queue_say(line("Dictating. Click where you want the text, then talk, {t}."), force=True)
        actionlog.log("dictation", "started")
        QTimer.singleShot(3500, self._dictation_again)
        return True

    def _dictation_again(self):
        if self.dictating and not self.speaking and not self.listening and not self.transcribing:
            self.listen_now()

    def handle_dictation(self, text):
        """While dictating, what you say is typed instead of being treated as a command."""
        action = parse_dictation(self.cmds.clean(text))
        if action == "stop":
            self.dictating = False
            self.queue_say(line("Dictation off, {t}."), force=True)
            actionlog.log("dictation", "stopped")
            return True
        self._release_focus()
        if action == "newline":
            typer.hotkey("enter")
            self.last_typed = 0
        elif action == "paragraph":
            typer.hotkey("enter")
            typer.hotkey("enter")
            self.last_typed = 0
        elif action == "delete":
            typer.backspace(self.last_typed)
            self.last_typed = 0
        else:
            typed = text.strip() + " "
            typer.type_text(typed)
            self.last_typed = len(typed)
            self.heard.show_heard(text)
        QTimer.singleShot(600, self._dictation_again)
        return True

    # ------------------------------------------------------------ system
    def _pc_sleep_pc(self, _a):
        actionlog.log("system", "put the PC to sleep")
        QTimer.singleShot(1200, sysctl.sleep_pc)
        return self._ok("Sleeping, {t}.")

    def _pc_shutdown_in(self, seconds):
        if not sysctl.run(sysctl.shutdown_command("shutdown", seconds)):
            self.queue_say(line("I couldn't schedule that, {t}."), force=True)
            return True
        actionlog.log("system", "shutdown in %d seconds" % seconds)
        return self._ok("Okay, {t}. Say cancel shutdown if you change your mind.")

    def _pc_dark(self, a):
        if self._need_windows():
            return True
        was_dark = sysctl.dark_mode()
        want_dark = (not was_dark) if a["toggle"] else a["mode"] == "dark"
        sysctl.set_dark_mode(want_dark)
        self.push_undo([("dark_mode", was_dark)])
        actionlog.log("system", "dark mode " + ("on" if want_dark else "off"))
        return self._ok("%s mode, {t}." % ("Dark" if want_dark else "Light"))

    def _pc_settings(self, name):
        if self._need_windows():
            return True
        sysctl.open_settings(name)
        actionlog.log("system", "opened %s settings" % name)
        return True

    def _pc_empty_bin(self, _a):
        sysctl.empty_recycle_bin()
        actionlog.log("system", "emptied the Recycle Bin")
        return self._ok()

    def _pc_ip(self, _a):
        def done(ok, public):
            mine, theirs = sysctl.local_ip(), (public if ok else "")
            text = "Local address: %s\nPublic address: %s" % (mine or "unknown", theirs or "couldn't check")
            self.card.show_text("Your IP", text, copy_text=theirs or mine, chip="NET")
            self.queue_say(line("Your local address is %s, {t}." % (mine or "unknown")), force=True)
        self.worker.run(sysctl.public_ip, done)
        return True

    def _pc_nowplaying(self, _a):
        state, title = winctl.spotify_state() if sys.platform == "win32" else (None, "")
        if state == "playing":
            self.queue_say(line("%s, {t}." % title), force=True)
        elif state == "paused":
            self.queue_say(line("Spotify is paused, {t}."), force=True)
        else:
            self.queue_say(line("Spotify isn't open, {t}."), force=True)
        return True

    # ------------------------------------------------------------ files
    def _file_target(self, ref):
        ref = ref.lower()
        if "download" in ref:
            return fileops.newest_file(fileops.known_folder("downloads"))
        m = re.search(r"(first|second|third|fourth|fifth)", ref)
        if m and self.file_results:
            n = ORD_WORDS[m.group(1)]
            return Path(self.file_results[n - 1]["path"]) if n <= len(self.file_results) else None
        return Path(self.last_file) if self.last_file else None

    def _no_file(self):
        self.queue_say(line("I don't know which file you mean, {t}."), force=True)
        return True

    def _pc_mkdir(self, a):
        parent = fileops.known_folder(a["where"]) or fileops.known_folder("desktop")
        path, created = fileops.make_folder(a["name"], parent)
        if created:
            self.push_undo([("rmdir", str(path))])
        actionlog.log("files", "made folder " + str(path))
        where = {"desktop": "your desktop", "home": "your home folder"}.get(a["where"].lower(), "your %s folder" % a["where"].lower())
        self.card.show_text("Folder", str(path), chip="FILES")
        return self._ok(("Made %s in %s, {t}." % (path.name, where)) if created else "That folder already exists, {t}.")

    def _pc_move_file(self, a):
        src = self._file_target(a["file"])
        dest = fileops.known_folder(a["dest"]) or fileops.find_subfolder(a["dest"])
        if not src or not src.exists():
            return self._no_file()
        if dest is None:
            self.queue_say(line("I don't know a folder called %s, {t}." % a["dest"]), force=True)
            return True
        return self._confirm_file_change(
            "Move %s from %s to %s, {t}?" % (src.name, src.parent, dest), src,
            lambda: fileops.move(src, dest), "moved %s to %s" % (src.name, dest),
            lambda new: "Moved %s to %s, {t}." % (new.name, dest.name))

    def _pc_rename_file(self, a):
        src = self._file_target(a["file"])
        if not src or not src.exists():
            return self._no_file()
        new_name = fileops.safe_name(a["name"])
        if not new_name:
            self.queue_say(line("That isn't a usable file name, {t}."), force=True)
            return True
        if "." not in new_name and src.suffix:
            new_name += src.suffix
        return self._confirm_file_change(
            "Rename %s to %s in %s, {t}?" % (src.name, new_name, src.parent), src,
            lambda: fileops.rename(src, a["name"]), "renamed %s to %s" % (src.name, new_name),
            lambda new: "Renamed it to %s, {t}." % new.name)

    def _confirm_file_change(self, question, src, change, record, done_text):
        """Ask first. The yes only counts for the same, unchanged file that was asked about."""
        def identity():
            try:
                st = src.stat()
            except OSError:
                return None
            return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        shown = identity()

        def go():
            if shown is None or identity() != shown:
                self.queue_say(line("That file changed, so I left it alone, {t}."), force=True)
                return True
            new, pairs = change()
            self.last_file = str(new)
            self.push_undo([("move_back", pairs)])
            actionlog.log("files", record)
            return self._ok(done_text(new))
        self.ask_confirm(question, go)
        return True

    def _pc_zip(self, what):
        folder = fileops.known_folder(what) or fileops.find_subfolder(what.replace("folder ", "").strip())
        src = folder or self._file_target(what)
        if not src or not Path(src).exists():
            return self._no_file()
        self.queue_say(line("Zipping, {t}."), force=True)

        def done(ok, out):
            if not ok:
                self.queue_say(line("The zip failed, {t}."), force=True)
                return
            self.push_undo([("delete_file", str(out))])
            actionlog.log("files", "zipped %s to %s" % (src, out))
            self.queue_say(line("Made %s, {t}." % Path(out).name), force=True)
        self.worker.run(lambda: fileops.zip_path(src), done)
        return True

    def _pc_organize(self, _a):
        folder = fileops.known_folder("downloads")
        plan = fileops.plan_organize(folder, min_age_seconds=300)
        if not plan:
            return self._ok("There's nothing to sort in Downloads, {t}.")
        kinds = len({str(d) for _s, d in plan})

        def go():
            pairs = []
            for src, dest in plan:
                try:
                    _new, p = fileops.move(src, dest)
                    pairs += p
                except OSError as exc:
                    print("[Nox] could not move %s: %s" % (src, exc))
            self.push_undo([("move_back", pairs)])
            actionlog.log("files", "sorted %d downloads" % len(pairs))
            self.queue_say(line("Sorted %d files, {t}. Say undo to put them back." % len(pairs)), force=True)
        self.ask_confirm("I'll sort %d files into %d folders inside Downloads. Go ahead, {t}?" % (len(plan), kinds), go)
        return True

    def _pc_delete_file(self, ref):
        src = self._file_target(ref)
        if not src or not src.exists():
            return self._no_file()
        try:
            fileops.to_recycle_bin(src)
        except OSError as exc:
            self.queue_say(line("I couldn't delete it: %s, {t}." % exc), force=True)
            return True
        actionlog.log("files", "moved %s to the Recycle Bin" % src.name)
        return self._ok("%s is in the Recycle Bin, {t}." % src.name)

    # ------------------------------------------------------------ developer
    def _project(self, name):
        if name:
            found = dev.find_project(name)
            if not found:
                self.queue_say(line("I can't find a project called %s, {t}." % name), force=True)
                return None
            self.current_project = found
            return found
        return self.current_project or ("Nox", _cfg.APP_DIR)

    def _pc_project(self, name):
        found = self._project(name)
        if found and dev.open_in_code(found[1]):
            actionlog.log("dev", "opened project %s" % found[0])
            return self._ok("Opening %s, {t}." % found[0])
        if found:
            self.queue_say(line("I couldn't start VS Code, {t}."), force=True)
        return True

    def _pc_projects(self, _a):
        names = sorted(dev.list_projects())
        self.card.show_text("Your projects", "\n".join(names) or "No projects found.", chip="DEV")
        self.queue_say(line("You have %d projects, {t}." % len(names)), force=True)
        return True

    def _pc_git(self, a):
        found = self._project(a["project"])
        if not found:
            return True
        if not dev.is_repo(found[1]):
            self.queue_say(line("%s isn't a git repository, {t}." % found[0]), force=True)
            return True
        args = {"status": ["status", "-sb"], "log": ["log", "--oneline", "-8"], "diff": ["diff", "--stat"],
                "branch": ["branch", "-vv"], "fetch": ["fetch"], "pull": ["pull"], "push": ["push"]}[a["cmd"]]

        def done(ok, res):
            good, out = res if ok else (False, str(res))
            self.card.show_text("git %s - %s" % (a["cmd"], found[0]), out or "(nothing to show)", chip="GIT")
            actionlog.log("git", "%s in %s" % (a["cmd"], found[0]))
            self.queue_say(line(("Done, {t}." if good else "Git said no, {t}.")), force=True)
        self.worker.run(lambda: dev.run_git(found[1], args), done)
        return True

    def _pc_git_commit(self, message):
        found = self._project(None)
        if not found or not dev.is_repo(found[1]):
            self.queue_say(line("There's no git project to commit, {t}."), force=True)
            return True

        def work():
            dev.run_git(found[1], ["add", "-A"])
            return dev.run_git(found[1], ["commit", "-m", message])

        def done(ok, res):
            good, out = res if ok else (False, str(res))
            self.card.show_text("git commit - %s" % found[0], out, chip="GIT")
            actionlog.log("git", "commit in %s: %s" % (found[0], message))
            self.queue_say(line("Committed, {t}." if good else "The commit failed, {t}."), force=True)
        self.worker.run(work, done)
        return True

    def _pc_terminal(self, name):
        found = self._project(name)
        if found and dev.open_terminal(found[1]):
            actionlog.log("dev", "opened a terminal in %s" % found[0])
        return True

    def _pc_ollama_check(self, _a):
        self.worker.run(dev.ollama_running, lambda ok, up: self.queue_say(
            line("Ollama is running, {t}." if (ok and up) else "Ollama isn't running, {t}."), force=True))
        return True

    def _pc_ollama_start(self, _a):
        if dev.start_ollama():
            return self._ok("Starting Ollama, {t}.")
        self.queue_say(line("I can't find Ollama, {t}."), force=True)
        return True

    # ------------------------------------------------------------ safety log
    def _pc_actionlog(self, _a):
        entries = actionlog.recent(8)
        if not entries:
            return self._ok("I haven't done anything on your PC yet, {t}.")
        self.card.show_text("What I did lately", "\n".join(actionlog.describe(e) for e in reversed(entries)), chip="LOG")
        self.queue_say(line("The last thing I did: %s, {t}." % entries[-1]["text"]), force=True)
        return True

    # ------------------------------------------------------------ routines
    def _pc_routine_run(self, name):
        routine = self.routines_map().get(name)
        if not routine:
            self.queue_say(line("I don't have a routine called %s, {t}." % name), force=True)
            return True
        run = {"name": name, "steps": list(routine.get("steps") or []), "i": 0, "problems": [], "say": routine.get("say")}
        self.routine = run
        actionlog.log("routine", name)
        self._routine_next(run)
        return True

    def _pc_routine_stop(self, _a):
        if self.routine:
            self.routine = None
            return self._ok("Routine stopped, {t}.")
        return self._ok("No routine is running, {t}.")

    def _pc_routine_list(self, _a):
        r = self.routines_map()
        text = "\n".join("%s  -  %s" % (n, routines.describe(v)) for n, v in r.items())
        self.card.show_text("Your routines", text or "No routines yet.", chip="ROUTINES")
        self.queue_say(line("You have %d routine%s, {t}." % (len(r), "" if len(r) == 1 else "s")), force=True)
        return True

    def _pc_routine_delete(self, args):
        name = args[0]
        key = next((n for n in self.routines_map() if n.lower() == name.lower()), None)
        if not key:
            self.queue_say(line("I don't have a routine called %s, {t}." % name), force=True)
            return True
        _cfg.del_value("routines", key)
        return self._ok("Deleted %s, {t}." % key)

    def _pc_routine_create(self, args):
        name, how = args
        steps, unknown = routines.steps_from_words(how, self.cmds.find_app)
        if not steps:
            self.queue_say(line("I didn't understand what it should open, {t}."), force=True)
            return True
        _cfg.set_value("routines", name, {"aliases": [], "say": "%s is ready, {t}." % name.capitalize(), "steps": steps})
        extra = (" I didn't know %s." % ", ".join(unknown)) if unknown else ""
        return self._ok("Saved the routine %s, {t}.%s" % (name, extra))

    def _routine_next(self, run):
        if self.routine is not run:
            return
        if run["i"] >= len(run["steps"]):
            return self._routine_done(run)
        step = run["steps"][run["i"]]
        run["i"] += 1

        def advance(extra=0.0):
            QTimer.singleShot(int((extra + 0.4) * 1000), lambda: self._routine_next(run))

        delay = float(step.get("delay", 0) or 0)
        if delay:
            QTimer.singleShot(int(delay * 1000), lambda: self._routine_step(run, step, advance))
        else:
            self._routine_step(run, step, advance)

    def _routine_step(self, run, step, advance):
        if self.routine is not run:
            return
        try:
            self._routine_do(run, step, advance)
        except Exception as exc:
            print("[Nox] routine step failed:", exc)
            run["problems"].append(str(step)[:40])
            advance()

    def _routine_do(self, run, step, advance):
        if "say" in step:
            self.queue_say(line(step["say"]), force=True)
        elif "theme" in step:
            self.set_theme(step["theme"])
        elif "volume" in step:
            set_volume_percent(int(step["volume"]))
        elif "media" in step:
            press_key(step["media"])
        elif step.get("pomodoro"):
            self._v15_pomodoro(None)
        elif step.get("screensaver"):
            self._v15_screensaver(None)
        elif "wait" in step:
            return advance(float(step["wait"]))
        elif "spotify" in step:
            want = step["spotify"]

            def work():
                if not winctl.wait_for("spotify.exe", 15 if want == "play" else 1):
                    raise RuntimeError("Spotify isn't open")
                time.sleep(1.5)                          # let it load what it was playing
                state, _title = winctl.spotify_state()
                if (want == "play" and state == "paused") or (want == "pause" and state == "playing"):
                    press_key("playpause")
                return True

            def after(ok, _res):
                if not ok and want == "play":
                    run["problems"].append("Spotify isn't open")
                advance()
            if sys.platform == "win32":
                self.worker.run(work, after)
                return
        elif "open" in step:
            found = self.cmds.find_app(step["open"])
            if not found or not self.launch(found[0], found[1]):
                run["problems"].append("open " + str(step["open"]))
        elif "uri" in step or "url" in step:
            target = step.get("uri") or step.get("url")
            try:
                os.startfile(target) if sys.platform == "win32" else subprocess.Popen(["xdg-open", target])
            except OSError:
                run["problems"].append("open " + str(target))
                return advance()
            if step.get("process") and step.get("monitor") and sys.platform == "win32":
                proc, mon, mode = step["process"], int(step["monitor"]), step.get("mode", "keep")

                def place():
                    w = winctl.wait_for(proc, 20)
                    if not w:
                        raise RuntimeError("no window")
                    time.sleep(0.8)                       # let it finish drawing before it's moved
                    winctl.to_monitor(w["hwnd"], mon, mode)
                    return True

                def placed(ok, _res):
                    if not ok:
                        run["problems"].append("%s's window" % proc.replace(".exe", ""))
                    advance()
                self.worker.run(place, placed)
                return
        else:
            run["problems"].append("a step I don't know")
        advance()

    def _routine_done(self, run):
        self.routine = None
        if run["problems"]:
            self.queue_say(line("%s is mostly ready, {t}, but I couldn't do: %s." % (
                run["name"].capitalize(), ", ".join(run["problems"][:3]))), force=True)
        elif run.get("say"):
            self.queue_say(line(run["say"]), force=True)

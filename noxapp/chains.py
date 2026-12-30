"""Running multi-step commands ("copy the second one and paste it in Word"), undo, and the hub-closing rules."""

import os
import time

import shutil

from PyQt6.QtGui import QGuiApplication

from . import favourites, sysctl
from .chain import ORD_NAMES, describe
from .config import conf, line
from .system import focus_process_window, send_ctrl_combo


def join_phrases(phrases):
    if not phrases:
        return ""
    if len(phrases) == 1:
        return phrases[0]
    return ", ".join(phrases[:-1]) + " and " + phrases[-1]


def capital(text):
    return text[:1].upper() + text[1:]


class ChainMixin:
    """Multi-step commands, the undo stack and the rules for when the hub closes."""

    # ------------------------------------------------------------ when does the hub close?
    def hub_should_close(self, kind):
        """kind: "paste", "open", "play" (things that send you somewhere) or "end" (end of any command).
        hub.close_after in nox_config.json: "sends" (default), "always" or "never"."""
        policy = str(conf("hub", "close_after") or "sends").lower()
        if policy == "never":
            return False
        if kind == "end":
            return policy == "always"
        return True

    # ------------------------------------------------------------ work that finishes on another thread
    def async_cb(self, fn):
        self._async_seq += 1
        self._async_cbs[self._async_seq] = fn
        return self._async_seq

    def _on_async_done(self, token, ok, info):
        fn = self._async_cbs.pop(token, None)
        if fn:
            fn(ok, info)

    # ------------------------------------------------------------ small helpers
    def app_label(self, key):
        if not key:
            return ""
        name = key.title().replace("Vs ", "VS ")
        return name

    def _item_label(self, idx, step=None):
        if step is not None and step.n == -1:
            return "the last one"
        name = ORD_NAMES.get(idx + 1)
        return ("the %s one" % name) if name else ("number %d" % (idx + 1))

    def _target(self, run, step):
        """Select the item a step is about. Returns (ok, reason)."""
        if not self.hub_active():
            return False, "there's nothing on screen"
        count = len(self.hub.items)
        if step.n is not None:
            idx = count - 1 if step.n == -1 else step.n - 1
            if not 0 <= idx < count:
                lab = ("%s one" % ORD_NAMES[step.n]) if step.n in ORD_NAMES else "number %d" % step.n
                return False, "there's no %s, only %d results" % (lab, count)
        elif step.rel:
            base = self.hub.index if self.hub.index >= 0 else -1
            idx = base + step.rel
            if not 0 <= idx < count:
                return False, "there's no %s" % step.target_label()
        else:
            idx = run["target"] if run["target"] is not None else (self.hub.index if self.hub.index >= 0 else 0)
        if idx != self.hub.index:
            self.hub.select(idx)
        run["target"] = idx
        return True, ""

    def _close_hub(self, run):
        if self.hub_visible():
            run["undo"].append(("reopen", self.hub.snapshot()))
            self.hub.close_hub()
            return True
        return False

    # ------------------------------------------------------------ the runner
    def run_chain(self, steps, heard=None):
        for s in steps:                      # an unknown app is caught before anything is done
            if s.kind in ("paste", "launch") and s.app and not self.cmds.find_app(s.app):
                self.heard.set_understood("I don't know an app called %s" % s.app, ok=False, seconds=6.0)
                self.queue_say(line("I don't know an app called %s, so I didn't do anything, {t}." % s.app), force=True)
                return True
        run = {"steps": steps, "i": 0, "done": [], "undo": [], "target": None, "over": False}
        names = lambda n: self.app_label(self._find_app_key(n))
        self.heard.set_understood(describe(steps, names))
        self._chain_next(run)
        return True

    def _find_app_key(self, name):
        found = self.cmds.find_app(name) if name else None
        return found[0] if found else name

    def _chain_next(self, run):
        if run["i"] >= len(run["steps"]):
            self._chain_finish(run)
            return
        step = run["steps"][run["i"]]
        handler = getattr(self, "_step_" + step.kind)

        used = []

        def done(ok, reason="", phrase=""):
            if used or run["over"]:
                return                      # a step reports once; nothing runs after the chain has ended
            used.append(True)
            if not ok:
                self._chain_fail(run, step, reason)
                return
            if phrase:
                run["done"].append(phrase)
            run["i"] += 1
            self._chain_next(run)
        try:
            handler(run, step, done)
        except Exception as exc:
            print("[Nox] chain step failed:", exc)
            if not run["over"] and not used:
                done(False, "something went wrong")

    def _chain_finish(self, run):
        run["over"] = True
        if self.hub_should_close("end") and self.hub_visible():
            self._close_hub(run)
            run["done"].append("closed the hub")
        if run["undo"]:
            self.push_undo(run["undo"])
        if self.hub_visible():
            self.hub.purge_unfavourited()
        self.queue_say(line(capital(join_phrases(run["done"])) + ", {t}."), force=True)

    def _chain_fail(self, run, step, reason):
        run["over"] = True
        if run["undo"]:
            self.push_undo(run["undo"])
        done = join_phrases(run["done"])
        text = ("%s, but %s" % (capital(done), reason)) if done else capital(reason)
        self.heard.set_understood(capital(reason), ok=False, seconds=7.0)
        self.queue_say(line(text + ", {t}."), force=True)

    # ------------------------------------------------------------ the steps
    def _step_select(self, run, step, done):
        ok, reason = self._target(run, step)
        if not ok:
            return done(False, reason)
        done(True, phrase="picked %s" % self._item_label(run["target"], step))

    def _step_copy(self, run, step, done):
        ok, reason = self._target(run, step)
        if not ok:
            return done(False, reason)
        label = self._item_label(run["target"], step)
        video = self.hub.current_item().get("kind") == "video"
        self.hub.copy_current(lambda good: done(True, phrase=("copied the link to %s" if video else "copied %s") % label)
                              if good else done(False, "I couldn't copy %s" % label))

    def _step_save(self, run, step, done):
        ok, reason = self._target(run, step)
        if not ok:
            return done(False, reason)
        it = self.hub.current_item()
        label = self._item_label(run["target"], step)
        if it.get("kind") == "video":
            return done(False, "videos can't be saved, but you can favourite them")

        def after(good, info):
            if good:
                run["undo"].append(("delete_file", info))
                done(True, phrase="saved %s" % label)
            else:
                done(False, "I couldn't save %s" % label)
        self.save_image(it, done=after)

    def _fav(self, run, step, done, on):
        ok, reason = self._target(run, step)
        if not ok:
            return done(False, reason)
        it = dict(self.hub.current_item())
        label = self._item_label(run["target"], step)
        state = self.hub.favourite(on, quiet=True)
        if state == "added":
            run["undo"].append(("fav_add", it))
            done(True, phrase="favourited %s" % label)
        elif state == "removed":
            run["undo"].append(("fav_remove", it))
            done(True, phrase="removed %s from favourites" % label)
        elif state == "exists":
            done(True, phrase="%s was already a favourite" % label)
        else:
            done(True, phrase="%s wasn't a favourite" % label)

    def _step_fav(self, run, step, done):
        self._fav(run, step, done, True)

    def _step_unfav(self, run, step, done):
        self._fav(run, step, done, False)

    def _step_open(self, run, step, done):
        ok, reason = self._target(run, step)
        if not ok:
            return done(False, reason)
        it = self.hub.current_item()
        label = self._item_label(run["target"], step)
        if not it.get("page"):
            return done(False, "%s has no page to open" % label)
        self.open_url(it["page"])
        if self.hub_should_close("open"):
            self._close_hub(run)
        done(True, phrase="opened %s in your browser" % label)

    def _step_play(self, run, step, done):
        ok, reason = self._target(run, step)
        if not ok:
            return done(False, reason)
        it = self.hub.current_item()
        label = self._item_label(run["target"], step)
        if it.get("kind") != "video":
            return done(False, "%s is a picture, not a video" % label)
        self.play_video(it)
        if self.hub_should_close("play"):
            self._close_hub(run)
        done(True, phrase="playing %s" % label)

    def _step_close(self, run, step, done):
        if self._close_hub(run):
            done(True, phrase="closed the hub")
        else:
            done(True)

    def _step_launch(self, run, step, done):
        found = self.cmds.find_app(step.app)
        if not found:
            return done(False, "I don't know an app called %s" % step.app)
        key, app = found
        if self.launch(key, app):
            done(True, phrase="opened %s" % self.app_label(key))
        else:
            done(False, "I couldn't open %s" % self.app_label(key))

    def _step_paste(self, run, step, done):
        key = app = None
        if step.app:
            found = self.cmds.find_app(step.app)
            if not found:
                return done(False, "I don't know an app called %s, so I didn't paste" % step.app)
            key, app = found
        where = self.app_label(key)
        if self.hub_visible() and self.hub_should_close("paste"):
            self._close_hub(run)           # so the hub isn't covering the app when the paste lands

        def after(good, reason):
            if good:
                run["undo"].append(("undo_paste", (app or {}).get("process")))
                done(True, phrase="pasted it%s%s" % (" as text" if step.plain else "",
                                                     (" in %s" % where) if where else " here"))
                return
            why = reason or ("couldn't paste into %s" % where if where else "couldn't paste")
            if "paste" not in why:
                why += ", so I didn't paste"
            done(False, why)
        self.paste_to(key, app, plain=step.plain, done=after)

    # ------------------------------------------------------------ undo
    def push_undo(self, effects):
        if effects:
            self.undo_stack.append({"effects": list(effects), "t": time.time()})
            del self.undo_stack[:-5]

    def undo_last(self):
        if not self.undo_stack:
            self.queue_say(line("Nothing to undo, {t}."), force=True)
            return True
        entry = self.undo_stack[-1]
        moves = [pair for kind, data in entry["effects"] if kind == "move_back" for pair in data]
        if moves:
            current, original = moves[0]
            more = " and %d more" % (len(moves) - 1) if len(moves) > 1 else ""
            self.ask_confirm("Move %s%s back to %s, {t}?" % (os.path.basename(current), more,
                             os.path.dirname(original)), lambda: self._undo_entry(entry))
            return True
        return self._undo_entry(entry)

    def _undo_entry(self, entry):
        if not self.undo_stack or self.undo_stack[-1] is not entry:
            self.queue_say(line("Something else happened since, so I didn't undo, {t}."), force=True)
            return True
        self.undo_stack.pop()
        phrases = []
        for kind, data in reversed(entry["effects"]):
            try:
                if kind == "reopen":
                    if self.hub.restore_snapshot(data):
                        phrases.append("reopened the hub")
                elif kind == "fav_add":
                    favourites.remove(data)
                    phrases.append("removed it from favourites")
                elif kind == "fav_remove":
                    favourites.add(data)
                    phrases.append("put it back in favourites")
                elif kind == "delete_file":
                    if data and os.path.exists(data):
                        os.remove(data)
                        phrases.append("deleted the saved picture")
                elif kind == "move_back":
                    kept = 0
                    for current, original in reversed(data):
                        if os.path.exists(original) or not os.path.exists(current):
                            kept += 1                    # never overwrite a file that is there now
                            continue
                        shutil.move(current, original)
                    phrases.append("put the files back" if not kept else "left %d files where they are" % kept)
                elif kind == "rmdir":
                    os.rmdir(data)                       # only works while the folder is still empty
                    phrases.append("removed the folder")
                elif kind == "dark_mode":
                    sysctl.set_dark_mode(data)
                    phrases.append("switched the theme back")
                elif kind == "restore_clipboard":
                    QGuiApplication.clipboard().setText(data)
                    phrases.append("put your old clipboard text back")
                elif kind == "undo_paste":
                    if data:
                        focus_process_window(data)
                        time.sleep(0.25)
                    if send_ctrl_combo(0x5A):
                        phrases.append("undid the paste")
            except Exception as exc:
                print("[Nox] undo step failed:", exc)
        if self.hub_visible():
            self.hub.refresh_favs()
        if phrases:
            self.queue_say(line("Undone: " + join_phrases(list(reversed(phrases))) + ", {t}."), force=True)
        else:
            self.queue_say(line("I couldn't undo that, {t}."), force=True)
        return True

"""Chinese study helper: word lessons and flashcard quizzes on the result card, with spoken feedback."""

import html

from PyQt6.QtCore import QTimer

from . import study
from .config import conf, line


def card_html(entry, pinyin=True, meaning=True, example=True):
    hanzi, py, mean, ex, expy, exen = entry
    out = ['<div align="center"><span style="font-size:76px; color:#FFFFFF;">%s</span></div>' % html.escape(hanzi)]
    if pinyin:
        out.append('<div align="center" style="font-size:24px; color:#B3E3FF;">%s</div>' % html.escape(py))
    if meaning:
        out.append('<div align="center" style="font-size:19px; color:#EEEAFF;">%s</div>' % html.escape(mean))
    if example and ex:
        out.append('<p align="center" style="font-size:17px; color:#FFFFFF;">%s<br>'
                   '<span style="color:#B9B3EC; font-size:14px;">%s<br>%s</span></p>'
                   % (html.escape(ex), html.escape(expy), html.escape(exen)))
    return "".join(out)


def speak_zh_blocking(text):
    """Say Chinese with a Windows Chinese voice if one is installed. Returns False when there isn't one."""
    try:
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pass
        import pyttsx3
        engine = pyttsx3.init()
        voice = None
        for v in engine.getProperty("voices"):
            blob = ("%s %s %s" % (getattr(v, "id", ""), getattr(v, "name", ""), getattr(v, "languages", ""))).lower()
            if any(k in blob for k in ("zh", "chinese", "huihui", "yaoyao", "kangkang", "hanhan")):
                voice = v
                break
        if voice is None:
            return False
        engine.setProperty("voice", voice.id)
        engine.setProperty("rate", 150)
        engine.say(text)
        engine.runAndWait()
        return True
    except Exception as exc:
        print("[Nox] Chinese speech failed:", exc)
        return False


class StudyMixin:
    """Word lessons and quizzes."""

    def study_active(self):
        return bool(self.study_state)

    # ---------------------------------------------------------------- showing cards
    def _study_show(self):
        st = self.study_state
        entry = st["entry"]
        quiz = st["mode"] == "quiz"
        revealed = st["revealed"]
        page = card_html(entry, pinyin=revealed, meaning=revealed, example=revealed)
        buttons = []
        if quiz and not revealed:
            buttons.append(("Show answer", lambda: self.do_study("reveal"), True))
        elif quiz:
            buttons += [("I knew it", lambda: self.do_study("right"), True), ("Again", lambda: self.do_study("wrong"), False)]
        else:
            buttons += [("Next word", lambda: self.do_study("teach"), True), ("Quiz me", lambda: self.do_study("quiz"), False)]
        buttons.append(("Say it", lambda: self.do_study("speak"), False))
        title = "Chinese quiz  %d" % st["asked"] if quiz else "New word"
        self.card.show_html(title, page, buttons, chip="STUDY")

    def _say_zh(self, text):
        if conf("study", "speak_chinese") is False:
            return

        def done(ok, result):
            if ok and result is False and not getattr(self, "_zh_warned", False):
                self._zh_warned = True
                self.queue_say(line("I can't find a Chinese voice on this PC, {t}. Add Chinese speech in Windows settings."),
                               force=True)
        self.worker.run(lambda: speak_zh_blocking(text), done)

    # ---------------------------------------------------------------- the actions
    def do_study(self, action, arg=None):
        st = self.study_state
        if action == "teach":
            entry = self.deck.pick_new()
            self.deck.mark(entry[0], True)
            self.study_state = {"mode": "learn", "entry": entry, "revealed": True, "tries": 0, "asked": 0, "right": 0}
            self._study_show()
            self.queue_say(line("%s means %s, {t}." % (entry[1], entry[2].split(",")[0])), force=True)
            self._say_zh(entry[0])
        elif action == "quiz":
            self.study_state = {"mode": "quiz", "entry": None, "revealed": False, "tries": 0, "asked": 0, "right": 0}
            self._quiz_next(first=True)
        elif action == "stats":
            s = self.deck.stats()
            self.queue_say(line("You've seen %d of %d words and know %d well. %d %s due for review, {t}."
                                % (s["seen"], s["total"], s["known"], s["due"], "is" if s["due"] == 1 else "are")),
                           force=True)
        elif action == "lookup":
            hits = study.find(arg)
            if hits:
                entry = hits[0]
                self.study_state = {"mode": "learn", "entry": entry, "revealed": True, "tries": 0, "asked": 0, "right": 0}
                self._study_show()
                self.queue_say(line("%s, %s, {t}." % (entry[1], entry[2].split(",")[0])), force=True)
        elif not st:
            return False
        elif action == "reveal":
            st["revealed"] = True
            self._study_show()
            self.queue_say(line("%s, which means %s, {t}." % (st["entry"][1], st["entry"][2].split(",")[0])), force=True)
        elif action in ("right", "wrong"):
            self._study_grade(action == "right")
        elif action == "next":
            if st["mode"] == "quiz":
                self._quiz_next()
            else:
                self.do_study("teach")
        elif action == "speak":
            self._say_zh(st["entry"][0])
        elif action == "stop":
            self._study_stop()
        return True

    def _quiz_next(self, first=False):
        st = self.study_state
        if not st or st["mode"] != "quiz":
            return
        prev = st["entry"][0] if st["entry"] else None
        st.update(entry=self.deck.pick_for_quiz(avoid=prev), revealed=False, tries=0)
        st["asked"] += 1
        self._study_show()
        if first:
            self.queue_say(line("Quiz time, {t}. What does this one mean?"), force=True)
        else:
            self.queue_say(line("Next one, {t}."), force=True)
        self._say_zh(st["entry"][0])

    def _study_grade(self, right):
        st = self.study_state
        entry = st["entry"]
        if st["mode"] != "quiz":
            return
        self.deck.mark(entry[0], right)
        st["right"] += 1 if right else 0
        st["revealed"] = True
        self._study_show()
        meaning = entry[2].split(",")[0]
        text = ("Yes, %s means %s, {t}." if right else "It's %s, it means %s, {t}.") % (entry[1], meaning)
        self.queue_say(line(text), force=True)
        st["graded"] = st.get("graded", 0) + 1
        asked = st["asked"]
        QTimer.singleShot(2600, lambda: self._quiz_next() if (self.study_state is st and st["asked"] == asked) else None)

    def _study_stop(self):
        st, self.study_state = self.study_state, None
        self.card.hide()
        if st and st["mode"] == "quiz" and st.get("graded"):
            self.queue_say(line("You got %d of %d, {t}." % (st["right"], st["graded"])), force=True)
        else:
            self.queue_say(line("Study mode off, {t}."), force=True)

    def do_study_answer(self, text):
        """In a quiz, anything she doesn't recognise as a command is treated as your answer."""
        st = self.study_state
        if not st or st["mode"] != "quiz":
            return False
        if st["revealed"]:
            self.queue_say(line("Say next, or say stop to finish, {t}."), force=True)
            return True
        if study.check_answer(text, st["entry"]):
            self._study_grade(True)
        else:
            st["tries"] += 1
            if st["tries"] >= 2:
                self._study_grade(False)
            else:
                self.queue_say(line("Not quite, {t}. Try again, or say show answer."), force=True)
        return True

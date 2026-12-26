"""Clipboard actions ("summarize what I copied") and screen reading, using the local Ollama models."""

import re

from PyQt6.QtCore import QBuffer, QIODevice, Qt
from PyQt6.QtGui import QCursor, QGuiApplication

from . import hanzi, llm
from .config import conf, line

CJK = re.compile(r"[\u3400-\u9fff]")

CLIP_PROMPTS = {
    "summarize": ("Summarize the user's text in two to four short sentences, in plain language. "
                  "Output only the summary.", False, "Summary"),
    "translate": ("Translate the user's text into {arg}. Output only the translation, nothing else.", True, "Translation"),
    "fix": ("Fix the spelling and grammar of the user's text. Keep the meaning, tone and language. "
            "Output only the corrected text.", True, "Corrected text"),
    "rewrite": ("Rewrite the user's text so it is {arg}. Keep the meaning. Output only the rewritten text.", True,
                "Rewritten text"),
    "explain": ("Explain the user's text in simple words for a student, in under 120 words.", False, "Explanation"),
    "pinyin": ("For the user's Chinese text, write the pinyin with tone marks on one line, then the English meaning on "
               "the next line. Output only those two lines.", True, "Pinyin"),
}

HANZI_SCREEN_PROMPT = ("List the Chinese characters visible on this screenshot. Put the most prominent or largest character "
                       "or word first. Output only the Chinese characters, separated by spaces, and nothing else.")

SCREEN_PROMPTS = {
    "describe": "Describe what is on this screenshot in a few short sentences: which app or page it is, and what the "
                "person seems to be doing. Mention anything important like errors or dialogs.",
    "error": "Find the error, warning or problem message on this screenshot. Quote the key line, explain in plain "
             "words what it means and give the most likely fix in two or three steps. If there is none, say so.",
    "read": "Read out the important text on this screenshot, in reading order. Skip menus and decoration.",
    "translate": "Translate the main text on this screenshot into English. Output the translation only.",
}


def short_speech(text, limit=230):
    """The first sentence or two, so she doesn't read a whole essay aloud."""
    text = re.sub(r"[#*`>_]+", "", text).strip()
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for part in parts:
        if out and len(out) + len(part) > limit:
            break
        out = (out + " " + part).strip()
        if len(out) >= limit * 0.6:
            break
    return out[:limit].rstrip()


class AIMixin:
    """Jobs for the local language models."""

    # ------------------------------------------------------------ clipboard actions
    def do_clip(self, task, arg=None):
        clip = QGuiApplication.clipboard()
        text = (clip.text() or "").strip()
        if not text:
            self.queue_say(line("Your clipboard has no text, {t}."), force=True)
            return True
        system, replaces, title = CLIP_PROMPTS[task]
        if task == "translate":
            arg = arg or ("English" if CJK.search(text) else "Simplified Chinese")
        if task == "pinyin" and not CJK.search(text):
            self.queue_say(line("That text isn't Chinese, {t}."), force=True)
            return True
        system = system.replace("{arg}", str(arg or ""))
        model = conf("clipboard", "model") or conf("brain", "model")
        self.card.show_busy(title, "Working on it...")
        old = text

        def work():
            if task == "pinyin":
                try:
                    from pypinyin import Style, pinyin
                    return " ".join(x[0] for x in pinyin(text, style=Style.TONE))
                except ImportError:
                    pass
            return llm.chat(model, system, text[:6000], temperature=0.2, num_predict=600)

        def done(ok, result):
            if not ok:
                self._ai_failed(result, model)
                return
            self.card.show_text(title, result)
            if replaces:
                clip.setText(result)
                self.push_undo([("restore_clipboard", old)])
                self.queue_say(line("Done, it's on your clipboard, {t}."), force=True)
            else:
                self.queue_say(line(short_speech(result) + ", {t}.") if len(result) < 400
                               else line("The summary is on your screen, {t}."), force=True)
        self.worker.run(work, done)
        return True

    # ------------------------------------------------------------ screen reading
    def _screen_image(self):
        """A screenshot as base64 JPEG, or None. Taken before any card of ours is shown, so it isn't in the picture."""
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        pm = screen.grabWindow(0)
        if pm.isNull():
            return None
        max_w = int(conf("vision", "max_width") or 1280)
        if pm.width() > max_w:
            pm = pm.scaledToWidth(max_w, Qt.TransformationMode.SmoothTransformation)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pm.save(buf, "JPEG", 82)
        return llm.b64(bytes(buf.data()))

    def do_screen(self, kind):
        image = self._screen_image()
        if image is None:
            self.queue_say(line("I couldn't take a screenshot, {t}."), force=True)
            return True
        model = conf("vision", "model") or "gemma3:4b"
        title = {"describe": "Your screen", "error": "About this error", "read": "Text on your screen",
                 "translate": "Your screen, translated"}[kind]
        self.card.show_busy(title, "Looking at your screen...")
        self.queue_say(line("Let me look, {t}."), force=True)

        def work():
            return llm.chat(model, "You look at screenshots and answer briefly and accurately.", SCREEN_PROMPTS[kind],
                            images=[image], temperature=0.2, num_predict=600, timeout=240)

        def done(ok, result):
            if not ok:
                self._ai_failed(result, model, vision=True)
                return
            self.card.show_text(title, result)
            self.queue_say(line(short_speech(result) + ", {t}."), force=True)
        self.worker.run(work, done)
        return True

    # ------------------------------------------------------------ explain a Chinese character or word
    def do_hanzi(self, source, text=None):
        """Explain a Chinese character/word that's on screen, on the clipboard, or typed."""
        if source == "text":
            return self._hanzi_explain(hanzi.pick_term(text or ""))
        if source == "clipboard":
            term = hanzi.pick_term(QGuiApplication.clipboard().text() or "")
            if not term:
                self.queue_say(line("There's no Chinese on your clipboard, {t}."), force=True)
                return True
            return self._hanzi_explain(term)
        image = self._screen_image()
        if image is None:
            self.queue_say(line("I couldn't take a screenshot, {t}."), force=True)
            return True
        model = conf("vision", "model") or "gemma3:4b"
        self.card.show_busy("Chinese character", "Looking at your screen...")
        self.queue_say(line("Let me look, {t}."), force=True)

        def work():
            return llm.chat(model, "You read text from screenshots exactly.", HANZI_SCREEN_PROMPT, images=[image],
                            temperature=0.0, num_predict=60, timeout=240)

        def done(ok, result):
            if not ok:
                self._ai_failed(result, model, vision=True)
                return
            term = hanzi.pick_term(result)
            if not term:
                self.card.show_text("Chinese character", "I couldn't see any Chinese characters on your screen.", chip="OOPS")
                self.queue_say(line("I can't see any Chinese characters, {t}."), force=True)
                return
            self._hanzi_explain(term)
        self.worker.run(work, done)
        return True

    def _hanzi_explain(self, term):
        if not term:
            self.queue_say(line("I couldn't find a Chinese character in that, {t}."), force=True)
            return True
        model = conf("clipboard", "model") or conf("brain", "model")
        self.card.show_busy(term, "Looking it up...")

        def work():
            used, entry = term, hanzi.fetch_entry(term)
            if not entry and len(term) > 1:
                used, entry = term[0], hanzi.fetch_entry(term[0])
            if entry:
                text = llm.chat(model, hanzi.EXPLAIN_SYSTEM, "Term: %s\n\nDictionary text:\n%s" % (used, entry),
                                temperature=0.1, num_predict=450)
            else:
                text = llm.chat(model, hanzi.FALLBACK_SYSTEM, "Term: %s" % used, temperature=0.2, num_predict=400)
            return used, hanzi.pinyin_of(used), text, bool(entry)

        def done(ok, result):
            if not ok:
                self._ai_failed(result, model)
                return
            used, py, text, grounded = result
            body = text if grounded else text + "\n\n(No dictionary entry found, so this comes from the model alone. Double-check it.)"
            self.card.show_text(used + ("   " + py if py else ""), body, chip="HANZI")
            self.card.set_buttons([("Copy", self.card._copy, True),
                                   ("Dictionary page", lambda: self.open_url(hanzi.page_url(used)), False),
                                   ("Say it", lambda: self._say_zh(used), False), ("Close", self.card.hide, False)])
            self.queue_say(line(short_speech(text.split("\n")[0]) + ", {t}."), force=True)
            self._say_zh(used)
        self.worker.run(work, done)
        return True

    # ------------------------------------------------------------ errors
    def _ai_failed(self, exc, model, vision=False):
        if isinstance(exc, llm.LLMError) and exc.offline:
            self.card.show_text("Ollama isn't running", "Start Ollama, then try again.", chip="OOPS")
            self.queue_say(line("Ollama is offline, {t}."), force=True)
        elif isinstance(exc, llm.LLMError) and exc.missing_model:
            self.card.show_text("I need a model first",
                                "I don't have the model \"%s\" yet. In PowerShell run:\n\n    ollama pull %s\n\n"
                                "Then ask me again." % (model, model), chip="OOPS")
            self.queue_say(line("I need the %s model first, {t}. The command is on screen." % model), force=True)
        else:
            print("[Nox] model job failed:", exc)
            self.card.show_text("That didn't work", "Something went wrong: %s" % exc, chip="OOPS")
            self.queue_say(line("That didn't work, {t}."), force=True)

"""Chat mode through Ollama."""

import json
import re
import threading
import urllib.error
import urllib.request

from PyQt6.QtCore import QObject, pyqtSignal

from . import config as _cfg


# ---------------------------------------------------------------- brain (Ollama)
def clean_reply(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"[*_`#>]+", "", text)
    text = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([.!?,])", r"\1", text)
    sentences = re.findall(r"[^.!?]+[.!?]+|[^.!?]+$", text)
    out = " ".join(s.strip() for s in sentences[:2]).strip()
    if len(out) > 220:
        out = out[:220].rsplit(" ", 1)[0] + "..."
    return out


class Brain(QObject):
    reply = pyqtSignal(str)
    failed = pyqtSignal(str)
    intent = pyqtSignal(object, str)      # parsed JSON (or None), the original sentence

    def __init__(self, config):
        super().__init__()
        self.history = []
        self.busy = False
        self.facts = None
        self.configure(config)

    def configure(self, config):
        b = (config or {}).get("brain") or {}
        self.enabled = bool(b.get("enabled", True))
        self.model = str(b.get("model", "llama3.2:1b"))
        self.host = str(b.get("host", "http://localhost:11434")).rstrip("/")
        self.keep_alive = str(b.get("keep_alive", "5m"))
        self.max_tokens = max(80, int(b.get("max_tokens", 100)))
        self.intent_enabled = bool(b.get("intent_fallback", True))

    def persona(self):
        known = []
        try:
            known = [f for f in (self.facts() if self.facts else [])][:6]
        except Exception:
            pass
        extra = (" Things you know about them: " + "; ".join(known) + ".") if known else ""
        return ("You are Nox, a tiny shadow-ninja sprite who lives in the corner of the user's desktop. "
                "You are loyal, quick-witted, a little dramatic and gently cheeky, with a warm heart. "
                "Always call the user '%s'. Talk like a real friend speaking out loud: one or two short, "
                "natural sentences that react to what they actually said, with a bit of humour or attitude. "
                "Never use markdown, lists, emojis or actions in asterisks. Never explain your commands. "
                "If they ask for something you can't do, say so in character in a few words. "
                "Examples. User: I'm bored. Nox: Bored? Say the word and I'll throw a kunai at something, %s. "
                "User: I have an exam tomorrow. Nox: Then stop talking to a shadow and go revise, %s. I'll guard the door. "
                "User: how are you? Nox: Lurking, as always. Mostly waiting for you to need me.%s"
                % (_cfg.USER_TITLE, _cfg.USER_TITLE, _cfg.USER_TITLE, extra))

    INTENT_PROMPT = (
        "You turn one spoken command into JSON for a desktop assistant that shows a numbered gallery of pictures or "
        "videos. Answer with JSON only, like {\"steps\": [ ... ]}. Each step looks like "
        "{\"do\": ..., \"n\": ..., \"app\": ..., \"plain\": ...}. do is one of: select (highlight an item), "
        "copy (copy the item to the clipboard), save (save the picture to disk), favourite, unfavourite, "
        "open (open the item's web page in the browser), play (play a video), paste (paste the clipboard into an app), "
        "close (close the gallery), launch (start an app). n is the 1-based item number, -1 for the last one, or null "
        "for the item that is already selected. app is an app name, or null to paste into the current window. "
        "plain is true only to paste as plain text. If the sentence is not such a command, answer {\"steps\": []}. "
        "Examples: 'put the second picture in my word doc' -> "
        "{\"steps\":[{\"do\":\"copy\",\"n\":2},{\"do\":\"paste\",\"app\":\"word\"}]} "
        "'grab number four and drop it into notepad' -> "
        "{\"steps\":[{\"do\":\"copy\",\"n\":4},{\"do\":\"paste\",\"app\":\"notepad\"}]} "
        "'take me to the page of the last one' -> {\"steps\":[{\"do\":\"open\",\"n\":-1}]} "
        "'tell me a joke' -> {\"steps\":[]}")

    def translate(self, text, count=0):
        """Ask the model to turn a sentence into steps. Emits intent(json_or_None, text) when done."""
        self.busy = True
        threading.Thread(target=self._translate, args=(text, count), daemon=True).start()

    def _translate(self, text, count):
        result = None
        try:
            body = json.dumps({"model": self.model, "stream": False, "format": "json", "keep_alive": self.keep_alive,
                               "messages": [{"role": "system", "content": self.INTENT_PROMPT},
                                            {"role": "user", "content": "Items on screen: %d. Command: %s" % (count, text)}],
                               "options": {"temperature": 0, "num_predict": 160}}).encode("utf-8")
            req = urllib.request.Request(self.host + "/api/chat", data=body,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            result = json.loads((data.get("message") or {}).get("content", "") or "null")
        except Exception as exc:
            print("[Nox] intent translation failed:", exc)
        self.busy = False
        self.intent.emit(result, text)

    def forget(self):
        self.history = []

    def ask(self, text):
        self.busy = True
        threading.Thread(target=self._run, args=(text,), daemon=True).start()

    def _run(self, text):
        try:
            messages = ([{"role": "system", "content": self.persona()}] + self.history[-4:]
                        + [{"role": "user", "content": text}])
            body = json.dumps({"model": self.model, "messages": messages, "stream": False,
                               "keep_alive": self.keep_alive,
                               "options": {"num_predict": self.max_tokens, "temperature": 0.8}}).encode("utf-8")
            req = urllib.request.Request(self.host + "/api/chat", data=body,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            answer = clean_reply((data.get("message") or {}).get("content", ""))
            if not answer:
                raise ValueError("empty answer")
            self.history = (self.history + [{"role": "user", "content": text},
                                            {"role": "assistant", "content": answer}])[-8:]
            self.busy = False
            self.reply.emit(answer)
        except urllib.error.HTTPError as exc:
            self.busy = False
            self.failed.emit("model" if exc.code == 404 else "error")
        except (urllib.error.URLError, ConnectionError, OSError):
            self.busy = False
            self.failed.emit("offline")
        except Exception as exc:
            print("[Nox] brain problem:", exc)
            self.busy = False
            self.failed.emit("error")

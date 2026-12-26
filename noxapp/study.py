"""Chinese study helper, the pure part: spaced-repetition deck, lookups, answer checking and phrases."""

import difflib
import json
import os
import random
import re
import time
import unicodedata

from .config import APP_DIR
from .study_data import WORDS

PATH = APP_DIR / "nox_study.json"
INTERVALS_DAYS = [0, 1, 2, 4, 8, 16]       # how long until a card comes back, by box 0..5
DAY = 86400
BY_HANZI = {w[0]: w for w in WORDS}


def plain(text):
    """Lower-case letters only: no tone marks, spaces or punctuation (shuǐ -> shui)."""
    text = unicodedata.normalize("NFD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9\u3400-\u9fff]", "", text.replace("ü", "u"))


class Deck:
    def __init__(self, path=PATH):
        self.path = path
        self.cards = {}
        try:
            data = json.loads(open(str(path), encoding="utf-8").read())
            if isinstance(data.get("cards"), dict):
                self.cards = data["cards"]
        except Exception:
            pass

    def save(self):
        tmp = str(self.path) + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"cards": self.cards}, f, ensure_ascii=False)
            os.replace(tmp, str(self.path))
        except Exception as exc:
            print("[Nox] could not save study progress:", exc)

    def mark(self, hanzi, right, now=None):
        now = now or time.time()
        c = self.cards.setdefault(hanzi, {"box": 0, "due": 0, "seen": 0, "right": 0})
        c["seen"] += 1
        if right:
            c["right"] += 1
            c["box"] = min(5, c["box"] + 1)
        else:
            c["box"] = 0
        c["due"] = now + (INTERVALS_DAYS[c["box"]] * DAY if right else 300)
        self.save()

    def due(self, now=None):
        now = now or time.time()
        items = [(c["due"], h) for h, c in self.cards.items() if c.get("seen") and c["due"] <= now and h in BY_HANZI]
        return [BY_HANZI[h] for _d, h in sorted(items)]

    def unseen(self):
        return [w for w in WORDS if w[0] not in self.cards]

    def pick_new(self):
        pool = self.unseen()[:8]
        return random.choice(pool) if pool else random.choice(WORDS)

    def pick_for_quiz(self, now=None, avoid=None):
        due = [w for w in self.due(now) if w[0] != avoid]
        if due:
            return due[0]
        unseen = [w for w in self.unseen()[:8] if w[0] != avoid]
        if unseen:
            return random.choice(unseen)
        pool = [w for w in WORDS if w[0] != avoid]
        return random.choice(pool)

    def stats(self, now=None):
        seen = [c for c in self.cards.values() if c.get("seen")]
        return {"total": len(WORDS), "seen": len(seen), "known": sum(1 for c in seen if c["box"] >= 3),
                "due": len(self.due(now))}


def find(query):
    """Look a word up by hanzi, pinyin (with or without tones) or English meaning."""
    q = str(query).strip().lower()
    if not q:
        return []
    hits = [w for w in WORDS if w[0] == q]
    if hits:
        return hits
    pq = plain(q)
    if pq:
        hits = [w for w in WORDS if plain(w[1]) == pq]
        if hits:
            return hits
    q = re.sub(r"^(?:the |a |an |to )", "", q)
    return [w for w in WORDS if q in [re.sub(r"^to ", "", m.strip()) for m in w[2].lower().split(",")]]


def check_answer(spoken, entry):
    """Is what she heard a fair answer for this word's meaning (or its pinyin)?"""
    said = re.sub(r"[^a-z0-9' ]", " ", str(spoken).lower())
    said = re.sub(r"\b(?:it|this|that|means?|is|the|a|an|its|i think|maybe|probably)\b", " ", said)
    said = re.sub(r"\s+", " ", said).strip()
    if not said:
        return False
    meanings = [re.sub(r"^to ", "", m.strip().lower()) for m in entry[2].split(",")]
    for m in meanings:
        if m and (m == said or m in said.split() or (len(m) > 3 and m in said)
                  or difflib.SequenceMatcher(None, m, said).ratio() >= 0.82):
            return True
    return plain(said) == plain(entry[1])


# ---------------------------------------------------------------- what you can say
TEACH = (r"(?:teach me|give me|show me|tell me|i want to learn)(?: a| another| the next| one)?(?: new)? "
         r"(?:chinese )?(?:word|character|hanzi)(?: of the day)?|(?:word|character) of the day|new word|next word"
         r"|another word|learn (?:a )?(?:new )?(?:chinese )?word")
QUIZ = (r"quiz me|test me|flash ?cards?|start (?:a |the )?(?:quiz|flash ?cards?)|(?:chinese |vocab(?:ulary)? )?practice"
        r"|practice (?:chinese|my chinese|words|vocab(?:ulary)?)|chinese practice")
STATS = (r"how am i doing(?: with chinese)?|(?:my )?(?:chinese|study) (?:progress|stats)"
         r"|how many words (?:do i know|have i learned)")
LOOKUP = r"(?:what(?:'s| is| does)|how do (?:you|i) say) (.+?)(?: mean)?(?: in chinese)?"
SESSION = [
    ("stop", r"(?:stop|end|finish|exit|quit)(?: the)?(?: quiz| session| flashcards| practice| studying)?"
             r"|that's enough|i'm done|im done|done"),
    ("reveal", r"(?:show|reveal|tell me)(?: the)? answer|show it|reveal|i give up|what is it|flip"),
    ("speak", r"(?:say|read|speak|pronounce)(?: it| this| that| the word)?(?: (?:in|out loud|again|aloud))?(?: chinese)?"
              r"|how do you say it|how is it pronounced|pronounce it|say it again|play it"),
    ("right", r"i know(?: it| this| that)?|got it|correct|easy|right|i got it|yes"),
    ("wrong", r"(?:i )?(?:don't|do not|dont) know(?: it| this| that)?|again|wrong|no|not sure|forgot|i forgot|incorrect|hard"),
    ("next", r"next(?: one| word| card)?|another(?: one)?|skip"),
]


def parse_study(t, active=False):
    """Returns (action, arg) or None."""
    if active:
        for name, rx in SESSION:
            if re.fullmatch(rx, t):
                return (name, None)
    if re.fullmatch(QUIZ, t):
        return ("quiz", None)
    if re.fullmatch(TEACH, t):
        return ("teach", None)
    if re.fullmatch(STATS, t):
        return ("stats", None)
    m = re.fullmatch(LOOKUP, t)
    if m and find(m.group(1)):
        return ("lookup", m.group(1))
    return None

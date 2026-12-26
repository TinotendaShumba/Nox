"""What Nox remembers about you, and how she greets you."""

import json
import os
import random
import re
from datetime import datetime
from pathlib import Path

from .config import MEMORY_PATH
from .parsing import second_person


class Memory:
    def __init__(self, path=MEMORY_PATH):
        self.path = Path(path)
        self.data = {"facts": [], "reminders": [],
                     "stats": {"first_seen": None, "last_seen": None, "launches": 0, "chats": 0, "launch_days": {}}}
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                for key in ("facts", "reminders"):
                    if isinstance(loaded.get(key), list):
                        self.data[key] = loaded[key]
                if isinstance(loaded.get("stats"), dict):
                    self.data["stats"].update(loaded["stats"])
        except Exception:
            pass

    @property
    def stats(self):
        return self.data["stats"]

    def save(self):
        try:
            tmp = Path(str(self.path) + ".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(str(tmp), str(self.path))
        except Exception as exc:
            print("[Nox] could not save memory:", exc)

    def add_fact(self, text):
        text = re.sub(r"\s+", " ", text).strip()[:120]
        if text and text not in self.data["facts"]:
            self.data["facts"] = (self.data["facts"] + [text])[-40:]
            self.save()

    def clear_facts(self):
        self.data["facts"] = []
        self.save()

    def facts_spoken(self, n=5):
        return [second_person(f) for f in self.data["facts"][-n:]]

    def facts_for_prompt(self):
        return list(self.data["facts"][-8:])

    def note_launch(self, now):
        s = self.stats
        today = now.strftime("%Y-%m-%d")
        first = s["first_seen"] is None
        days_away = None
        if s["last_seen"]:
            try:
                last = datetime.strptime(str(s["last_seen"])[:10], "%Y-%m-%d").date()
                days_away = (now.date() - last).days
            except ValueError:
                pass
        days = s["launch_days"]
        days[today] = days.get(today, 0) + 1
        for old in sorted(days)[:-14]:
            del days[old]
        if first:
            s["first_seen"] = now.isoformat(timespec="seconds")
        s["last_seen"] = now.isoformat(timespec="seconds")
        s["launches"] = int(s["launches"]) + 1
        self.save()
        return dict(first=first, days_away=days_away, launches_today=days[today])

    def bump_chat(self):
        self.stats["chats"] = int(self.stats["chats"]) + 1
        self.stats["last_seen"] = datetime.now().isoformat(timespec="seconds")
        self.save()

    def add_reminder(self, at_epoch, msg):
        self.data["reminders"].append({"at": float(at_epoch), "msg": msg})
        self.data["reminders"].sort(key=lambda r: r["at"])
        self.save()

    def pop_due(self, now_epoch):
        due = [r for r in self.data["reminders"] if r["at"] <= now_epoch]
        if due:
            self.data["reminders"] = [r for r in self.data["reminders"] if r["at"] > now_epoch]
            self.save()
        return due

    def clear_reminders(self):
        n = len(self.data["reminders"])
        self.data["reminders"] = []
        self.save()
        return n


GREETINGS = {
    "first": ["Ready, {t}."],
    "late": ["Late night, {t}."],
    "morning": ["Morning, {t}."],
    "afternoon": ["Afternoon, {t}."],
    "evening": ["Evening, {t}."],
    "night": ["Here, {t}."],
    "again": ["Back, {t}."],
    "often": ["Here, {t}."],
    "away": ["{n} days, {t}. Ready."],
}


def choose_greeting(info, now, chats, rng=random):
    h = now.hour
    if info.get("first"):
        return rng.choice(GREETINGS["first"])
    away = info.get("days_away")
    if away is not None and away >= 3:
        return rng.choice(GREETINGS["away"]).replace("{n}", str(away))
    if h < 5:
        return rng.choice(GREETINGS["late"])
    if info.get("launches_today", 1) >= 3:
        return rng.choice(GREETINGS["often"])
    if info.get("launches_today", 1) == 2:
        return rng.choice(GREETINGS["again"])
    part = "morning" if h < 12 else "afternoon" if h < 18 else "evening" if h < 22 else "night"
    return rng.choice(GREETINGS[part])

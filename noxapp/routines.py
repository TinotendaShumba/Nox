"""Routines: one phrase that runs a whole set of steps ("game mode", "dinner time", "good night").

Routines live in nox_config.json under "routines". A step is one of:
  {"say": "text"}                          she says it
  {"open": "vs code"}                      open an app from your apps list
  {"uri": "steam://open/games"}            open a link/protocol (add "process": "steam.exe" to place the window)
  {"url": "https://www.youtube.com"}       open a web page
  {"monitor": 2, "mode": "maximize"}       (with open/uri) put the window on screen 1 (main) or 2, then maximize
  {"spotify": "play"} / {"spotify": "pause"}   only acts if Spotify isn't already in that state
  {"media": "playpause"}                   a media key (playpause, next, previous)
  {"volume": 30}   {"theme": "crimson"}   {"pomodoro": true}   {"screensaver": true}   {"wait": 3}
"""

import re

DEFAULT_ROUTINES = {
    "game mode": {
        "aliases": ["gaming mode", "game time", "gaming time", "let's game", "lets game", "time to game", "let's play"],
        "say": "Game mode is ready, {t}. Pick your game.",
        "steps": [
            {"theme": "crimson"},
            {"say": "Game on, {t}."},
            {"uri": "spotify:", "process": "Spotify.exe"},
            {"spotify": "play", "delay": 4},
            {"uri": "discord://", "process": "Discord.exe", "monitor": 2, "mode": "maximize"},
            {"uri": "steam://open/games", "process": "steam.exe", "monitor": 1, "mode": "maximize"},
        ],
    },
    "dinner time": {
        "aliases": ["dinner", "lunch time", "time to eat", "meal time", "mealtime", "eating time"],
        "say": "Enjoy your meal, {t}.",
        "steps": [{"spotify": "pause"}, {"theme": "golden"}, {"url": "https://www.youtube.com"}],
    },
    "study mode": {
        "aliases": ["study time", "time to study", "homework time"],
        "say": "Study mode is on, {t}. Good luck.",
        "steps": [{"theme": "forest"}, {"open": "vs code"}, {"pomodoro": True}],
    },
    "good night": {
        "aliases": ["night mode", "going to bed", "bedtime", "time for bed"],
        "say": "Good night, {t}.",
        "steps": [{"spotify": "pause"}, {"volume": 20}, {"screensaver": True}],
    },
}
START = r"(?:(?:start|run|activate|begin|launch|enable|do|switch to|go to|enter|turn on|it's|its|it is)\s+)?(?:the |my )?"
KNOWN_URIS = {"discord": ("discord://", "Discord.exe"), "steam": ("steam://open/games", "steam.exe"),
              "spotify": ("spotify:", "Spotify.exe"), "youtube": ("https://www.youtube.com", None),
              "netflix": ("https://www.netflix.com", None), "gmail": ("https://mail.google.com", None)}


def name_map(routines):
    """{spoken phrase: routine name} including aliases."""
    out = {}
    for name, r in routines.items():
        out[name.lower()] = name
        for a in (r.get("aliases") or []):
            out[a.lower()] = name
    return out


def parse_routine(t, routines):
    """Which routine does this sentence start? Returns its name or None."""
    names = name_map(routines)
    if not names:
        return None
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    m = re.fullmatch(START + "(" + alt + r")(?: routine| mode)?", t)
    return names[m.group(1)] if m else None


def parse_routine_admin(t):
    """("create", name, how) / ("delete", name) / ("list",) / ("stop",) or None."""
    m = re.fullmatch(r"(?:make|create|save|add)(?: me)? (?:a |new )?routine (?:called|named) (.+?) (?:that |which |to )(.+)", t)
    if m:
        return ("create", m.group(1).strip(), m.group(2).strip())
    m = re.fullmatch(r"(?:delete|remove|forget)(?: the| my)? routine(?: called| named)? (.+)", t)
    if m:
        return ("delete", m.group(1).strip())
    if re.fullmatch(r"(?:list|show|what are)(?: my| the)? routines|what routines do i have", t):
        return ("list",)
    if re.fullmatch(r"(?:stop|cancel|abort)(?: the| this)? routine", t):
        return ("stop",)
    return None


def steps_from_words(text, find_app):
    """"opens spotify and discord, then steam" -> a list of open-steps. Unknown names are returned separately."""
    steps, unknown = [], []
    for part in re.split(r"\s*(?:,|\band then\b|\bthen\b|\band\b)\s*", text):
        part = re.sub(r"^(?:it |they |she |nox )?(?:opens?|launch(?:es)?|starts?|runs?|plays?)\s+(?:up\s+)?(?:the |my )?", "", part.strip())
        if not part:
            continue
        key = part.lower()
        if key in KNOWN_URIS:
            uri, proc = KNOWN_URIS[key]
            step = {"url" if uri.startswith("http") else "uri": uri}
            if proc:
                step["process"] = proc
            steps.append(step)
        elif find_app(part):
            steps.append({"open": find_app(part)[0]})
        else:
            unknown.append(part)
    return steps, unknown


def describe(routine):
    out = []
    for s in routine.get("steps", []):
        if "say" in s:
            continue
        if "open" in s:
            out.append("open " + str(s["open"]))
        elif "uri" in s or "url" in s:
            out.append("open " + (s.get("process", "").replace(".exe", "") or str(s.get("uri") or s.get("url"))))
        elif "spotify" in s:
            out.append("Spotify " + s["spotify"])
        elif "volume" in s:
            out.append("volume %s%%" % s["volume"])
        elif "theme" in s:
            out.append("outfit " + s["theme"])
        elif s.get("pomodoro"):
            out.append("pomodoro")
        elif s.get("screensaver"):
            out.append("screen saver")
        elif "media" in s:
            out.append("media " + s["media"])
    return ", ".join(out)

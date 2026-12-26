"""What you can say to control your PC: windows, keys and dictation, system settings, files, dev tools, routines."""

import re

from . import routines as _routines
from .sysctl import SETTINGS
from .typer import PHRASES as KEY_PHRASES, keys_from_words

SIDE = r"(top left|top right|bottom left|bottom right|left|right|top|bottom|center|middle)"
SIDE_TAIL = r"(?: half| side| corner| part)?(?: of (?:the |my )?screen)?"
THIS = r"(?:this|it|that|the current|the active)"
FILE_REF = (r"(last download|latest download|newest download|most recent download|last downloaded file|that file|it|this file"
            r"|the (?:first|second|third|fourth|fifth) file)")
SCREENS = {"second": 2, "2nd": 2, "other": 2, "another": 2, "next": 2, "main": 1, "primary": 1, "first": 1, "1st": 1}
CLEAN_SIDE = {"middle": "center"}
ALIASES = {
    "select all": "select all", "new tab": "new tab", "open a new tab": "new tab", "close tab": "close tab",
    "close this tab": "close tab", "close the tab": "close tab", "next tab": "next tab", "previous tab": "previous tab",
    "last tab": "previous tab", "reopen tab": "reopen tab", "reopen the tab": "reopen tab", "reopen closed tab": "reopen tab",
    "refresh the page": "refresh", "reload the page": "refresh", "refresh page": "refresh", "go back a page": "go back",
    "browser back": "go back", "page back": "go back", "go forward a page": "go forward", "zoom in": "zoom in",
    "zoom out": "zoom out", "task view": "task view", "snipping tool": "screenshot tool", "screenshot tool": "screenshot tool",
    "address bar": "address bar", "focus the address bar": "address bar", "new window": "new window",
}


def parse_dictation(t):
    """While dictating: what is she hearing, text or a control word? -> "stop" / "newline" / "paragraph" / "delete" / None."""
    if re.fullmatch(r"(?:stop|end|finish|done|exit)(?: the)?(?: dictating| dictation)?|that's all|i'm done dictating", t):
        return "stop"
    if re.fullmatch(r"new line|next line|line break|press enter", t):
        return "newline"
    if re.fullmatch(r"new paragraph|next paragraph", t):
        return "paragraph"
    if re.fullmatch(r"(?:delete|scratch|undo|remove) that|scratch that|delete the last (?:sentence|thing)", t):
        return "delete"
    return None


def _target(word):
    word = (word or "").strip()
    return None if (not word or word in ("this", "it", "that", "the current", "the active", "current", "active")) else word


def parse_pc(t, routines=None):
    """Returns (name, arg, confirm_text_or_None) or None."""
    r = routines if routines is not None else _routines.DEFAULT_ROUTINES
    admin = _routines.parse_routine_admin(t)
    if admin:
        return ("routine_" + admin[0], admin[1:], None)
    name = _routines.parse_routine(t, r)
    if name:
        return ("routine_run", name, None)

    if re.fullmatch(r"what did you (?:just )?do|what have you done|show (?:me )?(?:the )?action log|what was that|what did you just do", t):
        return ("actionlog", None, None)
    if re.fullmatch(r"(?:start |begin |turn on )?dictat(?:e|ing|ion)(?: mode)?|type what i say|take (?:a )?dictation|start typing for me", t):
        return ("dictate", None, None)

    # ---- windows
    if re.fullmatch(r"minimi[sz]e (?:everything|all(?: windows)?)|show (?:the )?desktop|clear (?:the )?(?:desktop|screen)", t):
        return ("show_desktop", None, None)
    m = re.fullmatch(r"(?:snap|dock|put|move|tile) (?:" + THIS + r" )?(?:window )?(?:to |on |onto |at )?(?:the )?" + SIDE + SIDE_TAIL, t)
    if m and not re.search(r"screen|monitor|display", t.replace("of the screen", "").replace("of my screen", "")):
        return ("snap", {"target": None, "side": CLEAN_SIDE.get(m.group(1), m.group(1))}, None)
    m = re.fullmatch(r"(?:snap|dock|put|move|tile) (?:the )?(.+?)(?: window)? (?:to|on|onto|at) (?:the )?" + SIDE + SIDE_TAIL, t)
    if m:
        return ("snap", {"target": _target(m.group(1)), "side": CLEAN_SIDE.get(m.group(2), m.group(2))}, None)
    m = re.fullmatch(r"(?:move|send|put|throw|drag) (?:the )?(.+?)(?: window)? (?:to|on|onto) (?:my |the )?(" + "|".join(SCREENS)
                     + r")(?: screen| monitor| display)", t)
    if m:
        return ("to_monitor", {"target": _target(m.group(1)), "monitor": SCREENS[m.group(2)]}, None)
    m = re.fullmatch(r"(maximi[sz]e|minimi[sz]e)(?: (?:the )?(?:window|" + THIS + r"|(.+?)(?: window)?))?", t)
    if m and m.group(1).startswith("max"):
        return ("maximize", {"target": _target(m.group(2))}, None)
    if m:
        return ("minimize", {"target": _target(m.group(2))}, None)
    m = re.fullmatch(r"(?:switch|jump) to (?:the )?(.+?)(?: window| app)?", t)
    if m and m.group(1) not in ("dark mode", "light mode"):
        return ("switch", {"target": m.group(1)}, None)
    if re.fullmatch(r"close (?:this|that|the current|the active) window", t):
        return ("close_window", {"target": None}, None)

    # ---- keys, typing, scrolling
    m = re.fullmatch(r"press (.+)", t)
    if m:
        keys = keys_from_words(m.group(1))
        if keys:
            return ("keys", keys, None)
    if t in ALIASES:
        return ("keys", list(KEY_PHRASES[ALIASES[t]]), None)
    m = re.fullmatch(r"scroll (up|down)(?: (a lot|a little|a bit|fast|slowly|way))?", t)
    if m:
        amount = {"a lot": 8, "fast": 8, "way": 12, "a little": 1, "a bit": 2, "slowly": 1}.get(m.group(2), 4)
        return ("scroll", amount if m.group(1) == "up" else -amount, None)
    m = re.fullmatch(r"scroll to the (top|bottom)", t)
    if m:
        return ("keys", ["ctrl", "home" if m.group(1) == "top" else "end"], None)
    m = re.fullmatch(r"type (.+)", t)
    if m:
        return ("type", m.group(1), None)

    # ---- system
    m = re.fullmatch(r"(?:shut ?down|power off|turn off)(?: the)?(?: (?:pc|computer|laptop))? in (?:(\d+)|an?|one) ?(minutes?|mins?|hours?|hrs?)", t)
    if m:
        n = int(m.group(1) or 1) * (3600 if m.group(2).startswith("h") else 60)
        return ("shutdown_in", n, "Shut down in %s, {t}?" % _fmt(n))
    if re.fullmatch(r"(?:put|send) the (?:pc|computer|laptop) to sleep|sleep the (?:pc|computer|laptop)|(?:pc|computer|laptop) sleep", t):
        return ("sleep_pc", None, "Put the PC to sleep, {t}?")
    m = re.fullmatch(r"(?:switch to |turn on |enable |go |go to )?(dark|light) mode|toggle (?:the )?(dark|light) mode|turn off (dark|light) mode", t)
    if m:
        mode = m.group(1) or m.group(2) or m.group(3)
        if t.startswith("turn off"):
            mode = "light" if mode == "dark" else "dark"
        return ("dark", {"toggle": t.startswith("toggle"), "mode": mode}, None)
    m = re.fullmatch(r"(?:open|show|go to)(?: the| my)? (.+?)( settings)?", t)
    if m and m.group(1) in SETTINGS and (m.group(2) or m.group(1) in ("wifi", "wi-fi", "bluetooth", "night light", "windows update")):
        return ("settings", m.group(1), None)
    if re.fullmatch(r"empty (?:the |my )?(?:recycle bin|trash|bin)", t):
        return ("empty_bin", None, "Empty the Recycle Bin, {t}? That can't be undone.")
    if re.fullmatch(r"what(?:'s| is) my (?:ip|ip address)|my ip(?: address)?", t):
        return ("ip", None, None)
    if re.fullmatch(r"what(?:'s| is) (?:playing|this song|the song|on spotify)(?: on spotify)?", t):
        return ("nowplaying", None, None)

    # ---- files
    m = re.fullmatch(r"(?:make|create|new)(?: a| an)? (?:new )?folder(?: called| named)? (.+?)(?: (?:on|in) (?:my |the )?(desktop|documents|downloads|pictures|videos|music|home))?", t)
    if m:
        return ("mkdir", {"name": m.group(1), "where": m.group(2) or "desktop"}, None)
    m = re.fullmatch(r"move (?:my |the )?" + FILE_REF + r" (?:to|into) (?:my |the )?(.+)", t)
    if m:
        return ("move_file", {"file": m.group(1), "dest": m.group(2)}, None)
    m = re.fullmatch(r"rename (?:my |the )?" + FILE_REF + r" (?:to|as) (.+)", t)
    if m:
        return ("rename_file", {"file": m.group(1), "name": m.group(2)}, None)
    m = re.fullmatch(r"(?:zip|compress)(?: up)?(?: my| the)? (?:folder (?:called |named )?)?(.+?)(?: folder)?", t)
    if m and (re.fullmatch(FILE_REF, m.group(1)) or re.search(r"downloads|documents|desktop|pictures|videos|music", m.group(1))
              or "folder" in t):
        return ("zip", m.group(1), None)
    if re.fullmatch(r"(?:organi[sz]e|sort|clean up|tidy)(?: up)?(?: my| the)? downloads(?: folder)?", t):
        return ("organize", None, None)
    m = re.fullmatch(r"(?:delete|trash|remove|throw away|throw out) (?:my |the )?" + FILE_REF, t)
    if m:
        return ("delete_file", m.group(1), "Move it to the Recycle Bin, {t}?")

    # ---- developer
    m = re.fullmatch(r"(?:open|start|work on|show)(?: my| the)? (.+?) (?:project|repo|repository)(?: in (?:vs ?code|code))?", t) or \
        re.fullmatch(r"(?:open|edit) (?:my |the )?(.+?) in (?:vs ?code|code|visual studio code)", t)
    if m:
        return ("project", m.group(1), None)
    if re.fullmatch(r"(?:list|show|what are)(?: my)? projects|what projects do i have", t):
        return ("projects", None, None)
    m = re.fullmatch(r"git (status|log|diff|branch|fetch|pull|push)(?: (?:in|for|of) (?:the |my )?(.+?))?(?: project| repo)?", t)
    if m:
        confirm = {"pull": "Pull the latest changes, {t}?", "push": "Push your commits, {t}?"}.get(m.group(1))
        return ("git", {"cmd": m.group(1), "project": m.group(2)}, confirm)
    m = re.fullmatch(r"git commit(?: all)?(?: with (?:the )?message| message)? (.+)", t)
    if m:
        return ("git_commit", m.group(1), "Commit everything with the message \"%s\", {t}?" % m.group(1))
    m = re.fullmatch(r"open (?:a |the )?(?:terminal|command prompt|powershell) (?:here|in (.+)|for (.+))", t)
    if m:
        return ("terminal", m.group(1) or m.group(2), None)
    if re.fullmatch(r"(?:start|run|launch) ollama", t):
        return ("ollama_start", None, None)
    if re.fullmatch(r"is ollama (?:running|on|up)|check ollama", t):
        return ("ollama_check", None, None)
    return None


def _fmt(seconds):
    if seconds % 3600 == 0:
        h = seconds // 3600
        return "%d hour%s" % (h, "" if h == 1 else "s")
    m = seconds // 60
    return "%d minute%s" % (m, "" if m == 1 else "s")

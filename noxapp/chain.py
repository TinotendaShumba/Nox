"""Understanding sentences with several steps, like "copy the second one and paste it in Word".

parse_chain() turns a (cleaned, lower-case) sentence into a list of Steps; the runner in chains.py executes them.
Nothing here touches Qt or the screen, so it is easy to test.
"""

import difflib
import re

from .parsing import ORDINALS, words_to_digits

ORD_NAMES = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh",
             8: "eighth", 9: "ninth", 10: "tenth", -1: "last"}
HUB_KINDS = {"select", "copy", "save", "fav", "unfav", "open", "play"}
ALL_KINDS = HUB_KINDS | {"paste", "close", "launch"}

# words that sound a bit like an ordinal but are really something else
NOT_ORDINALS = {"tent", "tint", "sixty", "fifty", "forty", "firm", "fist", "fort", "thin", "thing", "sect", "secure",
                "seconds", "second's", "lasting", "lasts", "least", "list", "fifteen", "sixteen"}
NUMBER_WORDS = {"number", "no", "num", "item", "result", "picture", "photo", "image", "pic", "video", "clip"}
OBJECT_WORDS = {"one", "picture", "photo", "image", "pic", "video", "clip", "result", "item"}
LEAD_WORDS = {"the", "a", "an", "number", "no", "num", "item", "result", "picture", "photo", "image", "pic",
              "video", "clip", "one"}
HERE_WORDS = {"", "here", "there", "something", "somewhere", "anywhere", "anything", "it", "this", "that",
              "document", "file", "page", "window", "the document", "the window", "another app", "another window"}
PLAIN = (r"\bas (?:plain |normal )?text(?: only)?\b|\bplain text(?: only)?\b|\btext only\b"
         r"|\bwithout (?:any )?formatting\b|\bunformatted\b")
BROWSER = r"(?:in|on|with|using|via)(?: my| the| a)? (?:web )?(?:browser|chrome|edge|firefox|brave|internet)"

UNDO = (r"undo(?: that| it| this| the last (?:one|thing|command))?|never ?mind|take that back|revert(?: that| it)?"
        r"|cancel that|put it back|go back on that")


class Step:
    def __init__(self, kind, n=None, rel=None, it=False, app=None, plain=False):
        self.kind = kind        # select copy save fav unfav open play paste close launch
        self.n = n              # 1-based item number, -1 = last
        self.rel = rel          # +1 / -1: the next / previous one
        self.it = it            # "it" / "this one": whatever is selected
        self.app = app          # app name as spoken (paste / launch)
        self.plain = plain      # paste as plain text

    @property
    def explicit(self):
        return self.n is not None or self.rel is not None

    def target_label(self):
        if self.n is not None:
            return ORD_NAMES.get(self.n, "number %d" % self.n)
        if self.rel:
            return "next one" if self.rel > 0 else "previous one"
        return "it"

    def describe(self, app_label=None):
        t = ("#%d" % self.n if self.n and self.n > 0 else ("the last one" if self.n == -1
             else ("next" if self.rel and self.rel > 0 else ("previous" if self.rel else "it"))))
        where = app_label or self.app
        return {
            "select": "pick %s" % t, "copy": "copy %s" % t, "save": "save %s" % t,
            "fav": "favourite %s" % t, "unfav": "unfavourite %s" % t, "open": "open %s in browser" % t,
            "play": "play %s" % t, "close": "close the hub", "launch": "open %s" % where,
            "paste": "paste%s%s" % (" as text" if self.plain else "", (" in %s" % where) if where else " here"),
        }[self.kind]

    def __repr__(self):
        return "Step(%s n=%s rel=%s it=%s app=%s plain=%s)" % (self.kind, self.n, self.rel, self.it, self.app, self.plain)


# ---------------------------------------------------------------- targets
def ordinal_of(word):
    w = word.lower().lstrip("#")
    if w in ORDINALS:
        return ORDINALS[w]
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?", w)
    if m:
        return int(m.group(1)) or None
    if len(w) >= 4 and w not in NOT_ORDINALS:
        names = [k for k in ORDINALS if k.isalpha()]
        close = difflib.get_close_matches(w, names, n=1, cutoff=0.8)
        if close:
            return ORDINALS[close[0]]
    return None


def parse_target(rest):
    """Words after a verb. Returns ("none"|"it"|"n"|"rel", value) or None when they are not a target."""
    words = (rest or "").split()
    # words_to_digits() turned "one" into "1": "the second 1" (or a misheard "thirsd 1") really is "...one"
    if len(words) >= 2 and words[-1] == "1" and words[-2].lstrip("#") not in NUMBER_WORDS and not words[-2].isdigit():
        words[-1] = "one"
    if not words:
        return ("none", None)
    if words[0] in ("it", "this", "that", "them") and all(w in OBJECT_WORDS for w in words[1:]):
        return ("it", None)
    if words[0] in ("next", "previous") and all(w in OBJECT_WORDS for w in words[1:]):
        return ("rel", 1 if words[0] == "next" else -1)
    i = 0
    while i < len(words) and words[i] in LEAD_WORDS:
        i += 1
    if i >= len(words):
        # "the one" / "this one" style leftovers
        return ("it", None) if words and words[-1] == "one" else None
    if words[i] in ("next", "previous") and all(w in OBJECT_WORDS for w in words[i + 1:]):
        return ("rel", 1 if words[i] == "next" else -1)
    n = ordinal_of(words[i])
    if n is None or not all(w in OBJECT_WORDS for w in words[i + 1:]):
        return None
    return ("n", n)


def _with_target(kind, rest):
    t = parse_target(rest)
    if t is None:
        return None
    what, val = t
    if what == "n":
        return Step(kind, n=val)
    if what == "rel":
        return Step(kind, rel=val)
    return Step(kind, it=True)


# ---------------------------------------------------------------- clauses
def parse_paste(rest):
    r = (rest or "").strip()
    plain = False
    if re.search(PLAIN, r):
        plain = True
        r = re.sub(PLAIN, " ", r)
    r = re.sub(r"\s+", " ", r).strip()
    r = re.sub(r"^(?:it|that|this|them|the (?:picture|photo|image|pic|link|text|video))\b\s*", "", r)
    r = re.sub(r"^(?:in|into|in to|on|onto|to|inside|within|at)\b\s*", "", r)
    r = re.sub(r"^(?:the|my|a)\s+", "", r)
    r = re.sub(r"\s+(?:document|doc|file|app|window|page|program)$", "", r).strip()
    app = None if r in HERE_WORDS else r
    return Step("paste", app=app, plain=plain)


def parse_clause(c, find_app):
    c = re.sub(r"\s+", " ", c).strip()
    if not c:
        return None
    if re.fullmatch(r"(?:close|hide|dismiss|exit)(?: (?:this|it|the))?(?: (?:hub|panel|window|results|pictures|videos|photos))?"
                    r"|that's all|thats all|i'm done|im done|close it down", c):
        return Step("close")
    m = re.fullmatch(r"paste(?: (.*))?", c)
    if m:
        return parse_paste(m.group(1))
    # favourites (before plain "save")
    m = re.fullmatch(r"(?:unfavou?rite|unheart|unstar|unbookmark)(?: (.+))?", c)
    if m:
        return _with_target("unfav", m.group(1))
    m = re.fullmatch(r"(?:remove|delete|take|drop)(?: (.+?))?(?: (?:from|out of))?(?: my)? favou?rites?", c)
    if m:
        return _with_target("unfav", m.group(1))
    m = re.fullmatch(r"(?:favou?rite|heart|star|bookmark)(?: (.+))?", c)
    if m:
        return _with_target("fav", m.group(1))
    m = re.fullmatch(r"(?:save|add|put|keep|store|bookmark|pin)(?: (.+?))?(?: (?:to|in|into|as))?(?: my)? favou?rites?", c)
    if m:
        return _with_target("fav", m.group(1))
    m = re.fullmatch(r"(?:copy|clip)(?: (.+?))?(?: (?:to|onto|into) (?:the |my )?clipboard)?", c)
    if m:
        return _with_target("copy", m.group(1))
    m = re.fullmatch(r"(?:save|download)(?: (.+))?", c)
    if m:
        return _with_target("save", m.group(1))
    m = re.fullmatch(r"(?:play|watch)(?: (.+))?", c)
    if m:
        return _with_target("play", m.group(1))
    m = re.fullmatch(r"(?:open|show|view|visit|go to|launch)(?: (.+?))? " + BROWSER, c)
    if m:
        return _with_target("open", m.group(1))
    m = re.fullmatch(r"(?:show|pick|select|choose|go to|look at|view|take me to|jump to|display|highlight|give)(?: me| us)?"
                     r"(?: (.+))", c)
    if m:
        t = parse_target(m.group(1))
        if t and t[0] in ("n", "rel"):
            return _with_target("select", m.group(1))
    m = re.fullmatch(r"(?:open|view|visit)(?: (.+))", c)
    if m:
        t = parse_target(m.group(1))
        if t and t[0] in ("n", "rel", "it"):
            return _with_target("open", m.group(1))
    m = re.fullmatch(r"(?:open|launch|start)(?: up)?(?: (?:the|my))? (.+)", c)
    if m and find_app(m.group(1).strip()):
        return Step("launch", app=m.group(1).strip())
    return None


COMMAND_VERBS = {"copy", "paste", "open", "save", "show", "play", "pick", "select", "choose", "favourite", "favorite",
                "unfavourite", "close", "put", "send", "take", "bring", "give", "move", "grab", "get", "add", "remove",
                "delete", "go", "launch", "start", "watch", "drop", "keep", "store", "bookmark", "pin", "view"}


def looks_like_command(t):
    words = t.split()
    return len(words) >= 2 and words[0] in COMMAND_VERBS


SPLIT = re.compile(r"\s*[,;]\s*|\s+(?:and then|and also|and|then|after that|afterwards|also)\s+")


def split_clauses(t):
    return [p for p in (x.strip() for x in SPLIT.split(t)) if p]


def merge_launch(steps):
    """"open word and paste it" -> paste into word (the paste step opens it if needed)."""
    out = []
    i = 0
    while i < len(steps):
        s = steps[i]
        if s.kind == "launch" and i + 1 < len(steps) and steps[i + 1].kind == "paste" and steps[i + 1].app is None:
            steps[i + 1].app = s.app
            i += 1
            continue
        out.append(s)
        i += 1
    return out


def parse_chain(t, find_app, hub_active):
    """Returns None (not a multi-step sentence), or (steps, problem). problem is "nohub" when the steps need
    pictures/videos on screen and there are none."""
    t = words_to_digits(t)
    parts = split_clauses(t)
    if not parts:
        return None
    steps = []
    for part in parts:
        s = parse_clause(part, find_app)
        if s is None:
            return None
        steps.append(s)
    steps = merge_launch(steps)
    if len(steps) == 1:
        s = steps[0]
        # one plain step: select / close / plain paste / bare "play" stay with the older rules
        engaged = (s.kind in ("copy", "save", "fav", "unfav", "open")
                   or (s.kind == "play" and s.explicit) or (s.kind == "paste" and s.plain))
        if not engaged:
            return None
    needs_hub = any(s.kind in HUB_KINDS for s in steps)
    return steps, ("nohub" if needs_hub and not hub_active else None)


def describe(steps, label_of=None):
    label_of = label_of or (lambda name: name)
    return " \u2192 ".join(s.describe(label_of(s.app) if s.app else None) for s in steps)


# ---------------------------------------------------------------- from the language model
def validate_intent(obj, find_app=None):
    """Turn the model's JSON into Steps, or None if it does not look right. Only known actions get through."""
    try:
        raw = obj.get("steps") if isinstance(obj, dict) else None
    except Exception:
        return None
    if not isinstance(raw, list) or not raw or len(raw) > 6:
        return None
    names = {"select": "select", "pick": "select", "copy": "copy", "save": "save", "favourite": "fav",
             "favorite": "fav", "fav": "fav", "unfavourite": "unfav", "unfavorite": "unfav", "open": "open",
             "play": "play", "paste": "paste", "close": "close", "launch": "launch"}
    steps = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        kind = names.get(str(item.get("do", "")).lower().strip())
        if not kind:
            return None
        n = item.get("n")
        if isinstance(n, bool) or (n is not None and not isinstance(n, int)):
            return None
        if n is not None and not (n == -1 or 1 <= n <= 60):
            return None
        app = item.get("app")
        app = str(app).strip().lower() if isinstance(app, str) and app.strip() else None
        if app in HERE_WORDS:
            app = None
        s = Step(kind, n=n, it=(n is None and kind in HUB_KINDS), app=app, plain=bool(item.get("plain")))
        if kind == "launch" and not app:
            return None
        steps.append(s)
    return merge_launch(steps)

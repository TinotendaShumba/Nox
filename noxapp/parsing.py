"""Turning spoken/typed phrases into numbers, durations, clock times and picks."""

import re
from datetime import timedelta


def parse_clock(text, now):
    t = words_to_digits(text.lower().strip())
    if re.search(r"\bnoon\b", t):
        hours = [12]
        minute = 0
    elif re.search(r"\bmidnight\b", t):
        hours = [0]
        minute = 0
    else:
        m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?(?!\d)", t)
        if not m:
            return None
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        ap = (m.group(3) or "").replace(".", "")
        if hour > 23 or minute > 59:
            return None
        if ap == "pm" and hour < 12:
            hour += 12
        elif ap == "am" and hour == 12:
            hour = 0
        hours = [hour] if (ap or hour > 12 or hour == 0) else [hour % 12, hour % 12 + 12]
    best = None
    for h in hours:
        due = now.replace(hour=h, minute=minute, second=0, microsecond=0)
        if due <= now:
            due += timedelta(days=1)
        if best is None or due < best:
            best = due
    return best


def parse_reminder(t, now):
    rest = re.sub(r"^remind me\s*", "", t).strip()
    msg, when = "", None
    if re.match(r"(?:at|in)\s", rest):
        m = re.match(r"(?P<when>(?:at|in)\s+.+?)\s+(?:to|that)\s+(?P<msg>.+)$", rest)
        if m:
            when, msg = m.group("when"), m.group("msg")
        else:
            when = rest
    else:
        m = re.match(r"(?:to |that )?(?P<msg>.+)\s+(?P<when>(?:at|in)\s+[\w: ]+)$", rest)
        if m:
            when, msg = m.group("when"), m.group("msg")
    if not when:
        return None
    if when.startswith("in "):
        secs = parse_duration(when[3:])
        if secs is None:
            return None
        return now + timedelta(seconds=secs), msg.strip(), "in " + fmt_duration(secs)
    due = parse_clock(when[3:], now)
    if due is None:
        return None
    spoken = "at " + due.strftime("%I:%M %p").lstrip("0") + ("" if due.date() == now.date() else " tomorrow")
    return due, msg.strip(), spoken


def second_person(text):
    for pat, rep in ((r"\bi am\b", "you are"), (r"\bi'm\b", "you're"), (r"\bi've\b", "you've"),
                     (r"\bi'll\b", "you'll"), (r"\bi\b", "you"), (r"\bmy\b", "your"),
                     (r"\bme\b", "you"), (r"\bmine\b", "yours")):
        text = re.sub(pat, rep, text, flags=re.I)
    return text


# ---------------------------------------------------------------- commands
NUMWORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
            "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
            "nineteen": 19}


TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
        "eighty": 80, "ninety": 90}


UNIT_SECONDS = {"h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
                "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
                "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1}


YES_WORDS = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "do it", "go ahead",
             "yes please", "affirmative", "y"}


NO_WORDS = {"no", "nope", "nah", "cancel", "stop", "never mind", "nevermind", "dont", "don't",
            "do not", "negative", "n"}


def words_to_digits(text):
    text = re.sub(r"\bhalf an hour\b", "30 minutes", text)
    text = re.sub(r"\ban hour and a half\b", "90 minutes", text)
    text = re.sub(r"\b(an?) (hour|minute|second)s?\b", r"1 \2", text)
    tokens, out, i = text.split(), [], 0
    while i < len(tokens):
        w = tokens[i]
        if w in TENS:
            val = TENS[w]
            if i + 1 < len(tokens) and tokens[i + 1] in NUMWORDS and 0 < NUMWORDS[tokens[i + 1]] < 10:
                val += NUMWORDS[tokens[i + 1]]
                i += 1
            out.append(str(val))
        elif w in NUMWORDS:
            out.append(str(NUMWORDS[w]))
        else:
            out.append(w)
        i += 1
    return " ".join(out)


def parse_duration(text):
    t = words_to_digits(text.lower())
    total, found = 0.0, False
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b", t):
        total += float(num) * UNIT_SECONDS[unit]
        found = True
    if not found:
        m = re.search(r"\b(\d+(?:\.\d+)?)\b", t)
        if m:
            total, found = float(m.group(1)) * 60, True
    if not found or total < 1:
        return None
    return int(min(total, 24 * 3600))


def fmt_duration(seconds):
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append("%d hour%s" % (h, "" if h == 1 else "s"))
    if m:
        parts.append("%d minute%s" % (m, "" if m == 1 else "s"))
    if s or not parts:
        parts.append("%d second%s" % (s, "" if s == 1 else "s"))
    return " ".join(parts)


# ---- favourites (say "save this to favourites", "show my favourites" ...)
FAV_ADD = (r"(?:(?:save|add|put|keep|store|bookmark|pin)(?: it| this| that| the (?:picture|photo|image|pic|video))?"
           r"(?: (?:to|in|into|as))?(?: my)? favou?rites?"
           r"|(?:favou?rite|heart|star|bookmark)(?: it| this| that| the (?:picture|photo|image|pic|video))?)")
FAV_DEL = (r"(?:(?:remove|delete|take|drop)(?: it| this| that)?(?: (?:from|out of))?(?: my)? favou?rites?"
           r"|un(?:favou?rite|heart|star|bookmark)(?: it| this| that)?)")
FAV_SHOW = (r"(?:(?:show|open|see|view|list|display|pull up|bring up|go to)(?: me)?(?: all)?(?: my| the)?\s+"
            r"(?:favou?rites?|favou?rite (?:pictures|photos|images|pics|videos|clips)|saved (?:pictures|photos|images|pics|videos))"
            r"|(?:my )?favou?rites"
            r"|my favou?rite (?:pictures|photos|images|pics|videos|clips))")


ORDINAL_RE = (r"(?:(?:open|play|show|select|pick|choose|watch|go with|go for|take|view|see|give|get|"
              r"pull up|bring up|let me see|let me watch|i want|i'll take|i'd like|me|us|up|to see|to watch|to open)\s+)*"
              r"(?:the\s+|number\s+|no\s+|#\s*)*"
              r"(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|1st|2nd|3rd|\d{1,2}(?:th)?)"
              r"(?:\s+(?:one|1|video|picture|photo|image|result|pic|clip|vid))?")


SEARCH_VERB = r"(?:pull up|show me|show|find me|find|get me|get|display|bring up|look up|search for|search)"


ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
            "eighth": 8, "ninth": 9, "tenth": 10, "last": -1, "1st": 1, "2nd": 2, "3rd": 3}

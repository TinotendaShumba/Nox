"""What you can say for clipboard actions and for reading the screen. Pure text matching (no Qt)."""

import re

OBJ = (r"(?: (?:this|that|it|the clipboard|my clipboard|what i (?:just )?copied|the text|the copied text"
       r"|the text i copied|what i have copied))?")
STYLES = (r"formal|casual|friendly|professional|polite|simple|simpler|shorter|longer|clear|clearer|natural"
          r"|more formal|more casual|more friendly|more polite|more professional")

SCREEN = [
    ("error", r"(?:explain|what(?:'s| is| does)|help(?: me)? (?:with|fix))(?: this| the| that)? "
              r"(?:error|exception|warning|problem|message|bug|crash)(?: (?:on|in) (?:my |the )?screen)?(?: mean)?"
              r"|what(?:'s| is) wrong(?: here| with this)?|fix this error"),
    ("translate", r"translate (?:my |the )?screen|translate what(?:'s| is) on (?:my |the )?screen"),
    ("describe", r"what(?:'s| is) on (?:my |the )?screen|what am i looking at|describe (?:my |the )?screen"
                 r"|what do you see(?: on (?:my |the )?screen)?|look at (?:my |the )?screen|read (?:my |the )?screen"
                 r"|tell me about (?:my |the )?screen"),
    ("read", r"what does (?:this|it|that) say|read (?:this|that|it)(?: to me| out)?(?: (?:on|from) (?:the |my )?screen)?"
             r"|read the text(?: on (?:my |the )?screen)?"),
]


HANZI = r"(?:chinese |hanzi |kanji )?(?:character|char|hanzi|symbol|letter|word)"
ON = r"(?: (?:on|in) (?:my |the )?screen)?"
HANZI_SCREEN = [
    r"(?:explain|what(?:'s| is| does)|look up|search(?: for)?|tell me about|define|translate|read|identify)"
    r"(?: this| the| that| me)? " + HANZI + ON + r"(?: mean)?",
    r"what(?:'s| is) this " + HANZI + ON, r"what " + HANZI + r" is this" + ON, r"what does this " + HANZI + r" mean",
    r"(?:search(?: for)?(?: and explain)?|explain and search|search and explain)(?: this| that| the)? " + HANZI + ON,
    r"what(?:'s| is) this chinese" + ON, r"what does (?:this|that) chinese (?:say|mean)",
]
HANZI_CLIP = r"(?:explain|look up|define|translate)(?: the)? " + HANZI + r"s?(?: i (?:just )?copied| from (?:my )?clipboard| in (?:my )?clipboard)"
HANZI_TEXT = (r"(?:explain|look up|define|what(?:'s| is| does)|how do (?:you|i) (?:read|say)) (?:the )?(?:" + HANZI +
              r" )?([\u3400-\u9fff]+)(?: mean)?")


def parse_ai(t):
    """Returns ("clip", task, arg), ("screen", kind), ("hanzi", source, arg) or None."""
    m = re.fullmatch(HANZI_TEXT, t)
    if m:
        return ("hanzi", "text", m.group(1))
    if re.fullmatch(HANZI_CLIP, t):
        return ("hanzi", "clipboard", None)
    if any(re.fullmatch(rx, t) for rx in HANZI_SCREEN):
        return ("hanzi", "screen", None)
    for kind, rx in SCREEN:
        if re.fullmatch(rx, t):
            return ("screen", kind)
    if re.fullmatch(r"(?:summari[sz]e|sum up|tl;?dr|give me the gist of)" + OBJ, t):
        return ("clip", "summarize", None)
    m = re.fullmatch(r"translate" + OBJ + r"(?: (?:in)?to (?P<lang>[a-z ]+))?", t)
    if m:
        return ("clip", "translate", (m.group("lang") or "").strip() or None)
    if re.fullmatch(r"(?:fix|correct|proofread|check)(?: the| my)? (?:grammar|spelling|writing|text|typos|mistakes)"
                    r"(?: (?:of|in|for))?" + OBJ, t):
        return ("clip", "fix", None)
    m = re.fullmatch(r"(?:rewrite|rephrase|reword|redo)" + OBJ + r"(?: (?:in a |to be |so it's |so it is |to sound )?"
                     r"(?P<style>" + STYLES + r"))?", t)
    if m:
        return ("clip", "rewrite", (m.group("style") or "clearer").replace("more ", ""))
    m = re.fullmatch(r"make" + OBJ + r"(?: sound)?(?: more)? (?P<style>" + STYLES + r")", t)
    if m:
        return ("clip", "rewrite", m.group("style").replace("more ", ""))
    if re.fullmatch(r"explain" + OBJ + r"(?: simply| to me| in simple words)?", t):
        return ("clip", "explain", None)
    if re.fullmatch(r"(?:pinyin|romani[sz]e)(?: for| of)?" + OBJ + r"|how do (?:i|you) read" + OBJ, t):
        return ("clip", "pinyin", None)
    return None

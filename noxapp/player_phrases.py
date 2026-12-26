"""What you can say to the video player, playlists and "more results". Pure text matching (no Qt)."""

import re

UNIT = r"(seconds?|secs?|minutes?|mins?)"
MORE = (r"(?:more|more results|show more|load more|show me more|more pictures|more photos|more images|more videos"
        r"|more please|next page|another page|more of them|give me more|i want more|keep going)")
REOPEN = (r"(?:show|bring back|reopen|open|restore|bring up)(?: me)?(?: the)? "
          r"(?:results|hub|search results|last results|last search)(?: again)?")


def to_seconds(n, unit):
    n = int(n)
    return n * 60 if unit.startswith("min") else n


def parse_playlist(t):
    """"play my favourite videos" / "shuffle my favourites" -> True if shuffled, False if in order, None if neither."""
    if re.fullmatch(r"shuffle(?: all)?(?: my| the)?\s+favou?rite(?:s| videos| clips| ones)", t):
        return True
    if re.fullmatch(r"(?:play|watch|queue(?: up)?|start|put on)(?: me)?(?: all)?(?: of)?(?: my| the)?\s+"
                    r"favou?rite(?:s| videos| clips| ones)(?: (?:in )?(?:a )?(?:random order|shuffled?))?", t):
        return bool(re.search(r"random|shuffl", t))
    return None


def parse_player(tv, hub_active=False):
    """Commands for a playing video. tv is the cleaned sentence with number words turned into digits.
    Returns (action, value) for PlayerWindow.cmd_<action>, or None."""
    t = tv
    if re.fullmatch(r"(?:close|stop|exit|quit|hide|kill|shut)(?: the)? (?:player|video|movie|playback)"
                    r"|turn (?:it|the video|the player) off|that's enough|thats enough|i'm done watching|im done watching"
                    r"|stop watching", t):
        return ("close", None)
    if re.fullmatch(r"(?:restart|start over|replay|play it again|from the (?:start|beginning)|go to the (?:start|beginning))"
                    r"(?: it| the video| this| video)?", t):
        return ("restart", None)
    if re.fullmatch(r"(?:exit|leave|stop|close|turn off|get out of|back from|out of) full ?screen(?: mode)?"
                    r"|windowed(?: mode)?|un ?full ?screen", t):
        return ("exit_fullscreen", None)
    if re.fullmatch(r"(?:go |make it |switch to |enter |turn on |put it (?:in|on) )?full ?screen(?: mode)?"
                    r"|maximi[sz]e(?: it| the video| the player)?", t):
        return ("fullscreen", None)
    if re.fullmatch(r"mini ?(?:mode|player)|(?:go |switch to |make it )?(?:small|smaller|tiny|mini)(?: mode| player| window)?"
                    r"|shrink(?: it| the player| the video)?|minimi[sz]e(?: it| the video| the player)?|corner mode"
                    r"|picture in picture", t):
        return ("mini", None)
    if re.fullmatch(r"(?:big|bigger|normal|regular|restore|expand|large)(?: size| again| mode| player)?"
                    r"|make it (?:big|bigger|normal|large)|un ?mini|exit mini(?: mode| player)?|full size|normal size", t):
        return ("normal", None)
    m = re.fullmatch(r"(?:go|jump|seek|skip|start|move) to (?:minute )?(\d+):(\d{1,2})", t)
    if m:
        return ("seek_to", int(m.group(1)) * 60 + int(m.group(2)))
    m = re.fullmatch(r"(?:go|jump|seek|skip|move) to (\d+) ?(?:minutes?|mins?)(?: (?:and )?(\d+) ?(?:seconds?|secs?)?)?", t)
    if m:
        return ("seek_to", int(m.group(1)) * 60 + int(m.group(2) or 0))
    m = re.fullmatch(r"(?:go|jump|seek|skip|move) to (\d+) ?(?:seconds?|secs?)", t)
    if m:
        return ("seek_to", int(m.group(1)))
    if re.fullmatch(r"(?:go|jump|seek|skip|move) to (?:the )?(?:middle|halfway)(?: point)?", t):
        return ("seek_frac", 0.5)
    m = re.fullmatch(r"(?:skip|jump|go|move|fast forward|forward|seek|ahead)(?: (?:ahead|forward|on))?(?: by)? (\d+) ?" + UNIT, t)
    if m:
        return ("seek_by", to_seconds(m.group(1), m.group(2)))
    if re.fullmatch(r"(?:skip|forward|fast forward|ahead|jump ahead|go ahead|skip ahead|skip forward)(?: a bit| a little)?", t):
        return ("seek_by", 10)
    m = re.fullmatch(r"(?:back|go back|rewind|skip back|jump back|backwards?|go backwards?|rewind by)(?: by)?"
                     r"(?: (\d+) ?" + UNIT + r")?", t)
    if m:
        return ("seek_by", -(to_seconds(m.group(1), m.group(2)) if m.group(1) else 10))
    if re.fullmatch(r"next (?:video|clip|song)|skip (?:this|it|video|this video|to the next)|play (?:the )?next(?: (?:one|1)| video)?", t):
        return ("next", None)
    if not hub_active and re.fullmatch(r"next(?: (?:one|1))?", t):
        return ("next", None)
    if re.fullmatch(r"(?:previous|prev|last) (?:video|clip|song)|play (?:the )?(?:previous|last) (?:one|1|video)"
                    r"|go back to the (?:previous|last) (?:one|1|video)", t):
        return ("prev", None)
    if not hub_active and re.fullmatch(r"(?:previous|prev)(?: (?:one|1))?", t):
        return ("prev", None)
    m = re.fullmatch(r"(?:set |put )?(?:the )?(?:volume|sound)(?: level)? (?:to |at )?(\d{1,3})(?: percent| ?%)?", t)
    if m:
        return ("volume_set", min(100, int(m.group(1))))
    if re.fullmatch(r"(?:turn |make |set |put )?(?:the )?(?:volume |sound )?(?:up|louder)(?: a lot| a bit| a little| some)?"
                    r"|louder|turn it up|raise the volume", t):
        return ("volume_by", 10)
    if re.fullmatch(r"(?:turn |make |set |put )?(?:the )?(?:volume |sound )?(?:down|lower|quieter|softer)(?: a lot| a bit| a little| some)?"
                    r"|quieter|turn it down|lower the volume", t):
        return ("volume_by", -10)
    if re.fullmatch(r"unmute(?: it| the sound| the video| the volume| audio)?|sound on|turn the sound on", t):
        return ("unmute", None)
    if re.fullmatch(r"mute(?: it| the sound| the video| the volume| audio)?|sound off|turn the sound off|silence", t):
        return ("mute", None)
    if re.fullmatch(r"(?:pause|hold on|freeze|wait|stop)(?: it| the video| playback| this| playing)?", t):
        return ("pause", None)
    if re.fullmatch(r"(?:resume|continue|unpause|keep playing|carry on|go on|play|start|play it|play the video|play again)"
                    r"(?: it| the video| playing| playback)?", t):
        return ("resume", None)
    if re.fullmatch(r"what(?:'s| is| s) (?:this|playing|that)(?: video)?|what am i watching|what video is this"
                    r"|name of (?:this|the) video|what's this", t):
        return ("title", None)
    return None

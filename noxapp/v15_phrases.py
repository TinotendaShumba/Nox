"""What you can say for the daily briefing, file finding, pomodoro, nudges, auto outfit, plugins and the wake word."""

import re

from .chain import parse_target
from .files import looks_like_file_request


SAVER = (r"(?:i'm|im|i am) (?:leaving|going away|heading out|going out|stepping out|off now)(?: now| for now)?"
         r"|(?:start|activate|run|turn on|show|launch|put on)(?: the| my)? screen ?saver|screen ?saver(?: please| now| on)?"
         r"|(?:i'm|im|i am) (?:going to|gonna) (?:rest|sleep|bed|take a (?:nap|break|rest)|lie down)"
         r"|(?:(?:ok|okay|hey) )?(?:nox )?(?:my )?work(?:'s|s| is)? done(?: for today| for the day| now)?"
         r"|(?:i'm|im|i am) done (?:working|for (?:today|the day|now))|done for (?:today|the day)"
         r"|(?:i'll|ill|i will) be (?:right )?back|be right back|brb|(?:i'm|im|i am) (?:taking|going on) a break"
         r"|going to rest|time to rest|(?:i'm|im|i am) going to rest")


def parse_v15(t, files_active=False):
    """Returns (name, arg) or None."""
    if re.fullmatch(r"(?:run )?(?:a |the )?(?:self ?test|diagnostics?|health check|system check|checkup)|check yourself|check everything"
                    r"|what(?:'s| is) wrong with you|are you (?:ok|okay|working|ok nox)|run (?:a )?check|test yourself", t):
        return ("diagnostics", None)
    if re.fullmatch(SAVER, t):
        return ("screensaver", None)
    if files_active:
        if re.fullmatch(r"(?:show|reveal)(?: it| that| the (?:file|folder))? in (?:the |its )?(?:folder|explorer|file explorer)", t):
            return ("file_reveal", None)
        m = re.fullmatch(r"(?:open|pick|select|choose|launch)(?: me)?(?: (.+))", t)
        if m:
            target = parse_target(m.group(1))
            if target and target[0] == "n":
                return ("file_open", target[1])
    if re.fullmatch(r"good morning(?: nox)?|(?:my |the )?(?:daily |morning )?briefing|brief me(?: on my day)?"
                    r"|what(?:'s| is) my day (?:like|looking like)|how(?:'s| is) my day looking|start my day"
                    r"|what do i have (?:on )?today|what(?:'s| is) (?:on )?(?:for )?today", t):
        return ("briefing", None)
    m = re.fullmatch(r"(?:set|change|update) my (?:city|location|town) (?:to|as) (.+)|i live in (.+)|my city is (.+)", t)
    if m:
        city = next(g for g in m.groups() if g).strip()
        return ("city", " ".join(w[:1].upper() + w[1:] for w in city.split()))
    if re.fullmatch(r"(?:what(?:'s| is) )?the weather(?: like)?(?: today| now| outside)?|how(?:'s| is) the weather"
                    r"|weather(?: today| report| now)?|is it (?:raining|cold|hot)(?: outside)?", t):
        return ("weather", None)
    if re.fullmatch(r"(?:stop|end|cancel|quit)(?: the)? pomodoro(?: timer| session)?", t):
        return ("pomodoro_stop", None)
    if re.fullmatch(r"(?:start|begin|do|run)(?: a| the)? pomodoro(?: timer| session)?|pomodoro(?: time| mode)?", t):
        return ("pomodoro", None)
    if re.fullmatch(r"(?:stop|don't|dont|no more|turn off|disable) (?:nudging|nudge) me(?: please)?"
                    r"|stop (?:the )?(?:break )?(?:reminders|nudges)|turn off (?:the )?nudges", t):
        return ("nudges_off", None)
    if re.fullmatch(r"nudge me(?: again)?|turn on (?:the )?nudges|enable nudges|remind me to take breaks", t):
        return ("nudges_on", None)
    if re.fullmatch(r"(?:turn |switch )?off auto(?:matic)? outfits?|auto(?:matic)? outfits? off|stop changing (?:my |your )?outfit", t):
        return ("auto_outfit_off", None)
    if re.fullmatch(r"(?:turn |switch )?(?:on )?auto(?:matic)? outfits?(?: on| mode)?|change (?:my |your )?outfit"
                    r" (?:automatically|with the (?:time|weather))", t):
        return ("auto_outfit_on", None)
    if re.fullmatch(r"reload plugins?", t):
        return ("plugins_reload", None)
    if re.fullmatch(r"(?:list|show|what are)(?: my| the)? plugins?|what plugins do i have", t):
        return ("plugins_list", None)
    if re.fullmatch(r"(?:turn off|disable|stop)(?: the)? wake ?word|wake ?word off|stop listening for hey nox", t):
        return ("wake_off", None)
    if re.fullmatch(r"(?:turn on|enable|start|activate)(?: the)? wake ?word|wake ?word on|listen for hey nox|always listen", t):
        return ("wake_on", None)
    if looks_like_file_request(t):
        return ("files", t)
    return None

"""Varied replies: the same command gets a different line each time, so Nox sounds alive.

Every spoken line already goes through config.line(); that calls vary() first.
Add a new entry below to give any canned reply more variants. {t} is the name she calls you.
"""

import random
import re

# exact template -> alternatives (the original is always one of them)
EXACT = {
    "Done, {t}.": ["All done, {t}.", "Consider it done, {t}.", "Taken care of, {t}.", "Finished, {t}."],
    "Got it, {t}.": ["Understood, {t}.", "Right away, {t}.", "Yes, {t}."],
    "Okay, {t}.": ["Understood, {t}.", "Very well, {t}.", "As you say, {t}."],
    "Saved, {t}.": ["Safely stored, {t}.", "Tucked away, {t}.", "Saved it, {t}."],
    "Copied, {t}.": ["It's on the clipboard, {t}.", "Copied it, {t}.", "Clipboard's loaded, {t}."],
    "Pasted, {t}.": ["Landed, {t}.", "There you go, {t}.", "Pasted it in, {t}."],
    "Couldn't paste, {t}.": ["The paste slipped away, {t}.", "That paste failed, {t}.", "Nothing landed, {t}."],
    "Closed, {t}.": ["Hub dismissed, {t}.", "Back into the shadows, {t}.", "Put away, {t}."],
    "Opening, {t}.": ["Opening it up, {t}.", "One moment, {t}.", "On it, {t}."],
    "Nothing on screen yet, {t}.": ["Nothing to pick from yet, {t}.", "Ask me for pictures or videos first, {t}.",
                                    "The hub is empty, {t}."],
    "No results, {t}.": ["Found nothing, {t}.", "Came back empty-handed, {t}.", "Nothing turned up, {t}."],
    "Offline, {t}.": ["No internet, {t}.", "I can't reach the network, {t}.", "The net is down, {t}."],
    "Search failed, {t}.": ["The search stumbled, {t}.", "That search went wrong, {t}.", "Search broke, {t}."],
    "Save failed, {t}.": ["Couldn't save that, {t}.", "The save slipped, {t}.", "Saving failed, {t}."],
    "Copy failed, {t}.": ["Couldn't copy that, {t}.", "The copy slipped, {t}.", "Copying failed, {t}."],
    "Failed, {t}.": ["That didn't work, {t}.", "Something went wrong, {t}.", "No luck, {t}."],
    "Cancelled, {t}.": ["Stopped, {t}.", "Forget it, {t}.", "Never mind, {t}."],
    "Ready, {t}.": ["At your service, {t}.", "Awaiting orders, {t}.", "Listening, {t}.", "Right here, {t}."],
    "Nox, {t}.": ["Yes, {t}?", "I'm here, {t}.", "You called, {t}?", "Nox at your service, {t}."],
    "Hi, {t}.": ["Hello, {t}.", "Well met, {t}.", "Good to see you, {t}.", "There you are, {t}."],
    "Nice, {t}.": ["Splendid, {t}.", "Well done, {t}.", "Impressive, {t}."],
    "Dancing, {t}.": ["Watch these moves, {t}.", "Let's dance, {t}.", "Shadow dance, {t}."],
    "Sleeping, {t}.": ["Resting my eyes, {t}.", "Goodnight, {t}.", "Wake me if you need me, {t}."],
    "Up, {t}.": ["I'm awake, {t}.", "Back on duty, {t}.", "Awake and ready, {t}."],
    "Peeking, {t}.": ["Just a peek, {t}.", "Keeping watch, {t}.", "Sneaking a look, {t}."],
    "Bye, {t}.": ["Until next time, {t}.", "Back to the shadows, {t}.", "Goodbye, {t}."],
    "Mic on, {t}.": ["I'm listening, {t}.", "Ears open, {t}.", "Go ahead, {t}."],
    "Mic off, {t}.": ["Ears closed, {t}.", "Not listening, {t}.", "Muted, {t}."],
    "Captured, {t}.": ["Screenshot taken, {t}.", "Got the shot, {t}.", "Snap, {t}."],
    "Saved and copied, {t}.": ["Screenshot saved and on your clipboard, {t}.", "Snapped, saved and copied, {t}."],
    "Reloaded, {t}.": ["Settings refreshed, {t}.", "Fresh settings loaded, {t}.", "Reloaded it all, {t}."],
    "Chat cleared, {t}.": ["Chat wiped, {t}.", "Clean slate, {t}.", "Forgot that chat, {t}."],
    "Memory cleared, {t}.": ["Forgotten, {t}.", "Wiped clean, {t}.", "My memory is blank, {t}."],
    "Notes, {t}.": ["Here are your notes, {t}.", "Opening your notes, {t}."],
    "Notes cleared, {t}.": ["Notes gone, {t}.", "All notes erased, {t}."],
    "Noted, {t}.": ["Written down, {t}.", "I'll remember that, {t}.", "Added to your notes, {t}."],
    "5-minute break, {t}.": ["Five minutes to breathe, {t}.", "Break time, five minutes, {t}."],
    "Volume up, {t}.": ["Louder, {t}.", "Turning it up, {t}."],
    "Volume down, {t}.": ["Quieter, {t}.", "Turning it down, {t}."],
    "Next, {t}.": ["Skipping ahead, {t}.", "Next one, {t}."],
    "Previous, {t}.": ["Going back, {t}.", "Back one, {t}."],
    "Playing, {t}.": ["Music coming up, {t}.", "Let's play something, {t}."],
    "Locking, {t}.": ["Locking the screen, {t}.", "Securing the dojo, {t}."],
    "Unavailable, {t}.": ["Not available here, {t}.", "I can't reach that, {t}."],
    "No timers, {t}.": ["No timers running, {t}.", "Nothing is counting down, {t}."],
    "Cleared, {t}.": ["Wiped, {t}.", "All cleared, {t}."],
    "No notes, {t}.": ["You have no notes, {t}.", "The notebook is empty, {t}."],
    "No reminders, {t}.": ["No reminders, nothing to forget, {t}.", "Your reminders are empty, {t}."],
    "Nothing saved, {t}.": ["I don't know anything yet, {t}.", "My memory of you is empty, {t}."],
    "Timed out, {t}.": ["Too slow, {t}.", "I stopped waiting, {t}."],
    "Thinking, {t}.": ["Give me a moment, {t}.", "Still thinking, {t}."],
    "Ollama offline, {t}.": ["My brain is offline, {t}.", "I can't reach Ollama, {t}."],
    "Brain error, {t}.": ["My thoughts tangled, {t}.", "Something's wrong in my head, {t}."],
    "Focus stopped, {t}.": ["Focus mode off, {t}.", "Back to normal, {t}."],
    "No focus timer, {t}.": ["No focus session running, {t}.", "You're not in focus mode, {t}."],
    "Focus complete, {t}.": ["Well done, focus complete, {t}.", "Session complete, {t}."],
    "Unrecognized command, {t}.": ["I didn't catch that, {t}.", "That one's beyond me, {t}.", "Say that again, {t}?"],
    "Downloading, {t}.": ["Fetching it now, {t}.", "Downloading, one moment, {t}."],
    "Download failed, {t}.": ["The download broke, {t}.", "Couldn't download that, {t}."],
    # favourites and the hub
    "Added to favourites, {t}.": ["Favourited, {t}.", "Kept it for you, {t}.", "A fine choice, {t}."],
    "Removed from favourites, {t}.": ["Dropped it, {t}.", "No longer a favourite, {t}."],
    "Already a favourite, {t}.": ["That one's already saved, {t}.", "Already in your favourites, {t}."],
    "Not a favourite, {t}.": ["That wasn't a favourite, {t}.", "It isn't in your favourites, {t}."],
    "No favourites yet, {t}.": ["Your favourites are empty, {t}.", "Nothing saved to favourites yet, {t}."],
    "That's everything I found, {t}.": ["That's all there is, {t}.", "I've run out of results, {t}."],
    "That was the last one, {t}.": ["That's the end of the queue, {t}.", "No more videos in the queue, {t}."],
    "No favourite videos yet, {t}.": ["You haven't saved any favourite videos, {t}.", "Your favourite videos list is empty, {t}."],
    "The video player isn't available, so I opened it in your browser, {t}.": ["I can't use the player, so it's open in your browser, {t}."],
    "That video won't play here, so I opened it in your browser, {t}.": ["That one wouldn't play here, so it's in your browser, {t}.",
                                                                       "I couldn't play that, so I opened your browser, {t}."],
    "Link copied, {t}.": ["The link is on your clipboard, {t}.", "Copied the link, {t}."],
}

# regex -> alternatives; {0}, {1} ... are the captured groups
THEMES = "Shadow|Crimson|Ocean|Sakura|Forest|Golden"
PATTERNS = [
    (r"Opening (.+), \{t\}\.", ["Opening {0}, {t}.", "{0} coming right up, {t}.", "Launching {0}, {t}.",
                                "On it, opening {0}, {t}."]),
    (r"Closing (.+), \{t\}\.", ["Closing {0}, {t}.", "Shutting {0}, {t}.", "{0} is going down, {t}."]),
    (r"Unknown app: (.+), \{t\}\.", ["Unknown app: {0}, {t}.", "I don't know {0}, {t}.",
                                     "{0}? Never heard of it, {t}."]),
    (r"Timer (.+), \{t\}\.", ["Timer {0}, {t}.", "{0}, counting down, {t}.", "Timer set for {0}, {t}.",
                              "I'll tap your shoulder in {0}, {t}."]),
    (r"Focus (.+), \{t\}\.", ["Focus {0}, {t}.", "Focus mode, {0}, {t}.", "{0} of focus, I'll guard the door, {t}."]),
    (r"Volume (\d+)%, \{t\}\.", ["Volume {0}%, {t}.", "Setting volume to {0}%, {t}.", "{0}% volume, {t}."]),
    (r"Brightness (\d+)%, \{t\}\.", ["Brightness {0}%, {t}.", "Setting brightness to {0}%, {t}.",
                                     "{0}% brightness, {t}."]),
    (r"Pictures: (.+)\.\.\.", ["Pictures: {0}...", "Looking for {0}...", "Let me find {0}..."]),
    (r"Videos: (.+)\.\.\.", ["Videos: {0}...", "Hunting for {0} videos...", "Let me find {0}..."]),
    (r"(\d+) results, \{t\}\.", ["{0} results, {t}.", "Found {0}, {t}.", "Here are {0}, {t}."]),
    (r"(\d+) more, \{t\}\.", ["{0} more, {t}.", "Here are {0} more, {t}.", "{0} more for you, {t}."]),
    (r"Only (\d+) results, \{t\}\.", ["Only {0} results, {t}.", "I only found {0}, {t}.", "Just {0} here, {t}."]),
    (r"Playing #(\d+), \{t\}\.", ["Playing #{0}, {t}.", "Number {0}, coming up, {t}.", "Playing number {0}, {t}."]),
    (r"#(\d+), \{t\}\.", ["#{0}, {t}.", "Number {0}, {t}.", "Here's number {0}, {t}."]),
    (r"(%s), \{t\}\." % THEMES, ["{0}, {t}.", "{0} outfit, {t}.", "Changing into {0}, {t}.", "{0} it is, {t}."]),
]
COMPILED = [(re.compile(p), v) for p, v in PATTERNS]

_last = {}


def _fill(variant, groups):
    starts_with_group = variant.startswith("{")
    for i, g in enumerate(groups):
        variant = variant.replace("{%d}" % i, g)
    if starts_with_group and variant[:1].islower():
        variant = variant[0].upper() + variant[1:]
    return variant


def _choose(key, options):
    if len(options) == 1:
        return options[0]
    avoid = _last.get(key)
    pool = [o for o in options if o != avoid] or options
    pick = random.choice(pool)
    _last[key] = pick
    return pick


def vary(template):
    """Return a fresh wording for a canned reply (or the text unchanged if it has no variants)."""
    options = EXACT.get(template)
    if options:
        return _choose(template, [template] + options)
    for rx, variants in COMPILED:
        m = rx.fullmatch(template)
        if m:
            key = rx.pattern
            return _choose(key + "|" + template, [_fill(v, m.groups()) for v in variants])
    return template

"""The command brain: turns what you say into actions (apps, timers, notes, hub, paste ...)."""

import difflib
import re
from datetime import datetime
from urllib.parse import quote_plus

from .ai_phrases import parse_ai
from .chain import UNDO, describe, parse_chain
from .parsing import (
    FAV_ADD, FAV_DEL, FAV_SHOW, NO_WORDS, ORDINALS, ORDINAL_RE, SEARCH_VERB, YES_WORDS, fmt_duration, parse_duration,
    parse_reminder, words_to_digits,
)
from .pc_phrases import parse_pc
from .player_phrases import MORE, REOPEN, parse_player, parse_playlist
from .study import parse_study
from .v15_phrases import parse_v15
from .theme import THEME_ALIASES
from .util import clamp
from .hub.search import clean_query, useful_query


class Reply:
    def __init__(self, text="", action=None, confirm=None, fail=None, wave=False, brain=None):
        self.text, self.action, self.confirm, self.fail, self.wave = text, action, confirm, fail, wave
        self.brain = brain


class Commands:
    def __init__(self, host, config):
        self.host = host
        self.refresh(config)

    @staticmethod
    def compact(s):
        return re.sub(r"[\s\-_.]+", "", s.lower())

    def refresh(self, config):
        self.apps = config.get("apps") or {}
        self.alias_map = {}
        for key, app in self.apps.items():
            for name in [key] + list(app.get("aliases", [])):
                self.alias_map[self.compact(name)] = key

    def find_app(self, name):
        c = self.compact(name)
        if not c:
            return None
        if c in self.alias_map:
            key = self.alias_map[c]
            return key, self.apps[key]
        if len(c) >= 3:
            for alias, key in self.alias_map.items():
                if len(alias) >= 4 and (alias in c or c in alias):
                    return key, self.apps[key]
        close = difflib.get_close_matches(c, list(self.alias_map), n=1, cutoff=0.72)
        if close:
            key = self.alias_map[close[0]]
            return key, self.apps[key]
        return None

    @staticmethod
    def clean(text):
        t = text.lower().strip()
        t = re.sub(r"[?!.,;]+", " ", t)
        t = re.sub(r"\s+", " ", t).strip()
        t = t.replace("young master", " ").strip()
        t = re.sub(r"^(?:(?:hey|hi|ok|okay|yo)\s+)?nox\b\s*", "", t)
        for _ in range(2):
            t = re.sub(r"^(?:please|can you|could you|would you|will you|i want you to|i need you to|"
                       r"go ahead and|just)\s+", "", t).strip()
        t = re.sub(r"\s+(?:please|for me|now)$", "", t).strip()
        return t

    def yes_no(self, text):
        t = self.clean(text)
        if t in YES_WORDS:
            return True
        if t in NO_WORDS:
            return False
        return None

    def open_reply(self, name):
        host = self.host
        found = self.find_app(name)
        if not found:
            return Reply("Unknown app: %s, {t}." % name)
        key, app = found
        r = Reply("Opening %s, {t}." % key,
                  action=lambda k=key, a=app: host.launch(k, a),
                  fail="Failed to open %s, {t}." % key)
        if app.get("confirm"):
            r.confirm = "Open %s, {t}?" % key
        return r

    def handle(self, text):
        host = self.host
        t = self.clean(text)
        if not t:
            return Reply()
        now = datetime.now()

        if re.fullmatch(r"help|commands|what can you do|what do you do|how do you work", t):
            return Reply("Apps, routines, windows, files, git, videos, clipboard, screen, Chinese, briefing, {t}.")
        if re.fullmatch(r"(?:what|which) apps?(?: do you know| can you open)?|list (?:my )?apps|apps", t):
            names = sorted(self.apps)
            shown = ", ".join(names[:8]) + ("..." if len(names) > 8 else "")
            return Reply(shown if names else "No apps, {t}.")
        if re.fullmatch(r"forget(?: everything| our chat| this| all)?|clear (?:the )?chat|start over", t):
            return Reply("Chat cleared, {t}.", action=host.brain_forget)
        if re.fullmatch(r"reload(?: my)?(?: settings| config| apps)?", t):
            return Reply("Reloaded, {t}.", action=host.reload_config)

        # ---- nickname (before 'remember to' note rules)
        m = re.search(r"\b(?:call me|my nickname is|from now on call me|you can call me|address me as)\s+(.+)$",
                      text.strip(), re.I)
        if m:
            name = re.sub(r"[^\w' \-]", "", m.group(1)).strip()[:30]
            if name:
                return Reply("Okay, %s." % name, action=lambda n=name: host.set_nickname(n))
        if re.fullmatch(r"what do you (?:remember|know)(?: about me)?|do you remember (?:me|anything)", t):
            return Reply("", action=host.recall_say)
        if re.fullmatch(r"forget (?:everything |all )?(?:about me|my memories|what i (?:told|said)(?: you)?)"
                        r"|clear my memories|forget me", t):
            return Reply("Memory cleared, {t}.", action=host.forget_facts,
                         confirm="Forget memories, {t}?")
        if re.match(r"remember (?:that )?(?:i|my|me|we|i'm|i am|i've|i'll)\b", t):
            fact = re.sub(r"^.*?\bremember\s+(?:that\s+)?", "", text.strip(), count=1, flags=re.I)[:120]
            return Reply("Saved, {t}.", action=lambda f=fact: host.remember(f))

        # ---- quick notes
        if re.fullmatch(r"open (?:my )?notes(?: file)?", t):
            return Reply("Notes, {t}.", action=host.open_notes, fail="Couldn't open notes, {t}.")
        if re.fullmatch(r"(?:read|show|what are|what's in|list) (?:me )?(?:my )?notes", t):
            return Reply("", action=host.read_notes_say)
        if re.fullmatch(r"(?:clear|delete|erase) (?:all )?(?:my )?notes", t):
            return Reply("Notes cleared, {t}.", action=host.clear_notes, confirm="Clear notes, {t}?")
        if re.match(r"(?:(?:take|make|add|write|jot)(?: down)? (?:a )?note|note\b|write down|jot down|remember to)", t):
            m = re.search(r"(?:(?:take|make|add|write|jot)(?: down)? (?:a )?note(?: to self)?|note|write down|"
                          r"jot down|remember to)[:,]?\s*(.*)$", text.strip(), re.I)
            body = m.group(1).strip() if m else ""
            if not body:
                return Reply("Note what, {t}?")
            return Reply("Noted, {t}.", action=lambda b=body: host.add_note(b))

        # ---- reminders
        if re.fullmatch(r"(?:what(?:'s| are)? |show |list |any |do i have any )?(?:my )?reminders?", t):
            return Reply("", action=host.list_reminders_say)
        if re.fullmatch(r"(?:clear|cancel|delete) (?:all )?(?:my )?reminders?", t):
            return Reply("", action=host.clear_reminders_say)
        if t.startswith("remind me"):
            parsed = parse_reminder(t, now)
            if not parsed:
                return Reply("When, {t}?")
            due, msg, spoken = parsed
            text_back = "Reminder%s %s, {t}." % ((" to " + msg) if msg else "", spoken)
            return Reply(text_back, action=lambda ts=due.timestamp(), m_txt=msg: host.add_reminder(ts, m_txt))

        # ---- focus mode and breaks
        if re.fullmatch(r"(?:stop|end|cancel|quit) (?:the |my )?(?:focus|pomodoro)(?: mode| session| timer)?", t):
            return Reply("", action=host.cancel_focus_say)
        m = re.fullmatch(r"(?:start |begin |enter |turn on )?(?:a )?(?:focus|pomodoro)(?: mode| session| timer)?"
                         r"(?: for (.+))?", t)
        if m:
            secs = parse_duration(m.group(1)) if m.group(1) else None
            secs = secs or 25 * 60
            return Reply("Focus %s, {t}." % fmt_duration(secs), action=lambda s=secs: host.start_focus(s))
        if re.fullmatch(r"(?:take |have )?(?:a )?(?:short |quick )?break(?: time)?", t):
            return Reply("5-minute break, {t}.", action=lambda: host.start_timer(300))

        if re.fullmatch(r"(?:test|demo|show|try)(?: the| a)?(?: fake)? (?:download|progress)(?: bar| card)?", t):
            return Reply("", action=host.demo_download)

        # ---- playlists, "more results", and the video player
        shuffled = parse_playlist(t)
        if shuffled is not None:
            return Reply("", action=lambda s=shuffled: host.play_favourites(s))
        if re.fullmatch(REOPEN, t):
            return Reply("", action=host.hub_reopen)
        if re.fullmatch(MORE, t):
            if host.hub_active():
                return Reply("", action=host.hub_more)
            if re.fullmatch(r"more (?:results|pictures|photos|images|videos)|next page|another page", t):
                return Reply("Nothing on screen yet, {t}.")
        if host.player_active():
            act = parse_player(words_to_digits(t), host.hub_active())
            if act:
                return Reply("", action=lambda a=act: host.player_cmd(*a))

        # ---- clipboard actions and screen reading, Chinese study, briefing / files / pomodoro / wake word, plugins
        ai = parse_ai(t)
        if ai:
            if ai[0] == "hanzi":
                return Reply("", action=lambda a=ai: host.do_hanzi(a[1], a[2]))
            if ai[0] == "clip":
                return Reply("", action=lambda a=ai: host.do_clip(a[1], a[2]))
            return Reply("", action=lambda a=ai: host.do_screen(a[1]))
        study_cmd = parse_study(t, host.study_active())
        if study_cmd:
            return Reply("", action=lambda s=study_cmd: host.do_study(s[0], s[1]))
        extra = parse_v15(t, host.files_active())
        if extra:
            return Reply("", action=lambda e=extra: host.do_v15(e[0], e[1]))
        pc = parse_pc(t, host.routines_map())
        if pc:
            return Reply("", action=lambda p=pc: host.do_pc(p[0], p[1]), confirm=pc[2])
        plugin = host.plugin_match(t)
        if plugin:
            return Reply("", action=lambda p=plugin: host.plugin_run(*p))

        # ---- undo
        if re.fullmatch(UNDO, t):
            return Reply("", action=host.undo_last)

        # ---- sentences with several steps ("copy the second one and paste it in Word", "open the third one in browser")
        parsed = parse_chain(t, self.find_app, host.hub_active())
        if parsed is not None:
            steps, problem = parsed
            if problem == "nohub":
                return Reply("Nothing on screen yet, {t}.")
            return Reply("", action=lambda s=steps: host.run_chain(s))

        # ---- paste (whatever is on the clipboard, e.g. a picture Nox copied) into an app
        m = re.fullmatch(r"(?:open|launch|start)\s+(?:up\s+)?(?:the\s+|my\s+)?(.+?)\s+and\s+paste"
                         r"(?:\s+(?:it|that|this|the (?:picture|photo|image|pic)))?(?:\s+(?:in|into|there|here))?", t)
        if not m:
            m = re.fullmatch(r"paste(?:\s+(?:it|that|this|the (?:picture|photo|image|pic)))?"
                             r"(?:\s+(?:in|into|in to|on|onto|to|inside))?(?:\s+(?:the|my))?(?:\s+(.+?))?"
                             r"(?:\s+(?:document|doc|file|app|window|page))?", t)
        if m:
            name = (m.group(1) or "").strip()
            if name in ("", "here", "there", "it", "this", "that", "document", "file", "page", "window"):
                return Reply("", action=lambda: host.paste_to())
            found = self.find_app(name)
            if not found:
                return Reply("Unknown app: %s, {t}." % name)
            key, app = found
            return Reply("", action=lambda k=key, a=app: host.paste_to(k, a))

        # ---- favourites
        if re.fullmatch(FAV_SHOW, t):
            kind = "videos" if re.search(r"video|clip", t) else ("images" if re.search(r"picture|photo|image|pic", t) else None)
            return Reply("", action=lambda k=kind: host.show_favourites(k))

        # ---- the hub: pictures and videos
        if host.hub_active():
            if re.fullmatch(FAV_ADD, t):
                return Reply("", action=lambda: host.hub_favourite(True))
            if re.fullmatch(FAV_DEL, t):
                return Reply("", action=lambda: host.hub_favourite(False))
            tv2 = words_to_digits(t)
            m = re.fullmatch(ORDINAL_RE, tv2)
            if m:
                g = m.group(1)
                n = ORDINALS.get(g) or int(re.sub(r"\D", "", g))
                return Reply("", action=lambda num=n: host.hub_pick(num))
            if re.fullmatch(r"next(?: one| picture| photo| image| video| result)?", t):
                return Reply("", action=lambda: host.hub_move(1))
            if re.fullmatch(r"(?:previous|back|go back)(?: one| picture| photo| image| video| result)?", t):
                return Reply("", action=lambda: host.hub_move(-1))
            if re.fullmatch(r"(?:copy|copy it|copy this|copy that|copy picture|copy photo|copy image)(?: to clipboard)?", t):
                return Reply("", action=host.hub_copy)
            if re.fullmatch(r"(?:close|hide|dismiss|exit)(?: this| it| the)?(?: hub| panel| window| results| pictures| videos| photos)?"
                            r"|that's all|thats all|i'm done|im done", t):
                return Reply("Closed, {t}.", action=host.hub_close)
            if re.fullmatch(r"(?:open|show)(?: it| this| that)?(?: in| on)?(?: my| the)? browser|open (?:it|this|that|the page)", t):
                return Reply("Opening, {t}.", action=host.hub_open_page)
            if re.fullmatch(r"(?:save|download)(?: it| this| that)?(?: picture| photo| image)?", t):
                return Reply("", action=host.hub_save)
            if re.fullmatch(r"(?:play|watch)(?: it| this| that| the video)?", t):
                return Reply("", action=host.hub_play)
        if re.fullmatch(ORDINAL_RE, words_to_digits(t)) or re.fullmatch(FAV_ADD, t):
            return Reply("Nothing on screen yet, {t}.")
        m = (re.fullmatch(r"(?:%s\s+)?(?:some |a few |a |the )?(?:pictures|photos|images|pics)(?: of| for| about)?\s+(.+)"
                          % SEARCH_VERB, t)
             or re.fullmatch(r"(?:%s\s+)?(?!(?:open|close|take|save|send|delete|upload|print)\b)(.+?)\s+"
                             r"(?:pictures|photos|images|pics)" % SEARCH_VERB, t))
        q = useful_query(m.group(1)) if m else ""
        if q:
            return Reply("Pictures: %s..." % q, action=lambda qry=q: host.show_images(qry),
                         fail="Searching, {t}.")
        m = re.fullmatch(r"(?:show me|find me|teach me|show|find) how to (.+)", t)
        if m:
            q = "how to " + clean_query(m.group(1))
            return Reply("Videos: %s..." % q, action=lambda qry=q: host.show_videos(qry),
                         fail="Searching, {t}.")
        m = (re.fullmatch(r"(?:(?:pull up|show me|show|find me|find|get me|get|play|search for|search|look up)\s+)?"
                          r"(?:some |a few |a |the )?(?:youtube )?(?:videos?|tutorials?|clips?)"
                          r"(?: on| about| of| for)?\s+(.+)", t)
             or re.fullmatch(r"(?:pull up|show me|show|find me|find|get me|get|play)\s+(.+?)\s+(?:videos?|tutorials?)", t))
        q = useful_query(m.group(1)) if m else ""
        if q:
            if "tutorial" in t and "tutorial" not in q:
                q += " tutorial"
            return Reply("Videos: %s..." % q, action=lambda qry=q: host.show_videos(qry),
                         fail="Searching, {t}.")

        # ---- microphone
        if re.fullmatch(r"stop listening|mic off|(?:turn off|mute|disable) (?:the )?(?:mic|microphone)", t):
            return Reply("Mic off, {t}.", action=lambda: host.set_mic(False))
        if re.fullmatch(r"start listening|mic on|(?:turn on|unmute|enable) (?:the )?(?:mic|microphone)", t):
            return Reply("Mic on, {t}.", action=lambda: host.set_mic(True))
        if re.fullmatch(r"listen|listen to me|voice mode|start voice", t):
            return Reply("", action=host.listen_now)

        # ---- your computer
        if re.fullmatch(r"(?:take |grab )?(?:a )?(?:screenshot|screen shot|screen capture|capture (?:the )?screen)", t):
            return Reply("Captured, {t}.", action=host.take_screenshot)
        if re.fullmatch(r"(?:(?:how|what)(?:'s| is) )?(?:my )?battery(?: (?:level|status|life|percentage|percent))?"
                        r"|(?:check )?(?:my )?battery(?: check)?|how much battery(?: do i have| is left| left)?", t):
            return Reply("", action=host.battery_say)
        if (re.fullmatch(r"(?:check |how is |how's )(?:my )?(?:cpu|ram|memory|pc|computer|laptop|system)(?: doing)?", t)
                or re.fullmatch(r"(?:my )?(?:cpu|ram|memory|system|pc|computer|laptop)(?: and (?:cpu|ram|memory))?"
                                r" (?:check|status|usage|stats|performance)", t)
                or re.fullmatch(r"system status|performance check|pc status", t)):
            return Reply("", action=host.system_status_say)

        tv = words_to_digits(t)
        m = re.fullmatch(r"(?:set |put |make )?(?:the )?(?:volume|sound)(?: level)? (?:to |at )?(\d{1,3})(?: percent| %)?", tv)
        if m:
            pct = int(clamp(int(m.group(1)), 0, 100))
            return Reply("Volume %d%%, {t}." % pct, action=lambda p=pct: host.volume_set(p),
                         fail="Windows only, {t}.")
        if re.fullmatch(r"(?:turn |make |set )?(?:the )?(?:volume |sound )?(?:up|louder)(?: a lot| a bit| a little| some)?"
                        r"|turn it up|louder", t):
            steps = 10 if "a lot" in t else 2 if re.search(r"a bit|a little|some", t) else 5
            return Reply("Volume up, {t}.", action=lambda st=steps: host.volume_step("volup", st),
                         fail="Windows only, {t}.")
        if re.fullmatch(r"(?:turn |make |set )?(?:the )?(?:volume |sound )?(?:down|lower|quieter)(?: a lot| a bit| a little| some)?"
                        r"|turn it down|quieter", t):
            steps = 10 if "a lot" in t else 2 if re.search(r"a bit|a little|some", t) else 5
            return Reply("Volume down, {t}.", action=lambda st=steps: host.volume_step("voldown", st),
                         fail="Windows only, {t}.")
        if re.fullmatch(r"(?:mute|unmute)(?: the)?(?: sound| volume| audio| music)?", t):
            return Reply("Done, {t}.", action=lambda: host.media_key("mute"),
                         fail="Windows only, {t}.")
        if re.fullmatch(r"(?:play|pause|resume)(?: the)?(?: music| song| video| media| playback)?", t):
            ensure_music = t.startswith("play") and ("music" in t or "song" in t)
            return Reply("Playing, {t}." if ensure_music else "Done, {t}.",
                         action=lambda em=ensure_music: host.play_media_action(em),
                         fail="Windows only, {t}.")
        if re.fullmatch(r"(?:next|skip)(?: the| this)?(?: song| track)?|skip", t):
            return Reply("Next, {t}.", action=lambda: host.media_key("next"),
                         fail="Windows only, {t}.")
        if re.fullmatch(r"(?:previous|last|go back a?)(?: song| track)|previous", t):
            return Reply("Previous, {t}.", action=lambda: host.media_key("prev"),
                         fail="Windows only, {t}.")
        m = re.fullmatch(r"(?:set )?(?:the )?(?:screen )?brightness (?:to |at )?(\d{1,3})(?: percent| %)?", tv)
        if m:
            pct = int(clamp(int(m.group(1)), 0, 100))
            return Reply("Brightness %d%%, {t}." % pct, action=lambda p=pct: host.brightness_change(None, p),
                         fail="Windows laptops only, {t}.")
        if re.fullmatch(r"(?:turn |make )?(?:the )?(?:screen )?brightness (?:up|higher)|brighter|make it brighter", t):
            return Reply("", action=lambda: host.brightness_change(+20, None))
        if re.fullmatch(r"(?:turn |make )?(?:the )?(?:screen )?brightness (?:down|lower)|dim(?: the)?(?: screen)?|dimmer|make it dimmer", t):
            return Reply("", action=lambda: host.brightness_change(-20, None))

        # ---- fun: dancing, cheering, looks
        if re.fullmatch(r"(?:dance|do a dance|dance for me|show me a dance|boogie|let's dance)", t):
            return Reply("Dancing, {t}.", action=host.dance_now)
        if re.fullmatch(r"cheer|celebrate|yay|party|hooray|cheer for me", t):
            return Reply("Nice, {t}.", action=host.cheer_now)
        if re.fullmatch(r"(?:change|switch|new|next)(?: to)?(?: your| the)?(?: next| new)? (?:outfit|look|colou?rs?|style)", t):
            return Reply("", action=host.next_theme)
        m = (re.fullmatch(r"(?:wear|use|switch to|change to|put on|go) (?:the )?(shadow|crimson|ocean|sakura|forest|golden|gold|"
                          r"red|blue|pink|green|purple|default|normal)(?: outfit| theme| look| colou?rs?)?", t)
             or re.fullmatch(r"(?:change|switch|set|put on|wear|use) (?:your |the )?(?:outfit|theme|look|colou?rs?) (?:to )?"
                             r"(shadow|crimson|ocean|sakura|forest|golden|gold|red|blue|pink|green|purple|default|normal)", t))
        if m:
            name = THEME_ALIASES.get(m.group(1), m.group(1))
            return Reply("%s, {t}." % name.capitalize(), action=lambda c=name: host.set_theme(c))
        m = re.fullmatch(r"season (off|on|auto|winter|spring|summer|autumn|fall)", t)
        if m:
            mode = {"on": "auto", "fall": "autumn"}.get(m.group(1), m.group(1))
            return Reply("Season: %s, {t}." % mode, action=lambda md=mode: host.set_season(md))

        if (re.fullmatch(r"(?:quit|exit|close|stop|kill)\s+(?:nox|yourself)", t)
                or re.fullmatch(r"quit|exit|goodbye|good bye|bye|bye bye|go away", t)):
            return Reply("Bye, {t}.", action=host.quit_app, confirm="Quit, {t}?")

        if re.fullmatch(r"(?:shut ?down|power off|turn off)(?: the)?(?: (?:computer|pc|laptop|machine|system))?", t):
            return Reply("Shutdown in 30s, {t}.",
                         action=lambda: host.run_system("shutdown"),
                         confirm="Shut down in 30s, {t}?",
                         fail="Windows only, {t}.")
        if re.fullmatch(r"(?:restart|reboot)(?: the)?(?: (?:computer|pc|laptop|machine|system))?", t):
            return Reply("Restart in 30s, {t}.",
                         action=lambda: host.run_system("restart"),
                         confirm="Restart in 30s, {t}?",
                         fail="Windows only, {t}.")
        if re.fullmatch(r"(?:cancel|abort|stop)(?: the)? (?:shut ?down|restart|reboot)", t):
            return Reply("Cancelled, {t}.", action=lambda: host.run_system("abort"),
                         fail="Nothing to cancel, {t}.")
        if re.fullmatch(r"lock(?: the)?(?: (?:computer|pc|laptop|screen|system))?", t):
            return Reply("Locking, {t}.", action=lambda: host.run_system("lock"),
                         fail="Windows only, {t}.")

        if "timer" in t or "countdown" in t:
            if re.search(r"\b(?:cancel|stop|clear|delete|remove)\b", t):
                return Reply("", action=host.cancel_timers_say)
            if re.search(r"\b(?:left|remaining|how much|how long|check|status|list)\b", t):
                return Reply("", action=host.timers_say)
            seconds = parse_duration(t)
            if seconds is None:
                return Reply("Duration, {t}?")
            return Reply("Timer %s, {t}." % fmt_duration(seconds), action=lambda s=seconds: host.start_timer(s))

        if re.search(r"\bwhat time\b|\bthe time\b|^time$|\bcurrent time\b", t):
            return Reply("%s, {t}." % now.strftime("%I:%M %p").lstrip("0"))
        if re.search(r"\bwhat(?:'s| is)? (?:the |today'?s )?(?:date|day)\b|\bwhat day\b|^date$|^today$|\btoday'?s date\b", t):
            return Reply("%s, {t}." % (now.strftime("%A, %B ") + str(now.day) + now.strftime(", %Y")))

        m = re.match(r"(?:search(?: google| the web)? for|search|google|look up)\s+(.+)", t)
        if m:
            url = "https://www.google.com/search?q=" + quote_plus(m.group(1))
            return Reply("Searching %s, {t}." % m.group(1), action=lambda u=url: host.open_url(u))

        m = re.match(r"(?:close|quit|exit|kill|end)\s+(?:the\s+|my\s+)?(.+?)(?:\s+(?:app|application|program))?$", t)
        if m:
            found = self.find_app(m.group(1))
            if not found:
                return Reply("Unknown app: %s, {t}." % m.group(1))
            key, app = found
            if not app.get("process"):
                return Reply("No process set for %s, {t}." % key)
            return Reply("Closing %s, {t}." % key, action=lambda p=app["process"]: host.close_process(p),
                         confirm="Close %s, {t}?" % key,
                         fail="Couldn't close %s, {t}." % key)

        m = re.match(r"(?:open|launch|start|run|fire up|bring up|pull up|load)\s+(?:up\s+)?(?:the\s+|my\s+)?"
                     r"(.+?)(?:\s+(?:app|application|program))?$", t)
        if m:
            return self.open_reply(m.group(1))

        if re.fullmatch(r"(?:hi|hello|hey|yo|good (?:morning|afternoon|evening))(?: there)?", t):
            return Reply("Hi, {t}.", action=host.wave_now, wave=True)
        if re.fullmatch(r"thanks|thank you|thank you so much|thanks a lot|cheers", t):
            return Reply("Okay, {t}.")
        if re.fullmatch(r"how are you(?: doing)?|how are you today", t):
            return Reply("Ready, {t}.")
        if re.fullmatch(r"who are you|what are you|what is your name|what's your name", t):
            return Reply("Nox, {t}.")
        if re.fullmatch(r"go to sleep|sleep|take a nap|nap|good night|goodnight", t):
            return Reply("Sleeping, {t}.", action=host.go_sleep)
        if re.fullmatch(r"wake up|wake", t):
            return Reply("Up, {t}.", action=host.wake)
        if re.fullmatch(r"hide|go hide|peek|play hide and seek", t):
            return Reply("Peeking, {t}.", action=host.peek_now)
        if re.search(r"smoke bomb|vanish|disappear|teleport", t):
            return Reply("", action=host.smoke_bomb)
        if re.search(r"kunai|dagger|show (?:me )?your skills?", t):
            return Reply("Ready, {t}.", action=host.dagger_now)

        found = self.find_app(t) if len(t) <= 24 and t in self.alias_map_plain() else None
        if found:
            return self.open_reply(t)

        if host.study_active():
            return Reply("", action=lambda: host.do_study_answer(t))
        return Reply("Unrecognized command, {t}.", brain=text.strip())

    def alias_map_plain(self):
        names = set()
        for key, app in self.apps.items():
            names.add(key.lower())
            names.update(a.lower() for a in app.get("aliases", []))
        return names

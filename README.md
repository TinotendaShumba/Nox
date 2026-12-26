# Nox v1.7 (modular)

New in 1.7:

* **A new look**, redrawn from the upgrade concept: a glossy cat-eared helmet with a glowing visor, big shiny eyes, cat-mouth,
  blush, headphones, a headband with a metal moon plate and a starry tail, little robot arms with glowing bands, a translucent
  ghost-flame tail with sparkles, and a glowing ring under her. Every outfit recolours it.
* **New animations:** she hovers and breathes; her ears flick now and then, perk up when she's listening and droop when she's
  sad or asleep; the ring pulses and swells while she talks; stars and moons twinkle (brighter when she's happy); the visor
  has a slow shimmer; while she's thinking, her eyes narrow and holographic panels float around her; when she zips across the
  screen she leaves speed lines; a cheer gives you a thumbs up.
* **Self-test:** say "run diagnostics" (or "self test", "check yourself", "what's wrong with you"). She checks Python/Qt, Ollama
  and your models, the microphone and speech models, yt-dlp and the JavaScript runtime, your screens, the real Desktop /
  Documents / Downloads folders, apps (Spotify, Discord, Steam, VS Code, git...), the screen saver, your settings, the GPU
  and internet access, and shows a checklist with the exact fix for anything missing. "Copy" puts the whole report on the
  clipboard, ready to paste to me.

# Nox v1.6.1 (modular)

Fixed in 1.6.1: folders and files now use the real Desktop / Documents / Downloads locations from Windows (OneDrive often
moves them), so "make a folder called test on my desktop" lands on the Desktop you actually see. She now shows the full
path of what she made.

# Nox v1.6 (modular)

New in 1.6: she can do things on your PC. Risky things ask first, everything is logged (nox_actions.log, "what did you just
do?"), and most things can be undone with "undo".

* **Routines** (edit them under "routines" in nox_config.json, or say "make a routine called movie night that opens
  Spotify and Discord"; "list my routines", "delete routine ..."):
  * "game mode": her outfit changes, Spotify opens and plays, Discord goes to your second screen, Steam opens on your main
    screen at the library so you can pick a game.
  * "dinner time": pauses Spotify and opens YouTube. "study mode": VS Code + a pomodoro. "good night": pauses music, lowers
    the volume, starts the screen saver.
  * Steps: say, open (an app), uri / url (+ process, monitor, mode to place the window), spotify play/pause, media, volume,
    theme, pomodoro, screensaver, wait, delay. See routines.py for the list.
* **Windows:** "snap Chrome to the left", "snap this to the right", "move Discord to my second screen", "maximize this",
  "minimize everything", "show desktop", "switch to Chrome", "close this window".
* **Keys and dictation:** "press enter", "press control shift t", "select all", "new tab", "refresh the page", "scroll down",
  "type hello". "Dictate" types everything you say into the window you're in (new line, new paragraph, scratch that,
  stop dictating).
* **System:** "shut down in 30 minutes" (asks first; "cancel shutdown"), "put the PC to sleep", "dark mode" / "light mode",
  "open Wi-Fi settings", "empty the recycle bin", "what's my IP", "what's playing".
* **Files** (safe by design): "make a folder called X on my desktop", "move my last download to Documents", "rename my last
  download to budget", "zip my downloads folder", "organize my downloads" (asks first, "undo" puts everything back),
  "delete my last download" (asks first, goes to the Recycle Bin).
* **Dev:** "open the nox project in VS Code", "list my projects", "git status", "git push" (asks), "git commit with message ...",
  "open a terminal in nox", "start Ollama". Projects are the folders next to Nox (e.g. D:\DEV); add more under "dev".

# Nox v1.5 (modular)

New in 1.5 (everything is optional and off or harmless until you use it):

* **Video playback fix.** Qt's player often failed on YouTube streams ("Demuxing failed, I/O error"). Nox now plays
  through a small local relay (IPv4, the right headers). If that still fails it downloads the video first and plays the
  file, then tries YouTube's embedded player, then your browser. No download card is shown while it looks for the stream.
* **Clipboard actions:** "summarize what I copied", "translate this to Chinese", "fix the grammar", "rewrite it more
  formal", "make it shorter", "explain this", "pinyin for this". Fixes and translations land on your clipboard; "undo"
  puts your old text back.
* **Screen reading** (needs a vision model: `ollama pull gemma3:4b`): "what's on my screen", "explain this error",
  "read this", "translate my screen".
* **Chinese characters:** "explain this character" (looks at your screen), "explain the character I copied",
  "explain the character 水". She reads the Wiktionary entry and explains pinyin, meaning, structure and origin, with
  buttons for the dictionary page and for saying it aloud. Optional: `pip install pypinyin` for exact pinyin.
* **Study helper:** "teach me a word", "quiz me" (answer by voice, or say show answer / I know it / again / next / stop),
  "how am I doing". 86 starter words, spaced repetition in nox_study.json. She speaks Chinese if Windows has a Chinese voice.
* **Daily briefing:** "good morning" or "daily briefing": time, weather, reminders, notes and what you did last.
  First say "set my city to ...". "What's the weather" works too.
* **Files:** "find my report from yesterday", "open my last downloaded PDF", "find my Word document from last week".
  Several matches show in a list: "open the second one", "show it in the folder".
* **Focus:** "start a pomodoro" (25/5, long break after four rounds). Break nudges after 50 minutes in one app
  ("stop nudging me" / "nudge me again"; settings under "nudges").
* **Auto outfit:** "auto outfit" changes her outfit with the time of day and the weather (rain gives Ocean).
* **Screen saver:** "I'm leaving", "screensaver", "I'm going to rest", "ok Nox work's done", "brb" start the screen saver
  Windows has set (Wallpaper Engine's). She pauses a playing video first. To run a custom screen saver, set
  `"screensaver": {"command": ["C:/Tools/saver.exe", "--quiet"]}`. The command is an executable followed by
  separate arguments; an empty array uses the Windows screen saver. Simple v1.7 command strings are accepted in
  memory when they contain no shell operators; ambiguous shell commands are ignored and must be rewritten as an array.
* **Wake word (off by default):** "wake word on", then just say "Hey Nox" (or "Hey Nox open Word"). It runs on your
  PC: the microphone is only watched for loudness and short phrases are checked locally. It pauses while she talks or a
  video plays. Needs faster-whisper and sounddevice, which you already have.
* **Plugins:** drop a Python file in the plugins/ folder (see plugins/README.txt and example_dice.py), then say
  "reload plugins". "What plugins do I have" lists them.

# Nox v1.4 (modular)

New in 1.4: the video player, "more results", favourite-video playlists and a thumbnail cache.

* **Player.** "Play the third one" opens a themed floating player. For the best playback run `pip install yt-dlp`
  (direct stream, no ads, exact controls). Without it Nox tries YouTube's embedded player (`pip install PyQt6-WebEngine`)
  and finally your browser. Turn the player off with `"hub": {"player": "off"}`. Settings are in the `"player"` section of
  nox_config.json (volume, autoplay, max_height, mini_on_top).
* **Voice while a video plays:** pause, resume, restart, skip 30 seconds, go back 10 seconds, go to 2:30, go to the middle,
  volume up / down / 40, mute, unmute, fullscreen, exit fullscreen, mini mode, normal size, next video, previous video,
  what's this, close the player. Keys: Space, arrows, M, F, N, P, Esc.
* **Resume:** she remembers where you stopped (nox_resume.json).
* **Playlists:** "play my favourite videos", "shuffle my favourites". Videos in a search form a queue: "next video".
* **More results:** "more results" / "next page" adds the next page under the current ones (there's also a button).
* **Thumbnails** are cached in the cache/ folder (150 MB max, your favourites are never removed).
* "Show the results again" brings the last search back.

# Nox v1.3 (modular)

New in 1.3: multi-step commands, undo, a "heard / doing" pill, and the hub closes itself when you send something somewhere.

    copy the second one and paste it in Word
    open the third one in browser
    save and close
    favourite the first and copy it then paste into Notepad
    show the third one, copy it, paste it as text in Word, then close
    undo   (or: never mind)

* Steps are joined with "and", "then" or commas. Targets: "the second one", "number 3", "the last one", "next", "it".
  Misheard ordinals ("thirsd", "forth") still count.
* One reply at the end ("Copied the second one and pasted it in Word"). If a step fails she stops and says which one.
* The hub closes when a command sends you somewhere (paste, open in browser, play) or you say "close". Plain copy,
  save and favourite leave it open. Change this in nox_config.json: "hub": {"close_after": "sends"} - or "always" / "never".
* Undo reverses the last few commands: favourites, closing the hub, saved pictures (deleted), pastes (Ctrl+Z).
* If the rules don't understand a command-like sentence, your local model (Ollama) translates it into the same steps.
  It can only pick from the known actions. Turn it off with "brain": {"intent_fallback": false}.
* The pill above her bubble shows HEARD (what the mic caught) and DOING (what she understood).
* Paste as text: "paste it as text in Word" strips the formatting first.

New in 1.2: a redesigned hub (animated cards, big preview, loading skeletons, colours follow her outfit), favourites,
varied replies, and a ripple + tick animation when a paste lands. Say "save this to favourites" while something is
selected, "show my favourites" any time, "remove it from favourites" to drop one. Hub keys: arrows, Enter, F (favourite),
S (save), C (copy), O (open page), Delete (remove favourite), 1-9 (pick), Esc (close).

New in 1.1: download progress cards with speed and time left. Right-click Nox -> Preview -> download bar (or say "test download bar") to see one without downloading anything.

Run it exactly as before:

    python nox.py            (or  pythonw nox.py  to hide the console)

`nox.py` is only a launcher. All the code is in `noxapp/`.
Your data files (`nox_config.json`, `nox_state.json`, `nox_notes.txt`, `nox_memory.json`, `voices/`) stay next to `nox.py`, exactly where they were.

## Where things live

| File | What it holds |
|---|---|
| `noxapp/widget.py` | The Nox window: setup, main loop, wires everything together |
| `noxapp/paint.py` | Everything she draws (sprite, bubble, effects, badges) |
| `noxapp/behaviour.py` | Moving and reacting: clicks, peeking, teleport, dance, outfits, seasons, focus mode |
| `noxapp/conversation.py` | Speaking, the chat box, confirmations, Ollama brain glue |
| `noxapp/actions.py` | Things she does for you: open apps, paste, timers, notes, reminders, media, screenshots |
| `noxapp/listening.py` | Push-to-talk and the microphone |
| `noxapp/downloads.py` | Download jobs: progress, speed, ETA (voices, Whisper model, ...) |
| `noxapp/download_ui.py` | The floating download progress cards (coloured like her outfit) |
| `noxapp/chain.py` | Understands multi-step sentences (pure logic, easy to test) |
| `noxapp/chains.py` | Runs the steps, the hub-closing rules, undo |
| `noxapp/heard_ui.py` | The HEARD / DOING pill |
| `noxapp/player/window.py`, `backends.py`, `widgets.py`, `style.py` | The video player (window, stream/web backends, painted controls) |
| `noxapp/player_glue.py`, `player_phrases.py` | Connects the player to Nox; what you can say to it |
| `noxapp/streams.py`, `playqueue.py`, `resume.py`, `thumbcache.py` | Stream finding (yt-dlp), the queue, resume points, thumbnail cache |
| `noxapp/ai_glue.py`, `ai_phrases.py`, `llm.py` | Clipboard actions, screen reading, explaining characters (local Ollama models) |
| `noxapp/hanzi.py` | Wiktionary lookup for Chinese characters |
| `noxapp/study.py`, `study_glue.py`, `study_data.py` | Chinese study helper |
| `noxapp/helpers_glue.py`, `briefing.py`, `files.py`, `usage_log.py`, `v15_phrases.py` | Briefing, file finder, pomodoro, nudges, auto outfit, screen saver |
| `noxapp/plugins.py`, `wake.py`, `worker.py`, `resultcard.py`, `relay.py` | Plugins, wake word, background jobs, the answer card, the video relay |
| `noxapp/pc_glue.py`, `pc_phrases.py` | Voice control of the PC (windows, keys, system, files, dev, routines) |
| `noxapp/winctl.py`, `typer.py`, `sysctl.py`, `fileops.py`, `dev.py`, `routines.py`, `actionlog.py` | The Windows helpers behind it |
| `noxapp/art_svg.py`, `art_v2.py` | The sprite art: original source plus the redrawn v2 layers |
| `noxapp/diagnostics.py` | The self-test |
| `noxapp/hub_glue.py` | Connects Nox to the picture/video hub |
| `noxapp/shell.py` | Tray icon, right-click menu, mouse handling, show/hide/quit |
| `noxapp/commands.py` | The command parser (what you say -> what happens) |
| `noxapp/parsing.py` | Numbers, durations, clock times, "the second one" |
| `noxapp/brain.py` | Chat mode through Ollama (her personality prompt is here) |
| `noxapp/speech.py` | Her voice (Piper / pyttsx3), pitch, lip-sync |
| `noxapp/voice_in.py` | Recording and Whisper transcription |
| `noxapp/hub/search.py` | Picture and video searching |
| `noxapp/hub/panel.py` | The hub window (gallery, preview, favourites tab) |
| `noxapp/hub/widgets.py`, `hub/style.py` | The hub's painted cards/preview and its outfit-coloured stylesheet |
| `noxapp/favourites.py` | Saved pictures/videos (`nox_favourites.json`) |
| `noxapp/phrases.py` | Varied wordings for her replies - add more variants here |
| `noxapp/chat.py` | The chat box window |
| `noxapp/theme.py` | Outfits, seasons, UI colours that follow the outfit |
| `noxapp/sprites.py`, `art_svg.py` | The sprite art |
| `noxapp/config.py` | Settings, saved state, autostart, what she calls you |
| `noxapp/system.py` | Windows helpers: battery, CPU, volume, brightness, focusing windows |
| `noxapp/memory.py` | What she remembers, greetings |
| `noxapp/constants.py`, `util.py` | Sizes, canned lines, small helpers |

Errors from launching apps or pasting are written to `nox_errors.log` next to `nox.py`.

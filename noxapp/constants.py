"""Sizes, default voice, canned lines and animation targets."""



VOICE_ON = True


VOICE = "en_GB-jenny_dioco-medium"


PITCH = 1.06


SCALE = 0.62


W = 260


BUBBLE_H = 120


CW, CH = 200, 210


VOICES = [
    ("Jenny - bright and cute (British)", "en_GB-jenny_dioco-medium"),
    ("Amy - soft and friendly (American)", "en_US-amy-medium"),
    ("Alba - gentle (Scottish)", "en_GB-alba-medium"),
    ("HFC Female - clear (American)", "en_US-hfc_female-medium"),
]


PITCHES = [("Natural", 1.0), ("Cute", 1.06), ("Extra cute", 1.13)]


CLICK_LINES = ["Yes, {t}?", "Here, {t}.", "Need something, {t}?", "At your service, {t}."]


DIZZY_LINES = ["Whoops, dizzy, {t}.", "Too fast, {t}."]


ANGRY_LINES = ["Hey, {t}, stop poking.", "Enough, {t}."]


FORGIVE_LINE = "Fine, {t}."


WAKE_LINES = ["Awake, {t}.", "Up, {t}."]


BOMB_LINES = ["Here, {t}.", "Moved, {t}."]


PET_LINES = ["Nice, {t}.", "Okay, {t}."]


PEEK_LINE = "Here, {t}."


BASE = dict(eye=1.0, lx=0.0, ly=0.0, tilt=0.0, waves=0.0, dots=0.0, happy=0.0)


TARGETS = {
    "idle": dict(BASE),
    "listening": dict(BASE, eye=1.1, tilt=4.0, waves=1.0),
    "thinking": dict(BASE, eye=0.97, lx=3.5, ly=-4.0, tilt=-5.0, dots=1.0),
    "talking": dict(BASE),
    "happy": dict(BASE, happy=1.0),
}


# ---------------------------------------------------------------- Nox
SIZES = [("Tiny", 0.45), ("Small", 0.62), ("Medium", 0.80)]


SHOULDER_R = (152.0, 122.0)


SHOULDER_L = (48.0, 122.0)


FEET = (100.0, 206.0)


EMBERS = [(38, 0.00, 0.22, 2.2), (160, 0.30, 0.18, 2.6), (62, 0.55, 0.25, 1.8),
          (140, 0.80, 0.20, 2.0), (100, 0.42, 0.16, 2.4), (24, 0.70, 0.20, 1.8),
          (176, 0.10, 0.23, 1.8)]


DAGGER_TIME = 2.8


SULK_TIME = 7.0


YAWN_TIME = 2.2


PREVIEWS = ["idle", "listening", "thinking", "talking", "happy", "wave", "dizzy", "whoosh",
            "sleepy", "petting", "smoke bomb", "peek-a-boo", "annoyed", "dagger", "alert", "dance", "cheer"]

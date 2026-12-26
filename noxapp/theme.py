"""Outfits (colour themes), seasons, and the UI colours that follow the current outfit."""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor


DEFAULT_COLORS = {"rim": "#8C84F0", "rim_l": "#B5A9FF", "body_top": "#35316A", "body_bot": "#15132F",
                  "eye": "#7FE7FF", "eye_light": "#D5F8FF", "band": "#6A47E0", "band_d": "#3C2A9C",
                  "band_hi": "#9378FF", "aura": "#7468F2", "ear": "#4A3FA0", "plate_edge": "#4B3FA8",
                  "arm": "#241F4E", "deep": "#0B0A22", "ink": "#1A1250"}


THEMES = {
    "shadow": dict(DEFAULT_COLORS),
    "crimson": dict(rim="#FF6F94", rim_l="#FFB3C7", body_top="#4A2036", body_bot="#220D17", eye="#FF9AB0",
                    eye_light="#FFE3EA", band="#D92F4A", band_d="#8E1B31", band_hi="#FF6F86", aura="#FF4D73",
                    ear="#8E2D4B", plate_edge="#A8344F", arm="#3A1829", deep="#16090F", ink="#3A0E1A"),
    "ocean": dict(rim="#6EC7FF", rim_l="#B3E3FF", body_top="#1F4A6B", body_bot="#0C2236", eye="#9FFFE0",
                  eye_light="#E0FFF5", band="#1E88E5", band_d="#12569B", band_hi="#64B5F6", aura="#40B4FF",
                  ear="#2D6E9E", plate_edge="#2B6FA3", arm="#16364F", deep="#07131F", ink="#0B2A4A"),
    "sakura": dict(rim="#FFB3D9", rim_l="#FFD9EC", body_top="#6A3F73", body_bot="#341A3B", eye="#FFE0F0",
                   eye_light="#FFFFFF", band="#FF6FA8", band_d="#C2477A", band_hi="#FFA3C8", aura="#FF8FC4",
                   ear="#A86AB0", plate_edge="#B873B8", arm="#4A2B52", deep="#1F0F25", ink="#4A1A3A"),
    "forest": dict(rim="#7DDC9A", rim_l="#B8F0C8", body_top="#1F4D3A", body_bot="#0D2A1E", eye="#D6FF8A",
                   eye_light="#F3FFD0", band="#2E9E5B", band_d="#1B6B3A", band_hi="#6FD39A", aura="#5BD68A",
                   ear="#2F7A58", plate_edge="#2F8A5A", arm="#183A2B", deep="#071A12", ink="#0E3A24"),
    "golden": dict(rim="#F4C95D", rim_l="#FFE29A", body_top="#4A3B1A", body_bot="#241B0A", eye="#FFF1B0",
                   eye_light="#FFFAE0", band="#E0A12D", band_d="#A06E12", band_hi="#FFD066", aura="#FFC94A",
                   ear="#8A6B22", plate_edge="#9C7A26", arm="#33270F", deep="#171005", ink="#3A2A08"),
}


THEME_LABELS = [("Shadow (default)", "shadow"), ("Crimson", "crimson"), ("Ocean", "ocean"),
                ("Sakura", "sakura"), ("Forest", "forest"), ("Golden", "golden")]


THEME_ALIASES = {"gold": "golden", "red": "crimson", "blue": "ocean", "pink": "sakura", "green": "forest",
                 "purple": "shadow", "default": "shadow", "normal": "shadow", "dark": "shadow"}


PALETTE = dict(DEFAULT_COLORS)   # the full colour set of the current outfit (other windows read this)


def set_ui_colors(name):
    global C_OUTLINE, C_CYAN, C_DOTS, EMBER_COLOR, PALETTE
    pal = THEMES.get(name, DEFAULT_COLORS)
    PALETTE = dict(pal)
    C_OUTLINE, C_CYAN = QColor(pal["rim"]), QColor(pal["eye"])
    C_DOTS, EMBER_COLOR = QColor(pal["rim_l"]), pal["rim_l"]


def recolor_map(name):
    theme = THEMES.get(name, DEFAULT_COLORS)
    return {DEFAULT_COLORS[k]: theme[k] for k in DEFAULT_COLORS if theme.get(k) and theme[k] != DEFAULT_COLORS[k]}


SEASON_MODES = ("auto", "winter", "spring", "summer", "autumn", "off")


SEASON_ACCESSORY = {"winter": "hat_santa", "spring": "pin_flower", "summer": "sunglasses", "autumn": "pin_leaf"}


SEASON_STYLE = {"winter": ("snow", "#FFFFFF"), "spring": ("petal", "#FFB7D5"),
                "summer": ("firefly", "#FFE98A"), "autumn": ("leaf", "#E8772E")}


SEASON_SPEC = [(16, 0.00, 0.07, 5), (48, 0.35, 0.06, 4), (84, 0.70, 0.08, 5), (120, 0.15, 0.06, 6),
               (156, 0.55, 0.07, 4), (184, 0.90, 0.05, 5), (30, 0.50, 0.09, 4), (100, 0.25, 0.05, 4),
               (140, 0.80, 0.08, 5), (66, 0.10, 0.06, 5)]


def current_season(now):
    return ("winter" if now.month in (12, 1, 2) else "spring" if now.month in (3, 4, 5)
            else "summer" if now.month in (6, 7, 8) else "autumn")


def season_accessory(season, now):
    if season == "winter":
        return "hat_santa" if (now.month == 12 or (now.month == 1 and now.day <= 6)) else None
    return SEASON_ACCESSORY.get(season)


# ---------------------------------------------------------------- UI colours
C_OUTLINE = QColor("#8C84F0")


C_CYAN = QColor("#7FE7FF")


C_GOLD = QColor("#F4C95D")


C_PINK = QColor("#FF9EC4")


C_BUBBLE = QColor("#F6F5FF")


C_INK = QColor("#1B1950")


C_DOTS = QColor("#B7B1FF")


C_DAGGER = QColor("#DAD7F6")


EMBER_COLOR = "#A79BFF"


TEXT_FLAGS = (Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignTop.value
              | Qt.TextFlag.TextWordWrap.value)

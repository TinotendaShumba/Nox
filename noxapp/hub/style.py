"""The hub's look: a stylesheet built from the current outfit's palette, so it changes colour with her."""


def _rgb(hex_color):
    h = str(hex_color).lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgba(hex_color, alpha):
    r, g, b = _rgb(hex_color)
    return "rgba(%d,%d,%d,%d)" % (r, g, b, alpha)


def mix(a, b, k):
    """k=0 gives a, k=1 gives b."""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#%02X%02X%02X" % (round(ra + (rb - ra) * k), round(ga + (gb - ga) * k), round(ba + (bb - ba) * k))


def build_style(pal):
    c = dict(pal)
    c["txt"] = "#EEEAFF"
    c["muted"] = mix(pal["rim_l"], pal["body_top"], 0.45)
    c["rim_a"] = rgba(pal["rim"], 95)
    c["rim_soft"] = rgba(pal["rim"], 40)
    c["rim_hover"] = rgba(pal["rim"], 70)
    return """
QLabel { color: %(txt)s; font-family: 'Segoe UI', 'Inter', 'Helvetica Neue', sans-serif; background: transparent; }
QLabel#title { color: #FFFFFF; font-size: 18px; font-weight: 700; }
QLabel#chip { color: %(deep)s; background: %(rim)s; border-radius: 10px; padding: 3px 11px; font-size: 10px;
              font-weight: 800; letter-spacing: 1px; }
QLabel#count { color: %(muted)s; font-size: 12px; }
QLabel#caption { color: #FFFFFF; font-size: 15px; font-weight: 700; }
QLabel#credit { color: %(muted)s; font-size: 11px; }
QLabel#hint { color: %(muted)s; font-size: 11px; }
QLabel#empty { color: %(muted)s; font-size: 14px; }
QPushButton { font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 12px; font-weight: 600; color: %(txt)s;
              background: rgba(255,255,255,6%%); border: 1px solid %(rim_a)s; border-radius: 11px; padding: 9px 14px; }
QPushButton:hover { background: rgba(255,255,255,13%%); border-color: %(rim_l)s; }
QPushButton:pressed { background: rgba(255,255,255,20%%); }
QPushButton:disabled { color: %(muted)s; border-color: %(rim_soft)s; background: rgba(255,255,255,3%%); }
QPushButton#primary { border: none; color: #FFFFFF;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 %(band)s, stop:1 %(band_hi)s); }
QPushButton#primary:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 %(band_hi)s, stop:1 %(rim_l)s);
    color: %(deep)s; }
QPushButton#primary:disabled { background: %(rim_soft)s; color: %(muted)s; }
QPushButton#fav:checked { color: #FF9DB8; border-color: #FF8FB0; background: rgba(255,111,148,18%%); }
QPushButton#tab { border: none; background: transparent; color: %(muted)s; padding: 7px 14px; border-radius: 13px; }
QPushButton#tab:hover { color: #FFFFFF; background: rgba(255,255,255,8%%); }
QPushButton#tab:checked { color: %(deep)s; background: %(rim)s; }
QPushButton#close { border: none; background: rgba(255,255,255,7%%); color: %(muted)s; padding: 7px 11px;
                    border-radius: 13px; }
QPushButton#close:hover { background: #E5486A; color: #FFFFFF; }
QListWidget { background: transparent; border: none; outline: 0; }
QScrollBar:vertical { background: transparent; width: 11px; margin: 6px 2px; }
QScrollBar::handle:vertical { background: %(rim_a)s; border-radius: 4px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: %(rim)s; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QToolTip { background: %(deep)s; color: %(txt)s; border: 1px solid %(rim)s; padding: 4px 8px; }
""" % c

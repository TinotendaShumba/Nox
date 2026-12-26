"""The player's stylesheet, built from the current outfit's palette."""

from ..hub.style import mix, rgba


def build_player_style(pal):
    c = dict(pal)
    c["txt"] = "#EEEAFF"
    c["muted"] = mix(pal["rim_l"], pal["body_top"], 0.45)
    c["rim_a"] = rgba(pal["rim"], 95)
    return """
QLabel { color: %(txt)s; font-family: 'Segoe UI', 'Inter', sans-serif; background: transparent; }
QLabel#title { color: #FFFFFF; font-size: 14px; font-weight: 700; }
QLabel#sub { color: %(muted)s; font-size: 11px; }
QLabel#time { color: %(txt)s; font-size: 11px; font-weight: 600; }
QLabel#queue { color: %(deep)s; background: %(rim)s; border-radius: 9px; padding: 2px 9px; font-size: 10px;
               font-weight: 800; }
QLabel#status { color: %(txt)s; font-size: 15px; background: #000000; }
QSlider::groove:horizontal { height: 6px; border-radius: 3px; background: rgba(255,255,255,14%%); }
QSlider::sub-page:horizontal { border-radius: 3px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 %(band)s, stop:1 %(rim_l)s); }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: #FFFFFF;
                             border: 2px solid %(rim)s; }
QSlider::handle:horizontal:hover { background: %(rim_l)s; }
QToolTip { background: %(deep)s; color: %(txt)s; border: 1px solid %(rim)s; padding: 4px 8px; }
""" % c

"""The SVG art for the sprite (all body parts are built from this source)."""

import types


# ---------------------------------------------------------------- art
ART_SOURCE = r'''
RIM = "#8C84F0"
RIM_L = "#B5A9FF"
DEEP = "#0B0A22"
BODY_TOP, BODY_BOT = "#35316A", "#15132F"
CYAN = "#7FE7FF"
BAND, BAND_D = "#6A47E0", "#3C2A9C"
PLATE = "#DAD7F6"
GOLD = "#F4C95D"
PINK = "#FF8FB8"
LAV = "#D6D0FF"
MAG = "#6B2B7A"
INK = "#1A1250"


def doc(body, defs=""):
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="210" '
            'viewBox="0 0 200 210"><defs>%s</defs>%s</svg>' % (defs, body))


def mirror(x):
    return '<g transform="translate(200,0) scale(-1,1)">%s</g>' % x


BODY_GRAD = ('<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">'
             '<stop offset="0" stop-color="%s"/><stop offset="1" stop-color="%s"/></linearGradient>'
             % (BODY_TOP, BODY_BOT))

BODY_PATH = ("M46,146 C36,108 40,78 54,64 L60,32 L84,54 C94,50 106,50 116,54 L140,32 L146,64 "
             "C160,78 164,108 154,146 C140,158 60,158 46,146 Z")


def crescent(x, y, s=1.0, rot=0, stroke=INK):
    return ('<g transform="translate(%s,%s) rotate(%s) scale(%s)">'
            '<path d="M0,-14 A14 14 0 1 0 0,14 A20 20 0 0 1 0,-14Z" fill="%s" stroke="%s" '
            'stroke-width="2.2" stroke-linejoin="round"/></g>' % (x, y, rot, s, GOLD, stroke))


def aura():
    defs = ('<radialGradient id="ag" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#7468F2" stop-opacity=".30"/>'
            '<stop offset=".62" stop-color="#7468F2" stop-opacity=".22"/>'
            '<stop offset="1" stop-color="#7468F2" stop-opacity="0"/></radialGradient>')
    return doc('<ellipse cx="100" cy="112" rx="98" ry="100" fill="url(#ag)"/>', defs)


def wisps():
    body = ('<path d="M50,138 C42,168 54,186 66,200 C72,186 78,178 84,172 C86,190 94,202 100,209 '
            'C106,202 114,190 116,172 C122,178 128,186 134,200 C146,186 158,168 150,138 Z" '
            'fill="url(#bg)" stroke="%s" stroke-width="2.4" stroke-linejoin="round"/>' % RIM)
    return doc(body, BODY_GRAD)


def band_tails():
    out = ('<path d="M152,92 C170,94 182,106 191,124 L183,126 C177,113 167,104 152,99Z" fill="%s" stroke="%s" '
           'stroke-width="2" stroke-linejoin="round"/>'
           '<path d="M152,93 C166,100 176,114 179,134 L171,132 C169,118 161,108 152,100Z" fill="%s" stroke="%s" '
           'stroke-width="2" stroke-linejoin="round"/>' % (BAND, INK, BAND_D, INK))
    return doc(out)


def body():
    out = '<path d="%s" fill="url(#bg)" stroke="%s" stroke-width="2.6" stroke-linejoin="round"/>' % (BODY_PATH, RIM)
    out += '<path d="M63,41 L65,56 L78,54Z" fill="#4A3FA0"/><path d="M137,41 L135,56 L122,54Z" fill="#4A3FA0"/>'
    out += ('<path d="M49,112 C46,96 49,82 56,70" fill="none" stroke="%s" stroke-width="3.5" '
            'stroke-linecap="round" opacity=".55"/>' % RIM_L)
    return doc(out, BODY_GRAD)


def face_plate():
    return doc('<path d="M58,90 C58,83 64,81 70,81 L130,81 C136,81 142,83 142,90 L142,136 C142,144 134,149 126,149 '
               'L74,149 C66,149 58,144 58,136 Z" fill="%s" stroke="#4B3FA8" stroke-width="2"/>' % DEEP)


def blush():
    return doc('<ellipse cx="68" cy="131" rx="8" ry="4.5" fill="%s" opacity=".5"/>'
               '<ellipse cx="132" cy="131" rx="8" ry="4.5" fill="%s" opacity=".5"/>' % (PINK, PINK))


def eye_open():
    left = ('<ellipse cx="80" cy="116" rx="17" ry="17" fill="%s" opacity=".16"/>'
            '<path d="M68,105 Q80,101 92,110 L92,120 Q92,128 84,128 L76,128 Q68,128 68,120 Z" fill="url(#eg)"/>'
            '<circle cx="76" cy="113" r="3.2" fill="#FFFFFF"/><circle cx="86" cy="123" r="1.8" fill="#FFFFFF" opacity=".9"/>'
            % CYAN)
    defs = ('<linearGradient id="eg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="%s"/>'
            '<stop offset="1" stop-color="#D5F8FF"/></linearGradient>' % CYAN)
    return doc(left + mirror(left), defs)


def eye_happy():
    left = ('<path d="M69,123 Q80,104 91,123" fill="none" stroke="%s" stroke-width="5.2" stroke-linecap="round"/>' % CYAN)
    return doc(left + mirror(left))


def eye_closed():
    left = ('<path d="M69,118 Q80,125 91,118" fill="none" stroke="%s" stroke-width="4.6" stroke-linecap="round"/>' % CYAN)
    return doc(left + mirror(left))


def mouth_smile():
    return doc('<path d="M93,131 Q96.5,137 100,132 Q103.5,137 107,131" fill="none" stroke="%s" '
               'stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>' % LAV)


def mouth_open():
    return doc('<path d="M91,130 Q100,127.5 109,130 Q107,147 100,147 Q93,147 91,130Z" fill="%s" stroke="%s" '
               'stroke-width="2" stroke-linejoin="round"/><ellipse cx="100" cy="141" rx="5.5" ry="3.4" fill="%s"/>'
               % (MAG, LAV, PINK))


def mouth_o():
    return doc('<ellipse cx="100" cy="136" rx="4" ry="5" fill="%s" stroke="%s" stroke-width="2"/>' % (MAG, LAV))


def mouth_flat():
    return doc('<path d="M94,135 L106,135" stroke="%s" stroke-width="2.6" stroke-linecap="round"/>' % LAV)


def headband():
    out = ('<path d="M44,84 C70,75 130,75 156,84 L156,99 C130,90 70,90 44,99 Z" fill="%s" stroke="%s" '
           'stroke-width="2.2" stroke-linejoin="round"/>' % (BAND, INK))
    out += '<path d="M48,87 C72,80 128,80 152,87" fill="none" stroke="#9378FF" stroke-width="2" opacity=".7"/>'
    out += ('<rect x="84" y="77" width="32" height="20" rx="4" fill="%s" stroke="%s" stroke-width="2"/>' % (PLATE, INK))
    out += crescent(100, 87, 0.5, 20)
    out += '<circle cx="153" cy="92" r="5.5" fill="%s" stroke="%s" stroke-width="2"/>' % (BAND_D, INK)
    return doc(out)


def arm_right():
    out = ('<path d="M152,122 L164,144" fill="none" stroke="%s" stroke-width="16" stroke-linecap="round"/>'
           '<path d="M152,122 L164,144" fill="none" stroke="#241F4E" stroke-width="11.5" stroke-linecap="round"/>'
           '<circle cx="165" cy="147" r="7.5" fill="#241F4E" stroke="%s" stroke-width="2.2"/>' % (RIM, RIM))
    return doc(out)


def arm_left():
    return doc(mirror(arm_right().split("</defs>")[1].replace("</svg>", "")))


def arm_wave():
    out = ('<path d="M152,122 L177,100" fill="none" stroke="%s" stroke-width="16" stroke-linecap="round"/>'
           '<path d="M152,122 L177,100" fill="none" stroke="#241F4E" stroke-width="11.5" stroke-linecap="round"/>'
           '<circle cx="181" cy="95" r="8" fill="#241F4E" stroke="%s" stroke-width="2.2"/>' % (RIM, RIM))
    return doc(out)


def arm_think():
    path = "M152,122 C161,132 161,148 150,152 L128,150"
    out = ('<path d="%s" fill="none" stroke="%s" stroke-width="16" stroke-linecap="round" stroke-linejoin="round"/>'
           '<path d="%s" fill="none" stroke="#241F4E" stroke-width="11.5" stroke-linecap="round" stroke-linejoin="round"/>'
           '<circle cx="125" cy="149" r="8" fill="#241F4E" stroke="%s" stroke-width="2.2"/>' % (path, RIM, path, RIM))
    return doc(out)


def eye_spiral():
    import math
    pts = []
    for i in range(0, 49):
        th = i * (4 * math.pi / 48.0)
        r = 1.0 + th * 0.88
        pts.append("%.1f,%.1f" % (80 + r * math.cos(th), 116 + r * math.sin(th)))
    path = "M" + " L".join(pts)
    out = ('<circle cx="80" cy="116" r="15" fill="%s" opacity=".14"/>'
           '<path d="%s" fill="none" stroke="%s" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>'
           % (CYAN, path, CYAN))
    return doc(out)


def mouth_wavy():
    return doc('<path d="M90,135 Q95,128 100,135 Q105,142 110,135" fill="none" stroke="%s" '
               'stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>' % LAV)


def eye_angry():
    left = ('<ellipse cx="80" cy="117" rx="17" ry="16" fill="#FF6F94" opacity=".16"/>'
            '<path d="M68,100 Q80,102 92,115 L92,121 Q92,128 84,128 L76,128 Q68,128 68,121 Z" fill="url(#ea)"/>'
            '<circle cx="76" cy="116" r="3" fill="#FFFFFF"/>')
    defs = ('<linearGradient id="ea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FF7A9A"/>'
            '<stop offset="1" stop-color="#FFD3DE"/></linearGradient>')
    return doc(left + mirror(left), defs)


def mouth_frown():
    return doc('<path d="M92,139 Q100,130 108,139" fill="none" stroke="%s" stroke-width="2.8" '
               'stroke-linecap="round"/>' % LAV)


def back_body():
    out = '<path d="%s" fill="url(#bg)" stroke="%s" stroke-width="2.6" stroke-linejoin="round"/>' % (BODY_PATH, RIM)
    out += ('<path d="M44,84 C70,75 130,75 156,84 L156,99 C130,90 70,90 44,99 Z" fill="%s" stroke="%s" '
            'stroke-width="2.2" stroke-linejoin="round"/>' % (BAND, INK))
    out += '<path d="M48,87 C72,80 128,80 152,87" fill="none" stroke="#9378FF" stroke-width="2" opacity=".7"/>'
    out += crescent(100, 141, 0.8, 12)
    out += '<circle cx="100" cy="92" r="6" fill="%s" stroke="%s" stroke-width="2"/>' % (BAND_D, INK)
    out += ('<path d="M51,112 C48,96 51,82 58,70" fill="none" stroke="%s" stroke-width="3.5" '
            'stroke-linecap="round" opacity=".55"/>' % RIM_L)
    return doc(out, BODY_GRAD)


def back_tails():
    out = ('<path d="M100,96 C91,103 85,114 82,127 L90,126 C91,116 96,107 103,100Z" fill="%s" stroke="%s" '
           'stroke-width="2" stroke-linejoin="round"/>'
           '<path d="M100,96 C109,104 116,115 120,129 L112,127 C110,117 105,108 97,101Z" fill="%s" stroke="%s" '
           'stroke-width="2" stroke-linejoin="round"/>' % (BAND, INK, BAND_D, INK))
    return doc(out)


def hat_santa():
    out = ('<path d="M70,66 C72,46 94,30 120,31 C136,32 147,43 149,59 C141,52 133,54 131,67 Z" fill="#D63B4A" '
           'stroke="%s" stroke-width="2.2" stroke-linejoin="round"/>'
           '<path d="M82,52 C92,42 106,38 118,38" fill="none" stroke="#FF7C88" stroke-width="3" stroke-linecap="round" opacity=".7"/>'
           '<rect x="64" y="62" width="72" height="14" rx="7" fill="#FFFFFF" stroke="%s" stroke-width="2.2"/>'
           '<circle cx="149" cy="61" r="8" fill="#FFFFFF" stroke="%s" stroke-width="2.2"/>' % (INK, INK, INK))
    return doc(out)


def pin_leaf():
    out = ('<g transform="translate(128,82) rotate(28)">'
           '<path d="M0,-11 C10,-7 11,5 0,12 C-11,5 -10,-7 0,-11Z" fill="#E8772E" stroke="%s" stroke-width="1.8" stroke-linejoin="round"/>'
           '<path d="M0,-8 L0,13" stroke="#8A3B12" stroke-width="1.6" stroke-linecap="round"/>'
           '<path d="M0,0 L-5,-4 M0,4 L5,0" stroke="#8A3B12" stroke-width="1.3" stroke-linecap="round"/></g>' % INK)
    return doc(out)


def pin_flower():
    petals = "".join('<ellipse cx="0" cy="-8" rx="5.5" ry="8" fill="#FFB7D5" stroke="%s" stroke-width="1.5" '
                     'transform="rotate(%d)"/>' % (INK, k * 72) for k in range(5))
    out = '<g transform="translate(128,83)">%s<circle r="4" fill="#FFE98A" stroke="%s" stroke-width="1.5"/></g>' % (petals, INK)
    return doc(out)


def sunglasses():
    out = ('<g transform="translate(100,60)">'
           '<path d="M-6,0 Q0,-5 6,0" fill="none" stroke="%s" stroke-width="3" stroke-linecap="round"/>'
           '<rect x="-32" y="-9" width="26" height="17" rx="7" fill="#1B1B2E" stroke="%s" stroke-width="2"/>'
           '<rect x="6" y="-9" width="26" height="17" rx="7" fill="#1B1B2E" stroke="%s" stroke-width="2"/>'
           '<path d="M-27,-4 L-19,-4 M11,-4 L19,-4" stroke="#7FE7FF" stroke-width="2.4" stroke-linecap="round" opacity=".8"/></g>'
           % (INK, INK, INK))
    return doc(out)


def arm_wave_left():
    return doc(mirror(arm_wave().split("</defs>")[1].replace("</svg>", "")))


LAYERS = {
    "aura": aura, "wisps": wisps, "band_tails": band_tails, "body": body, "face_plate": face_plate,
    "blush": blush, "eye_open": eye_open, "eye_happy": eye_happy, "eye_closed": eye_closed,
    "mouth_smile": mouth_smile, "mouth_open": mouth_open, "mouth_o": mouth_o, "mouth_flat": mouth_flat,
    "eye_spiral": eye_spiral, "eye_angry": eye_angry, "mouth_frown": mouth_frown,
    "back_body": back_body, "back_tails": back_tails,
    "hat_santa": hat_santa, "pin_leaf": pin_leaf, "pin_flower": pin_flower, "sunglasses": sunglasses,
    "arm_wave_l": arm_wave_left, "mouth_wavy": mouth_wavy,
    "headband": headband, "arm_l": arm_left, "arm_r": arm_right, "arm_wave": arm_wave, "arm_think": arm_think,
}
'''


art = types.ModuleType("nox_art")


exec(ART_SOURCE, art.__dict__)
from .art_v2 import ART_V2  # noqa: E402

exec(ART_V2, art.__dict__)           # the redrawn look (and the new layers) replace the originals

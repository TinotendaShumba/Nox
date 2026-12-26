"""Nox's redrawn art (v2): a glossy cat-eared helmet with a glowing visor, a ghost-flame tail and little robot arms.

This is exec'd on top of the original art source (art_svg.py), replacing the layers it redraws and adding new ones.
It only uses SVG features Qt's renderer supports, and only the themeable colours, so every outfit still recolours it.
"""

ART_V2 = r'''
EYE_L, BAND_HI, AURA, EAR_C, PLATE_EDGE, ARM_C = "#D5F8FF", "#9378FF", "#7468F2", "#4A3FA0", "#4B3FA8", "#241F4E"
HEAD = ("M44,128 C41,92 52,48 100,41 C148,48 159,92 156,128 C155,146 146,154 134,158 "
        "C120,162 80,162 66,158 C54,154 45,146 44,128 Z")


def stop(o, c, op=1):
    return '<stop offset="%s" stop-color="%s" stop-opacity="%s"/>' % (o, c, op)


def lin(i, stops, x1=0, y1=0, x2=0, y2=1):
    return ('<linearGradient id="%s" x1="%s" y1="%s" x2="%s" y2="%s">%s</linearGradient>'
            % (i, x1, y1, x2, y2, "".join(stop(*s) for s in stops)))


def rad(i, stops, cx=.5, cy=.5, r=.5):
    return ('<radialGradient id="%s" cx="%s" cy="%s" r="%s">%s</radialGradient>'
            % (i, cx, cy, r, "".join(stop(*s) for s in stops)))


def pth(d, fill="none", stroke=None, sw=1, op=1, cap="round"):
    s = ' stroke="%s" stroke-width="%s" stroke-linecap="%s" stroke-linejoin="round"' % (stroke, sw, cap) if stroke else ""
    return '<path d="%s" fill="%s"%s opacity="%s"/>' % (d, fill, s, op)


def circ(cx, cy, r, fill, op=1, stroke=None, sw=1):
    s = ' stroke="%s" stroke-width="%s"' % (stroke, sw) if stroke else ""
    return '<circle cx="%s" cy="%s" r="%s" fill="%s"%s opacity="%s"/>' % (cx, cy, r, fill, s, op)


def star4(cx, cy, r, color, op=1, thin=.26):
    k = r * thin
    d = "M%s,%s L%s,%s L%s,%s L%s,%s L%s,%s L%s,%s L%s,%s L%s,%s Z" % (
        cx, cy - r, cx + k, cy - k, cx + r, cy, cx + k, cy + k, cx, cy + r, cx - k, cy + k, cx - r, cy, cx - k, cy - k)
    return '<path d="%s" fill="%s" opacity="%s"/>' % (d, color, op)


def moon(cx, cy, s, color, op=1, rot=0):
    return ('<g transform="translate(%s,%s) rotate(%s) scale(%s)" opacity="%s">'
            '<path d="M0,-10 A10 10 0 1 0 0,10 A7 7 0 0 1 0,-10Z" fill="%s"/></g>' % (cx, cy, rot, s, op, color))


# ------------------------------------------------------------------ glow, tail, ears
def aura():
    defs = (rad("a1", [(0, AURA, .34), (.55, AURA, .20), (1, AURA, 0)]) + rad("a2", [(0, CYAN, .16), (1, CYAN, 0)]))
    return doc('<ellipse cx="100" cy="112" rx="99" ry="101" fill="url(#a1)"/>'
               '<ellipse cx="100" cy="128" rx="70" ry="64" fill="url(#a2)"/>', defs)


def holo_ring():
    defs = rad("hr", [(0, CYAN, .30), (.6, AURA, .16), (1, AURA, 0)])
    out = ('<ellipse cx="100" cy="198" rx="74" ry="10" fill="url(#hr)"/>'
           '<ellipse cx="100" cy="198" rx="66" ry="8.8" fill="none" stroke="%s" stroke-width="1.6" opacity=".62"/>'
           '<ellipse cx="100" cy="198" rx="48" ry="6.4" fill="none" stroke="%s" stroke-width="1.3" opacity=".48"/>'
           '<ellipse cx="100" cy="198" rx="29" ry="4" fill="none" stroke="%s" stroke-width="1.1" opacity=".38"/>'
           % (CYAN, RIM_L, CYAN))
    for x, y in ((40, 196), (160, 201), (68, 205), (136, 193)):
        out += circ(x, y, 1.2, CYAN, .7)
    return doc(out, defs)


def wisps():
    defs = (lin("wt", [(0, BODY_BOT, .98), (.30, BODY_BOT, .88), (.68, AURA, .52), (1, RIM_L, .15)]) +
            lin("wi", [(0, RIM_L, .0), (.5, RIM_L, .28), (1, CYAN, .10)]) +
            lin("ws", [(0, AURA, .50), (1, AURA, 0)], 0, 0, 0, 1) + rad("wg", [(0, AURA, .32), (1, AURA, 0)]))
    outer = ("M62,144 C54,160 52,176 58,192 C60,198 56,203 49,206 C61,205 70,198 72,190 C72,198 76,204 82,209 "
             "C86,202 90,196 92,188 C92,198 96,205 102,210 C106,202 110,196 112,188 C114,196 120,202 128,205 "
             "C128,198 130,192 132,186 C138,192 147,194 157,190 C150,184 148,176 148,166 C147,156 144,148 138,144 Z")
    inner1 = "M74,152 C70,168 72,184 80,198 C84,190 86,180 88,170 C90,162 88,154 86,152 Z"
    inner2 = "M100,152 C96,170 98,190 104,206 C110,192 113,174 111,152 Z"
    inner3 = "M122,154 C124,168 129,180 138,188 C136,178 135,166 134,154 Z"
    licks = ('<path d="M58,168 C46,175 40,186 37,198 C46,191 52,186 58,183 Z" fill="url(#ws)"/>'
             '<path d="M147,166 C159,171 167,182 170,193 C161,187 155,183 148,181 Z" fill="url(#ws)"/>')
    out = (circ(100, 178, 60, "url(#wg)", .9) + licks +
           '<path d="%s" fill="url(#wt)" stroke="%s" stroke-width="1.5" stroke-linejoin="round" opacity=".95"/>' % (outer, RIM) +
           '<path d="%s" fill="url(#wi)"/><path d="%s" fill="url(#wi)"/><path d="%s" fill="url(#wi)"/>' % (inner1, inner2, inner3) +
           star4(84, 180, 3.4, EYE_L, .9) + star4(120, 188, 2.8, CYAN, .85) + star4(70, 166, 2.2, EYE_L, .65) +
           star4(136, 172, 2.4, EYE_L, .7) + circ(96, 194, 1.3, EYE_L, .85) + circ(126, 168, 1.1, CYAN, .8) +
           circ(108, 178, 1.1, "#FFFFFF", .75) + circ(76, 190, 1.0, "#FFFFFF", .65) + moon(112, 170, .62, RIM_L, .85, 20) +
           circ(92, 170, .9, CYAN, .7) + moon(70, 182, .45, PINK, .75, -30))
    return doc(out, defs)


def _ear():
    defs = (lin("eo", [(0, EAR_C), (1, BODY_BOT)]) + lin("ei", [(0, CYAN, .95), (1, RIM_L, .95)], 0, 1, 0, 0) +
            rad("eg", [(0, CYAN, .5), (1, CYAN, 0)]))
    out = (circ(62, 46, 20, "url(#eg)", .55) +
           '<path d="M50,80 C45,56 48,36 56,21 C58,21 61,22 63,24 C74,33 85,44 94,57 Z" fill="url(#eo)" stroke="%s" '
           'stroke-width="1.8" stroke-linejoin="round"/>' % RIM +
           '<path d="M58,66 C56,52 57,40 61,31 C69,37 77,45 83,54 Z" fill="url(#ei)" stroke="%s" stroke-width=".9" '
           'stroke-linejoin="round" opacity=".92"/>' % EYE_L +
           pth("M60,60 C59,50 60,42 62,36", stroke="#FFFFFF", sw=1.2, op=.55))
    return out, defs


def ear_l():
    out, defs = _ear()
    return doc(out, defs)


def ear_r():
    out, defs = _ear()
    return doc(mirror(out), defs)


# ------------------------------------------------------------------ helmet + visor
def body():
    defs = (lin("bd", [(0, BODY_TOP), (.55, BODY_TOP), (1, BODY_BOT)]) +
            rad("hl", [(0, RIM_L, .42), (1, RIM_L, 0)], .30, .16, .62) +
            lin("nk", [(0, RIM_L), (.5, CYAN), (1, RIM_L)], 0, 0, 1, 0))
    out = ('<path d="%s" fill="url(#bd)"/>' % HEAD +
           '<path d="%s" fill="url(#hl)"/>' % HEAD +
           '<path d="%s" fill="none" stroke="%s" stroke-width="1.9" stroke-linejoin="round" opacity=".95"/>' % (HEAD, RIM) +
           '<g transform="translate(100,100) scale(.962) translate(-100,-100)"><path d="%s" fill="none" stroke="%s" '
           'stroke-width=".8" opacity=".38"/></g>' % (HEAD, RIM_L) +
           pth("M55,94 C55,68 70,52 94,46", stroke="#FFFFFF", sw=3.2, op=.30) +
           pth("M52,106 C51,102 51,99 52,96", stroke="#FFFFFF", sw=2.2, op=.22) +
           pth("M100,42 L100,58", stroke=RIM, sw=1.2, op=.35) +
           pth("M90,45 L90,52 M110,45 L110,52", stroke=RIM_L, sw=1.0, op=.26) +
           pth("M54,152 C72,166 128,166 146,152", stroke=CYAN, sw=9, op=.16) +
           pth("M54,152 C72,166 128,166 146,152", stroke="url(#nk)", sw=3.6, op=.95) +
           pth("M60,156 C76,166 124,166 140,156", stroke="#FFFFFF", sw=.8, op=.35) +
           moon(100, 153, .5, RIM_L, .7) + circ(76, 150, .9, CYAN, .8) + circ(126, 149, .9, EYE_L, .8))
    return doc(out, defs)


def pods():
    """The headphone pieces on the sides of the helmet. Drawn over the arms so the arms tuck behind them."""
    defs = rad("pod", [(0, CYAN, .45), (1, CYAN, 0)])
    out = (circ(44, 120, 15, "url(#pod)", .7) + circ(156, 120, 15, "url(#pod)", .7) +
           '<ellipse cx="45" cy="120" rx="7.5" ry="12" fill="%s" stroke="%s" stroke-width="1.6"/>' % (ARM_C, RIM) +
           '<ellipse cx="155" cy="120" rx="7.5" ry="12" fill="%s" stroke="%s" stroke-width="1.6"/>' % (ARM_C, RIM) +
           circ(45, 120, 3.6, "none", .95, CYAN, 1.8) + circ(155, 120, 3.6, "none", .95, CYAN, 1.8) +
           pth("M41,112 C41,108 43,106 46,105", stroke="#FFFFFF", sw=1.1, op=.35) +
           pth("M159,112 C159,108 157,106 154,105", stroke="#FFFFFF", sw=1.1, op=.35))
    return doc(out, defs)


def face_plate():
    defs = (lin("vg", [(0, DEEP), (.6, DEEP), (1, ARM_C)]) +
            rad("vgl", [(0, CYAN, .13), (1, CYAN, 0)]))
    out = ('<rect x="58" y="81" width="84" height="68" rx="18" fill="url(#vg)" stroke="%s" stroke-width="1.8"/>' % RIM +
           '<rect x="61.5" y="84.5" width="77" height="61" rx="15" fill="none" stroke="%s" stroke-width=".9" opacity=".30"/>' % CYAN +
           circ(80, 116, 24, "url(#vgl)") + circ(120, 116, 24, "url(#vgl)"))
    for y in range(90, 148, 6):
        out += '<path d="M64,%s H136" stroke="#FFFFFF" stroke-width=".9" opacity=".035"/>' % y
    for x, y, r, o in ((68, 98, .8, .6), (132, 96, .7, .5), (74, 142, .7, .5), (128, 143, .8, .6), (101, 95, .6, .45),
                       (64, 124, .6, .4), (137, 128, .7, .45), (92, 144, .6, .4)):
        out += circ(x, y, r, EYE_L, o)
    return doc(out, defs)


def visor_glass():
    defs = lin("gl", [(0, "#FFFFFF", .20), (1, "#FFFFFF", 0)], 0, 0, 1, 1)
    out = ('<path d="M70,86 L88,86 L70,132 Z" fill="url(#gl)"/>'
           '<path d="M94,86 L100,86 L82,134 L77,134 Z" fill="#FFFFFF" opacity=".05"/>' +
           pth("M64,102 C64,93 70,88 80,86", stroke="#FFFFFF", sw=1.6, op=.30))
    return doc(out, defs)


def blush():
    defs = rad("bl", [(0, "#FF7BA3", .85), (.7, "#FF7BA3", .38), (1, "#FF7BA3", 0)])
    return doc('<ellipse cx="67" cy="134" rx="10" ry="6.2" fill="url(#bl)"/>'
               '<ellipse cx="133" cy="134" rx="10" ry="6.2" fill="url(#bl)"/>', defs)


# ------------------------------------------------------------------ eyes and mouths (eyes at x=80 and x=120, y=116)
def _eye(inner):
    return inner + mirror(inner)


def eye_open():
    defs = (rad("eg", [(0, EYE_L), (.55, CYAN), (1, CYAN, .9)], .5, .45, .55) +
            rad("go", [(0, CYAN, .60), (.55, CYAN, .22), (1, CYAN, 0)]))
    one = (circ(80, 116, 22, "url(#go)") + circ(80, 116, 13.8, "url(#eg)") +
           circ(80, 116, 13.8, "none", .55, "#FFFFFF", .9) + circ(75.4, 111.2, 4.6, "#FFFFFF", .97) +
           circ(84.5, 121, 2.2, "#FFFFFF", .9) + pth("M70,121 Q80,129 90,121", stroke=EYE_L, sw=1.3, op=.55))
    return doc(_eye(one), defs)


def eye_happy():
    one = (pth("M68,123 Q80,102 92,123", stroke=CYAN, sw=11, op=.22) + pth("M68,123 Q80,102 92,123", stroke=CYAN, sw=5.4) +
           pth("M69,121 Q80,104 91,121", stroke=EYE_L, sw=1.6, op=.8))
    return doc(_eye(one))


def eye_closed():
    one = (pth("M68,117 Q80,126 92,117", stroke=CYAN, sw=10, op=.2) + pth("M68,117 Q80,126 92,117", stroke=CYAN, sw=4.6) +
           pth("M70,118 Q80,124 90,118", stroke=EYE_L, sw=1.4, op=.7))
    return doc(_eye(one))


def eye_focus():
    defs = (rad("eg", [(0, EYE_L), (.55, CYAN), (1, CYAN, .9)], .5, .5, .6) +
            rad("go", [(0, CYAN, .55), (1, CYAN, 0)]))
    one = (circ(80, 119, 20, "url(#go)") +
           '<path d="M66,111 L94,119 L94,123 Q94,131 86,131 L75,131 Q66,131 66,123 Z" fill="url(#eg)"/>' +
           pth("M66,111 L94,119", stroke=EYE_L, sw=1.4, op=.9) + circ(75.5, 122.5, 3.4, "#FFFFFF", .95) + circ(85, 126.5, 1.6, "#FFFFFF", .85))
    return doc(_eye(one), defs)


def eye_angry():
    defs = rad("eg", [(0, "#FFE3EA"), (.55, PINK), (1, "#FF6F94", .9)], .5, .5, .6)
    one = (circ(80, 119, 20, PINK, .2) +
           '<path d="M66,110 L94,121 L94,124 Q94,131 86,131 L75,131 Q66,131 66,123 Z" fill="url(#eg)"/>' +
           pth("M64,108 L96,120", stroke="#FF6F94", sw=2.2) + circ(75.5, 123, 3, "#FFFFFF", .9))
    return doc(_eye(one), defs)


def _glow_stroke(d, color=None, w=2.6):
    color = color or CYAN
    return pth(d, stroke=color, sw=w * 2.4, op=.20) + pth(d, stroke=color, sw=w)


def mouth_smile():
    return doc(_glow_stroke("M93,131 Q96.5,137 100,131 Q103.5,137 107,131", w=2.1))


def mouth_open():
    defs = lin("mo", [(0, "#4A1458"), (1, MAG)])
    out = ('<path d="M90,128 C91,142 109,142 110,128 Z" fill="url(#mo)" stroke="%s" stroke-width="2" stroke-linejoin="round"/>' % CYAN +
           '<ellipse cx="100" cy="137.5" rx="5.6" ry="3.4" fill="%s" opacity=".95"/>' % PINK +
           pth("M92,129.4 H108", stroke="#FFFFFF", sw=1.3, op=.55))
    return doc(out, defs)


def mouth_o():
    return doc(circ(100, 134, 4.4, "#0B0A22", .85, CYAN, 2.2) + circ(100, 134, 7.5, "none", .18, CYAN, 3))


def mouth_flat():
    return doc(_glow_stroke("M93,133 H107", w=2.2))


def mouth_frown():
    return doc(_glow_stroke("M92,137 Q100,128 108,137", w=2.1))


def mouth_wavy():
    return doc(_glow_stroke("M91,133 q3,-4 6,0 t6,0 t6,0", w=2.0))


# ------------------------------------------------------------------ headband
def headband():
    defs = (lin("hb", [(0, BAND_HI), (.45, BAND), (1, BAND_D)]) +
            lin("pl", [(0, "#FFFFFF"), (.45, PLATE), (1, "#9C99C8")], 0, 0, 1, 1))
    band = "M45,97 C48,80 72,68 100,68 C128,68 152,80 155,97 L155,106 C150,92 128,84 100,84 C72,84 50,92 45,106 Z"
    out = ('<path d="M52,100 C60,92 80,88 100,88 C120,88 140,92 148,100 L148,108 C138,99 120,94 100,94 C80,94 62,99 52,108 Z" '
           'fill="%s" opacity=".30"/>' % DEEP +
           '<path d="%s" fill="url(#hb)" stroke="%s" stroke-width="1.6" stroke-linejoin="round"/>' % (band, ink_or(INK)) +
           pth("M48,92 C56,79 76,71 100,71 C124,71 144,79 152,92", stroke="#FFFFFF", sw=1.6, op=.38) +
           '<path d="M47,101 C54,91 74,87 100,87 C126,87 146,91 153,101" fill="none" stroke="#FFFFFF" stroke-width=".9" '
           'stroke-dasharray="3 3" opacity=".30"/>' +
           '<rect x="79" y="76" width="42" height="21" rx="4.5" fill="url(#pl)" stroke="%s" stroke-width="1.5"/>' % PLATE_EDGE +
           '<rect x="81" y="78" width="38" height="17" rx="3" fill="none" stroke="#FFFFFF" stroke-width=".9" opacity=".7"/>' +
           crescent(100, 86.5, .55) +
           circ(83.4, 80, .9, "#7C79AE", .9) + circ(116.6, 80, .9, "#7C79AE", .9) +
           circ(83.4, 93, .9, "#7C79AE", .9) + circ(116.6, 93, .9, "#7C79AE", .9) +
           circ(152, 92, 7, BAND_D, 1, INK, 1.8) + pth("M147,90 L157,95 M148,96 L156,89", stroke=BAND, sw=1.2, op=.8))
    return doc(out, defs)


def ink_or(c):
    return c


def band_tails():
    defs = (lin("t1", [(0, BAND), (1, BAND_HI)], 0, 0, 1, 0) + lin("t2", [(0, BAND_D), (1, BAND)], 0, 0, 1, 1))
    out = ('<path d="M150,89 C165,80 181,80 197,90 C192,93 189,92 187,97 C190,99 193,100 196,103 C183,101 169,98 150,98 Z" '
           'fill="url(#t1)" stroke="%s" stroke-width="1.5" stroke-linejoin="round"/>' % INK +
           '<path d="M150,95 C168,99 178,111 187,131 C182,129 180,132 177,137 C174,125 166,113 150,103 Z" '
           'fill="url(#t2)" stroke="%s" stroke-width="1.5" stroke-linejoin="round"/>' % INK +
           pth("M156,88 C168,84 180,85 190,91", stroke="#FFFFFF", sw=1.0, op=.3))
    for x, y, r in ((166, 90, .9), (176, 87, .8), (184, 93, .7), (172, 108, .8), (178, 120, .8), (170, 98, .7), (181, 101, .8)):
        out += circ(x, y, r, "#FFFFFF", .75)
    out += star4(179, 90, 3.4, EYE_L, .9) + star4(177, 123, 3.0, CYAN, .85)
    return doc(out, defs)


# ------------------------------------------------------------------ arms (shoulders at (48,122) and (152,122))
def _arm_segment(x1, y1, x2, y2, band=True):
    """A dark robot capsule from shoulder to hand with a glowing band and a lavender paw."""
    import math
    dx, dy = x2 - x1, y2 - y1
    n = math.hypot(dx, dy) or 1
    ux, uy = dx / n, dy / n
    px, py = -uy, ux
    mx, my = x1 + dx * .58, y1 + dy * .58
    out = ('<path d="M%s,%s L%s,%s" stroke="%s" stroke-width="16" stroke-linecap="round" fill="none"/>' % (x1, y1, x2, y2, RIM) +
           '<path d="M%s,%s L%s,%s" stroke="%s" stroke-width="12" stroke-linecap="round" fill="none"/>' % (x1, y1, x2, y2, ARM_C) +
           '<path d="M%s,%s L%s,%s" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round" fill="none" opacity=".16"/>'
           % (x1 + px * -3.6, y1 + py * -3.6, x2 + px * -3.6, y2 + py * -3.6))
    if band:
        out += ('<path d="M%s,%s L%s,%s" stroke="%s" stroke-width="8" stroke-linecap="round" fill="none" opacity=".28"/>'
                '<path d="M%s,%s L%s,%s" stroke="%s" stroke-width="3" stroke-linecap="round" fill="none"/>'
                % (mx - px * 5.2, my - py * 5.2, mx + px * 5.2, my + py * 5.2, CYAN,
                   mx - px * 5.2, my - py * 5.2, mx + px * 5.2, my + py * 5.2, CYAN))
    hx, hy = x2 + ux * 2.5, y2 + uy * 2.5
    out += (circ(hx, hy, 7.6, "#B9B2F0", 1, RIM, 1.5) + circ(hx - 2, hy - 2.4, 2.4, "#FFFFFF", .55) +
            circ(hx + px * 2.6 + ux * 3.2, hy + py * 2.6 + uy * 3.2, .9, "#4A3FA0", .8) +
            circ(hx - px * 2.6 + ux * 3.2, hy - py * 2.6 + uy * 3.2, .9, "#4A3FA0", .8))
    return out


def arm_right():
    return doc(_arm_segment(152, 122, 164, 144))


def arm_left():
    return doc(mirror(_arm_segment(152, 122, 164, 144)))


def arm_wave():
    return doc(_arm_segment(152, 122, 177, 88) + pth("M186,72 q4,-5 9,-1 M189,80 q6,-4 10,1", stroke=CYAN, sw=1.4, op=.7))


def arm_wave_left():
    return doc(mirror(_arm_segment(152, 122, 177, 88)))


def arm_think():
    return doc(_arm_segment(152, 122, 140, 152, band=True))


def arm_thumb():
    """A thumbs-up on her left side (shoulder at (48,122))."""
    one = _arm_segment(152, 122, 168, 118, band=True)
    one += ('<path d="M171,110 L171,98" fill="none" stroke="%s" stroke-width="6.4" stroke-linecap="round"/>'
            '<path d="M171,110 L171,98" fill="none" stroke="#B9B2F0" stroke-width="4" stroke-linecap="round"/>'
            '<path d="M170,101 L170,99" stroke="#FFFFFF" stroke-width="1.4" stroke-linecap="round" opacity=".6"/>' % RIM)
    return doc(mirror(one))


# ------------------------------------------------------------------ back view
def back_body():
    defs = lin("bd", [(0, BODY_TOP), (1, BODY_BOT)]) + rad("hl", [(0, RIM_L, .30), (1, RIM_L, 0)], .5, .2, .6)
    ears = ('<path d="M50,80 C45,56 48,36 56,21 C58,21 61,22 63,24 C74,33 85,44 94,57 Z" fill="%s" stroke="%s" stroke-width="1.8" '
            'stroke-linejoin="round"/>' % (EAR_C, RIM))
    out = (ears + mirror(ears) + '<path d="%s" fill="url(#bd)" stroke="%s" stroke-width="1.9" stroke-linejoin="round"/>' % (HEAD, RIM) +
           '<path d="%s" fill="url(#hl)"/>' % HEAD + pth("M52,100 C52,70 70,52 100,50", stroke="#FFFFFF", sw=2.6, op=.18) +
           '<path d="M46,98 C60,86 140,86 154,98 L154,108 C140,96 60,96 46,108 Z" fill="%s" stroke="%s" stroke-width="1.5"/>' % (BAND, INK) +
           circ(100, 97, 6, BAND_D, 1, INK, 1.6) + pth("M54,150 C72,164 128,164 146,150", stroke=CYAN, sw=3, op=.8) +
           star4(100, 130, 4, EYE_L, .6) + moon(100, 146, .5, RIM_L, .7))
    return doc(out, defs)


def back_tails():
    out = ('<path d="M100,96 C91,103 85,114 82,127 L90,126 C91,116 96,107 103,100Z" fill="%s" stroke="%s" stroke-width="1.5" stroke-linejoin="round"/>'
           '<path d="M100,96 C109,104 116,115 120,129 L112,127 C110,117 105,108 97,101Z" fill="%s" stroke="%s" stroke-width="1.5" stroke-linejoin="round"/>'
           % (BAND, INK, BAND_D, INK) + star4(84, 124, 2.4, EYE_L, .8) + star4(118, 126, 2.2, CYAN, .8))
    return doc(out)


# ------------------------------------------------------------------ extras: sparkles, holograms, speed lines
def sparkles_a():
    out = (star4(30, 80, 7, CYAN, .95) + star4(172, 62, 5, EYE_L, .9) + star4(24, 150, 4, RIM_L, .85) +
           star4(176, 160, 6, CYAN, .85) + moon(30, 178, 1.5, RIM_L, .9, -20) + circ(50, 54, 1.5, "#FFFFFF", .8) +
           circ(160, 44, 1.3, CYAN, .8) + circ(14, 112, 1.2, "#FFFFFF", .7))
    return doc(out)


def sparkles_b():
    out = (star4(168, 106, 4.5, EYE_L, .9) + star4(36, 118, 5.5, EYE_L, .9) + star4(150, 190, 4, CYAN, .8) +
           star4(52, 196, 4.5, CYAN, .85) + moon(172, 186, 1.3, PINK, .85, 30) + circ(184, 130, 1.3, "#FFFFFF", .8) +
           circ(20, 52, 1.2, CYAN, .8) + circ(176, 36, 1.4, "#FFFFFF", .7))
    return doc(out)


def holo_panels():
    defs = lin("pf", [(0, CYAN, .22), (1, CYAN, .05)])
    left = ('<g transform="translate(2,92) rotate(-6)"><rect x="0" y="0" width="44" height="40" rx="4" fill="url(#pf)" stroke="%s" '
            'stroke-width="1.2" opacity=".95"/>' % CYAN +
            ''.join('<rect x="5" y="%s" width="%s" height="2.2" rx="1" fill="%s" opacity=".7"/>' % (6 + 6 * i, 34 - 5 * (i % 3), EYE_L)
                    for i in range(5)) +
            '<circle cx="34" cy="31" r="5" fill="none" stroke="%s" stroke-width="1.2"/></g>' % CYAN)
    right = ('<g transform="translate(152,84) rotate(5)"><rect x="0" y="0" width="46" height="44" rx="4" fill="url(#pf)" stroke="%s" '
             'stroke-width="1.2"/>' % CYAN +
             ''.join('<rect x="%s" y="%s" width="5" height="%s" fill="%s" opacity=".8"/>' % (6 + 8 * i, 38 - h, h, EYE_L)
                     for i, h in enumerate((10, 18, 13, 24, 30))) +
             '<path d="M5,14 L17,10 L27,16 L40,6" fill="none" stroke="%s" stroke-width="1.3"/></g>' % CYAN)
    arc = pth("M8,86 C30,70 170,70 192,86", stroke=CYAN, sw=1.2, op=.5) + pth("M8,140 C40,156 160,156 192,140", stroke=CYAN, sw=1.2, op=.4)
    return doc(left + right + arc, defs)


def speed_lines():
    out = ""
    for y, x0, w, o in ((96, 2, 50, .55), (112, 0, 64, .45), (128, 8, 44, .5), (146, 0, 58, .4), (164, 10, 40, .45), (180, 4, 52, .35)):
        out += '<path d="M%s,%s L%s,%s" stroke="%s" stroke-width="2.4" stroke-linecap="round" opacity="%s"/>' % (x0, y, x0 + w, y, CYAN, o)
        out += '<path d="M%s,%s L%s,%s" stroke="#FFFFFF" stroke-width="1" stroke-linecap="round" opacity="%s"/>' % (x0 + 8, y - 1, x0 + w - 6, y - 1, o * .6)
    return doc(out)


LAYERS.update({
    "aura": aura, "holo_ring": holo_ring, "wisps": wisps, "ear_l": ear_l, "ear_r": ear_r, "body": body, "pods": pods,
    "face_plate": face_plate, "visor_glass": visor_glass, "blush": blush, "eye_open": eye_open, "eye_happy": eye_happy,
    "eye_closed": eye_closed, "eye_focus": eye_focus, "eye_angry": eye_angry, "mouth_smile": mouth_smile,
    "mouth_open": mouth_open, "mouth_o": mouth_o, "mouth_flat": mouth_flat, "mouth_frown": mouth_frown,
    "mouth_wavy": mouth_wavy, "headband": headband, "band_tails": band_tails, "arm_l": arm_left, "arm_r": arm_right,
    "arm_wave": arm_wave, "arm_wave_l": arm_wave_left, "arm_think": arm_think, "arm_thumb": arm_thumb,
    "back_body": back_body, "back_tails": back_tails, "sparkles_a": sparkles_a, "sparkles_b": sparkles_b,
    "holo_panels": holo_panels, "speed_lines": speed_lines,
})
'''

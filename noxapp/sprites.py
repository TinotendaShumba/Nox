"""Renders the SVG art into pixmaps and draws them; small path helpers."""

import re

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QPainter, QPainterPath, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from .art_svg import art
from .constants import CH, CW


# ---------------------------------------------------------------- sprites
class Sprites:
    SS = 2.0

    def __init__(self, recolor=None):
        self.pix = {}
        size = (int(CW * self.SS), int(CH * self.SS))
        pattern = re.compile("|".join(re.escape(k) for k in recolor)) if recolor else None
        for name, build in art.LAYERS.items():
            svg = build()
            if pattern:
                svg = pattern.sub(lambda mt: recolor[mt.group(0)], svg)
            renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
            pm = QPixmap(size[0], size[1])
            pm.fill(Qt.GlobalColor.transparent)
            pp = QPainter(pm)
            pp.setRenderHint(QPainter.RenderHint.Antialiasing)
            renderer.render(pp, QRectF(0, 0, size[0], size[1]))
            pp.end()
            self.pix[name] = pm
        self.src = QRectF(0, 0, size[0], size[1])
        self.dst = QRectF(0, 0, CW, CH)

    def draw(self, p, name, pivot=(0.0, 0.0), rot=0.0, sx=1.0, sy=1.0, dx=0.0, dy=0.0, alpha=1.0):
        p.save()
        if alpha < 1.0:
            p.setOpacity(alpha)
        p.translate(pivot[0] + dx, pivot[1] + dy)
        p.rotate(rot)
        p.scale(sx, sy)
        p.translate(-pivot[0], -pivot[1])
        p.drawPixmap(self.dst, self.pix[name], self.src)
        p.restore()


def heart_path(size):
    p = QPainterPath()
    p.moveTo(0, size * 0.9)
    p.cubicTo(-size * 1.5, -size * 0.1, -size * 0.6, -size * 1.1, 0, -size * 0.4)
    p.cubicTo(size * 0.6, -size * 1.1, size * 1.5, -size * 0.1, 0, size * 0.9)
    return p


def sparkle_path(r):
    p = QPainterPath()
    p.moveTo(0, -r)
    p.quadTo(0, 0, r, 0)
    p.quadTo(0, 0, 0, r)
    p.quadTo(0, 0, -r, 0)
    p.quadTo(0, 0, 0, -r)
    return p


def kunai_path():
    blade = QPainterPath()
    blade.moveTo(0, -20)
    blade.lineTo(5, -6)
    blade.lineTo(2.5, 3)
    blade.lineTo(-2.5, 3)
    blade.lineTo(-5, -6)
    blade.closeSubpath()
    return blade

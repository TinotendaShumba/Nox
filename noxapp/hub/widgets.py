"""Painted pieces of the hub: picture cards, the preview pane and a few drawing helpers."""

import time

from PyQt6.QtCore import QRectF, QPointF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QWidget

from .. import theme as _theme
from ..util import clamp

FONT = "Segoe UI"
CARD_W = 178
CARD_H = 156
TITLE_FLAGS = Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignTop.value | Qt.TextFlag.TextWordWrap.value
CENTER_FLAGS = Qt.AlignmentFlag.AlignCenter.value
PINK = QColor("#FF6F94")


# ---------------------------------------------------------------- helpers
def tint(color, alpha):
    c = QColor(color)
    c.setAlpha(int(clamp(alpha, 0, 255)))
    return c


def heart_path(cx, cy, s):
    path = QPainterPath()
    path.moveTo(cx, cy + 0.95 * s)
    path.cubicTo(cx - 1.5 * s, cy - 0.05 * s, cx - 0.7 * s, cy - 1.15 * s, cx, cy - 0.3 * s)
    path.cubicTo(cx + 0.7 * s, cy - 1.15 * s, cx + 1.5 * s, cy - 0.05 * s, cx, cy + 0.95 * s)
    path.closeSubpath()
    return path


def draw_heart_badge(p, center, radius=11):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tint("#0B0A22", 200))
    p.drawEllipse(center, radius, radius)
    p.setBrush(PINK)
    p.drawPath(heart_path(center.x(), center.y() + 0.5, radius * 0.5))


def draw_cover(p, pm, target):
    """Fill target with pm, cropping the overflow (like CSS object-fit: cover)."""
    pw, ph = pm.width(), pm.height()
    if pw <= 0 or ph <= 0 or target.height() <= 0:
        return
    want = target.width() / target.height()
    if pw / ph > want:
        sw = ph * want
        src = QRectF((pw - sw) / 2.0, 0.0, sw, float(ph))
    else:
        sh = pw / want
        src = QRectF(0.0, (ph - sh) / 2.0, float(pw), sh)
    p.drawPixmap(target, pm, src)


def draw_contain(p, pm, rect):
    pw, ph = pm.width(), pm.height()
    if pw <= 0 or ph <= 0:
        return
    s = min(rect.width() / pw, rect.height() / ph)
    w, h = pw * s, ph * s
    target = QRectF(rect.center().x() - w / 2.0, rect.center().y() - h / 2.0, w, h)
    p.drawPixmap(target, pm, QRectF(0.0, 0.0, float(pw), float(ph)))


def draw_shimmer(p, rect, now, offset=0.0, radius=12.0):
    """A dim placeholder with a light band sweeping across it (shown while things load)."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 16))
    p.drawRoundedRect(rect, radius, radius)
    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(rect, radius, radius)
    p.setClipPath(clip)
    k = (now * 0.8 + offset) % 1.0
    w = rect.width() * 0.6
    x = rect.left() - w + (rect.width() + 2 * w) * k
    g = QLinearGradient(x, 0.0, x + w, 0.0)
    g.setColorAt(0.0, QColor(255, 255, 255, 0))
    g.setColorAt(0.5, QColor(255, 255, 255, 40))
    g.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setBrush(g)
    p.drawRect(QRectF(x, rect.top(), w, rect.height()))
    p.restore()


def draw_play(p, center, radius, glow=0.0):
    p.setPen(Qt.PenStyle.NoPen)
    if glow > 0:
        p.setBrush(tint(_theme.C_OUTLINE, 70 * glow))
        p.drawEllipse(center, radius + 6 * glow, radius + 6 * glow)
    p.setBrush(tint("#0B0A22", 175))
    p.drawEllipse(center, radius, radius)
    p.setPen(QPen(tint("#FFFFFF", 210), 1.6))
    p.drawEllipse(center, radius, radius)
    tri = QPainterPath()
    k = radius * 0.42
    tri.moveTo(center.x() - k * 0.55, center.y() - k)
    tri.lineTo(center.x() + k * 0.95, center.y())
    tri.lineTo(center.x() - k * 0.55, center.y() + k)
    tri.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FFFFFF"))
    p.drawPath(tri)


def draw_chip(p, right_bottom, text, size=8):
    f = QFont(FONT, size)
    f.setBold(True)
    fm = QFontMetrics(f)
    w = fm.horizontalAdvance(text) + 12
    h = fm.height() + 3
    rect = QRectF(right_bottom.x() - w, right_bottom.y() - h, w, h)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tint("#0B0A22", 205))
    p.drawRoundedRect(rect, h / 2.0, h / 2.0)
    p.setFont(f)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(rect, CENTER_FLAGS, text)


# ---------------------------------------------------------------- card data
class CardData:
    def __init__(self, number, item=None, fav=False, loading=False):
        self.number = number
        self.item = item or {}
        self.fav = fav
        self.loading = loading
        self.pm = None
        self.loaded_at = 0.0

    @property
    def title(self):
        return self.item.get("title") or ""

    @property
    def kind(self):
        return self.item.get("kind") or "image"

    @property
    def extra(self):
        return self.item.get("extra") or ""


# ---------------------------------------------------------------- the grid cards
class CardDelegate(QStyledItemDelegate):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel

    def sizeHint(self, option, index):
        return QSize(CARD_W, CARD_H)

    def paint(self, p, option, index):
        card = self.panel.card_at(index.row())
        if card is None:
            return
        now = time.perf_counter()
        pal = _theme.PALETTE
        accent, accent2 = _theme.C_OUTLINE, _theme.C_DOTS
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)

        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(option.rect).adjusted(6, 6, -6, -6)
        if hovered or selected:
            p.translate(0.0, -2.0)

        if selected:
            p.setPen(Qt.PenStyle.NoPen)
            for i, a in ((4, 14), (3, 22), (2, 34), (1, 46)):
                p.setBrush(tint(accent, a))
                p.drawRoundedRect(r.adjusted(-i, -i, i, i), 15 + i, 15 + i)
        body = QLinearGradient(r.topLeft(), r.bottomLeft())
        lift = 1.0 if (hovered or selected) else 0.0
        body.setColorAt(0.0, tint(pal["body_top"], 225 + 25 * lift))
        body.setColorAt(1.0, tint(pal["body_bot"], 245))
        p.setBrush(body)
        if selected:
            p.setPen(QPen(accent, 2.0))
        elif hovered:
            p.setPen(QPen(tint(accent2, 170), 1.4))
        else:
            p.setPen(QPen(tint(accent, 60), 1.0))
        p.drawRoundedRect(r, 15, 15)

        thumb = QRectF(r.left() + 6, r.top() + 6, r.width() - 12, 96)
        if card.loading:
            draw_shimmer(p, thumb, now, card.number * 0.07, 11)
            line = QRectF(r.left() + 10, thumb.bottom() + 12, r.width() * 0.7, 9)
            draw_shimmer(p, line, now, card.number * 0.07 + 0.2, 4)
            line2 = QRectF(r.left() + 10, thumb.bottom() + 28, r.width() * 0.45, 9)
            draw_shimmer(p, line2, now, card.number * 0.07 + 0.35, 4)
            p.restore()
            return

        clip = QPainterPath()
        clip.addRoundedRect(thumb, 11, 11)
        p.save()
        p.setClipPath(clip)
        if card.pm is not None:
            fade = clamp((now - card.loaded_at) / 0.28, 0.0, 1.0)
            p.setOpacity(fade)
            draw_cover(p, card.pm, thumb)
            p.setOpacity(1.0)
            if fade < 1.0:
                draw_shimmer(p, thumb, now, 0.0, 11)
        else:
            draw_shimmer(p, thumb, now, card.number * 0.07, 11)
        p.restore()

        # number badge
        c = QPointF(thumb.left() + 15, thumb.top() + 15)
        p.setPen(QPen(tint(accent2, 200), 1.2))
        p.setBrush(tint("#0B0A22", 210))
        p.drawEllipse(c, 10.5, 10.5)
        nf = QFont(FONT, 8)
        nf.setBold(True)
        p.setFont(nf)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(c.x() - 10, c.y() - 10, 20, 20), CENTER_FLAGS, str(card.number))

        if card.kind == "video":
            draw_play(p, thumb.center(), 17, 1.0 if (hovered or selected) else 0.0)
            if card.extra:
                draw_chip(p, QPointF(thumb.right() - 6, thumb.bottom() - 6), card.extra)
        if card.fav:
            draw_heart_badge(p, QPointF(thumb.right() - 15, thumb.top() + 15), 11)

        # title (two lines at most)
        tf = QFont(FONT, 9)
        tf.setBold(selected)
        p.setFont(tf)
        p.setPen(QColor("#FFFFFF") if (hovered or selected) else tint("#E8E6FF", 225))
        area = QRectF(r.left() + 10, thumb.bottom() + 6, r.width() - 20, 34)
        fm = QFontMetrics(tf)
        text = fm.elidedText(card.title, Qt.TextElideMode.ElideRight, int(area.width() * 1.9))
        p.save()
        p.setClipRect(area)
        p.drawText(area, TITLE_FLAGS, text)
        p.restore()
        p.restore()


# ---------------------------------------------------------------- the big preview
class PreviewPane(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.cur = None
        self.prev = None
        self.t_fade = 0.0
        self.loading = False
        self.busy = False
        self.kind = "image"
        self.extra = ""
        self.fav = False

    def clear(self):
        self.cur = self.prev = None
        self.loading = self.busy = False
        self.fav = False
        self.update()

    def show_loading(self):
        self.prev = self.cur
        self.cur = None
        self.loading = True
        self.busy = False
        self.update()

    def show_pixmap(self, pm):
        self.prev = self.cur
        self.cur = pm
        self.t_fade = time.perf_counter()
        self.loading = False
        self.update()

    def set_overlay(self, kind, extra, fav):
        self.kind, self.extra, self.fav = kind, extra, fav
        self.update()

    def _draw_pm(self, p, pm, rect, opacity):
        p.setOpacity(opacity * 0.22)
        draw_cover(p, pm, rect)          # a soft backdrop, so the picture never sits on flat black
        p.setOpacity(opacity)
        draw_contain(p, pm, rect)
        p.setOpacity(1.0)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        now = time.perf_counter()
        pal = _theme.PALETTE
        accent = _theme.C_OUTLINE
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 17, 17)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tint(pal["deep"], 255))
        p.drawPath(path)

        p.save()
        p.setClipPath(path)
        k = clamp((now - self.t_fade) / 0.25, 0.0, 1.0)
        if self.cur is not None:
            if self.prev is not None and k < 1.0:
                self._draw_pm(p, self.prev, r, 1.0)
            self._draw_pm(p, self.cur, r, k)
        elif self.loading:
            draw_shimmer(p, r, now, 0.0, 17)
        if self.busy:
            seg = r.width() * 0.35
            x = r.left() - seg + (r.width() + 2 * seg) * ((now * 0.9) % 1.0)
            g = QLinearGradient(x, 0.0, x + seg, 0.0)
            g.setColorAt(0.0, tint(accent, 0))
            g.setColorAt(0.5, tint(_theme.C_DOTS, 255))
            g.setColorAt(1.0, tint(accent, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawRect(QRectF(x, r.bottom() - 3.0, seg, 3.0))
        p.restore()

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(tint(accent, 150), 1.5))
        p.drawPath(path)

        if self.cur is not None:
            if self.kind == "video":
                draw_play(p, r.center(), 30, 0.6)
                if self.extra:
                    draw_chip(p, QPointF(r.right() - 10, r.bottom() - 10), self.extra, 9)
            if self.fav:
                draw_heart_badge(p, QPointF(r.right() - 22, r.top() + 22), 14)
        p.end()

"""The download panel: a small floating card per running download, coloured like Nox's current outfit."""

import math
import time

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QPainterPath,
                         QPen)
from PyQt6.QtWidgets import QWidget

from . import theme as _theme
from .downloads import MANAGER, fmt_bytes, fmt_eta, fmt_speed
from .util import clamp, lerp

LEFT = Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value
RIGHT = Qt.AlignmentFlag.AlignRight.value | Qt.AlignmentFlag.AlignVCenter.value

CARD_W = 344
CARD_H = 74
GAP = 8
PAD = 10


def _tint(color, alpha):
    c = QColor(color)
    c.setAlpha(int(alpha))
    return c


class Card:
    """What one job looks like (painted by the panel; no child widgets needed)."""

    def __init__(self, job):
        self.job = job
        self.shown = 0.0            # smoothed bar fraction (never goes backwards)
        self.born = time.perf_counter()
        self.finished_at = None

    def step(self, dt):
        frac = self.job.fraction
        if frac is not None:
            target = max(self.shown, frac)
            self.shown = lerp(self.shown, target, clamp(dt * 9.0, 0.0, 1.0))
            if abs(self.shown - target) < 0.0015:
                self.shown = target


class DownloadPanel(QWidget):
    def __init__(self, nox):
        super().__init__()
        self.nox = nox
        self.cards = {}             # job id -> Card
        self.dismissed = False
        self.t = 0.0
        self.last = time.perf_counter()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setToolTip("Click to hide (the download keeps going)")
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)
        self.cleanup = QTimer(self)
        self.cleanup.setSingleShot(True)
        self.cleanup.timeout.connect(self.drop_finished)
        MANAGER.changed.connect(self.on_job)

    # ------------------------------------------------------------ job events (UI thread)
    def on_job(self, job):
        card = self.cards.get(job.id)
        if card is None:
            card = self.cards[job.id] = Card(job)
            self.dismissed = False
        if job.state != "running" and card.finished_at is None:
            card.finished_at = time.perf_counter()
            self.cleanup.start(2600 if job.state == "done" else 6500)
        self.relayout()
        if not self.dismissed and not self.isVisible():
            self.show()
            self.timer.start()
        self.update()

    def drop_finished(self):
        now = time.perf_counter()
        keep = {}
        for jid, card in self.cards.items():
            if card.finished_at is None:
                keep[jid] = card
            else:
                ttl = 2.5 if card.job.state == "done" else 6.4
                if now - card.finished_at < ttl:
                    keep[jid] = card
        self.cards = keep
        if not self.cards:
            self.timer.stop()
            self.hide()
            return
        self.relayout()
        if any(c.finished_at is not None for c in self.cards.values()):
            self.cleanup.start(900)

    # ------------------------------------------------------------ layout
    def relayout(self):
        n = max(1, len(self.cards))
        self.setFixedSize(CARD_W + 2 * PAD, n * CARD_H + (n - 1) * GAP + 2 * PAD)
        self.reposition()

    def reposition(self):
        n = self.nox
        s = n.scale_f
        cx, _ = n.sprite_center()
        w, h = float(self.width()), float(self.height())
        scr = QGuiApplication.primaryScreen().availableGeometry()
        left, top, right, bottom = float(scr.left()), float(scr.top()), float(scr.right()), float(scr.bottom())
        x = cx + 100 * s - w                       # right edge lines up with the sprite
        y = float(n.y()) - h + 6                   # sits just above Nox's speech bubble
        if y < top + 4:
            y = float(n.y()) + n.H - 6             # no room above: go below
        x = clamp(x, left + 4, max(left + 4, right - w - 4))
        y = clamp(y, top + 4, max(top + 4, bottom - h - 4))
        if abs(x - self.x()) >= 1 or abs(y - self.y()) >= 1:
            self.move(int(x), int(y))

    # ------------------------------------------------------------ animation
    def tick(self):
        now = time.perf_counter()
        dt = min(0.1, now - self.last)
        self.last = now
        self.t += dt
        for card in self.cards.values():
            card.step(dt)
        if self.isVisible():
            self.reposition()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dismissed = True
            self.hide()
            self.timer.stop()

    # ------------------------------------------------------------ painting
    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = PAD
        for card in self.cards.values():
            self.paint_card(p, card, QRectF(PAD, y, CARD_W, CARD_H))
            y += CARD_H + GAP
        p.end()

    def paint_card(self, p, card, r):
        job = card.job
        pal = _theme.PALETTE
        rim, rim_l, eye = _theme.C_OUTLINE, _theme.C_DOTS, _theme.C_CYAN
        failed = job.state == "failed"
        done = job.state == "done"
        accent = QColor("#FF7A8A") if failed else (QColor("#7DE3A8") if done else rim)
        accent2 = QColor("#FFB0B8") if failed else (QColor("#B6F5CF") if done else eye)

        # slide-in on arrival
        age = clamp((time.perf_counter() - card.born) / 0.28, 0.0, 1.0)
        ease = 1 - (1 - age) ** 3
        p.save()
        p.setOpacity(ease)
        p.translate(0, (1 - ease) * 10)

        # shadow + body
        for i, a in ((3, 14), (2, 22), (1, 30)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_tint("#000000", a))
            p.drawRoundedRect(r.adjusted(-i, -i + 2, i, i + 3), 15 + i, 15 + i)
        body = QLinearGradient(r.topLeft(), r.bottomLeft())
        body.setColorAt(0.0, _tint(pal.get("body_top", "#35316A"), 245))
        body.setColorAt(1.0, _tint(pal.get("body_bot", "#15132F"), 250))
        p.setBrush(body)
        p.setPen(QPen(_tint(accent, 190), 1.4))
        p.drawRoundedRect(r, 14, 14)

        # icon bubble with an arrow (or tick / cross)
        ic = QRectF(r.left() + 12, r.top() + 12, 34, 34)
        p.setPen(Qt.PenStyle.NoPen)
        glow = _tint(accent, 55 + 25 * math.sin(self.t * 3.0)) if not (done or failed) else _tint(accent, 70)
        p.setBrush(glow)
        p.drawEllipse(ic.adjusted(-3, -3, 3, 3))
        p.setBrush(_tint(pal.get("deep", "#0B0A22"), 255))
        p.setPen(QPen(accent, 1.6))
        p.drawEllipse(ic)
        pen = QPen(accent2, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        c = ic.center()
        if done:
            path = QPainterPath()
            path.moveTo(c.x() - 7, c.y() + 0.5)
            path.lineTo(c.x() - 2, c.y() + 5.5)
            path.lineTo(c.x() + 8, c.y() - 5)
            p.drawPath(path)
        elif failed:
            p.drawLine(int(c.x() - 5.5), int(c.y() - 5.5), int(c.x() + 5.5), int(c.y() + 5.5))
            p.drawLine(int(c.x() - 5.5), int(c.y() + 5.5), int(c.x() + 5.5), int(c.y() - 5.5))
        else:
            bob = 2.2 * math.sin(self.t * 5.0)
            p.drawLine(int(c.x()), int(c.y() - 8 + bob), int(c.x()), int(c.y() + 5 + bob))
            head = QPainterPath()
            head.moveTo(c.x() - 5.5, c.y() - 0.5 + bob)
            head.lineTo(c.x(), c.y() + 5.5 + bob)
            head.lineTo(c.x() + 5.5, c.y() - 0.5 + bob)
            p.drawPath(head)
            p.drawLine(int(c.x() - 7), int(c.y() + 9), int(c.x() + 7), int(c.y() + 9))

        # title + percent
        left = r.left() + 56
        right = r.right() - 14
        pct_text = ""
        frac = job.fraction
        if done:
            pct_text = "Ready"
        elif failed:
            pct_text = "Failed"
        elif frac is not None:
            pct_text = "%d%%" % int(card.shown * 100 + 0.5)
        title_font = QFont("Segoe UI", 10)
        title_font.setBold(True)
        pct_font = QFont("Segoe UI", 10)
        pct_font.setBold(True)
        p.setFont(pct_font)
        pw = QFontMetrics(pct_font).horizontalAdvance(pct_text) if pct_text else 0
        p.setPen(accent2)
        p.drawText(QRectF(right - pw - 2, r.top() + 10, pw + 4, 20),
                   RIGHT, pct_text)
        p.setFont(title_font)
        p.setPen(QColor("#F2F0FF"))
        title = QFontMetrics(title_font).elidedText(job.title, Qt.TextElideMode.ElideRight,
                                                     int(right - left - pw - 10))
        p.drawText(QRectF(left, r.top() + 10, right - left - pw - 8, 20),
                   LEFT, title)

        # progress bar
        bar = QRectF(left, r.top() + 36, right - left, 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_tint("#000000", 120))
        p.drawRoundedRect(bar, 4, 4)
        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(bar, 4, 4)
        p.setClipPath(clip)
        if frac is None and not (done or failed):
            # unknown size: a soft capsule glides back and forth
            seg = bar.width() * 0.32
            pos = (math.sin(self.t * 2.2) * 0.5 + 0.5) * (bar.width() - seg)
            g = QLinearGradient(bar.left() + pos, 0, bar.left() + pos + seg, 0)
            g.setColorAt(0.0, _tint(rim, 30))
            g.setColorAt(0.5, accent2)
            g.setColorAt(1.0, _tint(rim, 30))
            p.setBrush(g)
            p.drawRoundedRect(QRectF(bar.left() + pos, bar.top(), seg, bar.height()), 4, 4)
        else:
            fill_frac = 1.0 if (done or failed) else card.shown
            fw = max(bar.height(), bar.width() * fill_frac) if fill_frac > 0 else 0
            if fw:
                fill = QRectF(bar.left(), bar.top(), fw, bar.height())
                g = QLinearGradient(fill.left(), 0, fill.right(), 0)
                g.setColorAt(0.0, accent)
                g.setColorAt(1.0, accent2)
                p.setBrush(g)
                p.drawRoundedRect(fill, 4, 4)
                if not (done or failed):
                    # a shimmer that sweeps across the filled part
                    sw = 46.0
                    sx = fill.left() + ((self.t * 90.0) % (fw + sw * 2)) - sw
                    sh = QLinearGradient(sx, 0, sx + sw, 0)
                    sh.setColorAt(0.0, QColor(255, 255, 255, 0))
                    sh.setColorAt(0.5, QColor(255, 255, 255, 110))
                    sh.setColorAt(1.0, QColor(255, 255, 255, 0))
                    p.setBrush(sh)
                    p.drawRect(QRectF(sx, fill.top(), sw, fill.height()))
        p.restore()

        # numbers: size, speed, time left
        sub_font = QFont("Segoe UI", 8)
        p.setFont(sub_font)
        p.setPen(QColor("#B9B3EC"))
        if failed:
            sub = "Couldn't download - I'll try again next time"
        elif done:
            sub = "%s in %d s" % (fmt_bytes(job.done) if job.done else "Done",
                                  max(1, int(round(time.monotonic() - job.started))))
        elif frac is None:
            sub = "%s so far  -  size unknown" % fmt_bytes(job.done) if job.done else "Starting..."
        else:
            bits = ["%s of %s" % (fmt_bytes(job.done), fmt_bytes(job.total))]
            if job.speed > 0:
                bits.append(fmt_speed(job.speed))
            eta = fmt_eta(job.eta)
            if eta:
                bits.append(eta)
            sub = "   -   ".join(bits)
        sub = QFontMetrics(sub_font).elidedText(sub, Qt.TextElideMode.ElideRight, int(right - left))
        p.drawText(QRectF(left, r.top() + 48, right - left, 18),
                   LEFT, sub)
        p.restore()

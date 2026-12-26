"""A small floating pill that shows what Nox heard, and how she understood it."""

import time

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PyQt6.QtWidgets import QWidget

from . import theme as _theme
from .util import clamp

PAD_X = 16
PAD_Y = 9
MAX_W = 600


class HeardToast(QWidget):
    def __init__(self, nox):
        super().__init__()
        self.nox = nox
        self.heard = ""
        self.understood = ""
        self.ok = True
        self.until = 0.0
        self.born = 0.0
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.tick)

    # ------------------------------------------------------------ API
    def show_heard(self, text, seconds=5.0):
        self.heard, self.understood, self.ok = text.strip(), "", True
        self._start(seconds)

    def set_understood(self, text, ok=True, seconds=6.5):
        self.understood, self.ok = text, ok
        self._start(seconds)

    def _start(self, seconds):
        now = time.perf_counter()
        if now > self.until:
            self.born = now
        self.until = now + seconds
        self.relayout()
        if not self.isVisible():
            self.show()
        self.timer.start()
        self.update()

    # ------------------------------------------------------------ layout
    def fonts(self):
        small = QFont("Segoe UI", 8)
        small.setBold(True)
        body = QFont("Segoe UI", 10)
        body.setItalic(True)
        step = QFont("Segoe UI", 10)
        step.setBold(True)
        return small, body, step

    def relayout(self):
        small, body, step = self.fonts()
        fb, fs = QFontMetrics(body), QFontMetrics(step)
        w = 0
        lines = 0
        if self.heard:
            w = max(w, fb.horizontalAdvance("\u201c%s\u201d" % self.heard) + 62)
            lines += 1
        if self.understood:
            w = max(w, fs.horizontalAdvance(self.understood) + 62)
            lines += 1
        w = int(clamp(w + 2 * PAD_X, 160, MAX_W))
        h = int(2 * PAD_Y + max(1, lines) * 21)
        self.setFixedSize(w, h)
        self.reposition()

    def reposition(self):
        n = self.nox
        s = n.scale_f
        cx, _ = n.sprite_center()
        w, h = float(self.width()), float(self.height())
        scr = QGuiApplication.primaryScreen().availableGeometry()
        left, top, right, bottom = float(scr.left()), float(scr.top()), float(scr.right()), float(scr.bottom())
        x = cx + 100 * s - w
        y = float(n.y()) - h - 2
        dl = getattr(n, "downloads", None)
        if dl is not None and dl.isVisible():
            y -= dl.height() + 6
        if y < top + 4:
            y = float(n.y()) + n.H + 2
        x = clamp(x, left + 4, max(left + 4, right - w - 4))
        y = clamp(y, top + 4, max(top + 4, bottom - h - 4))
        if abs(x - self.x()) >= 1 or abs(y - self.y()) >= 1:
            self.move(int(x), int(y))

    def tick(self):
        now = time.perf_counter()
        left = self.until - now
        if left <= 0:
            self.timer.stop()
            self.hide()
            return
        self.setWindowOpacity(clamp(left / 0.6, 0.0, 1.0) if left < 0.6 else clamp((now - self.born) / 0.15, 0.0, 1.0))
        if self.isVisible():
            self.reposition()

    # ------------------------------------------------------------ painting
    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = _theme.PALETTE
        accent = _theme.C_OUTLINE if self.ok else QColor("#FF7A8A")
        accent2 = _theme.C_DOTS if self.ok else QColor("#FFB0B8")
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(Qt.PenStyle.NoPen)
        for i, a in ((2, 16), (1, 26)):
            p.setBrush(QColor(0, 0, 0, a))
            p.drawRoundedRect(r.adjusted(-i, -i + 1, i, i + 2), r.height() / 2 + i, r.height() / 2 + i)
        c = QColor(pal["body_bot"])
        c.setAlpha(240)
        p.setBrush(c)
        edge = QColor(accent)
        edge.setAlpha(190)
        p.setPen(edge)
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)

        small, body, step = self.fonts()
        y = r.top() + PAD_Y - 2
        x = r.left() + PAD_X + 4
        if self.heard:
            p.setFont(small)
            p.setPen(accent2)
            p.drawText(QRectF(x, y, 44, 21), Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value, "HEARD")
            p.setFont(body)
            p.setPen(QColor("#E8E6FF"))
            text = QFontMetrics(body).elidedText("\u201c%s\u201d" % self.heard, Qt.TextElideMode.ElideRight,
                                                 int(r.width() - 2 * PAD_X - 54))
            p.drawText(QRectF(x + 48, y, r.width() - 2 * PAD_X - 54, 21),
                       Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value, text)
            y += 21
        if self.understood:
            p.setFont(small)
            p.setPen(accent2)
            p.drawText(QRectF(x, y, 44, 21), Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value,
                       "DOING" if self.ok else "STOP")
            p.setFont(step)
            p.setPen(QColor("#FFFFFF"))
            text = QFontMetrics(step).elidedText(self.understood, Qt.TextElideMode.ElideRight,
                                                 int(r.width() - 2 * PAD_X - 54))
            p.drawText(QRectF(x + 48, y, r.width() - 2 * PAD_X - 54, 21),
                       Qt.AlignmentFlag.AlignLeft.value | Qt.AlignmentFlag.AlignVCenter.value, text)
        p.end()

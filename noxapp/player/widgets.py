"""Small painted controls for the player."""

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QPushButton, QSlider, QStyle

from .. import theme as _theme
from ..hub.widgets import tint


class IconButton(QPushButton):
    """A round button that paints its own icon, so it looks the same on every machine."""

    def __init__(self, icon, tip="", size=34, parent=None):
        super().__init__(parent)
        self.icon_name = icon
        self.setFixedSize(size, size)
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_icon(self, name):
        if name != self.icon_name:
            self.icon_name = name
            self.update()

    def sizeHint(self):
        return QSize(self.width(), self.height())

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hot = self.underMouse()
        down = self.isDown()
        accent = _theme.C_OUTLINE
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tint(accent, 120 if down else (70 if hot else 0)))
        p.drawEllipse(r)
        if self.icon_name in ("play", "pause"):
            p.setBrush(tint(accent, 255 if hot else 215))
            p.drawEllipse(r)
        col = QColor("#FFFFFF") if hot or self.icon_name in ("play", "pause") else tint("#E8E6FF", 225)
        p.setPen(QPen(col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        c = r.center()
        s = min(r.width(), r.height()) / 2.0
        getattr(self, "_draw_" + self.icon_name, lambda *a: None)(p, c, s, col)
        p.end()

    # ---- icons (c = centre, s = half the button size)
    def _fill(self, p, col):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)

    def _tri(self, p, x, y, w, h, right=True):
        path = QPainterPath()
        if right:
            path.moveTo(x, y - h / 2); path.lineTo(x + w, y); path.lineTo(x, y + h / 2)
        else:
            path.moveTo(x + w, y - h / 2); path.lineTo(x, y); path.lineTo(x + w, y + h / 2)
        path.closeSubpath()
        p.drawPath(path)

    def _draw_play(self, p, c, s, col):
        self._fill(p, col)
        self._tri(p, c.x() - s * 0.25, c.y(), s * 0.72, s * 0.85)

    def _draw_pause(self, p, c, s, col):
        self._fill(p, col)
        for dx in (-0.28, 0.12):
            p.drawRoundedRect(QRectF(c.x() + s * dx, c.y() - s * 0.42, s * 0.2, s * 0.84), 1.5, 1.5)

    def _draw_next(self, p, c, s, col):
        self._fill(p, col)
        self._tri(p, c.x() - s * 0.4, c.y(), s * 0.6, s * 0.7)
        p.drawRoundedRect(QRectF(c.x() + s * 0.26, c.y() - s * 0.35, s * 0.14, s * 0.7), 1, 1)

    def _draw_prev(self, p, c, s, col):
        self._fill(p, col)
        self._tri(p, c.x() - s * 0.2, c.y(), s * 0.6, s * 0.7, right=False)
        p.drawRoundedRect(QRectF(c.x() - s * 0.4, c.y() - s * 0.35, s * 0.14, s * 0.7), 1, 1)

    def _draw_close(self, p, c, s, col):
        k = s * 0.32
        p.drawLine(QPointF(c.x() - k, c.y() - k), QPointF(c.x() + k, c.y() + k))
        p.drawLine(QPointF(c.x() - k, c.y() + k), QPointF(c.x() + k, c.y() - k))

    def _corners(self, p, c, s, inward):
        k, a = s * 0.42, s * 0.2
        for sx in (-1, 1):
            for sy in (-1, 1):
                x, y = c.x() + sx * k, c.y() + sy * k
                d = -1 if inward else 1
                p.drawLine(QPointF(x, y), QPointF(x - sx * a * d, y))
                p.drawLine(QPointF(x, y), QPointF(x, y - sy * a * d))

    def _draw_full(self, p, c, s, col):
        self._corners(p, c, s, inward=False)

    def _draw_exitfull(self, p, c, s, col):
        self._corners(p, c, s, inward=True)

    def _draw_mini(self, p, c, s, col):
        k = s * 0.42
        p.drawRoundedRect(QRectF(c.x() - k, c.y() - k * 0.7, k * 2, k * 1.4), 2, 2)
        self._fill(p, col)
        p.drawRoundedRect(QRectF(c.x() + k * 0.1, c.y() + k * 0.05, k * 0.8, k * 0.5), 1, 1)

    def _draw_restore(self, p, c, s, col):
        k = s * 0.42
        p.drawRoundedRect(QRectF(c.x() - k, c.y() - k * 0.7, k * 2, k * 1.4), 2, 2)

    def _draw_vol(self, p, c, s, col):
        self._fill(p, col)
        body = QPainterPath()
        body.moveTo(c.x() - s * 0.5, c.y() - s * 0.18); body.lineTo(c.x() - s * 0.25, c.y() - s * 0.18)
        body.lineTo(c.x() + s * 0.05, c.y() - s * 0.45); body.lineTo(c.x() + s * 0.05, c.y() + s * 0.45)
        body.lineTo(c.x() - s * 0.25, c.y() + s * 0.18); body.lineTo(c.x() - s * 0.5, c.y() + s * 0.18)
        body.closeSubpath()
        p.drawPath(body)
        p.setPen(QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(c.x() - s * 0.1, c.y() - s * 0.3, s * 0.5, s * 0.6), -50 * 16, 100 * 16)
        p.drawArc(QRectF(c.x() - s * 0.1, c.y() - s * 0.5, s * 0.8, s * 1.0), -50 * 16, 100 * 16)

    def _draw_mute(self, p, c, s, col):
        self._draw_vol(p, c, s * 0.9, col)
        p.setPen(QPen(QColor("#FF7A8A"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(c.x() - s * 0.55, c.y() + s * 0.5), QPointF(c.x() + s * 0.55, c.y() - s * 0.5))


class SeekSlider(QSlider):
    """A slider you can click anywhere on to jump there."""

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() > self.minimum():
            value = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(event.position().x()),
                                                   max(1, self.width()))
            self.setValue(value)
            self.sliderMoved.emit(value)
        super().mousePressEvent(event)

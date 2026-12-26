"""A themed floating card for answers: text, a numbered list, or a study card, with buttons."""

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QListWidget, QPushButton, QStackedLayout,
                             QTextEdit, QVBoxLayout, QWidget)

from . import theme as _theme
from .hub.style import build_style, mix, rgba
from .hub.widgets import tint
from .util import clamp

SHADOW = 20
RADIUS = 20


class ResultCard(QWidget):
    row_picked = pyqtSignal(int)

    def __init__(self, nox):
        super().__init__()
        self.nox = nox
        self.copy_text = ""
        self.buttons = []
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(500, 380)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW + 18, SHADOW + 14, SHADOW + 18, SHADOW + 14)
        outer.setSpacing(10)
        head = QHBoxLayout()
        self.chip = QLabel("NOX")
        self.chip.setObjectName("chip")
        self.title = QLabel("")
        self.title.setObjectName("title")
        head.addWidget(self.chip)
        head.addWidget(self.title, 1)
        close = QPushButton("\u2715")
        close.setObjectName("close")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(lambda *_: self.hide())
        head.addWidget(close)
        outer.addLayout(head)
        self.stack = QStackedLayout()
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.rows = QListWidget()
        self.rows.setFrameShape(QFrame.Shape.NoFrame)
        self.rows.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.rows.itemActivated.connect(lambda it: self.row_picked.emit(self.rows.row(it)))
        self.rows.itemDoubleClicked.connect(lambda it: self.row_picked.emit(self.rows.row(it)))
        self.stack.addWidget(self.text)
        self.stack.addWidget(self.rows)
        outer.addLayout(self.stack, 1)
        self.btn_row = QHBoxLayout()
        self.btn_row.setSpacing(8)
        outer.addLayout(self.btn_row)
        self.apply_theme()

    # ------------------------------------------------------------ look
    def apply_theme(self):
        pal = _theme.PALETTE
        extra = ("QTextEdit, QListWidget { background: rgba(0,0,0,18%%); color: #EEEAFF; border-radius: 12px; padding: 8px;"
                 " font-family: 'Segoe UI'; font-size: 13px; }"
                 "QListWidget::item { padding: 8px 6px; border-radius: 8px; }"
                 "QListWidget::item:selected { background: %s; color: #FFFFFF; }" % rgba(pal["rim"], 80))
        self.setStyleSheet(build_style(pal) + extra)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = _theme.PALETTE
        body = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(1, 11):
            p.setBrush(QColor(0, 0, 0, int(26 * (1 - i / 11.0))))
            p.drawRoundedRect(body.adjusted(-i * 1.7, -i * 1.2 + 5, i * 1.7, i * 1.7 + 5), RADIUS + i, RADIUS + i)
        path = QPainterPath()
        path.addRoundedRect(body, RADIUS, RADIUS)
        bg = QLinearGradient(body.topLeft(), body.bottomRight())
        bg.setColorAt(0.0, tint(pal["body_top"], 250))
        bg.setColorAt(1.0, tint(pal["body_bot"], 252))
        p.setBrush(bg)
        p.drawPath(path)
        p.save()
        p.setClipPath(path)
        glow = QRadialGradient(body.left() + 120.0, body.top() + 10.0, 360.0)
        glow.setColorAt(0.0, tint(pal["aura"], 60))
        glow.setColorAt(1.0, tint(pal["aura"], 0))
        p.setBrush(glow)
        p.drawRect(body)
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(tint(_theme.C_OUTLINE, 200), 1.6))
        p.drawPath(path)
        p.end()

    def place(self):
        n = self.nox
        s = n.scale_f
        cx, _ = n.sprite_center()
        w, h = float(self.width()), float(self.height())
        scr = QGuiApplication.primaryScreen().availableGeometry()
        left, top, right, bottom = float(scr.left()), float(scr.top()), float(scr.right()), float(scr.bottom())
        x = cx - 100 * s - w - 8
        if x < left + 4:
            x = clamp(cx + 100 * s + 8, left + 4, max(left + 4, right - w - 4))
        y = clamp(float(n.y()) + n.H - h - 40, top + 4, max(top + 4, bottom - h - 4))
        self.move(int(x), int(y))

    def _show(self, title, chip="NOX"):
        self.title.setText(title)
        self.chip.setText(chip)
        self.place()
        self.show()
        self.raise_()

    def set_buttons(self, buttons):
        """buttons: [(label, callback, primary?)]. A Copy button is added automatically when there is text to copy."""
        while self.btn_row.count():
            item = self.btn_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.buttons = []
        self.btn_row.addStretch(1)
        for label, fn, primary in buttons:
            b = QPushButton(label)
            if primary:
                b.setObjectName("primary")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda *_a, f=fn: f())
            self.btn_row.addWidget(b)
            self.buttons.append(b)

    # ------------------------------------------------------------ what it can show
    def show_busy(self, title, message="Working on it..."):
        self.copy_text = ""
        self.text.setHtml('<p style="color:#B9B3EC; font-size:14px;">%s</p>' % message)
        self.stack.setCurrentWidget(self.text)
        self.set_buttons([("Close", self.hide, False)])
        self._show(title)

    def show_text(self, title, body, copy_text=None, chip="NOX"):
        self.copy_text = body if copy_text is None else copy_text
        self.text.setPlainText(body)
        self.stack.setCurrentWidget(self.text)
        self.set_buttons([("Copy", self._copy, True), ("Close", self.hide, False)])
        self._show(title, chip)

    def show_html(self, title, html, buttons, chip="STUDY"):
        self.copy_text = ""
        self.text.setHtml(html)
        self.stack.setCurrentWidget(self.text)
        self.set_buttons(buttons + [("Close", self.hide, False)])
        self._show(title, chip)

    def show_rows(self, title, rows, chip="FILES"):
        """rows: list of (main text, small text). Double-click or say "open the second one"."""
        self.copy_text = ""
        self.rows.clear()
        for i, (main, small) in enumerate(rows, 1):
            self.rows.addItem("%d.  %s\n      %s" % (i, main, small))
        if rows:
            self.rows.setCurrentRow(0)
        self.stack.setCurrentWidget(self.rows)
        self.set_buttons([("Open", lambda: self.row_picked.emit(max(0, self.rows.currentRow())), True),
                          ("Close", self.hide, False)])
        self._show(title, chip)

    def _copy(self):
        if self.copy_text:
            QGuiApplication.clipboard().setText(self.copy_text)

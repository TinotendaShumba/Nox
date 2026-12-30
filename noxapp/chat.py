"""The little chat box next to Nox."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from .util import clamp


# ---------------------------------------------------------------- chat box
CHAT_STYLE = """
#panel { background: #15132F; border: 2px solid #8C84F0; border-radius: 14px; }
QLineEdit { background: #0B0A22; color: #E8E6FF; border: 1px solid #4B3FA8; border-radius: 8px;
            padding: 6px 8px; font-size: 13px; selection-background-color: #6A47E0; }
QPushButton { background: #6A47E0; color: white; border: none; border-radius: 8px;
              padding: 6px 12px; font-weight: bold; }
QPushButton:hover { background: #7B5CF0; }
#no { background: #3A3566; }
#no:hover { background: #4B4580; }
QLabel { color: #D6D0FF; font-size: 12px; }
"""


class ChatLine(QLineEdit):
    nav = pyqtSignal(int)
    escaped = pyqtSignal()

    def keyPressEvent(self, e):
        key = e.key()
        if key == Qt.Key.Key_Up:
            self.nav.emit(-1)
        elif key == Qt.Key.Key_Down:
            self.nav.emit(1)
        elif key == Qt.Key.Key_Escape:
            self.escaped.emit()
        else:
            super().keyPressEvent(e)


class ChatBox(QWidget):
    submitted = pyqtSignal(str)
    answered = pyqtSignal(bool)
    mic_down = pyqtSignal()
    mic_up = pyqtSignal()

    def __init__(self, nox):
        super().__init__()
        self.nox = nox
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(360)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        panel = QFrame()
        panel.setObjectName("panel")
        outer.addWidget(panel)
        col = QVBoxLayout(panel)
        col.setContentsMargins(10, 10, 10, 10)
        col.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.line = ChatLine()
        self.line.setPlaceholderText("Type, or hold Mic to talk...")
        self.mic = QPushButton("Mic")
        self.mic.setToolTip("Hold to talk")
        self.send = QPushButton("Send")
        row.addWidget(self.line)
        row.addWidget(self.mic)
        row.addWidget(self.send)
        col.addLayout(row)

        self.confirm_row = QWidget()
        crow = QHBoxLayout(self.confirm_row)
        crow.setContentsMargins(0, 0, 0, 0)
        self.question = QLabel("Are you sure?")
        self.question.setWordWrap(True)
        self.question.setTextFormat(Qt.TextFormat.PlainText)   # file names are never markup
        crow.addWidget(self.question, 1)
        crow.addStretch(1)
        yes = QPushButton("Yes")
        no = QPushButton("No")
        no.setObjectName("no")
        yes.setFocusPolicy(Qt.FocusPolicy.NoFocus)             # mouse click only, not Space or Enter
        crow.addWidget(yes)
        crow.addWidget(no)
        col.addWidget(self.confirm_row)
        self.confirm_row.hide()

        self.setStyleSheet(CHAT_STYLE)
        self.history = []
        self.hist_i = 0
        self.line.returnPressed.connect(self.submit)
        self.send.clicked.connect(self.submit)
        self.mic.pressed.connect(lambda *_: self.mic_down.emit())
        self.mic.released.connect(lambda *_: self.mic_up.emit())
        self.line.nav.connect(self.navigate)
        self.line.escaped.connect(self.close_box)
        yes.clicked.connect(lambda *_: self.answered.emit(True))
        no.clicked.connect(lambda *_: self.answered.emit(False))

    def submit(self):
        text = self.line.text().strip()
        if not text:
            return
        self.history.append(text)
        self.hist_i = len(self.history)
        self.line.clear()
        self.submitted.emit(text)

    def navigate(self, step):
        if not self.history:
            return
        self.hist_i = int(clamp(self.hist_i + step, 0, len(self.history)))
        self.line.setText(self.history[self.hist_i] if self.hist_i < len(self.history) else "")

    def set_mic_visible(self, on):
        self.mic.setVisible(bool(on))

    def set_question(self, text):
        self.question.setText(text)
        self.adjustSize()

    def set_confirm(self, on):
        self.confirm_row.setVisible(bool(on))
        self.adjustSize()

    def close_box(self):
        self.hide()
        self.nox.on_chat_closed()

    def show_near(self):
        self.place()
        self.show()
        self.raise_()
        self.activateWindow()
        self.line.setFocus()

    def place(self):
        n = self.nox
        s = n.scale_f
        cx, _ = n.sprite_center()
        w, h = float(self.width()), float(self.height())
        scr = QGuiApplication.primaryScreen().availableGeometry()
        left, top, right, bottom = (float(scr.left()), float(scr.top()),
                                    float(scr.right()), float(scr.bottom()))
        x = cx - 100 * s - w - 4
        y = float(n.y()) + n.H - h - 12
        if x < left + 4:
            x = cx + 100 * s + 4
        x = clamp(x, left, max(left, right - w))
        y = clamp(y, top, max(top, bottom - h))
        if abs(x - float(self.x())) >= 1 or abs(y - float(self.y())) >= 1:
            self.move(int(x), int(y))

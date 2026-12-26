"""The player window: a themed floating card with a seek bar, volume and voice-controllable playback."""

import threading
import time

from PyQt6.QtCore import QEvent, QRectF, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (QColor, QGuiApplication, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen,
                         QRadialGradient, QShortcut)
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSizeGrip, QStackedLayout, QVBoxLayout, QWidget

from .. import resume, streams, usage_log
from .. import theme as _theme
from ..config import APP_DIR, conf, line
from ..hub.widgets import tint
from ..playqueue import PlayQueue
from ..relay import RELAY
from ..util import clamp
from .backends import StreamBackend, WebBackend
from .style import build_player_style
from .widgets import IconButton, SeekSlider

SHADOW = 22
RADIUS = 20
NORMAL_SIZE = (940, 610)
MINI_SIZE = (452, 340)


def fmt_ms(ms):
    s = max(0, int(ms // 1000))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return ("%d:%02d:%02d" % (h, m, sec)) if h else ("%d:%02d" % (m, sec))


class PlayerWindow(QWidget):
    resolved = pyqtSignal(int, bool, str, str)      # token, ok, stream url, error text
    file_ready = pyqtSignal(int, bool, str)         # token, ok, file path or error
    progress = pyqtSignal(int, int, int)            # token, bytes done, bytes total

    def __init__(self, nox):
        super().__init__()
        self.nox = nox
        self.queue = PlayQueue()
        self.backend = None
        self.stream = None
        self.web = None
        self.token = 0
        self.mode = "normal"                        # normal / mini / full
        self.normal_geo = None
        self.placed = False
        self.volume = int(clamp(int(conf("player", "volume") or 70), 0, 100))
        self.muted = False
        self.dragging = False
        self.pos_ms = 0
        self.dur_ms = 0
        self.last_save = 0.0
        self.sub_text = ""
        self.attempt = ""                              # relay / file / web: which way we're trying
        self._fail_key = None
        self.source_active = False                      # True while a loaded source can still report a failure
        self.pending_headers = {}
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(*NORMAL_SIZE)

        self.outer = QVBoxLayout(self)
        self.outer.setSpacing(8)

        # ---- title row
        self.title_row = QWidget()
        trow = QHBoxLayout(self.title_row)
        trow.setContentsMargins(0, 0, 0, 0)
        tcol = QVBoxLayout()
        tcol.setSpacing(0)
        self.title = QLabel("Nox player")
        self.title.setObjectName("title")
        self.sub = QLabel("")
        self.sub.setObjectName("sub")
        tcol.addWidget(self.title)
        tcol.addWidget(self.sub)
        trow.addLayout(tcol, 1)
        self.queue_chip = QLabel("")
        self.queue_chip.setObjectName("queue")
        trow.addWidget(self.queue_chip)
        trow.addSpacing(6)
        self.btn_mini = IconButton("mini", "Mini player", 30)
        self.btn_full = IconButton("full", "Full screen", 30)
        self.btn_close = IconButton("close", "Close", 30)
        for b in (self.btn_mini, self.btn_full, self.btn_close):
            trow.addWidget(b)
        self.outer.addWidget(self.title_row)

        # ---- the picture
        self.stage = QStackedLayout()
        self.status = QLabel("")
        self.status.setObjectName("status")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stage.addWidget(self.status)
        self.stage_host = QWidget()
        self.stage_host.setLayout(self.stage)
        self.stage_host.setMinimumSize(320, 180)
        self.outer.addWidget(self.stage_host, 1)

        # ---- controls
        self.controls = QWidget()
        crow = QHBoxLayout(self.controls)
        crow.setContentsMargins(0, 0, 0, 0)
        crow.setSpacing(8)
        self.btn_prev = IconButton("prev", "Previous video", 32)
        self.btn_play = IconButton("play", "Play / pause", 40)
        self.btn_next = IconButton("next", "Next video", 32)
        self.t_cur = QLabel("0:00")
        self.t_cur.setObjectName("time")
        self.seek = SeekSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, 1000)
        self.t_tot = QLabel("0:00")
        self.t_tot.setObjectName("time")
        self.btn_vol = IconButton("vol", "Mute", 30)
        self.vol = SeekSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(self.volume)
        self.vol.setFixedWidth(92)
        self.btn_restore = IconButton("restore", "Back to normal size", 30)
        self.btn_close_mini = IconButton("close", "Close", 30)
        for w in (self.btn_prev, self.btn_play, self.btn_next, self.t_cur):
            crow.addWidget(w)
        crow.addWidget(self.seek, 1)
        for w in (self.t_tot, self.btn_vol, self.vol, self.btn_restore, self.btn_close_mini):
            crow.addWidget(w)
        self.outer.addWidget(self.controls)
        self.grip = QSizeGrip(self)

        # ---- wiring
        self.btn_play.clicked.connect(lambda *_: self.cmd_toggle())
        self.btn_next.clicked.connect(lambda *_: self.cmd_next())
        self.btn_prev.clicked.connect(lambda *_: self.cmd_prev())
        self.btn_close.clicked.connect(lambda *_: self.close_player())
        self.btn_close_mini.clicked.connect(lambda *_: self.close_player())
        self.btn_mini.clicked.connect(lambda *_: self.cmd_mini())
        self.btn_restore.clicked.connect(lambda *_: self.cmd_normal())
        self.btn_full.clicked.connect(lambda *_: self.cmd_fullscreen() if self.mode != "full" else self.cmd_normal())
        self.btn_vol.clicked.connect(lambda *_: self.cmd_mute() if not self.muted else self.cmd_unmute())
        self.vol.valueChanged.connect(self._on_vol_slider)
        self.seek.sliderPressed.connect(lambda: setattr(self, "dragging", True))
        self.seek.sliderReleased.connect(self._seek_released)
        self.seek.sliderMoved.connect(self._seek_moved)
        self.resolved.connect(self._on_resolved)
        self.file_ready.connect(self._on_file)
        self.progress.connect(self._on_progress)

        for seq, fn in (("Space", self.cmd_toggle), ("Left", lambda: self.cmd_seek_by(-10)),
                        ("Right", lambda: self.cmd_seek_by(10)), ("Up", lambda: self.cmd_volume_by(5)),
                        ("Down", lambda: self.cmd_volume_by(-5)), ("M", self._toggle_mute),
                        ("F", self._toggle_full), ("N", self.cmd_next), ("P", self.cmd_prev),
                        ("Escape", self._escape)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(fn)

        self._apply_chrome()
        self.apply_theme()

    # ------------------------------------------------------------ look
    def apply_theme(self):
        self.setStyleSheet(build_player_style(_theme.PALETTE))
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.mode == "full":
            p.fillRect(self.rect(), QColor("#000000"))
            p.end()
            return
        pal = _theme.PALETTE
        body = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        radius = RADIUS if self.mode == "normal" else 16
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(1, 11):
            p.setBrush(QColor(0, 0, 0, int(26 * (1 - i / 11.0))))
            p.drawRoundedRect(body.adjusted(-i * 1.7, -i * 1.2 + 5, i * 1.7, i * 1.7 + 5), radius + i, radius + i)
        path = QPainterPath()
        path.addRoundedRect(body, radius, radius)
        bg = QLinearGradient(body.topLeft(), body.bottomRight())
        bg.setColorAt(0.0, tint(pal["body_top"], 250))
        bg.setColorAt(1.0, tint(pal["body_bot"], 252))
        p.setBrush(bg)
        p.drawPath(path)
        p.save()
        p.setClipPath(path)
        glow = QRadialGradient(body.left() + 160.0, body.top() + 10.0, 420.0)
        glow.setColorAt(0.0, tint(pal["aura"], 64))
        glow.setColorAt(1.0, tint(pal["aura"], 0))
        p.setBrush(glow)
        p.drawRect(body)
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(tint(_theme.C_OUTLINE, 200), 1.6))
        p.drawPath(path)
        p.end()

    def resizeEvent(self, event):
        self.grip.move(self.width() - self.grip.width() - SHADOW - 4, self.height() - self.grip.height() - SHADOW - 4)
        self.grip.raise_()
        super().resizeEvent(event)

    def mousePressEvent(self, event):
        # drag the window by its title area
        if event.button() == Qt.MouseButton.LeftButton and self.mode != "full":
            if event.position().y() < SHADOW + 56 or self.mode == "mini":
                wh = self.windowHandle()
                if wh is not None:
                    wh.startSystemMove()
        super().mousePressEvent(event)

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton and self.mode == "mini":
            wh = self.windowHandle()
            if wh is not None:
                wh.startSystemMove()
                return True
        if t == QEvent.Type.MouseButtonRelease and ev.button() == Qt.MouseButton.LeftButton and self.mode != "mini":
            self.cmd_toggle()
            return False
        if t == QEvent.Type.MouseButtonDblClick and ev.button() == Qt.MouseButton.LeftButton:
            self._toggle_full()
            return True
        return False

    def closeEvent(self, event):
        self._shutdown()
        super().closeEvent(event)

    # ------------------------------------------------------------ playing
    def play_queue(self, items, index=0):
        self.queue = PlayQueue(items, index)
        self._present()
        self._load_current()

    def _present(self):
        if not self.placed:
            scr = QGuiApplication.primaryScreen().availableGeometry()
            self.move(scr.center().x() - self.width() // 2, scr.center().y() - self.height() // 2)
            self.placed = True
        self.show()
        self.raise_()
        self.activateWindow()

    def _status(self, text):
        self.status.setText(text)
        self.stage.setCurrentWidget(self.status)

    def _load_current(self):
        it = self.queue.current()
        if not it:
            return
        self.token += 1
        self.pos_ms = self.dur_ms = 0
        self.title.setText(it.get("title") or "Video")
        usage_log.note("video", it.get("title"))
        self.sub_text = it.get("credit") or ""
        self.sub.setText(self.sub_text)
        chip = self.queue.text()
        self.queue_chip.setText(chip)
        self.queue_chip.setVisible(bool(chip) and self.mode == "normal")
        self.t_cur.setText("0:00")
        self.t_tot.setText(it.get("extra") or "0:00")
        self.seek.setValue(0)
        self.btn_prev.setEnabled(self.queue.has_prev())
        self.btn_next.setEnabled(self.queue.has_next())
        self.btn_play.set_icon("pause")
        self.attempt = ""
        self._fail_key = None
        self.source_active = False
        self._status("Finding the video...")
        self._start_stream(it, self.token)

    def _resume_ms(self, it):
        return resume.get(it.get("page")) * 1000

    def _start_stream(self, it, token):
        page = it.get("page") or ""
        if not (page and streams.available()):
            self._start_web(it, token, "yt-dlp isn't installed")
            return

        def work():
            try:
                info = streams.resolve(page, int(conf("player", "max_height") or 720))
                self.pending_headers[token] = info.get("headers") or {}
                self.resolved.emit(token, True, info["url"], "")
            except Exception as exc:
                self.resolved.emit(token, False, "", str(exc)[:160])
        threading.Thread(target=work, daemon=True).start()

    def _on_resolved(self, token, ok, url, err):
        if token != self.token:
            return
        it = self.queue.current()
        if not ok:
            print("[Nox] could not find a stream:", err)
            self._start_web(it, token, err)
            return
        be = self._get_stream()
        if be is None:
            self._start_web(it, token, "no Qt video support")
            return
        self._use(be)
        self.attempt = "relay"
        self.source_active = True
        be.load(RELAY.add(url, self.pending_headers.pop(token, {})), self._resume_ms(it))

    def _fallback_ms(self, it):
        """Where to continue from when we have to switch method part-way through."""
        return self.pos_ms if self.pos_ms > 5000 else self._resume_ms(it)

    def _start_file(self, it, token, why):
        """Second try: download the video to a file first, then play that."""
        print("[Nox] streaming failed (%s), downloading the video first" % why)
        self.attempt = "file"
        self.source_active = False
        self._status("Getting the video ready...")

        def work():
            try:
                path = streams.download(it.get("page") or "", APP_DIR / "cache" / "video",
                                        lambda done, total: self.progress.emit(token, int(done), int(total)),
                                        int(conf("player", "max_height") or 720))
                self.file_ready.emit(token, True, path)
            except Exception as exc:
                self.file_ready.emit(token, False, str(exc)[:160])
        threading.Thread(target=work, daemon=True).start()

    def _on_progress(self, token, done, total):
        if token == self.token and self.attempt == "file" and total > 0:
            self.status.setText("Getting the video ready...  %d%%" % int(100 * done / total))

    def _on_file(self, token, ok, path):
        if token != self.token:
            return
        it = self.queue.current()
        be = self._get_stream() if ok else None
        if be is None:
            self._start_web(it, token, path if not ok else "no Qt video support")
            return
        self._use(be)
        self.source_active = True
        be.load(QUrl.fromLocalFile(path).toString(), self._fallback_ms(it))

    def _start_web(self, it, token, why):
        self.attempt = "web"
        vid = streams.video_id(it.get("page"))
        be = self._get_web() if vid else None
        if be is None:
            self._give_up(it, why)
            return
        self._status("Opening YouTube's player...")
        self._use(be)
        self.source_active = True
        be.load(vid, self._resume_ms(it))

    def _give_up(self, it, why):
        print("[Nox] player gave up:", why)
        if it and it.get("page"):
            self.nox.open_url(it["page"])
        self.nox.queue_say(line("That video won't play here, so I opened it in your browser, {t}."), force=True)
        self.close_player()

    def _get_stream(self):
        if self.stream is None:
            try:
                self.stream = StreamBackend()
            except Exception as exc:
                print("[Nox] Qt video playback isn't available:", exc)
                self.stream = False
            else:
                self._wire(self.stream)
        return self.stream or None

    def _get_web(self):
        if self.web is None:
            try:
                self.web = WebBackend()
            except Exception as exc:
                print("[Nox] web player isn't available (pip install PyQt6-WebEngine):", exc)
                self.web = False
            else:
                self._wire(self.web)
        return self.web or None

    def _wire(self, be):
        be.widget().installEventFilter(self)
        self.stage.addWidget(be.widget())
        be.position.connect(lambda ms, b=be: self._on_position(b, ms))
        be.duration.connect(lambda ms, b=be: self._on_duration(b, ms))
        be.playing.connect(lambda on, b=be: self._on_playing(b, on))
        be.ready.connect(lambda b=be: self._on_ready(b))
        be.ended.connect(lambda b=be: self._on_ended(b))
        be.failed.connect(lambda msg, b=be: self._on_failed(b, msg))

    def _use(self, be):
        for other in (self.stream, self.web):
            if other and other is not be:
                other.stop()
        self.backend = be
        be.set_volume(self.volume / 100.0)
        be.set_muted(self.muted)

    # ------------------------------------------------------------ events from the backend
    def _on_ready(self, be):
        if be is self.backend:
            self.stage.setCurrentWidget(be.widget())

    def _on_position(self, be, ms):
        if be is not self.backend:
            return
        self.pos_ms = ms
        if not self.dragging and self.dur_ms > 0:
            self.seek.blockSignals(True)
            self.seek.setValue(int(ms * 1000 / self.dur_ms))
            self.seek.blockSignals(False)
        self.t_cur.setText(fmt_ms(ms))
        if time.time() - self.last_save > 5:
            self._save_progress()

    def _on_duration(self, be, ms):
        if be is self.backend and ms > 0:
            self.dur_ms = ms
            self.t_tot.setText(fmt_ms(ms))

    def _on_playing(self, be, on):
        if be is self.backend:
            self.btn_play.set_icon("pause" if on else "play")
            if on:
                self.stage.setCurrentWidget(be.widget())

    def _on_ended(self, be):
        if be is not self.backend:
            return
        it = self.queue.current()
        if it:
            resume.clear(it.get("page"))
        if self.queue.has_next() and conf("player", "autoplay") is not False:
            self.cmd_next(quiet=True)
        else:
            self.btn_play.set_icon("play")

    def _on_failed(self, be, msg):
        if be is not self.backend:
            return
        it = self.queue.current()
        if not self.source_active:
            return                                  # an echo of a failure we've already dealt with
        self.source_active = False
        key = (self.token, self.attempt)
        self._fail_key = key
        print("[Nox] playback problem (%s, %s): %s" % (be.name, self.attempt, msg))
        if be is self.stream and self.attempt == "relay":
            self._start_file(it, self.token, msg)
        elif be is self.stream and self.attempt == "file":
            self._start_web(it, self.token, msg)
        else:
            self._give_up(it, msg)

    def _save_progress(self):
        it = self.queue.current()
        if it and self.dur_ms > 0:
            resume.save(it.get("page"), self.pos_ms / 1000.0, self.dur_ms / 1000.0)
            self.last_save = time.time()

    # ------------------------------------------------------------ seek / volume widgets
    def _seek_moved(self, value):
        if self.dur_ms > 0:
            self.t_cur.setText(fmt_ms(self.dur_ms * value / 1000.0))

    def _seek_released(self):
        self.dragging = False
        if self.backend and self.dur_ms > 0:
            self.backend.seek_ms(self.dur_ms * self.seek.value() / 1000.0)

    def _on_vol_slider(self, v):
        self.set_volume(v, from_slider=True)

    def set_volume(self, v, from_slider=False):
        self.volume = int(clamp(v, 0, 100))
        if self.volume > 0 and self.muted:
            self.muted = False
        if not from_slider:
            self.vol.blockSignals(True)
            self.vol.setValue(self.volume)
            self.vol.blockSignals(False)
        for be in (self.stream, self.web):
            if be:
                be.set_volume(self.volume / 100.0)
                be.set_muted(self.muted)
        self.btn_vol.set_icon("mute" if (self.muted or self.volume == 0) else "vol")

    def _flash(self, text, ms=1400):
        self.sub.setText(text)
        QTimer.singleShot(ms, lambda: self.sub.setText(self.sub_text))

    # ------------------------------------------------------------ commands (voice, keys, buttons)
    def cmd_pause(self):
        if self.backend:
            self.backend.pause()

    def cmd_resume(self):
        if self.backend:
            self.backend.play()

    def cmd_toggle(self):
        if self.backend:
            self.backend.toggle()

    def cmd_restart(self):
        if self.backend:
            self.backend.seek_ms(0)
            self.backend.play()

    def cmd_seek_by(self, seconds):
        if not self.backend:
            return
        target = self.backend.position_ms() + int(seconds * 1000)
        if self.dur_ms > 0:
            target = min(target, self.dur_ms - 500)
        self.backend.seek_ms(max(0, target))
        self._flash("%s%d s" % ("+" if seconds >= 0 else "-", abs(int(seconds))))

    def cmd_seek_to(self, seconds):
        if self.backend:
            self.backend.seek_ms(max(0, int(seconds * 1000)))
            self._flash("Jumped to %s" % fmt_ms(seconds * 1000))

    def cmd_seek_frac(self, frac):
        if self.backend and self.dur_ms > 0:
            self.cmd_seek_to(self.dur_ms * clamp(frac, 0.0, 1.0) / 1000.0)

    def cmd_volume_by(self, delta):
        self.set_volume(self.volume + int(delta))
        self._flash("Volume %d%%" % self.volume)

    def cmd_volume_set(self, v):
        self.set_volume(int(v))
        self._flash("Volume %d%%" % self.volume)

    def cmd_mute(self):
        self.muted = True
        self.set_volume(self.volume)
        self._flash("Muted")

    def cmd_unmute(self):
        self.muted = False
        self.set_volume(self.volume if self.volume else 50)
        self._flash("Volume %d%%" % self.volume)

    def _toggle_mute(self):
        self.cmd_unmute() if self.muted else self.cmd_mute()

    def cmd_next(self, quiet=False):
        self._save_progress()
        if self.queue.next() is None:
            if not quiet:
                self.nox.queue_say(line("That was the last one, {t}."), force=True)
            return
        self._load_current()

    def cmd_prev(self):
        if self.backend and self.pos_ms > 5000:
            self.cmd_restart()
            return
        self._save_progress()
        if self.queue.prev() is None:
            self.cmd_restart()
            return
        self._load_current()

    def cmd_title(self):
        it = self.queue.current()
        if not it:
            return
        text = it.get("title") or "this video"
        if it.get("credit"):
            text += ", by %s" % it["credit"]
        self.nox.queue_say(line(text + ", {t}."), force=True)

    def cmd_close(self):
        self.close_player()

    # ---- window modes
    def _apply_chrome(self):
        mini, full = self.mode == "mini", self.mode == "full"
        self.title_row.setVisible(not mini and not full)
        for w in (self.btn_prev, self.btn_next, self.t_cur, self.t_tot, self.btn_vol, self.vol):
            w.setVisible(not mini)
        self.btn_restore.setVisible(mini)
        self.btn_close_mini.setVisible(mini)
        self.grip.setVisible(self.mode == "normal")
        self.queue_chip.setVisible(self.mode == "normal" and bool(self.queue_chip.text()))
        if full:
            self.outer.setContentsMargins(12, 8, 12, 10)
        else:
            self.outer.setContentsMargins(SHADOW + 14, SHADOW + 10, SHADOW + 14, SHADOW + 12)
        self.update()

    def cmd_mini(self):
        if self.mode == "mini":
            return
        if self.mode == "normal":
            self.normal_geo = self.geometry()
        elif self.mode == "full":
            self.showNormal()
        self.mode = "mini"
        self._apply_chrome()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, conf("player", "mini_on_top") is not False)
        self.resize(*MINI_SIZE)
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.right() - self.width() + SHADOW - 12, scr.bottom() - self.height() + SHADOW - 12)
        self.show()

    def cmd_normal(self):
        if self.mode == "normal":
            return
        was_full = self.mode == "full"
        self.mode = "normal"
        if was_full:
            self.showNormal()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, False)
        self._apply_chrome()
        if self.normal_geo is not None:
            self.setGeometry(self.normal_geo)
        else:
            self.resize(*NORMAL_SIZE)
        self.show()

    def cmd_fullscreen(self):
        if self.mode == "full":
            return
        if self.mode == "normal":
            self.normal_geo = self.geometry()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, False)
        self.mode = "full"
        self._apply_chrome()
        self.showFullScreen()

    def cmd_exit_fullscreen(self):
        if self.mode == "full":
            self.cmd_normal()

    def _toggle_full(self):
        self.cmd_exit_fullscreen() if self.mode == "full" else self.cmd_fullscreen()

    def _escape(self):
        if self.mode == "full":
            self.cmd_exit_fullscreen()

    # ------------------------------------------------------------ closing
    def _shutdown(self):
        self.token += 1
        self._save_progress()
        for be in (self.stream, self.web):
            if be:
                try:
                    be.stop()
                except Exception:
                    pass
        self.backend = None

    def close_player(self):
        self._shutdown()
        if self.mode == "full":
            self.showNormal()
        self.mode = "normal"
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, False)
        self._apply_chrome()
        self.hide()
        self.nox.on_player_closed()

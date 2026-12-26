"""Window shell: tray icon, right-click menu, mouse handling, show/hide/quit."""

import random
import sys
import time

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QActionGroup, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from .config import autostart_enabled, line
from .constants import PET_LINES, PITCHES, PREVIEWS, SIZES, VOICES, W
from .sprites import Sprites
from .theme import SEASON_MODES, THEME_LABELS
from .util import clamp


class ShellMixin:
    """Window shell: tray icon, right-click menu, mouse handling, show/hide/quit."""

    def make_tray_icon(self):
        size = 64
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        pp = QPainter(pm)
        pp.setRenderHint(QPainter.RenderHint.Antialiasing)
        pp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        ss = Sprites.SS
        src = QRectF(24 * ss, 22 * ss, 152 * ss, 152 * ss)
        for name in ("body", "face_plate", "eye_open", "mouth_smile", "headband"):
            pp.drawPixmap(QRectF(0, 0, size, size), self.sp.pix[name], src)
        pp.end()
        return QIcon(pm)

    def build_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.make_tray_icon(), self)
        self.tray.setToolTip("Nox")
        menu = QMenu()
        self.tray_menu = menu
        menu.addAction("Talk to Nox...").triggered.connect(lambda *_: self.open_chat())
        menu.addAction("Talk with the microphone").triggered.connect(lambda *_: self.listen_now())
        menu.addAction("Bring her back").triggered.connect(lambda *_: self.bring_back())
        menu.addAction("Show / hide Nox").triggered.connect(lambda *_: self.toggle_visible())
        if sys.platform == "win32":
            auto = menu.addAction("Start with Windows")
            auto.setCheckable(True)
            auto.setChecked(autostart_enabled())
            auto.toggled.connect(self.set_autostart_pref)
        menu.addSeparator()
        menu.addAction("Quit").triggered.connect(lambda *_: self.quit_app())
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.bring_back()
            self.open_chat()

    def bring_back(self):
        self.show()
        self.raise_()
        self.peek_edge = None
        self.slide = None
        _, (al, at, ar, ab) = self.screen_rects()
        self.move(int(ar - W - 8), int(ab - self.H + 6))
        self.pop_start = self.t
        self.b_vel = -240.0
        self.touch()
        self.save_state()

    def showEvent(self, e):
        self.timer.setInterval(16)
        super().showEvent(e)

    def toggle_visible(self):
        if self.isVisible():
            self.hide()
        else:
            self.show()

    def quit_app(self):
        self.save_state()
        if self.player:
            self.player.close_player()
        if self.wake:
            self.wake.stop()
        if self.tray:
            self.tray.hide()
        self.quit_requested.emit()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction("Talk to Nox...").triggered.connect(lambda *_: self.open_chat())
        menu.addAction("Talk with the microphone").triggered.connect(lambda *_: self.listen_now())
        menu.addAction("Say something").triggered.connect(lambda *_: self.greet(False))
        menu.addSeparator()

        voice_act = menu.addAction("Voice")
        voice_act.setCheckable(True)
        voice_act.setChecked(self.voice_on)
        voice_act.toggled.connect(self.set_voice_on)

        brain_act = menu.addAction("Chat brain (Ollama)")
        brain_act.setCheckable(True)
        brain_act.setChecked(self.brain_on and self.brain.enabled)
        brain_act.toggled.connect(self.set_brain_on)

        menu.addAction("Edit apps (nox_config.json)").triggered.connect(self.open_config)
        menu.addAction("Reload settings").triggered.connect(lambda *_: self.reload_config())

        vmenu = menu.addMenu("Voice")
        vgroup = QActionGroup(vmenu)
        for label, key in VOICES:
            act = vmenu.addAction(label)
            act.setCheckable(True)
            act.setChecked(self.speaker.voice_key == key)
            act.triggered.connect(lambda _c, k=key: self.set_voice(k))
            vgroup.addAction(act)

        pmenu = menu.addMenu("Pitch")
        pgroup = QActionGroup(pmenu)
        for label, val in PITCHES:
            act = pmenu.addAction(label)
            act.setCheckable(True)
            act.setChecked(abs(self.speaker.pitch - val) < 0.02)
            act.triggered.connect(lambda _c, v=val: self.set_pitch(v))
            pgroup.addAction(act)

        smenu = menu.addMenu("Size")
        sgroup = QActionGroup(smenu)
        for label, val in SIZES:
            act = smenu.addAction(label)
            act.setCheckable(True)
            act.setChecked(abs(self.scale_f - val) < 0.03)
            act.triggered.connect(lambda _c, v=val: self.apply_scale(v))
            sgroup.addAction(act)

        tmenu = menu.addMenu("Outfit")
        tgroup = QActionGroup(tmenu)
        for label, key in THEME_LABELS:
            act = tmenu.addAction(label)
            act.setCheckable(True)
            act.setChecked(self.theme == key)
            act.triggered.connect(lambda _c, k=key: self.set_theme(k))
            tgroup.addAction(act)

        se_menu = menu.addMenu("Season")
        se_group = QActionGroup(se_menu)
        for mode in SEASON_MODES:
            act = se_menu.addAction(mode.capitalize())
            act.setCheckable(True)
            act.setChecked(self.season_mode == mode)
            act.triggered.connect(lambda _c, m=mode: self.set_season(m))
            se_group.addAction(act)

        dance_music = menu.addAction("Dance when music plays")
        dance_music.setCheckable(True)
        dance_music.setChecked(self.sensor.enabled)
        dance_music.toggled.connect(self.set_dance_music)

        menu.addSeparator()
        menu.addAction("Smoke bomb").triggered.connect(lambda *_: self.smoke_bomb())
        menu.addAction("Peek-a-boo").triggered.connect(lambda *_: self.maybe_peek(force=True))
        menu.addAction("Dance").triggered.connect(lambda *_: self.dance_now())
        menu.addAction("Cheer").triggered.connect(lambda *_: self.cheer_now())
        menu.addAction("Kunai").triggered.connect(lambda *_: self.start_dagger(time.perf_counter()))
        menu.addAction("Alert").triggered.connect(lambda *_: self.trigger_alert())

        pm = menu.addMenu("Preview")
        for name in PREVIEWS:
            pm.addAction(name).triggered.connect(lambda _c, n=name: self.preview(n))
        pm.addAction("download bar").triggered.connect(lambda *_: self.demo_download())

        menu.addSeparator()
        menu.addAction("Hide").triggered.connect(self.hide)
        menu.addAction("Quit").triggered.connect(self.quit_app)
        menu.exec(event.globalPos())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            self.drag_off = (pos.x(), pos.y())
            self.press_pos = event.globalPosition()
            self.last_gp = event.globalPosition()
            self.last_move_t = time.perf_counter()
            self.moved = False
            self.press_t = time.perf_counter()
            self.pet_hold = False
            self.was_peek = self.peek_edge is not None
            self.touch()
        elif event.button() == Qt.MouseButton.RightButton:
            self.drag_off = None

    def mouseMoveEvent(self, event):
        if self.drag_off is None:
            return
        gp = event.globalPosition()
        if not self.moved and (gp - self.press_pos).manhattanLength() < 4:
            return
        self.moved = True
        self.pet_hold = False
        self.peek_edge = None
        self.slide = None
        self.track_motion(gp)
        nx, ny = gp.x() - self.drag_off[0], gp.y() - self.drag_off[1]
        (left, top, right, bottom), _ = self.screen_rects()
        s = self.scale_f
        nx = clamp(nx, left - (self.OX + 152 * s), (right + 1) - (self.OX + 48 * s))
        ny = clamp(ny, top - (self.OY + 150 * s), (bottom + 1) - (self.OY + 60 * s))
        self.move(int(nx), int(ny))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.drag_off is not None:
            was_pet = self.pet_hold
            self.drag_off = None
            self.pet_hold = False
            self.last_gp = None
            if was_pet:
                self.say(line(random.choice(PET_LINES)))
            elif not self.moved:
                self.handle_click(time.perf_counter())
            else:
                self.save_state()

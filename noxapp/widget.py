"""The Nox window itself: setup, main loop, and wiring of all the mixins."""

import math
import random
import sys
import threading
import time
from datetime import datetime

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QGuiApplication
from PyQt6.QtWidgets import QWidget

from . import config as _cfg
from . import favourites, thumbcache
from .actions import ActionsMixin
from .behaviour import BehaviourMixin
from .ai_glue import AIMixin
from .brain import Brain
from .chains import ChainMixin
from .chat import ChatBox
from .resultcard import ResultCard
from .study import Deck
from .study_glue import StudyMixin
from .wake import WakeListener, WakeMixin
from .worker import Worker
from .download_ui import DownloadPanel
from .heard_ui import HeardToast
from .helpers_glue import HelpersMixin
from .downloads import MANAGER
from .commands import Commands
from .config import conf, line, read_state
from .constants import (
    BOMB_LINES, BUBBLE_H, CH, CW, DAGGER_TIME, FORGIVE_LINE, PET_LINES, PITCH, SCALE, SULK_TIME,
    TARGETS, VOICE, VOICE_ON, W, YAWN_TIME,
)
from .conversation import ConversationMixin
from .hub_glue import HubMixin
from .listening import ListeningMixin
from .memory import Memory
from .paint import PaintMixin
from .pc_glue import PCMixin
from .player_glue import PlayerMixin
from .plugins import PluginMixin
from .permissions.runtime import PermissionRuntime
from .shell import ShellMixin
from .speech import Speaker
from .sprites import Sprites
from .system import MusicSensor
from .theme import SEASON_MODES, THEMES, recolor_map, set_ui_colors
from .util import clamp, lerp
from .voice_in import PTT_KEYS, Recorder, Transcriber
from .hub.panel import HubPanel
from .hub.search import Searcher


class Nox(PaintMixin, BehaviourMixin, ConversationMixin, ChainMixin, ActionsMixin, ListeningMixin,
          HubMixin, PlayerMixin, AIMixin, StudyMixin, HelpersMixin, PluginMixin, WakeMixin, PCMixin, ShellMixin, QWidget):
    """The little shadow sprite: window, main loop and wiring of everything else."""

    pasted = pyqtSignal(bool, str, int)      # from the paste thread: ok, why not, callback token
    async_done = pyqtSignal(int, bool, str)  # from worker threads: callback token, ok, info
    quit_requested = pyqtSignal()

    def __init__(self, permission_runtime):
        if not isinstance(permission_runtime, PermissionRuntime) or permission_runtime.closed:
            raise TypeError("Nox requires an initialized PermissionRuntime")
        super().__init__()
        self.permission_runtime = permission_runtime
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        state = read_state()
        s0 = clamp(float(state.get("scale", SCALE)), 0.3, 1.2)
        self.scale_f = s0
        self.OX = (W - CW * s0) / 2.0
        self.OY = BUBBLE_H - 28 * s0
        self.H = BUBBLE_H + int((CH - 28) * s0) + 10
        self.setFixedSize(W, self.H)
        area = QGuiApplication.primaryScreen().availableGeometry()
        al, at, ar, ab = (float(area.left()), float(area.top()), float(area.right()), float(area.bottom()))
        spot = (ar - W - 8, ab - self.H + 6)
        sx, sy = state.get("x"), state.get("y")
        if isinstance(sx, (int, float)) and isinstance(sy, (int, float)):
            spot = (clamp(float(sx), al, max(al, ar - W + 1)), clamp(float(sy), at, max(at, ab - self.H + 1)))
        self.move(int(spot[0]), int(spot[1]))

        self.theme = state.get("theme") if state.get("theme") in THEMES else "shadow"
        set_ui_colors(self.theme)
        self.sp = Sprites(recolor_map(self.theme))
        self.voice_on = bool(state.get("voice_on", VOICE_ON))
        self.speaker = Speaker(state.get("voice", VOICE), float(state.get("pitch", PITCH)))
        self.speaker.started.connect(self._on_audio_started)
        self.speaker.finished.connect(self._on_audio_finished)
        self.speaker.status.connect(lambda msg: self.notify(msg, 6.0))

        self.state = "idle"
        self.state_until = None
        self.cur = dict(TARGETS["idle"])
        self.speaking = False
        self.pending = ("", False)
        self.wave_until = 0.0
        self.paste_fx = (0.0, True)
        self.ear_t0, self.ear_side, self.ear_next = 0.0, 0, time.perf_counter() + 3.0
        self.paste_fx_until = 0.0
        self.pasted.connect(self.on_pasted)
        self.async_done.connect(self._on_async_done)
        self._async_cbs = {}
        self._async_seq = 0
        self.undo_stack = []
        self._last_paste_proc = None
        self.pending_intent = None
        self.waving = False
        self.env = None
        self.env_t0 = 0.0
        self.min_end = 0.0

        self.bubble_text = ""
        self.bubble_alpha = 0.0
        self.bubble_until = 0.0
        self.reveal_start = 0.0
        self.cps = 18.0

        now0 = time.perf_counter()
        self.t0 = now0
        self.last = now0
        self.t = 0.0
        self.pop_start = 0.0
        self.blink = 1.0
        self.blink_p = None
        self.next_blink = 2.0
        self.mouth = 0.0
        self.nod = 0.0
        self.head_tilt = 0.0
        self.b_off = 0.0
        self.b_vel = 0.0
        self.bursts = []
        self.puffs = []

        self.vel = (0.0, 0.0)
        self.last_gp = None
        self.last_move_t = 0.0
        self.last_sgn = [0, 0]
        self.reversals = []
        self.dizzy_until = 0.0
        self.dizzy = False
        self.wobble = 0.0
        self.wind = 0.0
        self.streaks = []
        self.preview_wind = 0.0

        self.last_activity = now0
        self.sleep_phase = 0
        self.yawn_t0 = 0.0
        self.no_wake_until = 0.0
        self.sag = 0.0
        self.last_cursor = (0.0, 0.0)

        self.press_t = 0.0
        self.pet_hold = False
        self.pet_until = 0.0
        self.pet_next = 0.0
        self.petting = False
        self.was_peek = False
        self.last_click_t = 0.0
        self.click_pending = False
        self.click_token = 0
        self.pokes = []

        self.vis = 1.0
        self.smoke_phase = None
        self.smoke_t0 = 0.0
        self.smoke_t1 = 0.0
        self.smoke_target = (0.0, 0.0)

        self.peek_edge = None
        self.peek_amt = 1.0
        self.peek_target = 1.0
        self.slide = None

        self.ann_phase = None
        self.ann_t0 = 0.0
        self.next_steam = 0.0
        self.turn = 0.0

        self.dagger_t0 = 0.0
        self.next_dagger = now0 + random.uniform(40, 80)
        self.alert_until = 0.0
        self.alert_t0 = 0.0
        self.tail_off = 0.0
        self.tail_vel = 0.0

        self.drag_off = None
        self.press_pos = None
        self.moved = False

        self.timers = []
        self.timer_seq = 0
        self.say_queue = []
        self.pending_confirm = None
        self.brain = Brain(_cfg.CONFIG)
        self.brain.reply.connect(self.on_brain_reply)
        self.brain.failed.connect(self.on_brain_failed)
        self.brain.intent.connect(self.on_intent)
        self.brain_busy = False
        self.brain_on = bool(state.get("brain_on", True))
        self.memory = Memory()
        self.greet_info = self.memory.note_launch(datetime.now())
        self.brain.facts = self.memory.facts_for_prompt
        self.dance_until = 0.0
        self.dancing = False
        self.dance_amt = 0.0
        self.next_note = 0.0
        self.music_playing = False
        self.sensor = MusicSensor(bool(state.get("dance_music", _cfg.CONFIG.get("dance_with_music", True))))
        self.sensor_next = 0.0
        self.cheer_until = 0.0
        self.next_cheer = 0.0
        self.focus = None
        self.season_mode = state.get("season") if state.get("season") in SEASON_MODES else "auto"
        self.season = None
        self.season_acc = None
        self.season_check = 0.0
        self.reminder_check = 0.0
        self._chat_was_open = False
        self.refresh_season()
        self.cmds = Commands(self, _cfg.CONFIG)
        self.chat = ChatBox(self)
        self.chat.submitted.connect(self.on_chat_submit)
        self.chat.answered.connect(self.answer_confirm)
        self.chat.mic_down.connect(self.on_mic_down)
        self.chat.mic_up.connect(self.on_mic_up)
        self.recorder = Recorder()
        self.stt = Transcriber()
        self.stt.heard.connect(self.on_voice_heard)
        self.stt.failed.connect(self.on_voice_failed)
        self.stt.status.connect(lambda msg: self.notify(msg, 6.0))
        self.mic_on = bool(state.get("mic_on", True))
        self.listening = False
        self.transcribing = False
        self.listen_mode = "auto"
        self.listen_t0 = 0.0
        self.speech_seen = False
        self.silence_since = None
        self.noise_floor = None
        self.levels = []
        self.hotkey_enabled = sys.platform == "win32" and bool(conf("voice", "enabled"))
        self.ptt_vk = PTT_KEYS.get(str(conf("voice", "push_to_talk_key")).lower(), 0xA3)
        self.ptt_since = None
        self.ptt_tried = False
        self.ptt_active = False
        self.chat.set_mic_visible(bool(conf("voice", "enabled")))
        self.hub = HubPanel(self)
        self.downloads = DownloadPanel(self)
        self.heard = HeardToast(self)
        self.worker = Worker()
        self.card = ResultCard(self)
        self.card.row_picked.connect(self.on_card_row)
        self.file_results = []
        self.last_file = None
        self.dictating, self.last_typed = False, 0
        self.current_project = None
        self.routine = None
        self.study_state = None
        self.deck = Deck()
        self.pomo = None
        self.weather_cache = None
        self.fg_name, self.fg_since, self.fg_nudged, self.last_chatter = "", time.time(), False, 0.0
        self.wake, self.wake_quiet_until = None, 0.0
        self.plugins_enabled = False
        self.plugins = []
        self.load_plugins()
        self.activity_timer = QTimer(self)
        self.activity_timer.timeout.connect(self.watch_activity)
        self.activity_timer.start(30000)
        self.outfit_timer = QTimer(self)
        self.outfit_timer.timeout.connect(self.update_auto_outfit)
        self.outfit_timer.start(600000)
        QTimer.singleShot(6000, self.update_auto_outfit)
        if _cfg.conf("wake", "enabled") and WakeListener.available():
            QTimer.singleShot(5000, self.start_wake)
        MANAGER.job_started.connect(self.on_download_started)
        MANAGER.job_finished.connect(self.on_download_finished)
        self.hub_busy = False
        self._paging = False
        self.player = None          # created the first time a video is played
        threading.Thread(target=thumbcache.prune, args=([f.get("thumb") for f in favourites.load()],),
                         daemon=True).start()
        self.video_win = None
        self.searcher = Searcher()
        self.searcher.done.connect(self.on_search_done)
        self.searcher.failed.connect(self.on_search_failed)
        self.tray = None
        self.tray_menu = None
        self.build_tray()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)

        QTimer.singleShot(900, lambda: self.greet(True))

    def apply_scale(self, s):
        corner = self.frameGeometry().bottomRight()
        self.scale_f = s
        self.OX = (W - CW * s) / 2.0
        self.OY = BUBBLE_H - 28 * s
        self.H = BUBBLE_H + int((CH - 28) * s) + 10
        self.setFixedSize(W, self.H)
        self.move(corner.x() - W + 1, corner.y() - self.H + 1)
        self.save_state()

    def sprite_center(self):
        s = self.scale_f
        return (float(self.x()) + self.OX + 100 * s, float(self.y()) + self.OY + 112 * s)

    def cursor_vec(self):
        pos = QCursor.pos()
        return float(pos.x()), float(pos.y())

    def screen_rects(self):
        scr = QGuiApplication.primaryScreen()
        g, a = scr.geometry(), scr.availableGeometry()
        return ((float(g.left()), float(g.top()), float(g.right()), float(g.bottom())),
                (float(a.left()), float(a.top()), float(a.right()), float(a.bottom())))

    def set_state(self, name, duration=None):
        self.state = name
        self.state_until = (time.perf_counter() + duration) if duration else None

    def tick(self):
        now = time.perf_counter()
        dt = min(now - self.last, 0.1)
        self.last = now
        self.t = now - self.t0
        k = 1 - math.exp(-dt * 10)

        self.update_slide(now)
        self.update_peek(now, dt)
        self.pump_say_queue()
        self.expire_confirm(now)
        if self.chat_visible():
            self.chat.place()
        if self.chat_visible() or self.brain_busy:
            self.last_activity = now

        cx, cy = self.cursor_vec()
        sx, sy = self.sprite_center()
        dxc, dyc = cx - sx, cy - sy
        dist = math.hypot(dxc, dyc)
        if math.hypot(cx - self.last_cursor[0], cy - self.last_cursor[1]) > 3 and dist < 260:
            self.touch()
        self.last_cursor = (cx, cy)
        if self.speaking:
            self.last_activity = now

        if self.state_until and now > self.state_until:
            self.state_until = None
            self.state = "talking" if self.speaking and self.bubble_text else "idle"

        self.waving = now < self.wave_until
        self.dizzy = now < self.dizzy_until
        self.dancing = now < self.dance_until or self.music_playing
        self.dance_amt = lerp(self.dance_amt, 1.0 if self.dancing else 0.0, 1 - math.exp(-dt * 6))
        if self.dancing and self.sleep_phase:
            self.sleep_phase = 0
        if now >= self.sensor_next:
            self.sensor_next = now + 0.35
            self.music_playing = self.sensor.poll()
        if now >= self.season_check:
            self.season_check = now + 60
            self.refresh_season()
        if now >= self.reminder_check:
            self.reminder_check = now + 1.0
            self.check_reminders()
        self.update_focus_and_cheer(now)
        self.poll_hotkey(now)
        self.update_listening(now)
        self.stt.maybe_unload(now)
        if self.hub_visible():
            self.hub.place()

        if self.sleep_phase == 0 and now - self.last_activity > _cfg.SLEEP_AFTER and self.can_idle():
            self.start_yawn(now)
        if self.sleep_phase == 1 and now - self.yawn_t0 > YAWN_TIME:
            self.sleep_phase = 2
        self.sag = lerp(self.sag, {0: 0.0, 1: 3.0, 2: 7.0}[self.sleep_phase], 1 - math.exp(-dt * 3))

        if self.dagger_t0 and now - self.dagger_t0 > DAGGER_TIME:
            self.dagger_t0 = 0.0
            self.next_dagger = now + random.uniform(40, 80)
            for _ in range(4):
                self.bursts.append(dict(x=165 + random.uniform(-8, 8), y=147 + random.uniform(-8, 8),
                                        vx=random.uniform(-25, 25), vy=random.uniform(-40, -15),
                                        life=1.0, size=random.uniform(3, 5), gold=False, heart=False))
        elif not self.dagger_t0 and now > self.next_dagger and self.can_idle():
            self.start_dagger(now)

        if self.ann_phase == "angry":
            if now >= self.next_steam:
                self.next_steam = now + 0.12
                for ex in (62.0, 138.0):
                    self.puffs.append(dict(x=ex, y=40.0, vx=random.uniform(-12, 12), vy=random.uniform(-70, -40),
                                           r=random.uniform(3, 5.5), vr=9.0, life=1.0, decay=1.2, steam=True))
            if now - self.ann_t0 > 2.4:
                self.ann_phase = "sulk"
                self.ann_t0 = now
        elif self.ann_phase == "sulk" and now - self.ann_t0 > SULK_TIME:
            self.ann_phase = None
            self.pokes = []
            self.say(line(FORGIVE_LINE))
        self.turn = lerp(self.turn, 1.0 if self.ann_phase == "sulk" else 0.0, 1 - math.exp(-dt * 7))

        if self.smoke_phase == "out":
            self.vis = lerp(self.vis, 0.0, 1 - math.exp(-dt * 14))
            if now - self.smoke_t0 > 0.45:
                self.vis = 0.0
                self.smoke_phase = "hidden"
                self.smoke_target = self.pick_teleport()
        elif self.smoke_phase == "hidden":
            if now - self.smoke_t0 > 1.3:
                self.move(int(self.smoke_target[0]), int(self.smoke_target[1]))
                self.pop_start = self.t
                self.smoke_phase = "in"
                self.smoke_t1 = now
                self.spawn_puffs(18)
        elif self.smoke_phase == "in":
            self.vis = lerp(self.vis, 1.0, 1 - math.exp(-dt * 12))
            if now - self.smoke_t1 > 0.55:
                self.vis = 1.0
                self.smoke_phase = None
                self.save_state()
                self.say(line(random.choice(BOMB_LINES)))

        if (self.drag_off is not None and not self.moved and not self.pet_hold
                and now - self.press_t > 0.5 and not self.ann_phase and not self.smoke_phase):
            self.pet_hold = True
            self.pet_next = now
            if not self.speaking:
                self.say(line(random.choice(PET_LINES)))
        self.petting = self.pet_hold or now < self.pet_until
        if self.petting and now >= self.pet_next:
            self.pet_next = now + 0.5
            self.bursts.append(dict(x=random.uniform(88, 112), y=48.0, vx=random.uniform(-10, 10),
                                    vy=random.uniform(-45, -30), life=1.0, size=random.uniform(5, 7.5),
                                    gold=False, heart=True))

        alerting = now < self.alert_until
        acc = -140 * (self.tail_off - (-24.0 if alerting else 0.0)) - 9 * self.tail_vel
        self.tail_vel += acc * dt
        self.tail_off += self.tail_vel * dt

        if now < self.preview_wind:
            self.vel = (1600 * math.sin(self.t * 3), 300 * math.cos(self.t * 3))
        elif self.drag_off is None or not self.moved or now - self.last_move_t > 0.08:
            decay = math.exp(-dt * 10)
            self.vel = (self.vel[0] * decay, self.vel[1] * decay)
        speed = math.hypot(self.vel[0], self.vel[1])
        self.wind = lerp(self.wind, clamp((speed - 450.0) / 900.0, 0.0, 1.0), 1 - math.exp(-dt * 10))
        self.wobble = lerp(self.wobble, 1.0 if self.dizzy else 0.0, 1 - math.exp(-dt * 6))

        target = dict(TARGETS[self.state])
        if self.waving:
            target["happy"] = 1.0
        neutral = not (self.dizzy or self.ann_phase or self.sleep_phase or self.petting
                       or self.smoke_phase or self.waving)
        if neutral and self.state in ("idle", "talking"):
            reach = clamp(dist / 120.0, 0.0, 1.0)
            if dist > 1:
                target["lx"] = dxc / dist * 3.5 * reach
                target["ly"] = dyc / dist * 3.5 * reach
            if dist < 70:
                target["eye"] = 0.6
            elif dist < 150:
                target["eye"] = 0.75
        if self.focus:
            target["eye"] = min(target["eye"], 0.85)
        if alerting:
            target["eye"] = 1.3
        if self.wind > 0.1:
            target["eye"] = min(target["eye"], 0.8)
            target["lx"] = clamp(self.vel[0] * 0.004, -3.5, 3.5)
            target["ly"] = clamp(self.vel[1] * 0.004, -3.5, 3.5)
        for key in self.cur:
            self.cur[key] = lerp(self.cur[key], target[key], k)

        if self.blink_p is None:
            self.blink = 1.0
            if self.t > self.next_blink:
                self.blink_p = 0.0
        else:
            self.blink_p += dt / 0.15
            if self.blink_p >= 1.0:
                self.blink_p = None
                self.blink = 1.0
                self.next_blink = self.t + random.uniform(2.5, 5.5)
            else:
                self.blink = 1 - 0.95 * math.sin(math.pi * self.blink_p)

        amp = 0.0
        if self.state == "talking":
            if self.env:
                idx = int((now - self.env_t0) * 50)
                amp = self.env[idx] if 0 <= idx < len(self.env) else 0.0
            else:
                amp = (0.5 + 0.5 * math.sin(self.t * 13)) * (0.55 + 0.45 * math.sin(self.t * 4.1 + 1))
        self.mouth = lerp(self.mouth, clamp(amp, 0.0, 1.0), 1 - math.exp(-dt * 30))
        self.nod = lerp(self.nod, math.sin(self.t * 7.0) * 1.6 * self.mouth, 1 - math.exp(-dt * 12))

        routine = int(self.t // 3.2) % 3 if self.dancing else 0
        dance_tilt = 0.0
        if self.dance_amt > 0.01:
            if routine == 0:
                dance_tilt = math.sin(self.t * 6.283) * 8.5 * self.dance_amt
            elif routine == 1:
                dance_tilt = math.cos(self.t * 9.425) * 6.0 * self.dance_amt
            else:
                dance_tilt = math.sin(self.t * 12.566) * 5.0 * self.dance_amt

        self.head_tilt = (self.cur["tilt"] + math.sin(self.t * 1.3) * 1.2
                          + clamp(self.vel[0] * 0.006, -12, 12)
                          + math.sin(self.t * 4.5) * 9 * self.wobble
                          + self.sag * 1.1
                          + dance_tilt)

        acc = -180 * self.b_off - 9 * self.b_vel
        self.b_vel += acc * dt
        self.b_off += self.b_vel * dt

        if self.wind > 0.12 and speed > 1:
            ux, uy = self.vel[0] / speed, self.vel[1] / speed
            for _ in range(1 + int(self.wind * 3)):
                if len(self.streaks) < 45 and random.random() < 0.8:
                    side = random.uniform(-85, 85)
                    ahead = random.uniform(10, 85)
                    self.streaks.append(dict(
                        x=100 + ux * ahead - uy * side, y=112 + uy * ahead + ux * side,
                        ux=ux, uy=uy, length=random.uniform(28, 70) * (0.6 + self.wind),
                        life=1.0, cyan=random.random() < 0.3))
        for st in self.streaks:
            v = 450 + 700 * self.wind
            st["x"] -= st["ux"] * v * dt
            st["y"] -= st["uy"] * v * dt
            st["life"] -= dt * 3.2
        self.streaks = [st for st in self.streaks if st["life"] > 0]

        for pf in self.puffs:
            pf["x"] += pf["vx"] * dt
            pf["y"] += pf["vy"] * dt
            pf["vx"] *= math.exp(-dt * 3)
            pf["vy"] *= math.exp(-dt * 3)
            pf["r"] += pf["vr"] * dt
            pf["life"] -= pf["decay"] * dt
        self.puffs = [pf for pf in self.puffs if pf["life"] > 0]

        for b in self.bursts:
            b["x"] += b["vx"] * dt
            b["y"] += b["vy"] * dt
            b["vy"] += 40 * dt
            b["life"] -= dt * 1.1
        self.bursts = [b for b in self.bursts if b["life"] > 0]

        want = (bool(self.bubble_text) and self.vis > 0.5
                and (self.state == "talking" or now < self.bubble_until))
        self.bubble_alpha = lerp(self.bubble_alpha, 1.0 if want else 0.0, 1 - math.exp(-dt * 8))

        if self.isVisible():
            self.update()
        iv = self.desired_interval(now)
        if iv != self.timer.interval():
            self.timer.setInterval(iv)

    def desired_interval(self, now):
        if not self.isVisible():
            return 250
        busy = (self.speaking or self.dizzy or self.petting or self.waving or self.ann_phase
                or self.smoke_phase or self.dagger_t0 or self.slide or self.brain_busy
                or self.puffs or self.bursts or self.streaks or self.wind > 0.02
                or abs(self.b_vel) > 2 or abs(self.b_off) > 0.2 or abs(self.tail_off) > 0.3
                or now < self.alert_until or self.drag_off is not None or self.chat_visible()
                or self.t - self.pop_start < 1.0 or self.state != "idle" or self.sleep_phase == 1
                or self.dancing or now < self.cheer_until or bool(self.timers) or bool(self.focus)
                or self.listening or self.transcribing or self.hub_busy
                or now < self.paste_fx_until)
        if busy:
            return 16
        if self.sleep_phase == 2:
            return 66
        return 33

    def closeEvent(self, event):
        """Route overlay close through the application shutdown gate."""
        event.ignore()
        self.quit_requested.emit()

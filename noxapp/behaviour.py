"""How Nox moves and reacts: clicks, peeking, teleporting, dancing, outfits, seasons, focus mode."""

import math
import random
import sys
import time
from datetime import datetime

from PyQt6.QtCore import QTimer

from .config import line
from .constants import ANGRY_LINES, CLICK_LINES, DIZZY_LINES, PEEK_LINE, W, WAKE_LINES
from .parsing import fmt_duration
from .sprites import Sprites
from .theme import (
    SEASON_ACCESSORY, SEASON_MODES, THEMES, THEME_LABELS, current_season, recolor_map,
    season_accessory, set_ui_colors,
)
from .util import clamp, lerp


class BehaviourMixin:
    """How Nox moves and reacts: clicks, peeking, teleporting, dancing, outfits, seasons, focus mode."""

    def touch(self):
        now = time.perf_counter()
        self.last_activity = now
        if self.sleep_phase and now >= self.no_wake_until:
            self.wake_up()

    def start_yawn(self, now):
        self.sleep_phase = 1
        self.yawn_t0 = now

    def wake_up(self):
        slept = time.perf_counter() - self.yawn_t0
        self.sleep_phase = 0
        self.b_vel = -240.0
        if slept > 8 and not self.speaking:
            self.say(line(random.choice(WAKE_LINES)))

    def can_idle(self):
        return (not self.speaking and not self.dizzy and not self.ann_phase and not self.smoke_phase
                and not self.petting and not self.dagger_t0 and not self.waving
                and not self.sleep_phase and self.peek_edge is None and not self.slide
                and self.wind < 0.05 and self.drag_off is None
                and not self.chat_visible() and not self.brain_busy
                and not self.dancing and not self.focus and time.perf_counter() >= self.cheer_until
                and not self.listening and not self.transcribing and not self.hub_busy
                and not self.hub_visible() and not self.player_active())

    def handle_click(self, now):
        if self.was_peek:
            self.leave_peek()
            self.b_vel = -320.0
            self.say(line(PEEK_LINE))
            return
        self.b_vel = -320.0
        if self.click_pending and now - self.last_click_t < 0.35:
            self.click_token += 1
            self.click_pending = False
            self.smoke_bomb()
            return
        self.last_click_t = now
        self.click_pending = True
        self.click_token += 1
        token = self.click_token
        QTimer.singleShot(330, lambda: self._commit_click(token))

    def _commit_click(self, token):
        if token != self.click_token:
            return
        self.click_pending = False
        now = time.perf_counter()
        if self.ann_phase == "sulk":
            self.notify("Hmph.", 1.5)
            self.ann_t0 += 1.0
            self.b_vel = -120.0
            return
        if self.ann_phase:
            return
        self.pokes = [x for x in self.pokes if now - x < 5.0] + [now]
        for _ in range(5):
            self.bursts.append(dict(x=random.uniform(70, 130), y=50.0,
                                    vx=random.uniform(-30, 30), vy=random.uniform(-70, -40),
                                    life=1.0, size=random.uniform(3.5, 6.5),
                                    gold=random.random() < 0.4, heart=False))
        if len(self.pokes) >= 5:
            self.start_annoyed()
            return
        self.say(line(random.choice(CLICK_LINES)), wave=random.random() < 0.4)

    def start_dizzy(self, now):
        first = now >= self.dizzy_until
        self.dizzy_until = now + 3.5
        self.wave_until = 0.0
        self.reversals = []
        if first and not self.speaking:
            self.say(line(random.choice(DIZZY_LINES)))

    def track_motion(self, gp):
        now = time.perf_counter()
        if self.last_gp is not None:
            dt = max(now - self.last_move_t, 0.004)
            dx, dy = gp.x() - self.last_gp.x(), gp.y() - self.last_gp.y()
            self.vel = (lerp(self.vel[0], dx / dt, 0.35), lerp(self.vel[1], dy / dt, 0.35))
            speed = math.hypot(self.vel[0], self.vel[1])
            for axis, d in enumerate((dx, dy)):
                if abs(d) >= 4:
                    sgn = 1 if d > 0 else -1
                    if self.last_sgn[axis] and sgn != self.last_sgn[axis] and speed > 350:
                        self.reversals.append(now)
                    self.last_sgn[axis] = sgn
            self.reversals = [r for r in self.reversals if now - r < 1.0]
            if len(self.reversals) >= 5:
                self.start_dizzy(now)
        self.last_gp = gp
        self.last_move_t = now

    def spawn_puffs(self, n, cx=100.0, cy=125.0):
        for _ in range(n):
            a = random.uniform(0, 2 * math.pi)
            v = random.uniform(30, 110)
            self.puffs.append(dict(x=cx + math.cos(a) * 10, y=cy + math.sin(a) * 10,
                                   vx=math.cos(a) * v, vy=math.sin(a) * v * 0.8,
                                   r=random.uniform(10, 20), vr=random.uniform(25, 55),
                                   life=1.0, decay=random.uniform(1.0, 1.6), steam=False))

    def smoke_bomb(self):
        if self.smoke_phase:
            return
        self.peek_edge = None
        self.slide = None
        self.last_activity = time.perf_counter()
        self.sleep_phase = 0
        self.smoke_phase = "out"
        self.smoke_t0 = time.perf_counter()
        self.spawn_puffs(18)

    def pick_teleport(self):
        _, area = self.screen_rects()
        al, at, ar, ab = area
        hi_x, hi_y = max(al, ar - W), max(at, ab - self.H)
        x, y = al, at
        for _ in range(8):
            x, y = random.uniform(al, hi_x), random.uniform(at, hi_y)
            if math.hypot(x - float(self.x()), y - float(self.y())) > 250:
                break
        return x, y

    def slide_to(self, x, y, dur=0.35, done=None):
        self.slide = dict(x0=float(self.x()), y0=float(self.y()), x1=float(x), y1=float(y),
                          t0=time.perf_counter(), dur=dur, done=done)

    def update_slide(self, now):
        sl = self.slide
        if not sl:
            return
        if self.drag_off is not None and self.moved:
            self.slide = None
            return
        u = clamp((now - sl["t0"]) / sl["dur"], 0.0, 1.0)
        e = 1 - (1 - u) ** 3
        self.move(int(lerp(sl["x0"], sl["x1"], e)), int(lerp(sl["y0"], sl["y1"], e)))
        if u >= 1.0:
            self.slide = None
            if sl["done"]:
                sl["done"]()

    def peek_positions(self, edge):
        (left, top, right, bottom), _ = self.screen_rects()
        s, ox, oy = self.scale_f, self.OX, self.OY
        x, y = float(self.x()), float(self.y())
        if edge == "left":
            return (left - (ox + 152 * s), y), (left - (ox + 66 * s), y)
        if edge == "right":
            return ((right + 1) - (ox + 48 * s), y), ((right + 1) - (ox + 134 * s), y)
        return (x, (bottom + 1) - (oy + 60 * s)), (x, (bottom + 1) - (oy + 134 * s))

    def nearest_edge(self):
        (left, top, right, bottom), _ = self.screen_rects()
        cx, cy = self.sprite_center()
        return min((("left", cx - left), ("right", right - cx), ("bottom", bottom - cy)),
                   key=lambda e: e[1])

    def maybe_peek(self, force=False):
        edge, dist = self.nearest_edge()
        if not force and dist > 70:
            return False
        _, shown = self.peek_positions(edge)
        self.peek_edge = None
        self.slide_to(shown[0], shown[1], 0.3, done=lambda e=edge: self._enter_peek(e))
        return True

    def _enter_peek(self, edge):
        self.peek_edge = edge
        self.peek_amt = 1.0
        self.peek_target = 1.0

    def update_peek(self, now, dt):
        if not self.peek_edge or self.slide or self.drag_off is not None:
            return
        hidden, shown = self.peek_positions(self.peek_edge)
        s = self.scale_f
        anchor = (shown[0] + self.OX + 100 * s, shown[1] + self.OY + 112 * s)
        cx, cy = self.cursor_vec()
        d = math.hypot(cx - anchor[0], cy - anchor[1])
        if d < 130:
            self.peek_target = 0.0
        elif d > 250:
            self.peek_target = 1.0
        self.peek_amt = lerp(self.peek_amt, self.peek_target, 1 - math.exp(-dt * 5))
        nx = lerp(hidden[0], shown[0], self.peek_amt)
        ny = lerp(hidden[1], shown[1], self.peek_amt)
        if abs(nx - float(self.x())) >= 1 or abs(ny - float(self.y())) >= 1:
            self.move(int(nx), int(ny))

    def leave_peek(self):
        if not self.peek_edge:
            return
        self.peek_edge = None
        _, (al, at, ar, ab) = self.screen_rects()
        x = clamp(float(self.x()), al + 6, max(al + 6, ar - W - 6))
        y = clamp(float(self.y()), at + 6, max(at + 6, ab - self.H - 6))
        self.slide_to(x, y, 0.35)

    def start_annoyed(self):
        self.pokes = []
        self.ann_phase = "angry"
        self.ann_t0 = time.perf_counter()
        self.wave_until = 0.0
        self.say(line(random.choice(ANGRY_LINES)), force=True)

    def start_dagger(self, now):
        self.dagger_t0 = now

    def trigger_alert(self):
        now = time.perf_counter()
        self.alert_t0 = now
        self.alert_until = now + 1.6
        self.tail_vel = -450.0
        self.b_vel = -200.0
        self.last_activity = now
        self.sleep_phase = 0

    def preview(self, name):
        now = time.perf_counter()
        if name == "dizzy":
            self.dizzy_until = now + 4.0
        elif name == "whoosh":
            self.preview_wind = now + 2.5
        elif name == "wave":
            self.wave_until = now + 3.5
        elif name == "sleepy":
            self.no_wake_until = now + 6.0
            self.start_yawn(now)
        elif name == "petting":
            self.pet_until = now + 3.5
        elif name == "smoke bomb":
            self.smoke_bomb()
        elif name == "peek-a-boo":
            self.maybe_peek(force=True)
        elif name == "annoyed":
            self.start_annoyed()
        elif name == "dagger":
            self.start_dagger(now)
        elif name == "alert":
            self.trigger_alert()
        elif name == "dance":
            self.dance_now(8.0)
        elif name == "cheer":
            self.cheer_now()
        else:
            self.env = None
            self.set_state(name, 4.0)

    def go_sleep(self):
        now = time.perf_counter()
        self.no_wake_until = now + 8.0
        self.start_yawn(now)

    def wake(self):
        self.sleep_phase = 0
        self.b_vel = -240.0

    def peek_now(self):
        self.maybe_peek(force=True)

    def wave_now(self):
        self.wave_until = time.perf_counter() + 2.5

    def dagger_now(self):
        self.start_dagger(time.perf_counter())

    def start_focus(self, seconds, label=None):
        now = time.perf_counter()
        self.focus = dict(start=now, end=now + seconds, label=label or fmt_duration(seconds))
        self.last_activity = now

    def cancel_focus_say(self):
        if self.focus:
            self.focus = None
            self.queue_say(line("Focus stopped, {t}."), force=True)
        else:
            self.queue_say(line("No focus timer, {t}."), force=True)

    def cheer_now(self):
        now = time.perf_counter()
        self.cheer_until = now + 3.5
        self.next_cheer = now
        self.wave_until = max(self.wave_until, now + 3.5)
        self.sleep_phase = 0
        self.last_activity = now
        self.beep()

    def dance_now(self, seconds=12.0):
        now = time.perf_counter()
        self.dance_until = now + seconds
        self.sleep_phase = 0
        self.last_activity = now

    def update_focus_and_cheer(self, now):
        if self.focus and now >= self.focus["end"]:
            self.focus = None
            self.cheer_now()
            if self.pomo:
                self.pomodoro_advance()
            else:
                self.queue_say(line("Focus complete, {t}."), wave=True, force=True)
        if now < self.cheer_until and now >= self.next_cheer:
            self.next_cheer = now + 0.5
            self.b_vel = -300.0
            for _ in range(8):
                self.bursts.append(dict(x=random.uniform(40, 160), y=random.uniform(40, 80),
                                        vx=random.uniform(-70, 70), vy=random.uniform(-90, -30),
                                        life=1.0, size=random.uniform(3, 6), gold=False, heart=False,
                                        color=random.choice(["#F4C95D", "#7FE7FF", "#FF8FB8", "#FFFFFF", "#A79BFF"])))
        if self.dancing and now >= self.next_note:
            self.next_note = now + 0.55
            self.bursts.append(dict(x=random.uniform(50, 150), y=70.0, vx=random.uniform(-18, 18),
                                    vy=random.uniform(-55, -35), life=1.0, size=random.uniform(12, 17),
                                    gold=False, heart=False, note=random.choice((1, 2)),
                                    color=random.choice(["#7FE7FF", "#F4C95D", "#FF8FB8"])))

    def set_theme(self, name):
        if name not in THEMES:
            return False
        self.theme = name
        set_ui_colors(name)
        self.sp = Sprites(recolor_map(name))
        if getattr(self, "hub", None) is not None:
            self.hub.apply_theme()
        if getattr(self, "player", None):
            self.player.apply_theme()
        if getattr(self, "card", None) is not None:
            self.card.apply_theme()
        if self.tray:
            self.tray.setIcon(self.make_tray_icon())
        self.save_state()
        return True

    def next_theme(self):
        names = [key for _, key in THEME_LABELS]
        i = names.index(self.theme) if self.theme in names else 0
        new = names[(i + 1) % len(names)]
        self.set_theme(new)
        self.queue_say(line("%s, {t}." % new.capitalize()), force=True)

    def set_season(self, mode):
        if mode not in SEASON_MODES:
            return False
        self.season_mode = mode
        self.refresh_season()
        self.save_state()
        return True

    def refresh_season(self):
        now = datetime.now()
        if self.season_mode == "off":
            self.season, self.season_acc = None, None
            return
        if self.season_mode == "auto":
            self.season = current_season(now)
            self.season_acc = season_accessory(self.season, now)
        else:
            self.season = self.season_mode
            self.season_acc = SEASON_ACCESSORY[self.season]

    def set_dance_music(self, on):
        self.sensor.enabled = bool(on) and sys.platform == "win32"
        if self.sensor.enabled and self.sensor.mode is None:
            self.sensor._setup()
        self.save_state()

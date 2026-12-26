"""Everything Nox draws: the sprite, bubble, effects, badges."""

import math
import random
import time

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF

from . import theme as _theme
from .constants import BUBBLE_H, CW, DAGGER_TIME, EMBERS, FEET, SHOULDER_L, SHOULDER_R, W, YAWN_TIME
from .sprites import heart_path, kunai_path, sparkle_path
from .theme import C_BUBBLE, C_DAGGER, C_GOLD, C_INK, C_PINK, SEASON_SPEC, SEASON_STYLE, TEXT_FLAGS
from .util import clamp, ease_out_back, fmt_clock_mmss, lerp


class PaintMixin:
    """Everything Nox draws: the sprite, bubble, effects, badges."""

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.draw_bubble(p)

        p.translate(self.OX, self.OY)
        p.scale(self.scale_f, self.scale_f)

        pop = max(0.001, ease_out_back(min((self.t - self.pop_start) / 0.7, 1.0)))
        squash = 1 + 0.02 * math.sin(self.t * 2 + 1.2) - clamp(self.b_vel * 0.0006, -0.1, 0.1)
        calm = 1.0 - 0.6 * self.sag / 7.0
        beat_boost = 1.0 + clamp(self.sensor.peak * 1.4, 0.0, 0.6) if self.music_playing else 1.0
        routine = int(self.t // 3.2) % 3 if self.dancing else 0
        if routine == 0:
            dance_hop = abs(math.sin(self.t * 6.283)) * 10 * beat_boost
        elif routine == 1:
            dance_hop = abs(math.sin(self.t * 12.566)) * 13 * beat_boost
        else:
            dance_hop = (0.5 + 0.5 * math.sin(self.t * 9.425)) * 7 * beat_boost
        yoff = (math.sin(self.t * 2) * 4 * calm + self.b_off + self.sag - dance_hop * self.dance_amt)
        flip = max(abs(math.cos(math.radians(self.turn * 180.0))), 0.001)

        self.draw_embers(p)
        self.draw_season(p)
        self.draw_focus_ring(p)
        self.draw_streaks(p)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, int(60 * self.vis)))
        width = 42 * pop * (1 - clamp(yoff, -12, 12) * 0.012)
        p.drawEllipse(QPointF(100, 212), width, 5 * pop)

        if self.vis > 0.02:
            p.save()
            p.setOpacity(clamp(self.vis, 0.0, 1.0))
            p.translate(FEET[0], FEET[1] + yoff)
            p.scale(pop / squash, pop * squash)
            p.translate(-FEET[0], -FEET[1])
            p.translate(100, 0)
            p.scale(flip, 1.0)
            p.translate(-100, 0)
            self.draw_character(p)
            p.restore()

        self.draw_puffs(p)
        self.draw_waves(p)
        self.draw_dots(p)
        self.draw_bursts(p)
        self.draw_paste_fx(p)
        self.draw_zzz(p)
        self.draw_alert(p)
        self.draw_kunai(p)
        self.draw_mic_indicator(p)
        self.draw_timer_badge(p)
        p.end()

    def draw_paste_fx(self, p):
        """A ripple, a pop-up tick (or cross) and sparkles when a paste lands (or fails)."""
        t0, ok = self.paste_fx
        age = time.perf_counter() - t0
        if age < 0 or age > 1.5:
            return
        accent = QColor("#7DE3A8") if ok else QColor("#FF7A8A")
        cx, cy = 100.0, 118.0
        p.save()
        p.setBrush(Qt.BrushStyle.NoBrush)
        for delay in (0.0, 0.2):
            k = (age - delay) / 0.95
            if 0.0 < k < 1.0:
                e = 1 - (1 - k) ** 3
                ring = QColor(accent)
                ring.setAlpha(int(210 * (1 - k)))
                p.setPen(QPen(ring, 0.8 + 3.2 * (1 - k)))
                rad = 24 + 92 * e
                p.drawEllipse(QPointF(cx, cy), rad, rad * 0.9)
        # sparkles flying outwards
        spread = clamp(age / 0.9, 0.0, 1.0)
        spread = 1 - (1 - spread) ** 2
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(8):
            ang = i * (math.pi / 4) + 0.35
            dist = 36 + 74 * spread
            spark = QColor(accent)
            spark.setAlpha(int(230 * (1 - spread)))
            p.setBrush(spark)
            r = 3.4 * (1 - 0.6 * spread)
            p.drawEllipse(QPointF(cx + math.cos(ang) * dist, cy + math.sin(ang) * dist * 0.9), r, r)
        # the badge pops above her head
        pop = ease_out_back(clamp(age / 0.34, 0.0, 1.0))
        fade = 1.0 if age < 1.0 else clamp((1.5 - age) / 0.5, 0.0, 1.0)
        bx, by = cx, 38.0 - 12.0 * clamp(age / 1.2, 0.0, 1.0)
        rr = 17.0 * max(pop, 0.01)
        s = rr / 17.0
        p.setOpacity(fade)
        p.setPen(QPen(accent, 2.0))
        p.setBrush(QColor(11, 10, 34, 235))
        p.drawEllipse(QPointF(bx, by), rr, rr)
        p.setPen(QPen(accent, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if ok:
            tick = QPainterPath()
            tick.moveTo(bx - 8 * s, by + 0.5 * s)
            tick.lineTo(bx - 2.5 * s, by + 6 * s)
            tick.lineTo(bx + 8.5 * s, by - 6 * s)
            p.drawPath(tick)
        else:
            p.drawLine(QPointF(bx - 6 * s, by - 6 * s), QPointF(bx + 6 * s, by + 6 * s))
            p.drawLine(QPointF(bx - 6 * s, by + 6 * s), QPointF(bx + 6 * s, by - 6 * s))
        p.restore()

    def draw_timer_badge(self, p):
        now = time.perf_counter()
        entries = []
        for tmr in self.timers:
            rem = max(0.0, tmr["end"] - now)
            if rem > 0:
                entries.append(f"⏱ {fmt_clock_mmss(rem)}")
        if self.focus:
            rem_f = max(0.0, self.focus["end"] - now)
            if rem_f > 0:
                entries.append(f"🎯 {fmt_clock_mmss(rem_f)}")
        if not entries or self.vis < 0.5:
            return
        label = " | ".join(entries[:2])
        font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(label) + 14
        th = fm.height() + 6
        rx = clamp(100 - tw / 2.0, 4.0, CW - tw - 4.0)
        ry = 4.0
        rect = QRectF(rx, ry, tw, th)
        p.save()
        p.setPen(QPen(_theme.C_OUTLINE, 1.4))
        p.setBrush(QColor(21, 19, 47, 225))
        p.drawRoundedRect(rect, 7, 7)
        p.setPen(QColor("#FFFFFF"))
        p.setFont(font)
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), label)
        p.restore()

    def draw_character(self, p):
        sp, t, c = self.sp, self.t, self.cur
        back = self.turn > 0.5
        sway = -self.b_vel * 0.02
        windx = clamp(self.vel[0] * 0.01, -22, 22)

        jitter = 0.0
        if self.petting:
            jitter += math.sin(t * 45) * 0.9
        if self.ann_phase == "angry":
            jitter += math.sin(t * 38) * 1.6

        routine = int(t // 3.2) % 3 if self.dancing else 0
        if routine == 0:
            dance_x = math.sin(t * 6.283) * 7.5 * self.dance_amt
        elif routine == 1:
            dance_x = math.sin(t * 12.566) * 4.5 * self.dance_amt
        else:
            dance_x = math.cos(t * 6.283) * 8.5 * self.dance_amt

        p.save()
        p.translate(math.sin(t * 5) * 5 * self.wobble + jitter + dance_x, 0)
        p.translate(100, 150)
        p.rotate(self.head_tilt * 0.8)
        p.translate(-100, -150)

        aura = (0.75 + 0.25 * math.sin(t * 2.2)) * (1.0 - 0.45 * self.sag / 7.0)
        sp.draw(p, "aura", pivot=(100, 112), alpha=clamp(aura, 0.2, 1.0))
        # the glowing ring on the ground pulses, and swells while she talks (it stays put when she floats)
        pulse = math.sin(t * 2.0)
        grow = 1.0 + 0.05 * pulse + (0.07 if self.speaking else 0.0)
        sp.draw(p, "holo_ring", pivot=(100, 198), sx=grow, sy=grow, alpha=clamp(0.62 + 0.30 * pulse, 0.3, 1.0))
        # a slow float, so she hovers instead of standing
        if not (self.sleep_phase or self.petting):
            p.translate(0, math.sin(t * 1.6) * 2.2)
        self.draw_speed_lines(p)
        sp.draw(p, "wisps", pivot=(100, 148), rot=math.sin(t * 2.4) * 4 + clamp(self.vel[0] * 0.012, -18, 18),
                sx=1 + 0.03 * math.sin(t * 2.4 + 1))
        self.draw_sparkles(p)

        if back:
            sp.draw(p, "back_body", pivot=(100, 150), sy=1 + 0.01 * math.sin(t * 3 + 0.6))
            sp.draw(p, "back_tails", pivot=(100, 96), rot=math.sin(t * 2.6) * 5 + windx * 0.4)
            sp.draw(p, "arm_l", pivot=SHOULDER_L, rot=math.sin(t * 1.9 + 0.5) * 3)
            sp.draw(p, "arm_r", pivot=SHOULDER_R, rot=-math.sin(t * 1.9) * 3)
            p.restore()
            return

        stretch = self.sleep_phase == 1 or bool(self.dagger_t0)
        thinking = (self.state == "thinking" and not self.waving and not self.dizzy and not stretch)
        arm_up = self.waving or stretch or self.dancing

        sp.draw(p, "band_tails", pivot=(152, 92),
                rot=math.sin(t * 3.0) * 8 + sway * 2 + windx + self.tail_off)
        self.draw_ears(p)
        breathe = math.sin(t * 1.7)
        sp.draw(p, "body", pivot=(100, 150), sx=1 - 0.004 * breathe, sy=1 + 0.012 * breathe)

        cheering = time.perf_counter() < self.cheer_until and not self.dancing
        if cheering:
            sp.draw(p, "arm_thumb", pivot=SHOULDER_L, rot=math.sin(t * 8) * 4)       # thumbs up!
        elif not self.dancing:
            sp.draw(p, "arm_l", pivot=SHOULDER_L, rot=math.sin(t * 1.9 + 0.5) * 3)
        if not arm_up and not thinking:
            sp.draw(p, "arm_r", pivot=SHOULDER_R, rot=-math.sin(t * 1.9) * 3)
        sp.draw(p, "pods")                                   # the headphones sit over the tops of the arms

        p.save()
        p.translate(c["lx"] * 0.5, self.nod)
        sp.draw(p, "face_plate")
        sp.draw(p, "blush", alpha=clamp(0.85 + 0.15 * math.sin(t * 2.6), 0.5, 1.0))
        if self.petting or self.sleep_phase == 2:
            sp.draw(p, "blush")
        self.draw_eyes(p)
        self.draw_mouth(p)
        sp.draw(p, "visor_glass", dx=2.5 * math.sin(t * 0.7), alpha=clamp(0.75 + 0.25 * math.sin(t * 1.3), 0.4, 1.0))
        sp.draw(p, "headband")
        if self.season_acc:
            sp.draw(p, self.season_acc)
        p.restore()

        if thinking:
            sp.draw(p, "holo_panels", pivot=(100, 112), dy=math.sin(t * 1.8) * 2.5, rot=math.sin(t * 0.9) * 1.2,
                    alpha=clamp(0.6 + 0.25 * math.sin(t * 3.1), 0.3, 1.0))
            sp.draw(p, "arm_think", pivot=SHOULDER_R, rot=math.sin(t * 2.2) * 1.5)
        elif self.waving:
            sp.draw(p, "arm_wave", pivot=SHOULDER_R, rot=math.sin(t * 10) * 14)
        elif self.dagger_t0:
            sp.draw(p, "arm_wave", pivot=SHOULDER_R, rot=-6 + math.sin(t * 14) * 3)
        elif self.sleep_phase == 1:
            sp.draw(p, "arm_wave", pivot=SHOULDER_R, rot=-12)
        elif self.dancing:
            if routine == 0:
                w = math.sin(t * 12.566)
                sp.draw(p, "arm_wave", pivot=SHOULDER_R, rot=-4 + 18 * w)
                sp.draw(p, "arm_wave_l", pivot=SHOULDER_L, rot=4 + 18 * w)
            elif routine == 1:
                sp.draw(p, "arm_wave", pivot=SHOULDER_R, rot=14 * math.sin(t * 15.7))
                sp.draw(p, "arm_wave_l", pivot=SHOULDER_L, rot=-14 * math.sin(t * 15.7))
            else:
                sp.draw(p, "arm_wave", pivot=SHOULDER_R, rot=-14 + 8 * math.cos(t * 9.425))
                sp.draw(p, "arm_l", pivot=SHOULDER_L, rot=16 * math.sin(t * 9.425))
        if self.wobble > 0.05:
            self.draw_dizzy_stars(p)
        p.restore()

    # ------------------------------------------------------------ ears, sparkles and speed lines
    def draw_ears(self, p):
        """Ears that live: a small flick now and then, perked up when listening, drooping when sad or asleep."""
        sp, t, now = self.sp, self.t, time.perf_counter()
        if now > self.ear_next:
            self.ear_side = random.choice((-1, 1, 0))
            self.ear_t0 = now
            self.ear_next = now + random.uniform(3.2, 8.5)
        flick = 0.0
        k = (now - self.ear_t0) / 0.32
        if 0.0 <= k <= 1.0:
            flick = math.sin(math.pi * k) * 11.0
        rot_l = -1.2 * math.sin(t * 1.3) - (flick if self.ear_side in (-1, 0) else 0.0)
        rot_r = 1.2 * math.sin(t * 1.3 + 1.0) + (flick if self.ear_side in (1, 0) else 0.0)
        sy = 1.0
        if self.listening or self.state == "listening":
            rot_l, rot_r, sy = rot_l + 3.0, rot_r - 3.0, 1.06                      # ears up: I'm listening
        elif self.sleep_phase or self.sag > 2.0:
            rot_l, rot_r, sy = rot_l - 13.0, rot_r + 13.0, 0.93                    # ears down
        sp.draw(p, "ear_l", pivot=(72, 66), rot=rot_l, sy=sy)
        sp.draw(p, "ear_r", pivot=(128, 66), rot=rot_r, sy=sy)

    def draw_sparkles(self, p):
        """Little stars and moons around her that twinkle in turns (and shine brighter when she's happy)."""
        sp, t = self.sp, self.t
        happy = 1.0 if (self.dancing or time.perf_counter() < self.cheer_until) else 0.0
        if self.sleep_phase == 2:
            return
        base = 0.55 + 0.45 * happy
        a = clamp(base * (0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 2.3))), 0.0, 1.0)
        b = clamp(base * (0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 2.3 + 2.4))), 0.0, 1.0)
        sp.draw(p, "sparkles_a", pivot=(100, 110), dy=math.sin(t * 0.9) * 2.0, alpha=a)
        sp.draw(p, "sparkles_b", pivot=(100, 110), dy=math.sin(t * 0.9 + 2.0) * 2.0, alpha=b)

    def draw_speed_lines(self, p):
        """Streaks behind her while she zips across the screen."""
        slide = getattr(self, "slide", None)
        if not slide:
            return
        try:
            direction = 1.0 if slide["x1"] >= slide["x0"] else -1.0
        except (KeyError, TypeError):
            return
        self.sp.draw(p, "speed_lines", pivot=(100, 110), sx=direction, alpha=0.85)

    def eye_mode(self):
        if self.dizzy:
            return "spiral"
        if self.ann_phase == "angry":
            return "angry"
        if self.sleep_phase:
            return "closed"
        if self.dancing or time.perf_counter() < self.cheer_until:
            return "happy"
        if (self.state == "thinking" or self.dagger_t0) and not self.petting:
            return "focus"                                   # narrowed, concentrating eyes
        if self.petting or self.cur["happy"] > 0.5:
            return "happy"
        if self.cur["eye"] * self.blink < 0.3:
            return "closed"
        return "open"

    def draw_eyes(self, p):
        sp, c = self.sp, self.cur
        mode = self.eye_mode()
        if mode == "spiral":
            ang = self.t * 300
            sp.draw(p, "eye_spiral", pivot=(80, 116), rot=ang)
            sp.draw(p, "eye_spiral", pivot=(80, 116), rot=-ang, dx=40)
            return
        if mode == "angry":
            sp.draw(p, "eye_angry")
        elif mode == "happy":
            sp.draw(p, "eye_happy")
        elif mode == "closed":
            sp.draw(p, "eye_closed")
        elif mode == "focus":
            e = c["eye"] * self.blink
            sp.draw(p, "eye_focus", pivot=(100, 120), sy=e, dx=c["lx"] * 0.8, dy=c["ly"] * 0.8 * e)
        else:
            e = c["eye"] * self.blink
            sp.draw(p, "eye_open", pivot=(100, 116), sy=e, dx=c["lx"] * 0.8, dy=c["ly"] * 0.8 * e)
        flash = clamp(1.0 - (time.perf_counter() - self.alert_t0) / 0.25, 0.0, 1.0)
        if flash > 0.02:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, int(190 * flash)))
            p.drawEllipse(QPointF(80, 116), 17, 17)
            p.drawEllipse(QPointF(120, 116), 17, 17)

    def draw_mouth(self, p):
        sp = self.sp
        if self.state == "talking":
            a = self.mouth
            sp.draw(p, "mouth_open", pivot=(100, 130), sx=0.85 + 0.15 * a, sy=0.12 + 0.88 * a)
        elif self.dizzy:
            sp.draw(p, "mouth_wavy")
        elif self.ann_phase == "angry":
            sp.draw(p, "mouth_frown")
        elif self.dancing or time.perf_counter() < self.cheer_until:
            sp.draw(p, "mouth_open", pivot=(100, 130), sy=0.5 + 0.3 * abs(math.sin(self.t * 6.283)))
        elif self.sleep_phase == 1:
            u = clamp((time.perf_counter() - self.yawn_t0) / YAWN_TIME, 0.0, 1.0)
            sp.draw(p, "mouth_open", pivot=(100, 130), sy=0.1 + 0.9 * math.sin(math.pi * u))
        elif self.sleep_phase == 2 or self.petting:
            sp.draw(p, "mouth_smile")
        elif self.state == "happy":
            sp.draw(p, "mouth_open", pivot=(100, 130), sy=0.7)
        elif self.state == "listening":
            sp.draw(p, "mouth_o")
        elif self.state == "thinking":
            sp.draw(p, "mouth_flat")
        else:
            sp.draw(p, "mouth_smile")

    def draw_dizzy_stars(self, p):
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            a = self.t * 6 + i * 2.094
            col = QColor(C_GOLD)
            col.setAlphaF(clamp(self.wobble, 0.0, 1.0))
            p.setBrush(col)
            p.save()
            p.translate(100 + 38 * math.cos(a), 34 + 8 * math.sin(a))
            p.rotate(self.t * 120)
            p.drawPath(sparkle_path(5.5 + 1.5 * math.sin(a)))
            p.restore()

    def draw_bubble(self, p):
        if not self.bubble_text or self.bubble_alpha < 0.02:
            return
        count = int((time.perf_counter() - self.reveal_start) * self.cps)
        shown = self.bubble_text[:max(0, count)]
        font = QFont("Segoe UI", 10)
        fm = QFontMetrics(font)
        r = fm.boundingRect(0, 0, 220, 1000, TEXT_FLAGS, self.bubble_text)
        bw, bh = r.width() + 24, r.height() + 20
        bottom = BUBBLE_H - 16
        rect = QRectF((W - bw) / 2, bottom - bh, bw, bh)

        shape = QPainterPath()
        shape.addRoundedRect(rect, 13, 13)
        tail = QPainterPath()
        tail.addPolygon(QPolygonF([QPointF(W / 2 - 8, bottom - 2), QPointF(W / 2 + 8, bottom - 2),
                                   QPointF(W / 2, BUBBLE_H - 3)]))
        tail.closeSubpath()
        shape = shape.united(tail)

        p.save()
        p.setOpacity(self.bubble_alpha)
        p.setPen(QPen(_theme.C_OUTLINE, 2))
        p.setBrush(C_BUBBLE)
        p.drawPath(shape)
        p.setPen(C_INK)
        p.setFont(font)
        p.drawText(QRectF(rect.x() + 12, rect.y() + 10, rect.width() - 24, rect.height() - 20),
                   TEXT_FLAGS, shown)
        p.restore()

    def draw_embers(self, p):
        p.setPen(Qt.PenStyle.NoPen)
        for x0, phase, speed, size in EMBERS:
            u = (self.t * speed + phase) % 1.0
            col = QColor(_theme.EMBER_COLOR)
            col.setAlphaF(math.sin(math.pi * u) * 0.75 * self.vis)
            p.setBrush(col)
            x = x0 + math.sin(self.t * 1.3 + phase * 6.28) * 7
            p.drawEllipse(QPointF(x, 200 - u * 170), size, size)

    def draw_streaks(self, p):
        for st in self.streaks:
            col = QColor("#7FE7FF" if st["cyan"] else "#DAD7FF")
            col.setAlphaF(clamp(st["life"], 0.0, 1.0) * 0.8)
            p.setPen(QPen(col, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(st["x"], st["y"]),
                       QPointF(st["x"] + st["ux"] * st["length"], st["y"] + st["uy"] * st["length"]))

    def draw_puffs(self, p):
        for pf in self.puffs:
            a = clamp(pf["life"], 0.0, 1.0)
            if pf["steam"]:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(225, 220, 255, int(150 * a)))
            else:
                p.setPen(QPen(QColor(108, 99, 217, int(150 * a)), 2))
                p.setBrush(QColor(36, 31, 78, int(215 * a)))
            p.drawEllipse(QPointF(pf["x"], pf["y"]), pf["r"], pf["r"])

    def draw_waves(self, p):
        amount = self.cur["waves"]
        if amount < 0.03:
            return
        for i, radius in enumerate((82, 96)):
            pulse = 0.5 + 0.5 * math.sin(self.t * 6 - i * 1.2)
            col = QColor(_theme.C_CYAN)
            col.setAlphaF(clamp(amount * (0.3 + 0.7 * pulse), 0.0, 1.0))
            p.setPen(QPen(col, 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            r = radius + 3 * math.sin(self.t * 6 - i * 1.2)
            rect = QRectF(100 - r, 112 - r, 2 * r, 2 * r)
            for start in (-24, 156):
                path = QPainterPath()
                path.arcMoveTo(rect, start)
                path.arcTo(rect, start, 48)
                p.drawPath(path)

    def draw_dots(self, p):
        amount = self.cur["dots"]
        if amount < 0.03:
            return
        n = int(self.t * 1.8) % 4
        bob = math.sin(self.t * 2) * 3
        p.setPen(Qt.PenStyle.NoPen)
        for i, (x, y, r) in enumerate([(158, 34, 3.5), (172, 20, 4.5), (187, 6, 6)]):
            if i < n:
                col = QColor(_theme.C_DOTS)
                col.setAlphaF(amount)
                p.setBrush(col)
                p.drawEllipse(QPointF(x, y + bob), r, r)

    def draw_bursts(self, p):
        p.setPen(Qt.PenStyle.NoPen)
        for b in self.bursts:
            col = QColor(b["color"]) if b.get("color") else QColor(C_PINK if b["heart"] else (C_GOLD if b["gold"] else _theme.C_CYAN))
            col.setAlphaF(clamp(b["life"], 0.0, 1.0))
            p.setBrush(col)
            p.save()
            p.translate(b["x"], b["y"])
            if b.get("note"):
                font = QFont("Segoe UI Symbol")
                font.setPixelSize(int(b["size"]))
                p.setFont(font)
                p.setPen(col)
                p.drawText(QPointF(0, 0), "\u266a" if b["note"] == 1 else "\u266b")
                p.setPen(Qt.PenStyle.NoPen)
            elif b["heart"]:
                p.drawPath(heart_path(b["size"]))
            else:
                p.rotate(b["life"] * 120)
                p.drawPath(sparkle_path(b["size"]))
            p.restore()

    def draw_zzz(self, p):
        if self.sleep_phase != 2 or self.vis < 0.5:
            return
        font = QFont("Segoe UI")
        font.setBold(True)
        for i in range(3):
            u = (self.t * 0.3 + i / 3.0) % 1.0
            font.setPixelSize(int(9 + u * 10))
            col = QColor("#B7B1FF")
            col.setAlphaF(math.sin(math.pi * u) * 0.9)
            p.setFont(font)
            p.setPen(col)
            p.drawText(QPointF(132 + u * 34 + math.sin(u * 7 + i) * 4, 60 - u * 56), "Z")

    def draw_alert(self, p):
        now = time.perf_counter()
        if now >= self.alert_until:
            return
        e = ease_out_back(min((now - self.alert_t0) / 0.25, 1.0))
        p.save()
        p.translate(100, 16)
        p.scale(max(e, 0.001), max(e, 0.001))
        p.setPen(QPen(QColor(26, 18, 80), 1.5))
        p.setBrush(C_GOLD)
        p.drawRoundedRect(QRectF(-4, -13, 8, 16), 3, 3)
        p.drawEllipse(QPointF(0, 9), 3.8, 3.8)
        p.restore()

    def draw_kunai(self, p):
        if not self.dagger_t0:
            return
        u = clamp((time.perf_counter() - self.dagger_t0) / DAGGER_TIME, 0.0, 1.0)
        hand = (165.0, 147.0)

        def pos_at(v):
            def orbit(a):
                return 100 + 72 * math.cos(a), 112 + 54 * math.sin(a)
            if v < 0.15:
                e = 1 - (1 - v / 0.15) ** 2
                tx, ty = orbit(0.0)
                return lerp(hand[0], tx, e), lerp(hand[1], ty, e)
            if v > 0.85:
                e = ((v - 0.85) / 0.15) ** 2
                tx, ty = orbit(4 * math.pi)
                return lerp(tx, hand[0], e), lerp(ty, hand[1], e)
            return orbit((v - 0.15) / 0.7 * 4 * math.pi)

        p.setPen(Qt.PenStyle.NoPen)
        for k in range(1, 6):
            x, y = pos_at(max(0.0, u - k * 0.012))
            col = QColor(_theme.C_CYAN)
            col.setAlphaF(0.5 * (1 - k / 6.0))
            p.setBrush(col)
            p.drawEllipse(QPointF(x, y), 3.2 - k * 0.35, 3.2 - k * 0.35)
        x, y = pos_at(u)
        p.save()
        p.translate(x, y)
        p.rotate(u * 1500)
        p.setPen(QPen(_theme.C_OUTLINE, 1.3))
        p.setBrush(C_DAGGER)
        p.drawPath(kunai_path())
        p.setBrush(QColor("#3A2F8F"))
        p.drawRect(QRectF(-1.8, 3, 3.6, 8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_theme.C_OUTLINE, 1.8))
        p.drawEllipse(QPointF(0, 15), 4, 4)
        p.restore()

    def draw_season(self, p):
        if not self.season:
            return
        kind, color = SEASON_STYLE[self.season]
        p.setPen(Qt.PenStyle.NoPen)
        for x0, phase, speed, size in SEASON_SPEC:
            col = QColor(color)
            if kind == "firefly":
                glow = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(self.t * 3 + phase * 9))
                col.setAlphaF(clamp(glow * 0.85 * self.vis, 0.0, 1.0))
                p.setBrush(col)
                x = x0 + math.sin(self.t * 0.8 + phase * 7) * 14
                y = 40 + (phase * 160) % 150 + math.sin(self.t * 1.1 + phase * 5) * 10
                p.drawEllipse(QPointF(x, y), size * 0.9, size * 0.9)
                continue
            u = (self.t * speed + phase) % 1.0
            col.setAlphaF(clamp(math.sin(math.pi * u) * 0.9 * self.vis, 0.0, 1.0))
            p.setBrush(col)
            x = x0 + math.sin(self.t * 1.4 + phase * 6.28) * 10
            y = -8 + u * 226
            if kind == "snow":
                p.drawEllipse(QPointF(x, y), size * 0.55, size * 0.55)
            else:
                p.save()
                p.translate(x, y)
                p.rotate(self.t * 70 + phase * 360)
                p.drawEllipse(QPointF(0, 0), size * 0.9, size * 0.5)
                p.restore()

    def draw_focus_ring(self, p):
        f = self.focus
        if not f:
            return
        progress = clamp((time.perf_counter() - f["start"]) / max(1.0, f["end"] - f["start"]), 0.0, 1.0)
        rect = QRectF(4, 14, 192, 192)
        track = QColor(_theme.C_CYAN)
        track.setAlphaF(0.14)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(track, 3))
        p.drawEllipse(rect)
        ring = QColor(_theme.C_CYAN)
        ring.setAlphaF(0.7)
        p.setPen(QPen(ring, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        path = QPainterPath()
        path.arcMoveTo(rect, 90)
        path.arcTo(rect, 90, -360 * progress)
        p.drawPath(path)

    def draw_mic_indicator(self, p):
        if not self.listening and not self.transcribing:
            return
        p.setPen(Qt.PenStyle.NoPen)
        if self.listening:
            pulse = 0.5 + 0.5 * math.sin(self.t * 8)
            halo = QColor("#FF5C7A")
            halo.setAlphaF(0.30 + 0.30 * pulse)
            p.setBrush(halo)
            r = 7 + 14 * clamp(self.recorder.level * 12, 0.0, 1.0)
            p.drawEllipse(QPointF(24, 46), r, r)
            p.setBrush(QColor("#FF5C7A"))
            p.drawEllipse(QPointF(24, 46), 6, 6)
        else:
            for i in range(3):
                col = QColor(_theme.C_DOTS)
                col.setAlphaF(0.35 + 0.65 * (0.5 + 0.5 * math.sin(self.t * 7 - i * 0.9)))
                p.setBrush(col)
                p.drawEllipse(QPointF(16 + i * 10, 46), 3.5, 3.5)

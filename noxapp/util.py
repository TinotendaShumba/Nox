"""Tiny math/format helpers."""

import math


def lerp(a, b, k):
    return a + (b - a) * k


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def ease_out_back(x):
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def fmt_clock_mmss(seconds):
    sec = max(0, int(math.ceil(seconds)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

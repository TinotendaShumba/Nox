# Character Track A - Implementation Plan

Status: **PLAN ONLY. No source file has been modified.** This document is the only file created by this task.
Scope: improve the existing legacy renderer (`PaintMixin` + `Sprites`). Prime 0.3/0.4 is **not** integrated and the Character API is **not** touched.
Author: Claude (Character). Counterpart: Codex (Core).

Ownership used in this plan (as confirmed):

| Owner | Files |
|---|---|
| Claude (presentation) | `noxapp/art_svg.py`, `noxapp/art_v2.py`, `noxapp/sprites.py`, `noxapp/paint.py` |
| Shared (coordinate) | `noxapp/theme.py`, `noxapp/constants.py` |
| Codex (Core) | `noxapp/widget.py`, `noxapp/conversation.py`, `noxapp/listening.py`, `noxapp/behaviour.py` |

Every statement about existing code below was verified by reading the file on `D:\DEV\Nox` in this session. Things I could **not** verify are listed in section 9.

---------------------------------------------------------------------------------------------------------------------

## 1. Summary of the approach (one screen)

1. **ERROR is a transient presentation overlay, not a new `state` value.** The underlying state (`idle/listening/thinking/talking/happy`) keeps running underneath, so "return to the appropriate normal state" is automatic by construction. This avoids touching `TARGETS`, `Nox.set_state()` and the state-expiry code in `widget.tick()` (Core).
2. **INTERRUPTED is a short event**, built on the existing alert (`trigger_alert`, `draw_alert`, the eye flash and the widened eyes already driven by `alert_until`) plus a new ear-snap pulse. No persistent state.
3. **Smoother transitions** come from a small presentation-side smoothing layer inside `PaintMixin` (smoothed ear pose, crossfaded eye/mouth/arm sprites, faded holo panels). It needs no Core change because it runs inside `paintEvent`.
4. **One new SVG layer** (`eye_worried`). Everything else (red accent frame, glitch, badge) is vector code in `paint.py`, so there is no extra pixmap memory and no theme-recolour risk.
5. **With the new effects inactive and transitions settled, output must be pixel-identical to today.** That is the acceptance gate for every phase, enforced by golden-frame tests captured *before* any change.

---------------------------------------------------------------------------------------------------------------------

## 2. Verified interface (what the presentation code actually depends on)

### 2.1 Frame loop (verified in `widget.py`)
`QTimer(16 ms) -> Nox.tick() -> self.update() -> PaintMixin.paintEvent()`. `tick()` computes `self.t`, `self.cur` (blend dict), `self.blink`, `self.mouth`, `self.nod`, `self.head_tilt`, `self.vis`, flags, particles; `desired_interval(now)` then sets the timer to 16/33/66/250 ms.

### 2.2 Layer registry and recolouring (verified in `art_svg.py`, `art_v2.py`, `sprites.py`, `theme.py`)
* `art_svg.py` builds module `art` by `exec`-ing `ART_SOURCE`, then `exec`-ing `ART_V2` **into the same namespace**. `art_v2` redefines layers and ends with `LAYERS.update({...})`. A new layer = a new function in `ART_V2` + one entry in that `LAYERS.update`.
* `Sprites.__init__` rasterises **every** entry of `art.LAYERS` at `SS = 2.0` (400x420 px, about 0.67 MB each) and applies `recolor` by regex-substituting the 15 hex values of `DEFAULT_COLORS`. A new layer is picked up automatically; `Sprites.draw(name)` raises `KeyError` for an unknown name.
* A theme change (`BehaviourMixin.set_theme`) **replaces** `self.sp` with a new `Sprites`. Anything I store on `self.sp` would be lost; presentation state must live on the widget (`PaintMixin`), not on `Sprites`.
* Only colours listed in `DEFAULT_COLORS` are themed. `#FF5C7A` (mic dot), `#FF7A8A` (paste-fail badge) and `#FF6F94` (angry eye) are **not** in that set, so error-red stays red in every outfit. Caveat: the `crimson` and `sakura` outfits are already pink/red, so **ERROR must be distinguishable by shape and motion, never by colour alone**.
* `Sprites.draw(..., alpha)` calls `p.setOpacity(alpha)` (absolute). `paintEvent` wraps the character in `p.setOpacity(self.vis)`, so today every layer drawn with `alpha < 1` ignores `vis` during the smoke-bomb fade. See the alpha fix in section 3 (`sprites.py`).

### 2.3 Facts about the current states that the plan relies on (verified in `paint.py`, `constants.py`, `conversation.py`, `listening.py`, `behaviour.py`)
* `TARGETS` has exactly five keys: `idle, listening, thinking, talking, happy`. `widget.tick()` does `TARGETS[self.state]`, so **an unknown state name raises `KeyError` every frame**. Therefore: do not introduce a new `state` value, and do not add anything to `PREVIEWS` before `BehaviourMixin.preview()` handles it (it falls through to `set_state(name, 4.0)`).
* Eye sprite and mouth sprite are chosen discretely (`eye_mode()`, `draw_mouth()`); only `cur["eye"/"lx"/"ly"]` and the scaling arguments are continuous.
* Ear pose is a hard switch (`draw_ears`): listening `+3/-3, sy 1.06`; asleep or `sag > 2` `-13/+13, sy 0.93`; random flick `sin(pi*k)*11` on top.
* Right arm: `arm_r` is skipped when `arm_up` (waving/stretch/dancing) or `thinking`; `arm_think` and `holo_panels` appear/disappear instantly; wave variants have cause-specific rotation.
* `trigger_alert()` (behaviour.py) sets `alert_t0`, `alert_until = now + 1.6`, `tail_vel = -450`, `b_vel = -200`, `last_activity`, `sleep_phase = 0`. `widget.tick()` already widens the eyes (`target["eye"] = 1.3`) while `now < alert_until`; `draw_eyes` already paints a 0.25 s white eye flash from `alert_t0`; `desired_interval` already treats `now < alert_until` as busy (16 ms). The only caller I found is the tray menu / `preview("alert")`.
* Failure paths in Core have **no common signal**: they call `queue_say(line("... couldn't ..."), force=True)` (`on_brain_failed`, `run_reply` when `not ok`, `do_pc` exception, many `_pc_*`), or `notify(...)` (`on_voice_failed`, mic problems). So ERROR needs explicit Core call sites (section 6).
* Barge-in (`start_listening` while `speaking`): calls `speaker.stop()` and `say_queue.clear()` but not the `speaking`/`env`/`min_end` cleanup; `_on_audio_finished` waits out `min_end`. **By reading, `speaking` stays True for the rest of the original utterance** (blocks `say()`, keeps the ground-ring swell and `desired_interval` busy). A late `Speaker.started` after barge-in would also set `state="talking"`. Both are Core issues (section 6, item C3). Not run; needs a live check.

---------------------------------------------------------------------------------------------------------------------

## 3. Files to modify

| File | Change | Size |
|---|---|---|
| `noxapp/paint.py` | New FX layer inside `PaintMixin`; changes to `paintEvent` (one call), `draw_character`, `draw_ears`, `draw_eyes`, `eye_mode`, `draw_mouth`, `draw_alert`; new methods; new module constants | **Large** |
| `noxapp/art_v2.py` | Add `eye_worried()` and register it in the final `LAYERS.update` | Small |
| `noxapp/sprites.py` | `Sprites.draw`: make `alpha` multiplicative (`p.setOpacity(p.opacity() * alpha)`) | Tiny |
| `noxapp/art_svg.py` | **No change.** (`art_v2` extends the namespace it builds.) | None |
| `noxapp/theme.py` | **No change.** Error colours stay private to `paint.py` (precedent: `#FF5C7A`, `#FF7A8A` are already hard-coded there). | None |
| `noxapp/constants.py` | Later, once Core supports it: append `"error"`, `"interrupted"` to `PREVIEWS`. **`TARGETS` is not modified.** | Tiny, **gated** |
| New (needs Codex approval of location): `tests/test_paint_golden.py` + `tests/golden/*.png`, `tools/paint_bench.py` | Golden-frame harness, transition tests, micro-benchmark | Medium |

Core-owned edits I will **request** (not make): section 6.

---------------------------------------------------------------------------------------------------------------------

## 4. Design

### 4.1 New attributes and methods in `PaintMixin` (no `widget.py` change required)

`PaintMixin` is the first base class of `Nox`, so **class-level attributes are inherited as instance defaults**. That removes any dependency on `Nox.__init__`.

```python
class PaintMixin:
    # --- new class-level defaults (perf_counter timeline, same convention as alert_t0 / alert_until)
    error_t0 = -1e9        # when the last ERROR started
    error_until = 0.0      # end of the ERROR hold
    error_sev = 1.0        # 0.5..1.0, scales intensity
    intr_t0 = -1e9         # when the last INTERRUPTED started
    _fx = None             # lazily created dict of smoothed presentation values (instance attribute once created)
    _fx_dead = False       # set True if the new FX code ever raises (see 4.8)
```

New public methods (the only API Core needs; all GUI-thread only):

| Method | Purpose |
|---|---|
| `trigger_error(severity=1.0)` | start/refresh the ERROR overlay |
| `trigger_interrupt()` | start the INTERRUPTED event |
| `fx_busy(now) -> bool` | True while any new effect/transition needs 16 ms frames (for `desired_interval`) |

New module-level constants in `paint.py`: `C_ERR = QColor("#FF5C7A")`, `C_ERR_SOFT = QColor("#FF7A8A")`, timing constants (table in 4.7), `FX_ENABLED = True` (kill switch).

### 4.2 The presentation layer `_fx` (created lazily, updated once per `paintEvent`)

`paintEvent` starts with `fx = self._fx_step()`. `_fx_step()`:
* `now = time.perf_counter()`; `dt = clamp(now - fx["last"], 0, 0.1)`; if `dt == 0` (extra paint events) it returns without changing anything, so it is idempotent.
* Computes the **targets** from existing flags with exactly the same conditions that `paint.py` uses today, then moves smoothed values toward them with `k = 1 - exp(-dt/tau)`.

`_fx` holds:

| Key | Meaning |
|---|---|
| `eye = Crossfade`, `mouth = Crossfade` | two-slot crossfades (4.3) |
| `ear_l`, `ear_r`, `ear_sy` | smoothed ear offsets (degrees / scale) |
| `arm_rest`, `arm_think`, `arm_wave` | right-arm variant weights 0..1 |
| `panels` | holo-panel weight 0..1 |
| `err` | smoothed ERROR level 0..1 |
| `open_last` | last computed `mouth_open` scale (to hold during a fade-out) |
| `last` | previous frame time |

### 4.3 Crossfade helper (used for eyes and mouth)

```python
class Crossfade:            # tiny, no allocation per frame
    key = None              # key currently being faded IN (the "to" slot)
    prev = None             # key being faded OUT (the "from" slot) or None
    mix = 1.0               # 0..1 progress of `key`
    def set(self, key, dur):    # no-op if key == self.key
        if key != self.key:
            self.prev, self.key, self.mix, self.dur = self.key, key, 0.0, dur
    def step(self, dt):
        if self.prev is not None:
            self.mix = min(1.0, self.mix + dt / self.dur)
            if self.mix >= 1.0: self.prev = None
    def alphas(self):       # (alpha_to, alpha_from) - "dissolve with cover"
        a_to = self.mix
        a_from = 1.0 if self.mix < 0.5 else 2.0 * (1.0 - self.mix)
        return a_to, a_from
```

Why this rule: the outgoing sprite stays fully opaque for the first half and then fades; the incoming fades in over the whole duration. There is no brightness dip where the two overlap and no pop at the end. Retargeting in the middle of a fade makes the half-visible incoming sprite the new "outgoing" at full alpha (a small pop); this only happens if two semantic changes land within one fade (about 90 ms), which is not expected, and is listed as a known limitation.

Drawing: `draw(prev, alpha=a_from)` then `draw(key, alpha=a_to)`; when `prev is None` it is a single draw at alpha 1 (**identical to today**, same call, same arguments).

### 4.4 Smooth transitions

**Eyes.** Split today's `eye_mode()` into:
* `eye_kind()` - the *semantic* kind, **ignoring blink**. Precedence (first match wins): `spiral` (dizzy) > `angry` (ann_phase == "angry") > **`worried`** (err > 0.5, new) > `closed` (sleep_phase) > `happy` (dancing / cheer) > `focus` (thinking/dagger and not petting) > `happy` (petting or `cur["happy"] > 0.5`) > `open`.
* The existing blink rule (`cur["eye"] * blink < 0.3 -> "closed"`) is applied **after** the crossfade as an immediate swap, exactly as today, so the 150 ms blink is not smeared. Crossfade duration for semantic changes: **90 ms** (`EYE_FADE`).
* Per-kind drawing parameters are unchanged (`eye_open` / `eye_focus` use `pivot`, `sy = cur["eye"]*blink`, `dx/dy` from `lx/ly`; `eye_spiral` draws two rotated copies). The shared `eye_flash` (alert) block is unchanged.

**Mouth.** `draw_mouth()` becomes `mouth_kind()` (same if/elif ladder, plus the ERROR rule below) + `Crossfade` + a `_draw_mouth_kind(kind)` that draws one kind with its current parameters. The `open` kind computes its scale from the active cause in the same order as today (talking amplitude, dance, yawn, happy 0.7) and caches it in `open_last` so a fading-out `open` mouth keeps a sensible shape. Duration **80 ms** (`MOUTH_FADE`). Speech-synced opening is unaffected: amplitude scaling is applied inside the `open` kind, not by the crossfade.

**Ears.** `draw_ears` keeps the flick logic untouched (`ear_next/ear_t0/ear_side` are widget attributes it already writes). The hard `+3/-3/1.06` and `-13/+13/0.93` switches become **targets** that `_fx_step` approaches with `tau = 90 ms` (`EAR_TAU`). Flick and the new snap/droop are added on top. Settled output equals today's.

**Right arm.** Three weights replace the three boolean branches, computed from today's exact conditions: `rest` (no `arm_up`, no `thinking`), `think` (`thinking`), `wave` (`waving` / `dagger_t0` / `sleep_phase == 1`, with today's cause-specific `rot`). Each variant is drawn when its weight is above 0.02, with `alpha = weight`. Duration **140 ms** (`ARM_TAU`). The **dancing** branch (both arms, routine-specific poses) is deliberately left exactly as is (instant), as are the left arm and the thumbs-up.

**Holo panels.** `thinking`'s `holo_panels` alpha is multiplied by `fx["panels"]` (rise 180 ms, fall 120 ms). Their float/rotation formulas are unchanged. `dots` and `waves` are already blended by `cur`.

### 4.5 ERROR visual (overlay)

`trigger_error(severity=1.0)`:
```
now = perf_counter()
self.error_t0 = now (only if now - old error_t0 > 0.8, so repeated errors do not retrigger the glitch constantly)
self.error_until = now + ERROR_HOLD (2.4 s)
self.error_sev = clamp(severity, 0.5, 1.0)
# same wake-up precedent as trigger_alert():
self.last_activity = now ; self.sleep_phase = 0
```
`fx["err"]` follows `1.0 if now < error_until else 0.0` with `tau 60 ms` rising, `250 ms` falling. All of the following scale with `err` (and `error_sev`), so the overlay **fades out into the unchanged underlying state**:

| Element | Implementation | Cost |
|---|---|---|
| **Worried expression** | `eye_kind() == "worried"` -> new sprite `eye_worried` through the eye crossfade; mouth kind `frown` (existing `mouth_frown`) unless the character is speaking | 0 extra draws at rest |
| **Ears-down pose** | ear targets blend toward `rot -9 / +9, sy 0.96` by `err`, plus a tiny tremble `0.8*sin(t*28)*err` | 0 |
| **Red/pink accent** | visor frame: `drawRoundedRect(QRectF(58,81,84,68), 18, 18)` with `C_ERR`, alpha `0.55*err*pulse`, width 2.4, plus a wide soft stroke alpha `0.18*err`; a faint warm wash behind the head (cached `QRadialGradient` brush, alpha `0.16*err`) | 2 vector draws, 1 cached brush |
| **Brief glitch** | only while `age = now - error_t0 < 0.45 s`, intensity `g = 1 - age/0.45`; frame index `k = int(age*24)`, hash `h = (k*2654435761) & 0xFFFFFFFF`: (a) face-group jitter `dx = ((h & 15) - 7.5)*0.4*g` units; (b) 2-3 horizontal "tear" bars clipped to the face plate (`C_ERR` alpha `0.22*g` plus a 1-unit white line); (c) eyes drawn once more with `dx = +3, alpha 0.35*g` (colour-split ghost); (d) on frames where `(h>>5)&3 == 0` the eyes are drawn at 0.35 alpha (flicker). Deterministic per frame, no random calls, no allocation beyond a few `QRectF` | up to 1 extra `drawPixmap` for 0.45 s |
| **Status badge** | the existing paste-failure badge geometry (red ring, white-on-dark X, ripple) reused above the head, at `(100, 36)`, visible 0.1-1.9 s then fades. Implemented by extracting `draw_paste_fx`'s badge block into `_draw_status_badge(p, accent, ok, age, cx, cy)`; `draw_paste_fx` calls it with identical arguments (covered by a golden test). If that extraction is judged too risky, the block is duplicated instead | 1 small group of vector draws |
| **Return** | `err` falls to 0 (250 ms); eye/mouth crossfade back to the underlying kind; ears relax with `EAR_TAU`; nothing in `state` was ever changed | - |

Timeline (seconds after `trigger_error`): `0-0.06` attack, `0-0.45` glitch, `0.1-1.9` badge, `0.06-2.4` hold (worried pose, slow 1.6 Hz frame pulse), `2.4-2.65` release.

ERROR coexistence rules (precedence for the *face*; the speech line itself is Core's business):

| Situation | Behaviour |
|---|---|
| `dizzy` (spiral eyes) or `ann_phase` (angry/sulk) active | eyes/mouth keep their kind (dizzy/angry win); frame accent, badge and ears still apply; if `ann_phase == "sulk"` (back view) the overlay is skipped |
| `smoke_phase` (hidden/teleporting) | overlay is drawn but scaled by `vis`, as everything else; no special case |
| speaking (`state == "talking"`) | **speech owns the mouth** (as in the API 1.1 contract); eyes/ears/frame/badge still show the error |
| `sleep_phase` | `trigger_error` clears it (same precedent as `trigger_alert`/`say`), so no sleep/error mix |
| `dancing` / `cheer` | ERROR wins the eyes (worried) until released; dance motion itself is unchanged |
| `petting` | ERROR wins the eyes |
| new `trigger_interrupt()` during ERROR | ERROR is released immediately (`error_until = now`): the user acted, so the error is stale |
| `back` view (`turn > 0.5`) | `draw_character` returns early today; the overlay is skipped there too |

### 4.6 INTERRUPTED (event, no persistent state)

`trigger_interrupt()`:
```
self.trigger_alert()                 # existing (Core): "!" pop, tail snap, bounce, wake, eye flash, wide eyes
now = perf_counter()
self.alert_until = now + 0.7         # shorten the 1.6 s alert (attribute exists in Nox.__init__)
self.intr_t0 = now
self.error_until = min(self.error_until, now)
```
New visuals (all driven by `u = (now - intr_t0) / 0.35`, `env = sin(pi*u)` for `u in [0,1]`):
* **Ear snap:** both ears get `+9*env` inward rotation and `sy + 0.08*env` on top of the smoothed pose, i.e. a quick perk that eases back into whatever state follows.
* **Face reaction:** already provided by the alert (white eye flash 0.25 s, eyes widened to 1.3 via `cur["eye"]`). No new sprite.
* `draw_alert` gets a 0.2 s **fade-out** at the end of its window (today the "!" disappears abruptly at 1.6 s). This also softens the existing Alert preview; flagged as a deliberate, tiny change to an existing event (see regressions R-9).
* The state that follows (normally `listening`) is entered by Core; the crossfades/smoothing above make that hand-over clean.

### 4.7 Timing and parameter table (single place, module constants)

| Constant | Value | Used for |
|---|---|---|
| `EYE_FADE` | 0.09 s | eye semantic crossfade |
| `MOUTH_FADE` | 0.08 s | mouth crossfade |
| `EAR_TAU` | 0.09 s | ear pose smoothing |
| `ARM_TAU` | 0.14 s | right-arm variant weights |
| `PANEL_IN / PANEL_OUT` | 0.18 s / 0.12 s | holo panels |
| `ERROR_HOLD` | 2.4 s | ERROR hold |
| `ERR_ATTACK / ERR_RELEASE` | 0.06 s / 0.25 s | ERROR level |
| `GLITCH_TIME` | 0.45 s | glitch window |
| `INTR_TIME` | 0.35 s | ear snap |
| `INTR_ALERT` | 0.7 s | shortened alert |

### 4.8 Safety net
New logic runs inside `_fx_step()` and the new draw helpers. In PyQt6 an unhandled exception raised from `paintEvent` aborts the process, so: `paintEvent` wraps **only the call to `_fx_step()`** in `try/except Exception`; on failure it prints one line to stderr, sets `_fx_dead = True`, and from then on every FX branch falls back to the legacy code path (`Crossfade` bypassed, smoothed values replaced by today's hard switches). `FX_ENABLED = False` does the same permanently. The legacy path must remain in the code and stay covered by the golden tests.

### 4.9 Z-order (existing, with new items marked)
`aura, holo_ring, [float], speed_lines, wisps, sparkles, band_tails, ears (smoothed), body, arm_l / thumb, arm_r (variant weights), pods, [face group: face_plate, blush, eyes (crossfade + glitch ghost), mouth (crossfade), visor_glass, ERROR frame + glitch bars, headband, season accessory], thinking panels (weight) + arm_think (weight), wave/dance arms, dizzy stars` -> outside the character: `puffs, waves, dots, bursts, paste_fx, zzz, alert, kunai, mic indicator, timer badge` + **ERROR status badge** (after `paste_fx`).

---------------------------------------------------------------------------------------------------------------------

## 5. New SVG assets

Only **one** new layer, added to `art_v2.py` and to its final `LAYERS.update`:

| Layer | Spec |
|---|---|
| `eye_worried` | Two eyes in the same 200x210 space and at the same centres (80,116)/(120,116) as `eye_open`, drawn as left eye + `mirror()`. Same themed orb recipe as `eye_open` (soft glow circle `CYAN`, orb gradient `EYE_L -> CYAN`, outline, main highlight, small second highlight) but built as an explicit path (the technique `eye_angry` and `eye_focus` already use; no `clipPath`, which Qt's renderer may not support) with a **slanted upper edge**: outer corner low, inner corner high (`/ \` when viewed from the front, the mirror image of `eye_angry`'s `\ /`). A slightly larger lower highlight reads as "teary". Optional thin lower-rim tint in the non-themed `#FF7A8A` at low opacity. Uses only `DEFAULT_COLORS` values for the themed parts, so all six outfits recolour it |

No other raster asset is needed: `mouth_frown` already exists; ears-down uses rotation; frame, wash, glitch bars, ghost eyes and badge are vector code. Memory: +1 pixmap (about 0.67 MB) on top of the existing ~40 layers. Must be checked in all six themes (an outfit-change rebuild creates it again automatically).

---------------------------------------------------------------------------------------------------------------------

## 6. Dependencies on Codex-owned Core changes

Nothing in sections 4.2-4.4 (transitions) needs Core. The items below are needed for ERROR/INTERRUPTED to be reachable and for correct behaviour. **I will not edit these files.**

| ID | File | Request | Needed for |
|---|---|---|---|
| **C1** | `conversation.py`, `listening.py` | Call `self.trigger_error()` at agreed failure sites. Candidates: `on_brain_failed` (all kinds), `on_voice_failed`, `run_reply` when `not ok`, mic failures in `start_listening`, `do_pc`'s exception branch. **Core to decide the list**; "Nothing heard"/"Unclear" are mild and should probably *not* raise ERROR | ERROR reachable |
| **C2** | `listening.py` | In `start_listening`, when `self.speaking` was True: after `speaker.stop()` call `self.trigger_interrupt()` | INTERRUPTED reachable |
| **C3** | `conversation.py` / `listening.py` | Fix barge-in state: clear `speaking`, `env`, `min_end` and pending `_speech_done` promptly; make a late `Speaker.started` after a barge-in a no-op. Visuals depend on `speaking` becoming False (ground-ring swell, busy interval, `state`) | INTERRUPTED clean return |
| **C4** | `widget.py` | In `desired_interval`'s `busy` expression add `or self.fx_busy(now)`. Without it the overlay still works but runs at the idle cadence (33 ms, about 30 fps) when `state == "idle"`; it does not break | smooth 60 fps effects |
| **C5** | `behaviour.py` | In `preview()` add branches `elif name == "error": self.trigger_error()` and `elif name == "interrupted": self.trigger_interrupt()` **before** the final `else` | tray QA |
| **C6** | `constants.py` (shared) | After C5 lands: append `"error"`, `"interrupted"` to `PREVIEWS`. **Order matters**: adding them first makes `preview()` call `set_state("error")` and the next `tick()` raises `KeyError` | tray QA |
| **C7** | all | Confirm the attribute inventory in Appendix A is a stable contract (notify me before renaming/removing any listed attribute) | regression safety |
| **C8** | `widget.py` (optional) | Nothing required. `Nox.set_state` and the `state_until` expiry are **not** used by this design | - |

Core behaviour I rely on but do not change: `trigger_alert()` keeps setting `alert_t0`, `alert_until`, `tail_vel`, `b_vel`, `last_activity`, `sleep_phase`; `widget.tick()` keeps widening the eyes while `now < alert_until`; `paste_fx` stays as the paste success/failure feedback.

---------------------------------------------------------------------------------------------------------------------

## 7. Regressions and how to test them

### 7.1 Test harness (the key to doing this safely)
`PaintMixin` only needs the attributes in Appendix A, so a **`FakeNox`** (a plain object mixing in `PaintMixin`, with stub attributes and a real `Sprites(recolor_map(theme))`) can render `draw_character(p)` into an offscreen `QImage` without starting the app, the permission runtime or any Core code. Text-bearing overlays (bubble, badges with fonts) are excluded from golden images because `Segoe UI` differs by OS; the character region contains no text.

* **Golden frames (captured BEFORE any change, on the untouched code):** states `idle, listening, thinking, talking(mouth 0 / 0.5 / 1), happy`; flags `sleep_phase 1/2, petting, dancing (3 routines), cheering, waving, dagger, dizzy, ann_phase angry/sulk, alert, smoke fade (vis 0.5), thinking arm`; accessories `hat_santa, pin_leaf, pin_flower, sunglasses`; all six themes; scales 0.45 / 0.62 / 0.80; fixed `t` values so sine terms are deterministic. A few hundred small PNGs.
* **Gate:** with ERROR/INTERRUPT inactive and all smoothed values settled, every frame must be **identical (or within a tiny tolerance for the `Sprites.draw` alpha fix in section 3)**.
* **Transition tests:** step `_fx_step` with a synthetic clock and assert (a) weights/alphas stay in [0,1] and settle; (b) `Crossfade.alphas()` is continuous and monotone; (c) per-frame ear angle change is bounded; (d) no alpha sum exceeds 1 on the arm variants after settle; (e) retargeting mid-fade never raises.
* **ERROR/INTERRUPT tests:** timeline snapshots at 0, 0.1, 0.3, 0.6, 1.5, 2.4, 3.0 s in each theme (error accent present, shape cues present, identical to baseline at 3.0 s); `trigger_interrupt` during ERROR releases it; re-triggers within 0.8 s do not restart the glitch; kill-switch path equals baseline; an injected exception in `_fx_step` disables the FX without crashing.
* **Performance:** `tools/paint_bench.py` times `draw_character` per frame over 2000 frames (software raster, fixed machine) before and after: budget **no change at rest** (zero extra draws), **<= +10 % mean and <= 1-2 extra `drawPixmap` during transitions/ERROR**. A debug env flag `NOX_PAINT_PROFILE=1` logs mean/p95 `paintEvent` ms every 5 s in the real app (zero cost when off). Live measurement needs the real app (section 9).
* **Manual QA matrix (no voice):** mute; use the tray `Preview` menu: every state, `alert`, `error`, `interrupted`; chat open/close; mic hold; brain offline (stop Ollama) and wrong model; barge-in while speaking; outfit change during ERROR; size change (Tiny/Small/Medium); sleep -> error; dizzy -> error; high-DPI display.

### 7.2 Known regression risks

| # | Risk | Mitigation |
|---|---|---|
| R-1 | Eye/mouth crossfades change timing of what used to be instant swaps (lip-sync start looks softer) | 80-90 ms fades; speech scaling is inside the `open` kind; verify in a talking sequence |
| R-2 | Blink gets smeared | blink swap stays instantaneous and outside the crossfade |
| R-3 | `Sprites.draw` alpha fix (section 3) alters smoke-bomb fade of aura/ring/sparkles/blush | it is a bug fix (they currently ignore `vis`); golden test with `vis = 0.5` documents the intended difference; identical at `vis = 1` |
| R-4 | Right-arm weights change z-order/overlap | arm variants keep today's draw order; dance branch untouched |
| R-5 | Ear pose now eases instead of snapping (sleep/listening) | settled pose identical; transition tested |
| R-6 | Extra pixmap and transient extra draws affect performance | budget and benchmark above; zero draws at rest |
| R-7 | Theme change rebuilds `Sprites`; presentation state must survive | state lives on the widget, not on `Sprites`; test theme switch mid-fade |
| R-8 | An exception in new paint code aborts the app | try/except around `_fx_step`, kill switch, legacy fallback (4.8) |
| R-9 | `draw_alert` fade-out slightly changes the existing Alert | tiny, optional; golden for alert at t < 1.4 s stays identical |
| R-10 | `_draw_status_badge` extraction changes paste feedback | golden test for `paste_fx` ok/fail at several ages (needs a font-free comparison of the geometry, or the extraction is skipped and the block duplicated) |
| R-11 | Name clashes (`trigger_error`, `trigger_interrupt`, `fx_busy`, `error_*`, `intr_*`, `_fx`) with unread modules | Codex to confirm no clash (C7); I read none of them in the modules listed in section 9 |
| R-12 | ERROR looks like the `crimson`/`sakura` theme | shape/motion cues (slanted eyes, droop, glitch, glyph), not colour only; check in all outfits |
| R-13 | Overlay cadence drops to 33 ms without C4 | acceptable fallback; documented |
| R-14 | Barge-in Core defect makes INTERRUPTED look wrong (ring still swollen, state flips) | C3; verify live |

---------------------------------------------------------------------------------------------------------------------

## 8. Recommended implementation sequence

Each phase ends with its gate; a phase is not started until the previous gate passes.

| Phase | Work | Gate |
|---|---|---|
| **P0 Preconditions** | Section 10 answers; capture **golden frames and benchmark baseline on untouched code**; freeze Appendix A | goldens + baseline committed/archived |
| **P1 Scaffold** | `sprites.py` alpha fix (section 3); `_fx`, `_fx_step`, `Crossfade`, kill switch, try/except; `fx_busy`; **no visible change** | goldens identical; benchmark unchanged |
| **P2 Ears, arm, panels** | smoothed ears, arm variant weights, panel fade | goldens identical when settled; transition tests pass |
| **P3 Eye + mouth crossfade** | `eye_kind`, `mouth_kind`, drawing helpers | goldens identical when settled; blink unchanged; lip-sync check |
| **P4 Asset** | `eye_worried` in `art_v2.py`; contact sheet in six themes | visual review; layer count +1; memory +~0.7 MB |
| **P5 ERROR** | `trigger_error`, accent frame/wash, glitch, badge helper, ears droop, coexistence rules | timeline snapshots; kill-switch parity; theme sweep |
| **P6 INTERRUPTED** | `trigger_interrupt`, ear snap, alert shortening + fade | timeline snapshots; ERROR release |
| **P7 Wire-up (Codex)** | C1-C6 landed by Codex | tray previews work; live no-voice QA matrix passes |
| **P8 Measure and tune** | live `NOX_PAINT_PROFILE`, 60 fps check during ERROR/transition, timing tweaks | performance budget met; review sign-off |

Why this order: P1-P3 are invisible refactors that can be proven identical, so any later visual difference is attributable to P4-P6. P7 is the only phase that depends on Codex and is deliberately last.

---------------------------------------------------------------------------------------------------------------------

## 9. What I could not verify (and why it matters)

* I read `widget.py, paint.py, sprites.py, constants.py, theme.py, util.py, art_svg.py, art_v2.py, shell.py, conversation.py, listening.py, behaviour.py, speech.py, wake.py, pc_glue.py, helpers_glue.py, main.py`. **I did not read** `actions.py, ai_glue.py, chain*.py, hub*, player*, study*, plugins.py, commands.py` etc. and the filesystem tool cannot grep, so I cannot rule out other callers of `trigger_alert`, `paste_fx` (who sets it) or other readers of `state`/`TARGETS`, nor name clashes.
* Nothing was run. No live frame times, no confirmation of the barge-in behaviour, no check of Qt SVG feature support beyond what existing layers already use.
* **Execution environment:** my sandbox is separate from `D:\DEV\Nox`; through the filesystem tools I can read and write files there but **cannot run Python against them**. All golden/benchmark/transition tests therefore need either (a) a snapshot of the current `noxapp/` that I can run in my sandbox, or (b) Codex/you running the harness locally.
* `Segoe UI` text rendering differs across OS; text overlays are excluded from goldens.

---------------------------------------------------------------------------------------------------------------------

## 10. What I need from Codex before implementation can begin

1. **Hook contract** - approve these names and semantics: `trigger_error(severity=1.0)`, `trigger_interrupt()`, `fx_busy(now)` defined in `PaintMixin`; class-level defaults `error_t0, error_until, error_sev, intr_t0, _fx, _fx_dead`. Confirm **no name clash** anywhere in the tree (grep: `trigger_error`, `trigger_interrupt`, `fx_busy`, `error_until`, `error_t0`, `error_sev`, `intr_t0`, `_fx`).
2. **Failure policy (C1)** - the list of Core failure sites that should show ERROR, and those that should not (suggested: brain offline/model/other, voice failure, `run_reply` failure, mic unavailable, PC-action exception; not "Nothing heard"/"Unclear").
3. **Barge-in (C2, C3)** - commit to calling `trigger_interrupt()` from `start_listening` and to fixing the `speaking/env/min_end` cleanup and late-`started` race, or tell me if the behaviour I inferred by reading is wrong.
4. **`desired_interval` (C4)** - agree to add `or self.fx_busy(now)` (or tell me the alternative you prefer).
5. **Preview hooks (C5, C6)** - agree to the `preview()` branches first, then the `PREVIEWS` entries, in that order.
6. **Attribute stability (C7)** - accept Appendix A as a stable interface and give me advance notice of changes.
7. **Test location** - may I add `tests/test_paint_golden.py` and `tests/golden/`, and `tools/paint_bench.py`? If not, where?
8. **Execution** - either send me a current snapshot of `noxapp/` (zip) so I can run the harness in my sandbox, or confirm that you will run the harness and benchmark locally and share results. Also: Python and PyQt6 versions and the target OS/DPI of the dev machine.
9. **Repo workflow** - is `D:\DEV\Nox` under git? Should I work on a branch or hand you diffs? Confirm that I write only to `art_v2.py`, `sprites.py`, `paint.py` (and the approved test files) and never to Core-owned files, and how we avoid simultaneous edits to the shared files `constants.py` / `theme.py`.
10. **`paste_fx` and `trigger_alert` callers** - tell me every call site (I found none for `trigger_alert` besides the tray/preview) so that the shortened alert and the shared badge geometry do not surprise anyone.

---------------------------------------------------------------------------------------------------------------------

## Appendix A - interface inventory (attributes the presentation code reads or writes)

Verified in `widget.py` `__init__` / `tick()` unless noted.

**Read by `PaintMixin` (owner: Core, defined in `Nox.__init__`):** `sp, t, cur, scale_f, OX, OY, pop_start, b_vel, b_off, sag, sleep_phase, yawn_t0, turn, vis, vel, wobble, wind, head_tilt, state, speaking, listening, transcribing, recorder.level, mouth, nod, blink, petting, ann_phase, dancing, dance_amt, dizzy, waving, dagger_t0, cheer_until, alert_t0, alert_until, slide, tail_off, ear_t0, ear_side, ear_next, focus, timers, season, season_acc, streaks, puffs, bursts, paste_fx, bubble_text, bubble_alpha, reveal_start, cps, music_playing, sensor.peak, theme`.

**Written by existing `PaintMixin` code:** `ear_t0, ear_side, ear_next` (in `draw_ears`).

**Written by the new `trigger_*` methods (all exist in `Nox.__init__`):** `alert_until, alert_t0, tail_vel, b_vel, last_activity, sleep_phase` (the last five through the existing `trigger_alert()`; `alert_until` shortened directly).

**New, owned by `PaintMixin` as class-level defaults:** `error_t0, error_until, error_sev, intr_t0, _fx, _fx_dead`.

**Read by Core from the presentation layer (new):** `fx_busy(now)`, and the two `trigger_*` methods.

## Appendix B - unchanged by this plan
Idle, listening, thinking, speaking, sleep behaviour and visuals at rest; all existing events (wave, cheer, dance, dizzy, annoyed, smoke bomb, peek, dagger, alert, petting, paste feedback); all six outfits and all four seasonal accessories; `TARGETS`; `Nox.set_state`; the Character API and Prime packages (not touched).

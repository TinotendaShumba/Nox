# Character Track A — Independent Core Audit

**Repository:** `D:\DEV\Nox`  
**Review mode:** Read-only source audit. No implementation or tests were run.  
**Overall verdict: STOP** — the presentation direction is workable, but the plan must correct the speech interruption lifecycle and crossfade/compositing contract, and narrow its exception fallback and test claims before implementation authorization.

## 1. Scope and method

Read the complete `review/CHARACTER_TRACK_A_PLAN.md`, searched the repository with hidden-file-aware `rg` (excluding generated `.git`, `__pycache__`, `.venv`, build and dist content), then inspected all relevant Core, render, speech and preview call paths. The search included modules Claude said were unread, including `actions.py`, `commands.py`, `chains.py`, `plugins.py`, `wake.py`, `speech.py`, and the permission/runtime files. No source, test, configuration, plan or existing documentation was changed. This report is the only created file.

The local environment is Windows 11 build `10.0.26300`, Python `3.12.10`, PyQt `6.12.1`, Qt `6.12.0`. Git 2.54.0.1 is installed, but `D:\DEV\Nox` is not detected as a Git worktree (`git rev-parse --show-toplevel` failed). No Git branch or commit workflow is available at this path as inspected.

## 2. Findings ranked by severity

### High — Barge-in leaves speech ownership alive and permits stale callbacks

`ListeningMixin.start_listening()` calls `speaker.stop()` and clears `say_queue` when `self.speaking` is true, but it does not invalidate the current utterance, clear `speaking`, `env`, or `min_end`, or cancel delayed completion (`noxapp/listening.py:47-76`). `Speaker.stop()` only purges Windows `winsound` playback and is a no-op on other platforms (`noxapp/speech.py:142-148`). It does not stop synthesis or invalidate worker callbacks.

`Speaker._run()` emits `started` after synthesis and before playback, then emits `finished` (`noxapp/speech.py:164-194`). No utterance identifier is carried by either signal (`speech.py:109-111`). `_on_audio_started()` unconditionally installs the envelope/deadline and sets state to talking (`noxapp/conversation.py:46-58`). `_on_audio_finished()` unconditionally schedules `_speech_done()` after the remaining nominal `min_end` (`conversation.py:59-68`). `say()` refuses another utterance while `speaking` remains true (`conversation.py:28-45`), and `pump_say_queue()` also waits for it (`conversation.py:97-103`).

Therefore, after barge-in the UI can remain speech-busy until old `finished`/`min_end` handling completes, and queued next speech cannot begin. If stop occurs while synthesis is still running, the later `started` callback can change the state back to talking while listening is active. A late completion can also overwrite a newer utterance if Core begins clearing `speaking` promptly without first adding stale-callback identity checks. That last case is a concrete hazard of the obvious partial fix; the present code mostly avoids it by blocking the next utterance, at the cost of remaining stuck/busy.

The interruption outcome varies by platform: on this machine Windows playback purge exists, but synthesis is not canceled; on non-Windows `stop()` cannot stop playback at all. A state-only reset would not guarantee the old audio stops or that an old worker will not start playback later.

### High — The proposed crossfade opacity curve is not coverage-preserving

The plan defines `a_to = mix`, and `a_from = 1` for `mix < 0.5`, otherwise `2*(1-mix)` (`CHARACTER_TRACK_A_PLAN.md` section 4.3). With ordinary source-over painter compositing, for fully opaque overlapping source pixels the resulting coverage is:

`coverage = a_to + a_from * (1 - a_to)`.

At mix `0.5`, coverage is 1. At mix `0.75`, coverage is `0.75 + 0.5 * 0.25 = 0.875`; it returns to 1 only at mix 1. The latter half therefore exposes the underlying layer/background and can create a brightness/opacity dip. The plan’s “no brightness dip” claim does not follow from the specified formula. SVG sprite pixels are themselves transparent around features, so the visual effect needs real compositing validation rather than an alpha-sum assertion.

The retargeting rule also promotes a partially faded incoming sprite to a fully opaque outgoing sprite (`plan §4.3`), explicitly accepting a pop during rapid semantic changes. Blink, alert and speech state changes are real rapid transitions; this should not be waived as “not expected.”

### Medium — Exception fallback does not cover the new painter operations

The proposed safety net catches only `_fx_step()` (`plan §4.8`). New operations in `draw_eyes`, `draw_mouth`, `draw_ears`, arm/panel paths, status badge and glitch drawing remain in `paintEvent()` without the claimed fallback. An exception from these paths can still escape the Qt virtual callback. Also, a fallback after painter state or pixels have partially changed needs a defined `save()/restore()` and full redraw strategy; merely setting `_fx_dead` does not undo partial output.

Avoid asserting a blanket “never crashes” property from an `_fx_step()` catch. Make the new path minimize fallible operations and keep painter state exception-safe; test failures injected in both state calculation and FX draw helpers. Preserve the legacy renderer as a known fallback, but define how the frame is redrawn after a partial FX draw.

### Medium — `FakeNox` draw-only goldens do not prove full renderer behavior

An object mixing in `PaintMixin` can call `draw_character(p)` against a `QImage` painter if every referenced attribute is stubbed. It cannot call `paintEvent()` as written because that constructs `QPainter(self)`, which expects a real paint device/widget. Therefore the proposed harness does not exercise the actual outer transform, `self.vis` opacity, overlays or the `_fx_step()` exception boundary. It also cannot substantiate the claimed sprite-alpha behavior in the real `paintEvent` context unless the harness explicitly paints through the same opacity nesting.

Use two layers of tests: deterministic `draw_character`/helper unit tests, and an offscreen real `Nox`/`QWidget` render test or a refactored painter-target rendering entry point approved by Core. Do not call the draw-only FakeNox suite a full paintEvent regression test.

### Medium — Golden frames and benchmark need stronger controls

`draw_character()` and its helpers call `perf_counter()` and random functions (`paint.py:161-180,268-287,312-354,356-379`), while `Sprites` rasterizes through Qt SVG (`sprites.py:17-34`). Golden frames will vary unless time, random choices, `QImage` DPR/format, painter hints, theme, flags, and every input attribute are controlled. Qt/PyQt/QtSvg build changes and OS rasterization can alter antialiasing. Segoe UI is only one source of cross-machine variance; SVG rasterization and DPI also matter.

The benchmark’s `draw_character()` timing (`plan §7.1`) omits the real `paintEvent` setup, transforms, outer draw calls, Qt event dispatch and update cadence. It is useful as a microbenchmark of character-body cost but cannot establish end-to-end frame latency. Benchmark the actual offscreen full-frame path and separately measure live `paintEvent` p50/p95 with warm-up and fixed display/Qt settings. Keep instrumentation disabled by default and out of a presentation-only phase unless separately approved.

### Low — The shared alert duration changes existing caller behavior

`trigger_alert()` sets a 1.6-second `alert_until` (`noxapp/behaviour.py:237-244`). It is called by timer completion and reminders (`noxapp/actions.py:167-179,287-295`), the preview branch (`behaviour.py:246-269`), and the shell’s dedicated Alert item (`noxapp/shell.py:170`). `widget.tick()` uses it to widen eyes and update tail dynamics (`widget.py:449-450,479-480`); `desired_interval()` uses it to remain at 16 ms (`widget.py:577-585`); `paint.py:522-526` displays the alert until the same deadline.

If `trigger_interrupt()` calls `trigger_alert()` and then shortens `alert_until` to 0.7 seconds, only interruption invocations are shortened, but the shared alert glyph, widened eyes, tail/animation cadence all end earlier for that invocation. The plan also proposes globally fading the alert (`plan §4.6`), changing the existing Alert preview and timer/reminder visual. Keep alert semantics unchanged; make interruption use a separate duration/overlay or pass an explicit duration without changing default `trigger_alert()` callers. Treat any global fade as an explicit compatibility change requiring owner review.

## 3. Complete repository search results

### 3.1 Requested hook/effect names

The search included all repository content other than generated directories. In production source:

| Name | Definitions / reads / writes / calls found |
|---|---|
| `trigger_alert` | Definition: `noxapp/behaviour.py:237`. Calls: `noxapp/actions.py:172` timer completion; `noxapp/actions.py:292` due reminder; `noxapp/behaviour.py:268` alert preview; `noxapp/shell.py:170` direct Alert menu item. |
| `paste_fx` | Initial write: `noxapp/widget.py:104`. Runtime write: `noxapp/actions.py:132` in `on_pasted`. Read: `noxapp/paint.py:77-83` in `draw_paste_fx`. Its timeout is initialized at `widget.py:106`, written `actions.py:133`, and read by `widget.py:585` to choose update cadence. |
| `trigger_error` | No production definition or call site. Appears only in the Character plan. |
| `trigger_interrupt` | No production definition or call site. Appears only in the Character plan. |
| `fx_busy` | No production definition or call site. Appears only in the Character plan. |
| `error_until`, `error_t0`, `error_sev`, `intr_t0` | No production definitions/readers/writers. Plan-only names. |
| `_fx` | No production use found. Plan-only name (the search also finds the plan’s prose and code examples). |

Thus the proposed names do not currently collide with a production attribute/method in the searched repository. `_fx` and the `error_*`/`intr_*` values should remain presentation-private; do not turn implementation details into a Core stability promise.

### 3.2 `self.state` readers and writers

The relevant `Nox.state` is a string state, not the independent download-operation `self.state` in `noxapp/downloads.py:59,68,110`.

| File/lines | Classification |
|---|---|
| `noxapp/widget.py:98` | Initial write `idle`; `widget.py:328-330` `set_state()` write and `state_until`; `widget.py:358-360` direct expiration write (`talking` if speaking with bubble, otherwise `idle`). |
| `noxapp/widget.py:463,468,502,565,582` | Reads for `TARGETS`, neutral eye behavior, talking mouth amplitude, bubble visibility and frame interval. |
| `noxapp/conversation.py:39,57,68,91,95,172,179,197,207` | Writes only through `set_state()` for thinking/talking/listening/idle transitions. |
| `noxapp/conversation.py:67,90,94,178,206` | State reads for speech completion, chat open/close and brain/intent response cleanup. |
| `noxapp/listening.py:75,87,94,146,157` | Writes through `set_state()` for listening/thinking/idle transitions. |
| `noxapp/listening.py:145,156` | Reads when restoring state after transcription success/failure. |
| `noxapp/hub_glue.py:39,48-49` | Writes thinking then listening/idle; reads thinking. |
| `noxapp/behaviour.py:275` | Generic preview fallback writes the supplied name through `set_state(name, 4.0)`. This is why preview-list entries must have a dedicated branch before the fallback and why non-`TARGETS` states must not be added. |
| `noxapp/paint.py:210,282,321,358,372,374,376` | Presentation reads for thinking, listening ears, focus eyes, talking mouth and happy/listening/thinking mouth selection. |

No other production `self.state` writer/reader or `set_state()` call site was found. `noxapp/character_api.py` and its tests have a separate Character interface state API and are not the legacy `Nox.state` field.

### 3.3 `TARGETS` and `PREVIEWS`

- `TARGETS` is defined with exactly `idle`, `listening`, `thinking`, `talking`, `happy` at `noxapp/constants.py:64-70`. It is imported by `widget.py:34-35`, used to initialize `cur` at `widget.py:100`, and indexed by current `state` at `widget.py:463`. Adding `error`/`interrupted` to TARGETS is unnecessary and unsafe unless `tick()` state semantics change.
- `PREVIEWS` is defined at `noxapp/constants.py:100-101`, imported by `noxapp/shell.py:12`, and iterated to create menu actions at `shell.py:172-174`. `BehaviourMixin.preview()` has named event branches at `behaviour.py:246-272` and otherwise falls through to `set_state(name, 4.0)` at lines 273-275. Implement preview branches first, then append the matching menu entries. List ordering controls menu order, not state registration.

### 3.4 State-changing callers by behavior

- **Speech:** `ConversationMixin.say()` sets speech active and, with voice on, first sets `thinking`; `_on_audio_started()` sets `talking`; `_speech_done()` restores listening/idle (`conversation.py:28-68`). State can also be changed by state expiry in `widget.py:358-360`.
- **Listening/transcribing:** start, stop, transcription success/failure set listening/thinking or restore listening/idle (`listening.py:47-96,143-158`). `on_wake()` routes wake follow-up into voice chat or `listen_now()` (`wake.py:206-212`).
- **Sleep:** sleep is a separate `sleep_phase`, not a `Nox.state` value. `start_yawn()` sets phase 1 (`behaviour.py:31-33`); `widget.tick()` advances it to phase 2 (`widget.py:384-388`). `wake_up()`/`wake()` clear it (`behaviour.py:35-40,282-285`). `say()`, `trigger_alert()`, listening start, cheering and dancing also wake/clear sleep (`conversation.py:34-35`, `behaviour.py:244,307-320`, `listening.py:73-75`).
- **Dancing/cheering:** `widget.tick()` derives `dancing` from `dance_until` or music sensor state (`widget.py:362-367`). `dance_now()` changes deadline and clears sleep; `cheer_now()` changes cheer/wave deadlines and clears sleep (`behaviour.py:307-320`). These are overlays/flags, not new `state` values.
- **Interruption:** current interruption path is `start_listening()` while `speaking`; it stops speaker and clears queued speech, then after recorder success sets listening (`listening.py:56-76`). There is no `trigger_interrupt()` call yet.
- **Other Core state transitions:** `HubMixin` controls thinking/listening/idle (`hub_glue.py:39-49`); generic preview fallback may set a known target state (`behaviour.py:273-275`).

## 4. Barge-in: exact lifecycle and recommended correction

### Current call sequence

1. `say()` checks `speaking`; if false, marks it true, stores `pending`, clears sleep and either starts `Speaker.speak()` or schedules simulated started/finished callbacks (`conversation.py:28-45`).
2. `Speaker.speak()` starts a daemon thread. Piper synthesis can run before `started`; after synthesis the worker emits `started`, calls platform playback, then emits `finished` (`speech.py:139-194`).
3. On the Qt object, `started` calls `_on_audio_started(env, duration)`, which has no stale/canceled check; it sets `env`, `min_end`, bubble/cps and state talking (`conversation.py:46-58`).
4. `finished` calls `_on_audio_finished()`, which waits until `min_end` even if audio playback has already been interrupted (`conversation.py:59-62`). `_speech_done()` then clears speaking/env and restores state (`conversation.py:63-68`).
5. `start_listening()` calls `speaker.stop()` and clears queued lines, but leaves all current utterance state untouched (`listening.py:56-58`). It sets listening only after `recorder.start()` succeeds (`listening.py:60-76`).

### Determination

Claude’s suspected “speaking remains true after audio stopped” bug is confirmed in the application state machine. `speaking` remains true until `_speech_done()`, not when stop is requested. It blocks `say()` and queue pumping and makes `desired_interval()` busy; it also enlarges the ground ring (`paint.py:189-192`). On Windows purge can stop active `PlaySound`, but not a synthesis thread that has not yet emitted `started`. On non-Windows `Speaker.stop()` is empty. A late start can therefore set talking during an active listening session. `min_end` can postpone the completion callback after a stop.

### Safe lifecycle correction before visual wiring

Use an explicit monotonically increasing utterance generation/token, owned by Core:

1. Every `say()` allocates a token and associates it with the pending utterance. `Speaker.started` and `Speaker.finished` carry that token; queued Qt events and timer callbacks retain it.
2. Barge-in atomically invalidates the active token before requesting audio stop, clears the current envelope/deadline, clears queued speech, and marks the interrupted utterance inactive exactly once. Only then does it start listening and emit `trigger_interrupt()` once for that barge-in.
3. `_on_audio_started(token, ...)`, `_on_audio_finished(token)` and `_speech_done(token)` ignore any token not equal to the active token. An old finish timer must never clear state or envelope for a newer utterance.
4. The speaker worker must check cancellation before emitting `started` and before beginning playback. Invalidation and playback-start admission need a small synchronized boundary so a worker cannot pass a check, pause, then start stale audio after the interrupt. Stop support must be explicit for the supported platform; logical UI invalidation alone does not stop audio.
5. Completion is idempotent per token. No `min_end` wait should be applied to a canceled utterance; duration smoothing may remain for normal completion only.

This is a Core-owned change (`conversation.py`, `listening.py`, and likely `speech.py` because signals and worker need a token). It is required before a Character visual callback is wired to interruption. Do not clear `speaking` without token guards; that creates the stale completion/new utterance corruption window.

### Required deterministic tests

- Barge-in before worker emits `started`; then release a barrier and prove stale start cannot set talking, replace current envelope or show old bubble.
- Barge-in after playback start; prove active audio stop semantics and immediate `speaking=False`, `env=None`, no old `min_end` delay, listening remains active.
- Barge-in on an unsupported/no-op stop backend returns a controlled unsupported/failure state rather than pretending audio stopped; no stale callback may mutate UI.
- Deliver old `finished` and old scheduled `_speech_done` after a newer token starts; prove they do not clear the new utterance or change state.
- Repeated/duplicate completion for one token is harmless; queue advances exactly once.
- `start_listening()` recorder-start failure after barge-in has a defined state and interruption outcome.
- Test both `voice_on=True` asynchronous worker and `voice_on=False` QTimer path with controlled Qt event processing.

## 5. Presentation interface assessment

### `trigger_error(severity=1.0)`

No current name collision exists. The proposed method should validate/coerce severity and be GUI-thread-only. It assumes `last_activity` and `sleep_phase` are initialized; both are initialized in `Nox.__init__` (`widget.py:153-155`), as are other values used by existing paint/alert behavior. Class-level defaults are inherited because `PaintMixin` is the first listed base of `Nox` (`widget.py:57-58`), but calling the method during partial construction is not supported. Document a post-`Nox.__init__` call precondition. Repeated errors should have explicit semantics: extend/refresh hold without repeatedly restarting glitch; do not silently conflate severity refresh with event time.

### `trigger_interrupt()`

No name collision exists, but reusing `trigger_alert()` and mutating `alert_until` conflates two event durations. Existing Alert preview, timer completion and reminder completion all use 1.6 seconds. Keep `trigger_alert()`’s existing default duration and appearance. Prefer a dedicated interrupt pulse and a separate alert presentation deadline/parameter; do not globally fade or shorten the shared alert. If exact reuse is retained, pass an explicit interrupt-only duration and test that shell Alert, reminder and timer alert retain 1.6-second behavior.

### `fx_busy(now)`

`Nox.desired_interval(now)` already includes speech, listening, alert and many activity flags (`widget.py:574-590`). During idle ERROR, without a new busy condition it would generally fall to the 33 ms idle interval; therefore adding a bounded `fx_busy(now)` is reasonable. Its semantics should be pure/read-only and use the caller’s monotonic `now`; it should return true only while a transition/overlay requires the 16 ms cadence, then false when settled. It must not create `_fx` as a side effect during the interval query. Add tests that it is false before initialization only if such calls are supported; otherwise make post-init precondition explicit.

### Attribute inventory and MRO

`PaintMixin` is first in the `Nox` base list, so class-level defaults resolve through the MRO. `error_*`, `intr_t0`, `_fx`, `_fx_dead` have no production collision today. Assigning scalar defaults per instance is normal; `_fx` must be created as an instance dict on first use, never mutated as a class-level container. `Nox.__init__` initializes `state`, speech, envelope and alert attributes, but the plan’s Appendix A is not a complete guaranteed interface list: it contains nested attributes (`recorder.level`, `sensor.peak`), values initialized across several mixins, and new presentation-private details. Do not freeze the entire appendix as a permanent public contract. Freeze only the minimal Core↔presentation methods/semantics (`trigger_error`, `trigger_interrupt`, `fx_busy`) and coordinate changes to exact fields they read.

## 6. Core error hook policy

Do not call ERROR for every false return or every user-facing notification. Add it once at the owner of the final classified failure, so one failure does not cause duplicate triggers through both a low-level exception and `run_reply()`.

| Site | Recommendation | Reason |
|---|---|---|
| `ConversationMixin.on_brain_failed(kind)` (`conversation.py:204-213`) | Trigger ERROR for actual transport/offline, missing-model, and unexpected brain failure. Keep model/offline user-facing feedback as today. | These are genuine service failures that currently produce distinct failure feedback. Do not trigger for normal brain reply content. |
| `ListeningMixin.on_voice_failed(kind)` (`listening.py:154-158`) | Trigger ERROR for actual recorder/transcription backend failure; not for junk/unclear transcript. | `on_voice_heard()` treats unclear input as an ordinary correction (`listening.py:143-152`). |
| `start_listening()` mic-off / dependency unavailable (`listening.py:50-55`) | Do not trigger ERROR; these are expected configuration/status messages. | Avoid making normal “mic off” or optional dependency guidance look like a failure alarm. |
| Recorder start exception (`listening.py:60-64`) | Trigger ERROR once. | Actual device failure. |
| `ConversationMixin.run_reply()` action false/exception (`conversation.py:137-147`) | Only trigger for a classified unexpected execution failure. Do not blindly treat every `False` as ERROR until `Reply` distinguishes expected denial/cancel/no-op from failure. | Current boolean result merges different meanings; confirmed cancellation or policy denial should not be presented as a fault. The exception branch can be classified as failure at the catch. |
| `ActionsMixin.do_pc()` and other PC error paths | Do not add independent triggers if their result bubbles into `run_reply`; classify there. For asynchronous callbacks that do not return through it, trigger at the final failure owner. | Prevent duplicate ERROR for one request. |
| “Nothing heard” / “Unclear”, mic off, unavailable feature, user No/reject, queue/confirmation timeout | No ERROR by default. | Normal interaction outcomes or expected absence, not an application fault. |

Before C1 changes, inspect each `Reply.action` result contract and async callback path so “operation refused” is not confused with “operation failed.”

## 7. Answers to Claude’s ten questions

1. **Hook names and semantics:** no name collisions in current production code. Approve the names only with the refinements above: GUI-thread-only presentation hooks, validated severity, `fx_busy(now)` pure/read-only and cadence-bounded; interrupt must not shorten the shared alert behavior implicitly. Keep `_fx` and fields private to presentation.
2. **Core failure sites for ERROR:** use the table in §6. Trigger for real backend/service/action failures once at their final classification site. Do not trigger for mic-off, missing optional setup instructions, unclear/no-speech, user cancellation/rejection, or ordinary negative action outcomes. Current boolean action result needs better classification before broad wiring.
3. **Barge-in:** the bug is real. Do not wire only C2. Implement the tokenized cancellation/completion correction in §4 first, including `speech.py` signal/worker behavior and platform stop semantics. A UI flag reset alone is insufficient.
4. **`desired_interval()`:** integrate `or self.fx_busy(now)` once effect timing exists. Keep it false for settled presentation and do not instantiate/mutate FX state as part of scheduling.
5. **Preview branches/`PREVIEWS`:** dedicated `preview()` branches must land before adding list entries. Otherwise the generic fallback calls `set_state("error"/"interrupted")`, and `widget.tick()` indexes `TARGETS[self.state]`, causing `KeyError` (`behaviour.py:273-275`, `widget.py:463`). List order itself is not an API; put entries near `alert` after branch implementation.
6. **Attribute stability:** reject Appendix A as a frozen public interface inventory. Agree instead to a small reviewed hook contract and precise reads. Class-level defaults are safe only if mutable state is per-instance. Any cross-owner field dependency must be recorded before implementation.
7. **Tests/tools locations:** conditionally approve `tests/test_paint_golden.py` (or clearer `tests/test_paint_rendering.py`), `tests/golden/paint/`, and `tools/paint_bench.py`. Golden fixtures should be a small curated set plus structural/unit coverage, with environment metadata, deterministic time/random/input control, and exact PyQt/Qt/DPR specification. Do not generate hundreds of brittle images or call FakeNox a full widget golden. Keep benchmark out of normal unit-test discovery.
8. **Python, PyQt and OS:** Python 3.12.10, PyQt6 6.12.1, Qt 6.12.0, Windows 11 build 10.0.26300 on this machine. I can run future authorized tests/benchmarks locally in this environment; no snapshot is required. This audit did not run them.
9. **Git/workflow:** Git is installed (2.54.0.1), but `D:\DEV\Nox` is not a Git repository as checked. Do not assume branches/commits are available. Use a separate working copy or patch bundle with before/after file hashes and a reviewed diff until repository metadata is intentionally established. Claude should modify only owned `art_v2.py`, `sprites.py`, `paint.py` and approved test/tool files. `constants.py`/`theme.py` need explicit coordination. Core owns C1–C4 and speech files; do not edit shared/Core files concurrently.
10. **Complete `paste_fx` and `trigger_alert` caller lists:** `paste_fx` writes: `widget.py:104` initialization, `actions.py:132` `on_pasted`; reads `paint.py:77-83`. Timeout write `widget.py:106`, runtime write `actions.py:133`, scheduler read `widget.py:585`. `trigger_alert` definition is `behaviour.py:237`; calls are `actions.py:172` (`_timer_done`), `actions.py:292` (`check_reminders`), `behaviour.py:268` (`preview("alert")`), and `shell.py:170` dedicated Alert menu. No other production calls found.

## 8. Rendering, tests and tooling recommendations

### Opacity and painter nesting

`paintEvent()` wraps the character in `p.save()`, `p.setOpacity(clamp(self.vis,...))`, then calls `draw_character()` (`paint.py:53-63`). `Sprites.draw()` saves painter state and, only if `alpha < 1`, calls `p.setOpacity(alpha)` (`sprites.py:36-45`). `QPainter.setOpacity` sets the painter opacity; it does not multiply by the inherited `vis`. Thus the identified smoke-fade bug is real for every `Sprites.draw(..., alpha<1)` inside the character group: the layer’s alpha replaces the parent `vis`. The multiplicative fix `p.setOpacity(p.opacity() * alpha)` is directionally correct for nested opacity, and should be tested with outer opacity 1, .5 and 0 and sprite alpha 1, .5 and 0. It may change current `vis < 1` appearance as intended; at `vis=1`, it should remain pixel-identical.

### Alpha/crossfade change required

Before P1/P3, replace the unsupported crossfade explanation with an explicitly chosen compositing model. Test over a transparent and opaque background using representative sprite alpha (including partially transparent eye/mouth pixels), verify premultiplied color/coverage and prevent a mid-fade pop. A robust approach is to create a single crossfaded premultiplied image/layer or use a compositing mode with mathematically demonstrated output, rather than relying on sequential source-over opacity guesses. Include transition interruption/re-target tests at 25%, 50%, 75% and repeated semantic changes.

### Golden and FakeNox design

- Pin test machine/Qt/PyQt/QtSvg version and DPR. Control clocks, random selection, all flags and `QImage.Format`; store fixture metadata.
- Golden images should only cover deterministic frames and use exact same runtime build. Compare a selected set across six themes and a few opacity/event states; pair them with numeric/unit invariants rather than hundreds of images.
- Keep FakeNox for isolated helper/draw tests. Add an offscreen actual widget or common renderer-target test for full `paintEvent` transforms, visibility opacity, overlay order and exception containment.
- Capture baseline before source edits, but the `Sprites.draw` multiplicative opacity correction is an intentional difference at `vis < 1`; mark the exact expected-change fixture separately. Do not apply a blanket tolerance that hides unrelated changes.
- If QSvg output differs across environments, run deterministic goldens only on the pinned local environment and use structure/pixel-region invariants in portable tests.

### Benchmark

Keep `tools/paint_bench.py` as an optional manual tool. Measure both `draw_character()` micro-cost and full offscreen frame rendering after warmup, reporting median and p95 (plus mean only for comparability). Count extra `drawPixmap` calls per frame and compare idle, transition and ERROR frames. Real display refresh and platform compositor behavior require a separate manual QA check; offscreen timings cannot establish 60 fps on the desktop.

## 9. Minimal safe sequence and required gates

### Phase 0 — Core lifecycle and contracts (blocker before effects)

1. Approve only the minimal presentation hooks and event semantics; do not freeze Appendix A.
2. Implement/test tokenized speech cancellation and stale callback protection in Core (`conversation.py`, `listening.py`, `speech.py`). Resolve platform stop behavior and recorder failure order.
3. Decide action failure classification for `Reply` and asynchronous operations; wire ERROR once only after that decision.
4. Establish deterministic offscreen render and benchmark harness baseline with no source changes; pin environment and capture selected frames.

**Gate:** barge-in lifecycle tests pass, and untouched renderer baseline is reproducible. No visual effects are wired before this gate.

### Phase 1 — Presentation scaffold and opacity

Claude changes `sprites.py` and `paint.py` only after Core contract approval. Implement opacity multiplication and render-state helper without visible crossfade/effects. Do not catch only `_fx_step()` and call the system safe; test actual draw helper exception strategy.

**Gate:** `vis` nested-opacity tests pass; stable baseline unchanged at opacity 1; only the documented multiplicative difference occurs below 1.

### Phase 2 — Transitions

Correct crossfade compositing, re-targeting, and painter state. Add ears/arms/panel transition code and eye/mouth semantic crossfades only after mathematical and pixel tests.

**Gate:** coverage/color continuity and no rapid retarget pop within the agreed bound; settled output matches approved baseline.

### Phase 3 — ERROR/INTERRUPTED assets and behavior

Add `eye_worried` in `art_v2.py`; then visual overlays in `paint.py`. Keep shared Alert timing unchanged. Do not wire Core failures until failure classes and behavior are approved.

**Gate:** theme matrix, timing snapshots, callback/kill-switch paths and performance budget pass.

### Phase 4 — Coordinated Core preview/behavior wiring

Core adds preview branches before PREVIEWS entries, `desired_interval()` hook, error call sites and interruption trigger with token lifecycle. Constants are changed only after the branch exists and owners coordinate.

**Gate:** tray previews function without unknown state; user interaction, sleep, speech, listening, dance and interruption coexistence matrix passes; legacy Alert/timer/reminder behavior stays unchanged.

## 10. Required changes to Claude’s plan before authorization

1. Correct the crossfade opacity/coverage math and remove “no brightness dip” until measured with source-over and transparent sprite pixels.
2. Replace the accepted rapid-retarget pop limitation with either a no-pop transition design or an explicit product decision with focused tests.
3. Expand the exception strategy beyond `_fx_step()` and define safe painter restoration/full-frame fallback for errors in draw helpers.
4. Treat FakeNox as a unit/draw harness, not a complete `paintEvent` renderer; add offscreen real-widget/full-frame coverage.
5. Separate interrupt alert duration/presentation from default `trigger_alert()` so timer/reminder/preview behavior remains unchanged.
6. Make speech token/cancellation fixes a prerequisite owned by Core; do not invoke interrupt hook until stale audio and stale callback races are covered.
7. Replace the full Appendix A stability request with a small agreed hook contract and reviewed list of presentation reads.
8. Pin deterministic test environment and refine benchmark claims to separate microbenchmark from full-frame/perceived performance.

## 11. Final recommendation

**Do not grant Character Track A implementation authorization yet.** The plan can proceed after the high-severity lifecycle and compositing blockers are corrected, the fallback and test scope are precise, and Core approves the minimal hook contract. Ownership boundaries remain clear: Claude may own `art_svg.py`, `art_v2.py`, `sprites.py`, `paint.py`; Core owns speech and behavior lifecycle; `constants.py`/`theme.py` remain coordinated shared files. No Character API or Nox Prime integration is implicated.

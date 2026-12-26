# API conformance checklist — Nox Character API 1.1 / Nox Prime 0.3

Use: the API owner implements the contract; then runs
`python harness/conformance/check_api_symbols.py --path <official repo root> --zip releases/nox-prime-0.3.zip --zip releases/nox-prime-0.1.zip`
(structural IDs `SY/EF/CM/PV`) and `python -m unittest discover -s harness/tests` (behavioural IDs) against the **official** module
(edit only `harness/api_binding.py` if the event field names differ). A PASS on the harness **mock** proves nothing about the official API.

**Source:** `1.0` = official 1.0 document · `1.1` = approved at review · `AM-x` = amendment x · `PKG` = package convention · `ASSUMED` = defined by no document · `OPEN` = owner decision.
**Owner:** `API` = official API implementation · `PKG` = Nox Prime · `HOST` = host adapter in Nox core.
**Status:** `mock-pass` = passes against the harness mock only · `needs-official` = cannot be settled without the official module/validator · `package-only` = true regardless of the API module.

## A. Module and symbols (`noxapp.character_api`)
| ID | Requirement | Source | Owner | Status | Check |
|---|---|---|---|---|---|
| SY-01 | module `noxapp.character_api` is importable | 1.0 | API | needs-official | `check_api_symbols` |
| SY-02 | `CHARACTER_API_VERSION` is a `"major.minor"` string; major `1` (value `"1.1"` once 1.1 is implemented) | 1.0 | API | needs-official | `check_api_symbols` |
| SY-03 | `AnimationPriority` with `IDLE < STATE < EXPRESSION < USER_EVENT < SYSTEM_EVENT`, int-convertible | 1.0 (order) / ASSUMED (IntEnum) | API | needs-official | `check_api_symbols` |
| SY-04 | `CharacterEvent` exists | 1.0 | API | needs-official | `check_api_symbols` |
| SY-05 | `Character` exists with class attribute `api_version: str` (package declares `"1.1"`) | 1.0 | API/PKG | needs-official | `check_api_symbols`, `Compatibility.test_api_version_declared` |
| SY-06 | `CharacterHost` exposes exactly `request_repaint()`, `schedule_callback(delay_ms, callback)`, `cancel_callback(handle)` | 1.0 | API/HOST | needs-official | `check_api_symbols` |
| SY-07 | `CompletionReason(IntEnum)`: `COMPLETED=0 INTERRUPTED=1 CANCELLED=2 SHUTDOWN=3` | 1.1 | API | needs-official | `check_api_symbols` |

## B. `CharacterEvent` fields
| ID | Field and meaning / default | Source | Owner | Package reads | Status |
|---|---|---|---|---|---|
| EF-01 | `name: str`, required | 1.0 content / ASSUMED identifier | API | `name` | needs-official |
| EF-02 | `priority: AnimationPriority`; package falls back to `USER_EVENT` if absent | ASSUMED identifier & default | API | `priority` | needs-official |
| EF-03 | transition duration, ms; package falls back to 160 | ASSUMED identifier & default | API | `transition_ms`, `transition`, `transition_duration_ms` | needs-official |
| EF-04 | `loop: Optional[bool]`, `None` = package-defined | 1.0 (semantics) / ASSUMED identifier | API | `loop` | needs-official |
| EF-05 | one-shot flag (`one_shot=False` with `loop=None` ⇒ loop) | 1.0 content / ASSUMED identifier & this reading | API | `one_shot`, `oneshot` | needs-official |
| EF-06 | `on_complete: Optional[Callable[[], None]]` | 1.0 content / ASSUMED identifier | API | `on_complete`, `completion_callback`, `callback`, `on_done` | needs-official |
| EF-07 | `on_end: Optional[Callable[[CompletionReason], None]]`, default `None` | 1.1 | API | `on_end` | needs-official |
| EF-08 | events are only **read** by the package (never mutated, never stored beyond callbacks) | PKG | PKG | — | package-only |

## C. `Character` methods (names, parameters, defaults, base-class defaults)
| ID | Signature | Return | Source | Owner | Base-class default (1.1) | Status |
|---|---|---|---|---|---|---|
| CM-01 | `attach(host, viewport_size)` | — | 1.0 | API(abstract)/PKG | abstract | mock-pass |
| CM-02 | `play(event)` | `bool` | 1.0 | PKG | abstract | mock-pass |
| CM-03 | `set_expression(name, transition_ms=160)` | `bool` | 1.0 | PKG | abstract | mock-pass |
| CM-04 | `set_state(name)` | `bool` | 1.0 | PKG | abstract | mock-pass |
| CM-05 | `tick(monotonic_seconds)` | — | 1.0 | PKG | abstract | mock-pass |
| CM-06 | `paint(painter, viewport, monotonic_seconds)` | — | 1.0 | PKG | abstract | mock-pass |
| CM-07 | `shutdown()` idempotent | — | 1.0 | PKG | abstract | mock-pass |
| CM-08 | `cancel(name=None, priority=None, transition_ms=None)` | `bool` | 1.1 | PKG | returns `False` | needs-official |
| CM-09 | `set_speech_level(level)` | `None` | 1.1 | PKG | no-op | needs-official |
| CM-10 | `capabilities()` | `frozenset[str]` | 1.1 | PKG | `frozenset()` | needs-official |
| CM-11 | `set_motion_budget(left, top, right, bottom)` | `None` | 1.1 (not implemented by PKG) | API default | no-op | needs-official |
| CM-12 | `motion_bounds(animation=None)` | `Optional[Margins]` | 1.1 AM-D (not implemented by PKG) | API default | `None` | needs-official |
| CM-13 | `set_velocity(vx, vy)` | `None` | 1.1 (not implemented by PKG) | API default | no-op | needs-official |
| CM-14 | `set_theme(theme)` | `bool` | 1.1 AM-H (not implemented by PKG) | API default | `False` | needs-official |
| CM-15 | `set_accessory(name)` | `bool` | 1.1 AM-H (not implemented by PKG) | API default | `False` | needs-official |
| CM-16 | `Character.__init__` takes no required arguments | — | ASSUMED | API | — | needs-official (every test depends on it) |
Check: `check_api_symbols` (CM-01…CM-15 and `CM-xxd` default probes).

## D. Callback behaviour (full text: API_NOTES §1.3)
| ID | Requirement | Source | Owner | Test (harness) | Status |
|---|---|---|---|---|---|
| CB-1 | endings queued at the instant they occur, state final | PKG (contract) | PKG | `CallbackContract.test_cb2_cb4_synchronous_and_state_already_final` | mock-pass |
| CB-2 | flushed synchronously before the outermost public call returns | PKG (contract) | PKG/HOST | `…test_cb2_cb4_…`, `…test_cb10_natural_end_delivered_at_end_of_the_completing_tick` | mock-pass |
| CB-3 | FIFO; `on_complete` then `on_end` | PKG (contract) | PKG | `…test_cb3_order_complete_before_end_and_fifo_across_events` | mock-pass |
| CB-4 | state final before callbacks run | PKG (contract) | PKG | `…test_cb2_cb4_synchronous_and_state_already_final` | mock-pass |
| CB-5 | re-entrant calls run immediately; endings appended to the outer flush; `shutdown()` in a callback delivers everything queued | PKG (contract) | PKG | `…test_cb5_reentrant_calls_run_immediately_and_endings_queue_fifo`, `…test_cb5_shutdown_inside_a_callback_still_delivers_everything_queued` | mock-pass |
| CB-6 | each callback at most once | 1.0 ("report completion once") | PKG | `…test_cb6_exactly_once_per_callback`, `PriorityAndCompletion.test_on_complete_exact_1_0_behaviour` | mock-pass |
| CB-7 | exceptions logged and contained; one failing callback never blocks another | PKG (contract) | PKG | `…test_cb7_exception_in_one_callback_does_not_block_the_rest`, `PriorityAndCompletion.test_callback_isolation_and_reentrancy` | mock-pass |
| CB-8 | no callbacks for rejected/unknown `play`, release requests, states, expressions | PKG (contract) | PKG | `…test_cb8_no_callbacks_for_requests_that_never_start` | mock-pass |
| CB-9 | nothing delivered after shutdown that was not queued before | PKG (contract) | PKG | `…test_cb9_nothing_is_delivered_after_shutdown` | mock-pass |
| CB-10 | `on_complete()` takes no arguments; `on_end(reason)` one `CompletionReason` | 1.0 (no-arg) / 1.1 | PKG | `PriorityAndCompletion.test_on_complete_exact_1_0_behaviour`, `PriorityAndCompletion.test_on_end_reasons_each_once` | needs-official (EF-06/07, SY-07) |
| CB-11 | **D1:** `on_complete` for `CANCELLED`/`SHUTDOWN` | **OPEN** | **API owner** | `OnCompletePolicyD1.test_default_is_option_a_every_ending_reports_on_complete`, `OnCompletePolicyD1.test_option_b_1_0_endings_only_keeps_on_end_for_everything` | open decision |
| CB-12 | callbacks on the GUI thread only | 1.0 | HOST | — | needs-official (U6) |
| CB-13 | `on_complete` for natural end / interruption unchanged from 1.0 (once, no args, same timing) | 1.0 / AM-A | PKG | `OnCompletePolicyD1.test_unchanged_1_0_endings_fire_under_both_options` | mock-pass |

## E. Priority, interruption, states
| ID | Requirement | Source | Owner | Test | Status |
|---|---|---|---|---|---|
| PR-1 | order `IDLE < STATE < EXPRESSION < USER_EVENT < SYSTEM_EVENT` | 1.0 | API | `check_api_symbols` SY-03 | needs-official |
| PR-2 | lower-priority `play()` never replaces an active event; returns `False`; no callbacks | 1.0 (rule) / ASSUMED (`False`) | PKG | `PriorityAndCompletion.test_priority_rules` | mock-pass |
| PR-3 | same-or-higher priority interrupts; old event fades over the new `transition_ms`; reports once | 1.0 | PKG | `PriorityAndCompletion.test_priority_rules`, `Cancel.test_fade_out_is_gradual_then_gone` | mock-pass |
| PR-4 | unknown/unsupported names return `False`, never raise | 1.0 | PKG | `PriorityAndCompletion.test_unsupported_names` | mock-pass |
| PR-5 | `set_state` never cancels/shortens an event `>= STATE`; `IDLE` events yield (`INTERRUPTED`) | 1.1 | PKG | `States.test_state_change_keeps_events_at_or_above_state_priority`, `States.test_state_change_fades_idle_priority_events` | mock-pass |
| PR-6 | loop events end only by cancel/interrupt; one-shots complete once | 1.0 | PKG | `PriorityAndCompletion.test_completion_once_and_loop` | mock-pass |
| ST-1 | 7 states supported, case-insensitive, unknown → `False` | 1.1 | PKG | `States.test_all_states_and_case`, `States.test_arrives_at_target` | mock-pass |
| ST-2 | all 42 ordered transitions continuous (no pops) | 1.1 | PKG | `States.test_all_42_transitions_are_continuous` | mock-pass |
| ST-3 | sleep enter sequence; wake-up ≥ 250 ms to 95 % open; retarget during wake does not restart | 1.1 | PKG | `States.test_sleep_enter_sequence`, `…test_wake_up_never_snaps_eyes_open`, `…test_retarget_during_wake_does_not_restart_it`, `…test_sleep_to_sleep_and_quick_back` | mock-pass |
| ST-4 | expression overrides face, not pose; `auto` releases | 1.1 | PKG | `States.test_expression_overrides_face_not_pose`, `States.test_expression_transition_is_gradual` | mock-pass |

## F. Cancel, release, urgent transition
| ID | Requirement | Source | Owner | Test | Status |
|---|---|---|---|---|---|
| CN-1 | `cancel` returns `True` iff matched and authorised; otherwise `False`, idempotent | 1.1 | PKG | `Cancel.test_semantics` | mock-pass |
| CN-2 | `priority=None` = owner convention, not identity check | AM-B | PKG | `Cancel.test_owner_convention_is_not_identity_check` | mock-pass |
| CN-3 | fade over `transition_ms` (default event's own); `0` = hard cut | 1.1 | PKG | `Cancel.test_fade_out_is_gradual_then_gone`, `Cancel.test_zero_transition_cuts_immediately` | mock-pass |
| CN-4 | one-shots cancellable early | 1.1 | PKG | `Cancel.test_cancel_one_shot_early` | mock-pass |
| CN-5 | urgent protocol `cancel(None, SYSTEM_EVENT, 0)` then `set_state` | AM-C | PKG/HOST | `Cancel.test_urgent_host_transition` | mock-pass |
| CN-6 | refused cancel (priority/name) leaves the fading event untouched | PKG (contract §1.1) | PKG | `IdleRelease.test_refused_cancel_never_touches_a_fading_event` | mock-pass |
| CN-7 | `play("idle")` release request: table in API_NOTES §1.1 (`True` when nothing active) | PKG | PKG | `IdleRelease.test_return_value_table`, `…test_same_effect_and_reasons`, `…test_zero_ms_release_with_nothing_active_still_drops_a_fading_event` | mock-pass |
| CN-8 | `x.release_via_idle` advertised | PKG | PKG | `IdleRelease.test_capability_is_advertised_as_package_private` | mock-pass |

## G. Speech
| ID | Requirement | Source | Owner | Test | Status |
|---|---|---|---|---|---|
| SP-1 | level clamped 0–1; NaN/inf/garbage → 0 | 1.1 | PKG | `Speech.test_input_sanitised` | mock-pass |
| SP-2 | attack 40 ms / release 90 ms smoothing | 1.1 | PKG | `Speech.test_level_drives_mouth_with_attack_and_release` | mock-pass |
| SP-3 | only moves mouth in `talking`; closes when leaving | 1.1 | PKG | `Speech.test_only_moves_mouth_in_talking`, `Speech.test_mouth_closes_when_leaving_talking` | mock-pass |
| SP-4 | stale > 250 ms → closes | 1.1 | PKG | `Speech.test_staleness_decays_to_zero` | mock-pass |
| SP-5 | procedural fallback (no input / `None` / stale at entry) | 1.1 + PKG clarification | PKG | `Speech.test_procedural_fallback_and_return_to_it`, `Speech.test_entering_talking_with_stale_level_uses_fallback` | mock-pass |
| SP-6 | speech owns mouth-open | 1.1 | PKG | `Speech.test_speech_owns_mouth_open` | mock-pass |
| SP-7 | call before first tick stamped on that tick | PKG | PKG | `Speech.test_level_before_first_tick` | mock-pass |
| SP-8 | host feeds numeric envelope only (no audio objects) | 1.1 | HOST | — | needs-official (adapter) |

## H. Capabilities
| ID | Requirement | Source | Owner | Test | Status |
|---|---|---|---|---|---|
| CP-1 | `capabilities()` is a `frozenset[str]` of `[a-z0-9_.]` IDs; reports only what is fully implemented | AM-E | PKG | `Compatibility.test_capabilities` | mock-pass |
| CP-2 | 0.3 reports exactly `event.cancel, event.on_end, speech.level, state.*(7), x.release_via_idle` | AM-E | PKG | `Compatibility.test_capabilities` | mock-pass |
| CP-3 | official document lists the standard IDs (API_NOTES §5 proposed text) | AM-E | **API** | — | needs-official |
| CP-4 | theme/accessory/motion IDs **not** reported; methods inert | AM-F, AM-H | PKG | `Compatibility.test_unimplemented_extension_points_stay_inert` | needs-official (base defaults) |

## I. Lifecycle, rendering, coordinates
| ID | Requirement | Source | Owner | Test | Status |
|---|---|---|---|---|---|
| LC-1 | `shutdown()` idempotent; after it every method no-ops / `False`; resources released | 1.0 | PKG | `Lifecycle.test_shutdown_idempotent_and_clean`, `Lifecycle.test_shutdown_before_attach_and_double_attach` | mock-pass |
| LC-2 | no threads/timers/I-O; bounded caches | 1.0 | PKG | `Lifecycle.test_bounded_caches_long_run_all_states` + static audit | package-only |
| LC-3 | robust to clock oddities; deterministic | PKG | PKG | `Lifecycle.test_time_jump_and_zero_dt_no_nan`, `Lifecycle.test_deterministic` | package-only |
| CD-1 | logical 200×210; uniform scale; bottom-anchored; clipped; painter state restored; DPR-independent | 1.1 | PKG/HOST | `Lifecycle.test_paint_sizes_and_dpr`, `Lifecycle.test_painter_state_restored_in_every_state` | package-only (host viewport: needs-official) |
| CD-2 | T0 default budget; T1/T2 experimental | AM-F | HOST | — | needs-official (real widget) |

## J. Package format and compatibility
| ID | Requirement | Source | Owner | Evidence | Status |
|---|---|---|---|---|---|
| CO-1 | single module; layout `character.json` + `character.py` + declared assets; manifest fields unchanged; `version`/`api_version` are `major.minor` | 1.0 / AM-G | PKG | `check_package.py` (local approximation) | mock-pass (not the official validator) |
| CO-2 | package imports and runs without 1.1 symbols (`CompletionReason` fallback) | PKG | PKG | `Lifecycle.test_import_without_api_11_completion_reason` (stub, **not** a real 1.0 host) | stub-pass only |
| CO-3 | 0.1 and 0.2 byte-identical to delivery | PKG | PKG | `sha256sum -c releases/CHECKSUMS.sha256` | verified |
| CO-4 | 0.3 renders pixel-identical to 0.2 (no visual change) | PKG | PKG | harness render comparison (CONFORMANCE_REPORT §6) | verified |
| PV-01 | `noxapp.character_package.validate_package(path, check_dependencies=True)` exists | 1.0 | API | `check_api_symbols` | needs-official |
| PV-02 | validator **accepts** `nox-prime-0.1.zip` (`api_version "1.0"`) | — | API | run validator | **UNVERIFIED** |
| PV-03 | validator **accepts** `nox-prime-0.3.zip` (`api_version "1.1"`) when the host is 1.0 **and** when it is 1.1 | 1.0 (major-only rule, never exercised) | API | run validator | **UNVERIFIED (U1)** |
| PV-04 | validator **rejects** an otherwise identical package with `api_version "2.0"` | 1.0 | API | run validator on a modified manifest | **UNVERIFIED** |
| PV-05 | validator reports no error for `assets/preview.png` and no import of `character.py` during validation | 1.0 | API | run validator | **UNVERIFIED** |

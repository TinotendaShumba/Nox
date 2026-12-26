# Conformance report — Nox Prime 0.3 (API-conformance release)

Scope: the review of Milestone 2 asked for API conformance, **not** more animation. No movement, stunts, particles or visual features were added; the
official Nox API implementation was not touched. `nox-prime-0.1.zip` and `nox-prime-0.2.zip` are byte-identical to their deliveries (SHA-256 in
`releases/CHECKSUMS.sha256`, re-verified: `sha256sum -c` → OK for both). The corrected package is a **new version, 0.3**
(`version` must be `major.minor` per the package spec, so `0.2.1` was not an option).

## 1. Issues corrected

### 1a. Raised in the review
| # | Review item | Resolution | Where |
|---|---|---|---|
| 1 | Callback-timing contradiction (§1.3 "queued and flushed after the current call" vs §1.4 "delivered before `cancel()` returns") | One contract, rules **CB-1…CB-11**: queued at the instant of the ending; flushed synchronously on the caller's thread **before the outermost public call returns**; FIFO; `on_complete` then `on_end`; state already final; re-entrant calls run immediately and return normal values, their endings are appended to the same queue and delivered by the outer flush; exceptions contained. | API_NOTES §1.3; checklist CB-* |
| 2 | `play("idle")` "exact alias" of `cancel()` but different return value | Not an alias. Final contract is a **release request**: shares `cancel()`'s code path; differs only in returning `True` when nothing is active; refused → `False`; its own callbacks never fire. Also stated plainly that "idle as a release event" is a **package convention since 0.1, not an official 1.0 behaviour**; advertised as `x.release_via_idle`. Full return-value table. | API_NOTES §1.1; checklist CN-7/CN-8 |
| 3 | `on_complete` for CANCELLED/SHUTDOWN must be an explicit owner decision | **D1, OPEN.** Every ending classified as *unchanged 1.0* (completed, interrupted, IDLE event yielding), *new in 1.1* (cancel) or *not defined by 1.0* (shutdown). Options A/B with consequences; package default (A) isolated behind one constant `ON_COMPLETE_REASONS`; both options tested. | API_NOTES §1.3.1, §1.5; checklist CB-11/CB-13 |
| 4 | Verified vs assumed compatibility | Split into **V1–V5 (verified, and *against what*)** and **U1–U8 (assumed)**. "1.1 package works on a 1.0 host" is recorded as **NOT verified** (U1/PV-03); V1 only shows the package's own import behaviour against a harness stub. Fallback build `--api-version 1.0` provided as a script option, not shipped. | API_NOTES §8.2–8.3; checklist PV-* |
| 5 | Final API conformance checklist | `API_CONFORMANCE_CHECKLIST.md`: symbols, signatures, event fields, callback rules, priority rules, cancel/release, speech, capabilities, lifecycle, coordinates, package compatibility — each with ID, source, owner, status and the test that covers it (all 60 tests are cited; none dangling). Executable structural check: `harness/conformance/check_api_symbols.py`. | checklist |
| 7 | Keep 0.1 unchanged; preserve M2 as a separate version | Both frozen, checksummed; `build_package.py` now **refuses** to rebuild a frozen version. | releases/ |

### 1b. Defects found by this pass's own audit (reproduced against the frozen 0.2 source *before* fixing; the new tests fail on 0.2)
| # | Defect in 0.2 | Consequence | Fix in 0.3 | Test that fails on 0.2 |
|---|---|---|---|---|
| B1 | `shutdown()` called from inside a completion callback **dropped every callback still queued** (cleared `_done`) | an event's `on_complete`/`on_end(SHUTDOWN)` silently lost — breaks "exactly once" | `_done` is no longer cleared; the outer flush delivers everything | `CallbackContract.test_cb5_shutdown_inside_a_callback_still_delivers_everything_queued` |
| B2 | a **refused** `cancel(..., 0)` (insufficient priority / wrong name) still dropped the fading event | an unauthorised caller could cut another caller's fade | fading event is touched only when nothing is active | `IdleRelease.test_refused_cancel_never_touches_a_fading_event` |
| B3 | `play("idle", ms=0)` with nothing active did **not** drop a fading event, unlike `cancel(None, p, 0)` | urgent-cut behaviour depended on which spelling the host used | both share one path | `IdleRelease.test_zero_ms_release_with_nothing_active_still_drops_a_fading_event` |
| B4 | documentation said `play("idle")` was an "exact alias" and a "1.0 convention" | wrong on both counts (see 1a-2) | rewritten | — |
| B5 | tests built `CharacterEvent` with **positional** arguments | would break if the official field order differs | all events built through `harness/api_binding.py` with keywords; field names mapped in one place | — |
Also: 0.2's capability set lacked `x.release_via_idle` (new in 0.3; `Compatibility.test_capabilities` fails on 0.2). The earlier **Milestone 2 report is left unchanged** as the historical record; where it conflicts with the documents here (e.g. "idle … alias", 43 tests), these documents win.

### 1c. Unchanged by design
Pixel-identical rendering: 0.2 and 0.3 produce the same image for all 7 states (150 deterministic ticks, speech-driven for `talking`) plus an expression+event frame:
`8d70fbd1e7f7, 00a6553602cf, 5a753af5438a, 123a6d7d07a7, e48f84439275, 7506a050eb1f, fe16835c8c98, d26c91ab64b9` (SHA-256 prefixes, identical for both versions).
No code on the render path was touched; performance was not re-measured for 0.3 (the M2 figures stand).

## 2. Assumptions that remain (nothing here is resolved by this release)
| ID | Assumption / open item | Needs |
|---|---|---|
| **D1** | whether `on_complete` fires for `CANCELLED`/`SHUTDOWN` | **API owner decision** |
| **U1** | a 1.1 package (`api_version "1.1"`) is accepted by a 1.0 host's validator | official `validate_package`, host 1.0 |
| U2 | the official validator accepts 0.1 and 0.3 at all (manifest, assets, entry point) | official `validate_package` |
| U3 | `CharacterEvent` field names, defaults, order (package reads aliases defensively; harness binds in `api_binding.py`) | official `character_api` |
| U4 | `AnimationPriority` is int-convertible with the documented order | official `character_api` |
| U5 | `Character.__init__` needs no arguments; a 1.0 base tolerates extra public methods | official `character_api` |
| U6 | all callbacks and `tick`/`paint` run on the GUI thread | official adapter |
| U7 | `CompletionReason`, `on_end`, base-class defaults exist as in §1.3.1 / checklist CM-08…15 | official `character_api` |
| U8 | behaviour in the real Nox widget (DPI changes, hit-testing, T0 viewport) | real widget |
Also still true: performance numbers are from a software rasteriser on this machine; `play("sleep")` is `False` (state-only; Integration Guide row needs the correction);
T1/T2 are experimental; themes/accessories/motion are not implemented.

## 3. Test results (harness, mock API, offscreen Qt)
* `python -m unittest discover -s tests`: **60 tests — OK** (43 from M2 + 17 new).
* Same suite pointed at the frozen 0.2 source (`NOX_PKG_DIR=releases/src-0.2`): **5 failures, 2 errors**, all in new or updated tests (4 new + `test_capabilities`, and 2 errors because 0.2 has no D1 constant) — proving they detect B1–B3, the missing capability and the missing D1 constant.
* `check_api_symbols.py` against the mock: 39 PASS, 1 WARN (`PV-01`: the official validator is not available here), 0 FAIL. **This proves the checker works, nothing more.**
* `check_package.py` (local approximation of the spec rules + static source audit) on 0.3: PASS; 3 files, 90.9 KB.
* `demo.py --selftest`: PASS.

## 4. Which tests still require the official API implementation
Classification is computed from the test sources (`python conformance/classify_tests.py`): **29 package-only, 31 need official-API information.**
Tag counts (a test can carry several): EVENT_FIELDS 27, COMPLETION_REASON 16, PRIORITY_ENUM 28, BASE_DEFAULTS 1, HOST_1_0_STUB 1.
*Package-only* tests do not depend on the API module's shape but are still re-run against the official module as regression. Every test additionally assumes U5.
Beyond the unit tests, these **cannot be run at all yet** and are listed as UNVERIFIED: PV-02 (validator accepts 0.1), PV-03 (accepts 0.3 on a 1.0 and a 1.1 host), PV-04 (rejects major 2),
PV-05 (no import of `character.py`, `preview.png` accepted), SY-01…SY-07/EF-01…EF-09/CM-01…CM-16 against the real module, CB-12 and SP-8 (adapter behaviour), CD-2 (real widget).

| Test class | Test | Needs from the official API |
|---|---|---|
| CallbackContract | `test_cb10_natural_end_delivered_at_end_of_the_completing_tick` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| CallbackContract | `test_cb2_cb4_synchronous_and_state_already_final` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| CallbackContract | `test_cb3_order_complete_before_end_and_fifo_across_events` | EVENT_FIELDS, PRIORITY_ENUM |
| CallbackContract | `test_cb5_reentrant_calls_run_immediately_and_endings_queue_fifo` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| CallbackContract | `test_cb5_shutdown_inside_a_callback_still_delivers_everything_queued` | EVENT_FIELDS, PRIORITY_ENUM |
| CallbackContract | `test_cb6_exactly_once_per_callback` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| CallbackContract | `test_cb7_exception_in_one_callback_does_not_block_the_rest` | EVENT_FIELDS, PRIORITY_ENUM |
| CallbackContract | `test_cb8_no_callbacks_for_requests_that_never_start` | EVENT_FIELDS, PRIORITY_ENUM |
| CallbackContract | `test_cb9_nothing_is_delivered_after_shutdown` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| Cancel | `test_cancel_one_shot_early` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| Cancel | `test_fade_out_is_gradual_then_gone` | — (package-only) |
| Cancel | `test_owner_convention_is_not_identity_check` | PRIORITY_ENUM |
| Cancel | `test_semantics` | COMPLETION_REASON, PRIORITY_ENUM |
| Cancel | `test_urgent_host_transition` | EVENT_FIELDS, PRIORITY_ENUM |
| Cancel | `test_zero_transition_cuts_immediately` | — (package-only) |
| Compatibility | `test_api_version_declared` | — (package-only) |
| Compatibility | `test_capabilities` | — (package-only) |
| Compatibility | `test_unimplemented_extension_points_stay_inert` | BASE_DEFAULTS |
| IdleRelease | `test_capability_is_advertised_as_package_private` | — (package-only) |
| IdleRelease | `test_refused_cancel_never_touches_a_fading_event` | EVENT_FIELDS, PRIORITY_ENUM |
| IdleRelease | `test_return_value_table` | EVENT_FIELDS, PRIORITY_ENUM |
| IdleRelease | `test_same_effect_and_reasons` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| IdleRelease | `test_zero_ms_release_with_nothing_active_still_drops_a_fading_event` | EVENT_FIELDS, PRIORITY_ENUM |
| Lifecycle | `test_bounded_caches_long_run_all_states` | — (package-only) |
| Lifecycle | `test_deterministic` | — (package-only) |
| Lifecycle | `test_import_without_api_11_completion_reason` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM, HOST_1_0_STUB |
| Lifecycle | `test_paint_sizes_and_dpr` | — (package-only) |
| Lifecycle | `test_painter_state_restored_in_every_state` | — (package-only) |
| Lifecycle | `test_shutdown_before_attach_and_double_attach` | — (package-only) |
| Lifecycle | `test_shutdown_idempotent_and_clean` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| Lifecycle | `test_time_jump_and_zero_dt_no_nan` | — (package-only) |
| OnCompletePolicyD1 | `test_default_is_option_a_every_ending_reports_on_complete` | — (package-only) |
| OnCompletePolicyD1 | `test_option_b_1_0_endings_only_keeps_on_end_for_everything` | COMPLETION_REASON |
| OnCompletePolicyD1 | `test_unchanged_1_0_endings_fire_under_both_options` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| PriorityAndCompletion | `test_callback_isolation_and_reentrancy` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| PriorityAndCompletion | `test_completion_once_and_loop` | EVENT_FIELDS, PRIORITY_ENUM |
| PriorityAndCompletion | `test_on_complete_exact_1_0_behaviour` | EVENT_FIELDS, PRIORITY_ENUM |
| PriorityAndCompletion | `test_on_end_reasons_each_once` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| PriorityAndCompletion | `test_priority_rules` | EVENT_FIELDS, PRIORITY_ENUM |
| PriorityAndCompletion | `test_unsupported_names` | EVENT_FIELDS |
| Speech | `test_entering_talking_with_stale_level_uses_fallback` | — (package-only) |
| Speech | `test_input_sanitised` | — (package-only) |
| Speech | `test_level_before_first_tick` | — (package-only) |
| Speech | `test_level_drives_mouth_with_attack_and_release` | — (package-only) |
| Speech | `test_mouth_closes_when_leaving_talking` | — (package-only) |
| Speech | `test_only_moves_mouth_in_talking` | — (package-only) |
| Speech | `test_procedural_fallback_and_return_to_it` | — (package-only) |
| Speech | `test_speech_owns_mouth_open` | EVENT_FIELDS, PRIORITY_ENUM |
| Speech | `test_staleness_decays_to_zero` | — (package-only) |
| States | `test_all_42_transitions_are_continuous` | — (package-only) |
| States | `test_all_states_and_case` | — (package-only) |
| States | `test_arrives_at_target` | — (package-only) |
| States | `test_expression_overrides_face_not_pose` | — (package-only) |
| States | `test_expression_transition_is_gradual` | — (package-only) |
| States | `test_retarget_during_wake_does_not_restart_it` | — (package-only) |
| States | `test_sleep_enter_sequence` | — (package-only) |
| States | `test_sleep_to_sleep_and_quick_back` | — (package-only) |
| States | `test_state_change_fades_idle_priority_events` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| States | `test_state_change_keeps_events_at_or_above_state_priority` | EVENT_FIELDS, COMPLETION_REASON, PRIORITY_ENUM |
| States | `test_wake_up_never_snaps_eyes_open` | — (package-only) |

## 5. To close this out once the official API exists
1. Implement `CompletionReason`, `on_end`, the base-class defaults; decide **D1** (if B: set `ON_COMPLETE_REASONS = frozenset({COMPLETED, INTERRUPTED})`).
2. Edit `harness/api_binding.py` if event field names differ; put the official module on the path (replace `harness/noxapp/character_api.py`).
3. `python harness/conformance/check_api_symbols.py --path <repo> --zip releases/nox-prime-0.1.zip --zip releases/nox-prime-0.3.zip` and read the validator output for PV-02…PV-05.
4. `python -m unittest discover -s harness/tests`; investigate every failure in the "needs official" rows first.
5. If U1 fails: `python harness/build_package.py --api-version 1.0` (same code, manifest declares 1.0).

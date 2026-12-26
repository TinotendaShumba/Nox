# Stage 5.2-I Correction Pass Report

**Status:** correction implementation completed for independent review; Stage 5.2-I is not accepted.

## Scope

Corrected the six independent review findings within Stage 5.2-I dispatch infrastructure. Production remains `BOOTSTRAP_EMPTY`, with a frozen empty production handler registry, no production task submissions, and no production action migration. Gate 1, Gate 2, Gate 3, speech, Character and other action families remain untouched.

The requested `review/STAGE_5_2_I_ARCHITECTURE_PLAN.md` was not present in the workspace. The available Stage 5.2-I implementation plan, accepted Gate contract, boundary reconciliation and previous review bundle/note were inspected. The accepted Gate contract itself was not edited.

## Finding-to-fix mapping

| Finding | Correction | Regression evidence |
|---|---|---|
| 1. In-flight admission/shutdown race | `DispatchCoordinator` reserves admission under its condition before calling `SourceAuthority`; the lock is released during authority calls. Queue capacity counts queued plus reserved slots. Drain waits for reservations to settle. Rejected lease release occurs before reservation settlement or transfers to an explicit cleanup record; if that record cannot be inserted, the reservation retains the exact lease and remains unresolved. | `test_shutdown_waits_for_inflight_admission_and_unresolved_candidate_lease`, `test_concurrent_admission_and_shutdown_settle_reservation_once`, and `test_shutdown_wins_before_admission_reservation_without_lease_work`. The first holds lease acquisition, requests drain, blocks candidate release, checks logger/owner retention, then releases cleanup and verifies completion. Settlement is asserted exactly once. |
| 2. Constructor rollback released ownership after logger-close failure | Constructor rollback now requires dispatcher shutdown confirmation, then positive `logger.closed`, before attempting audit ownership release. Failed or uncertain rollback retains the partially built runtime and dependency references in an explicit `FAILED_DRAINING` unresolved registry; cleanup is not reported as successful. | `test_constructor_logger_close_failure_retains_unresolved_runtime_and_owner` injects logger close failure, asserts owner release was not called, verifies retained references and unresolved state, then cleans test-owned resources. `test_constructor_without_dispatcher_closes_logger_then_releases_owner` covers the no-dispatcher case. |
| 3. Lease retries depended on task records | `_LeaseCleanupRecord` holds the exact lease and bounded retry count independently of `_TaskRecord`. Total release attempts are capped at two. Unresolved records stop the worker instead of spinning; cleanup never re-executes a handler. If ledger insertion fails, the admission reservation itself retains the lease and is processed as a bounded cleanup record. | `test_task_accounting_failure_and_lease_release_failure_are_bounded` injects task-record insertion failure and a lease that fails release twice; it asserts two attempts, no handler entry, unresolved lease and retained resources. `test_lease_ledger_insertion_failure_keeps_reservation_until_retry_succeeds` checks recovery from failed ledger insertion without losing the reservation. Existing task-release retry test confirms no handler replay. |
| 4. Startup abandonment skipped dispatcher shutdown | A worker that observes abandonment still exits without dispatcher, logger or task-queue access. After queued `QThread.finished` delivery and successful `wait(0)`, the coordinator performs and verifies dispatcher shutdown before logger closure on this startup-abandoned path. Startup cannot have reached `ACCEPTING`, so no coordinator task/prompt dispatch was admitted. Shutdown failure leaves logger and audit ownership open. | `test_startup_abandonment_confirms_dispatcher_shutdown_before_logger_close`, `test_startup_abandonment_keeps_resources_if_dispatcher_shutdown_is_unconfirmed`, and existing `test_start_exception_without_proven_thread_termination_retains_resources`. `test_constructor_without_dispatcher_closes_logger_then_releases_owner` documents the no-dispatcher case. |
| 5. Capacity/admission test flake | The capacity test's handler no longer has a short internal timeout; a test-owned event releases it. Concurrent submitters use a barrier, all are joined with bounded deadlock guards, and completion is observed through queued task results before accounting is asserted. Startup-deadline test waits for actual coordinator closure instead of `isFinished()` plus one event pump. | `test_capacity_boundary_and_concurrent_admission` and `test_startup_deadline_is_original_deadline_not_fresh_wait`; the corrected full suite was then run five consecutive times, all clean (results below). |
| 6. Audit ownership release failure semantics | `AuditPathOwnership` tracks `OWNED`, `RELEASED`, `UNLOCK_UNCERTAIN`, and `CLOSE_UNCERTAIN`. On unlock error it retains the stream/path reference, stops claiming `owned`, retains same-process path exclusion, and does not close or issue a speculative second unlock. After a confirmed unlock, close errors retain the reference/local path entry and are retryable; successful release is confirmed by `stream.closed`. Runtime resource finalization verifies logger and owner terminal states before reporting closure. | `test_unlock_failure_retains_reference_and_local_exclusion_without_claiming_owned`, `test_stream_close_failure_is_uncertain_then_can_be_retried`, `test_unlock_and_close_failures_together_do_not_discard_references`, and `test_repeated_successful_release_is_idempotent`. Existing cross-process exclusion test remains; the close-failure test also demonstrates that after confirmed OS unlock, another process can acquire while local bookkeeping remains reserved. |

Key source locations: admission reservation and settlement are in `noxapp/permissions/qt_dispatch.py:72-83,160-169,231-322,385-495`; post-join shutdown/finalization are `qt_dispatch.py:514-587`. Audit ownership state and release are in `noxapp/permissions/runtime.py:24-174`; constructor rollback/reference retention is `runtime.py:200-289`.

## Test verification

Focused commands:

- `python -m unittest discover -s tests -p 'test_permission_qt_dispatch.py' -v` — **25 passed, 0 failed, 0 skipped**, 9.852 s, no warnings.
- `python -m unittest discover -s tests -p 'test_permission_runtime.py' -v` — **23 passed, 0 failed, 0 skipped**, 3.997 s, no warnings.

Five consecutive full runs after the final test synchronization correction:

| Run | Command | Passed | Failed | Skipped | Duration | Result |
|---:|---|---:|---:|---:|---:|---|
| 1 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 21.498 s | Clean |
| 2 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 20.219 s | Clean |
| 3 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 21.022 s | Clean |
| 4 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 21.588 s | Clean |
| 5 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 21.237 s | Clean |

Each full run emitted four existing `ResourceWarning` messages associated with unclosed reads in `noxapp/study.py` and `noxapp/usage_log.py`; these are unrelated and were not changed.

Earlier exploratory full-suite runs during this correction pass are also recorded rather than omitted:

| Run | Passed | Failed | Skipped | Duration | Result / failure |
|---|---:|---:|---:|---:|---|
| Preliminary 1 | 229 | 0 | 0 | 20.578 s | Clean |
| Preliminary 2 | 229 | 0 | 0 | 20.608 s | Clean |
| Preliminary 3 | 229 | 0 | 0 | 20.322 s | Clean |
| Preliminary 4 | 229 | 0 | 0 | 19.833 s | Clean |
| Preliminary 5 | 228 | 1 | 0 | 21.119 s | `test_startup_deadline_is_original_deadline_not_fresh_wait` checked `isFinished()` then pumped Qt once; corrected to wait for coordinator `closed` plus `worker_terminated`. |
| Diagnostic | 228 | 1 | 0 | 22.211 s | Existing `test_usage_log_empty_values_and_recent_item` saw a timestamp tie; two successive `usage_log.note()` calls left the earlier empty key as `max()`'s result. No unrelated source/test change was made. |

The preliminary startup failure and persistence timestamp tie are included as diagnostic transcripts. The final consecutive five runs listed above were performed after the startup-test correction and passed. Each full run had four existing resource warnings as noted above.

No project static-check configuration or established static-check command was found. No dependency was installed.

## Remaining limitations

- If the OS unlock call raises, its result may be ambiguous: the OS could have changed the lock before reporting failure. The implementation therefore reports `UNLOCK_UNCERTAIN`, retains references and same-process exclusion, and does **not** claim cross-process ownership remains held. It cannot safely retry an ambiguous unlock or close that handle.
- If unlock succeeds but stream close fails, the OS lock is already released; another process may acquire even though same-process bookkeeping is retained. This is accurately reported as uncertain and prevents a successful runtime-close result. No local Python bookkeeping can restore cross-process exclusion after that point.
- Persistent lease, dispatcher, logger or ownership cleanup failure remains unresolved/`FAILED_DRAINING`; there is no forced thread termination or generic recovery UI.
- The absent architecture-plan file remains a documentation-evidence gap for the independent reviewer.
- Stage 5.2-I is still not a system-wide permission boundary. No production action is protected by this worker scaffold.

## Exact scope confirmation

Changed implementation/tests: `noxapp/permissions/qt_dispatch.py`, `noxapp/permissions/runtime.py`, `tests/test_permission_qt_dispatch.py`, `tests/test_permission_runtime.py`.

Updated implementation note: `review/STAGE_5_2_I_IMPLEMENTATION_PLAN.md`.

No production handlers, action routes, configuration, user data, plugins, routines, chains, speech or Character files were modified. The accepted Gate 1-3 contract remains unchanged. No later stage was started.

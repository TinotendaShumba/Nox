# Nox Stage 5.2-I Final Acceptance Record

**Decision authority:** Shadow, independent reviewer  
**Disposition:** **PASS — Stage 5.2-I accepted**  
**Scope:** Dispatch infrastructure foundation only

## Acceptance decision and evidence precedence

Shadow independently reviewed the Stage 5.2-I correction bundle and issued an explicit **PASS**. This record captures that decision as the authoritative acceptance outcome. The disposition is supplied by the project owner’s current acceptance instruction; the implementation report and test output are supporting evidence, not the source of the acceptance decision.

The repository’s [correction report](STAGE_5_2_I_CORRECTION_REPORT.md) and the review note embedded in the earlier bundle predate Shadow’s final review decision. They accurately describe their then-current status (implementation submitted for review, not yet accepted) and remain historical evidence. They are superseded on acceptance status by Shadow’s subsequent explicit PASS. No historical report or bundle is being rewritten.

## Accepted scope

Stage 5.2-I establishes a runtime-owned, bounded, serial dispatch substrate: one Qt worker thread, immutable internal task records, FIFO task execution, bounded queue admission, task and context-lease accounting, startup and worker-termination tracking, and asynchronous resource closure. It protects audit logger and audit-path ownership until worker termination and required cleanup are confirmed. The application shutdown gate delays final Qt quit until the runtime participant reports completion.

The accepted implementation remains infrastructure, not a system-wide permission boundary. It does not provide an interaction gateway or production ingress, and it does not route live Nox actions through the dispatcher.

## The six reviewed findings and correction evidence

| Finding | Correction present in the reviewed implementation | Recorded regression coverage |
|---|---|---|
| 1. In-flight admission versus shutdown | Admission reservation is recorded under the coordinator condition before authority lease acquisition. The coordinator lock is not held during authority calls. Drain waits until reservations settle. Failed candidate-lease release stays represented by the reservation or lease ledger; unresolved ownership prevents finalization. | `test_shutdown_waits_for_inflight_admission_and_unresolved_candidate_lease`; `test_concurrent_admission_and_shutdown_settle_reservation_once`; `test_shutdown_wins_before_admission_reservation_without_lease_work`. |
| 2. Constructor rollback after logger-close failure | Runtime rollback requires confirmed dispatcher shutdown when constructed and positive logger-closed state before ownership release. Failure retains dependency references and a `FAILED_DRAINING` unresolved-construction record. | `test_constructor_logger_close_failure_retains_unresolved_runtime_and_owner`; `test_constructor_without_dispatcher_closes_logger_then_releases_owner`. |
| 3. Lease retry state coupled to task record | Exact lease and bounded retry count are held independently in cleanup records. Two total attempts are allowed; an unresolved record stops progress instead of spinning or re-running a handler. | `test_task_accounting_failure_and_lease_release_failure_are_bounded`; `test_lease_ledger_insertion_failure_keeps_reservation_until_retry_succeeds`; `test_task_lease_release_failure_retries_without_reexecuting_handler`. |
| 4. Startup abandonment skipped dispatcher shutdown | An abandoned worker exits without dispatcher/logger/task access. After `QThread.finished` delivery and `wait(0)` confirms native termination, the coordinator confirms dispatcher shutdown before closing the logger. Failure retains resources. | `test_startup_abandonment_confirms_dispatcher_shutdown_before_logger_close`; `test_startup_abandonment_keeps_resources_if_dispatcher_shutdown_is_unconfirmed`; `test_constructor_without_dispatcher_closes_logger_then_releases_owner`. |
| 5. Flaky capacity/concurrent admission test | Handler release is event-controlled; submitters synchronize with a barrier; bounded joins guard against deadlock without providing the ordering. Startup completion waits for coordinator closure and worker termination rather than a timing assumption. | `test_capacity_boundary_and_concurrent_admission`; `test_startup_deadline_is_original_deadline_not_fresh_wait`. |
| 6. Audit ownership release uncertainty | Audit ownership exposes `OWNED`, `RELEASED`, `UNLOCK_UNCERTAIN`, and `CLOSE_UNCERTAIN` states. References and same-process exclusion are retained on uncertain failures; the code does not falsely claim OS ownership after an ambiguous unlock. | `test_unlock_failure_retains_reference_and_local_exclusion_without_claiming_owned`; `test_stream_close_failure_is_uncertain_then_can_be_retried`; `test_unlock_and_close_failures_together_do_not_discard_references`; `test_repeated_successful_release_is_idempotent`; cross-process exclusion coverage remains. |

Primary source evidence is in `noxapp/permissions/qt_dispatch.py` (admission reservations, worker drain, lease ledger and finalization) and `noxapp/permissions/runtime.py` (audit ownership state, runtime construction and constructor rollback). The test names and outcomes above are recorded by the correction report.

## Verification recorded by the correction report

Focused runs:

| Command | Passed | Failed | Skipped | Duration | Warnings |
|---|---:|---:|---:|---:|---|
| `python -m unittest discover -s tests -p 'test_permission_qt_dispatch.py' -v` | 25 | 0 | 0 | 9.852 s | None recorded |
| `python -m unittest discover -s tests -p 'test_permission_runtime.py' -v` | 23 | 0 | 0 | 3.997 s | None recorded |

Five consecutive final full-suite runs after the final test synchronization correction:

| Run | Command | Passed | Failed | Skipped | Duration | Warnings / outcome |
|---:|---|---:|---:|---:|---:|---|
| 1 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 21.498 s | Four existing `ResourceWarning`s from `study.py` / `usage_log.py`; otherwise clean |
| 2 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 20.219 s | Same four existing warnings; otherwise clean |
| 3 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 21.022 s | Same four existing warnings; otherwise clean |
| 4 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 21.588 s | Same four existing warnings; otherwise clean |
| 5 | `python -m unittest discover -s tests -v` | 229 | 0 | 0 | 21.237 s | Same four existing warnings; otherwise clean |

These are the exact results transcribed from `review/STAGE_5_2_I_CORRECTION_REPORT.md`; tests were not rerun for this acceptance-record task. The report also transparently records earlier exploratory runs with a startup-test timing failure and an unrelated usage-log timestamp tie. Those occurred before the final synchronization correction and the five consecutive final runs above.

## Accepted operating boundary and limitations

- Production remains `BOOTSTRAP_EMPTY`; its handler registry is frozen and empty.
- No production handlers, action submissions, signal ingress, or action migrations were added.
- FIFO drain means every task admitted before DRAINING is processed FIFO; it is not cancellation. New admissions are rejected after DRAINING.
- The worker is one serial worker, and no forced thread termination is attempted.
- Logger close and audit-path release require worker quiescence and confirmed native thread termination. If lease, dispatcher, logger, or ownership cleanup is unresolved, the runtime does not report successful closure.
- OS unlock failure may have an ambiguous cross-process outcome. The implementation accurately reports uncertainty and retains local references/exclusion; it cannot promise that another process remains excluded after an ambiguous OS-level failure.
- The worker scaffold does not establish complete mediation of live Nox actions. Gate 1 ingress, Gate 2 confirmation presentation, Gate 3 production interaction/cancellation semantics, and production handler migration remain separate work and review gates.

## Historical-document treatment

Older archive notes and the correction report’s pre-review status wording are not deleted or changed. They describe a prior point in the review sequence. Shadow’s final independent PASS is the later decision and therefore supersedes those earlier statements about acceptance. The correction bundle remains the evidence package reviewed by Shadow; this record does not claim a new review or broaden the accepted scope.


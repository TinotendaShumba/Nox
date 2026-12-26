# Nox Stage 5.2 Gate 3 Shutdown Reconciliation

**Status:** Read-only source/contract analysis and proposed wording. No Gate 3 implementation or accepted-contract edit is authorized by this document.

## Finding

The accepted Gate 1–3 contract currently describes more than one lifecycle event under shutdown terminology. Stage 5.2-I has since been explicitly accepted with a different, concrete normal-shutdown rule: FIFO drain of all admitted tasks. These are not interchangeable. A normal application shutdown must not silently discard admitted tasks; an explicit session cancellation may fence and terminalize work for that session under Gate 3 rules.

## What Stage 5.2-I already guarantees

Current source evidence:

- `noxapp/permissions/qt_dispatch.py:231-361` runs the one serial worker. It waits while accepting; when draining, it takes queued tasks with `popleft()` and calls `ActionDispatcher.submit()` one at a time. Each task’s lease and accounting are settled after dispatch; cleanup retries are bounded and do not re-run a handler.
- `qt_dispatch.py:402-498` reserves admission under the condition before calling the authority outside the coordinator lock. A reservation remains visible across lease acquisition and candidate-lease cleanup. Queue/task insertion before DRAINING makes a FIFO task; if DRAINING wins first, admission rejects and resolves/releases the candidate lease or retains it as unresolved cleanup state.
- `qt_dispatch.py:500-508` moves ACCEPTING to DRAINING and notifies the worker; it does not clear the normal queue.
- `qt_dispatch.py:363-377` calls `ActionDispatcher.shutdown()` after the worker’s queue/lease/reservation processing reaches its exit point and performs no further dispatcher or logger access in the worker after shutdown.
- `qt_dispatch.py:514-587` receives Qt’s `finished` notification, verifies native termination using nonblocking `wait(0)`, checks unresolved accounting, and only then closes `ActionLogger` and releases audit-path ownership. Failure leaves `FAILED_DRAINING` rather than reporting successful closure.
- `noxapp/permissions/runtime.py` composes the coordinator and retains the empty frozen production handler registry; `main.py` delays final application quit until participant completion.

Recorded tests include `test_shutdown_drains_admitted_work_and_rejects_new_work`, `test_logger_and_audit_owner_stay_open_while_handler_is_active`, `test_shutdown_waits_for_inflight_admission_and_unresolved_candidate_lease`, `test_concurrent_admission_and_shutdown_settle_reservation_once`, `test_startup_abandonment_confirms_dispatcher_shutdown_before_logger_close`, and `test_shutdown_is_idempotent_and_closes_after_worker_join`. Stage 5.2-I is accepted based on Shadow’s PASS; these tests support that bounded infrastructure scope.

## What Gate 3 still needs to implement

Stage 5.2-I does not implement the interaction gateway, session-to-task mapping, prompt-control lane, context cancellation fence, cancellation marker recovery, or the full cancellation/retirement lifecycle in Gate contract §§4–6. Gate 3 still needs to:

1. Close session admission atomically under the coordinator’s admission lock and fence its context against the final RUNNING transition.
2. Process context-cancellation and prompt-rejection control records on the existing worker, independently of the 32 normal queued-task capacity, with exactly-once terminal ownership and audit reporting.
3. Ensure prompt rejection ends only that request/prompt. It does not cancel the interaction session.
4. Ensure explicit session cancellation prevents not-yet-RUNNING handlers. Work already RUNNING cannot be rolled back. Work for unrelated sessions remains eligible for FIFO drain.
5. Track task and control reservations, prompt records, context leases, active handlers and all audit attempts. Retirement requires verified terminal cleanup; unresolved cleanup keeps the context fenced and prevents dispatcher shutdown, logger closure, or audit ownership release.
6. Keep the audit logger alive through all worker tasks and control cleanup, and use `QThread.finished` plus `wait(0)` before final logger close and ownership release.

## Ordering model to reconcile

### Normal application shutdown

The single coordinator lock linearizes normal task admission against global DRAINING. When DRAINING wins, no new normal task is admitted. Every previously admitted normal task remains accounted and is processed FIFO. Shutdown does not call that work “canceled” and does not remove it merely because the application is closing. The worker performs dispatcher shutdown after admitted normal work and required cleanup reach their terminal conditions.

### Session/context cancellation

Session cancellation is not global shutdown. The coordinator lock linearizes session closure against root submission and prompt acceptance. A committed context fence wins against a final execution gate that has not committed RUNNING. A handler that committed RUNNING first may complete; cancellation cannot roll it back. Queued tasks belonging to the canceled context may be marked terminal and prevented from entering dispatcher execution only through the separately reviewed Gate 3 control protocol. Other sessions’ already-admitted tasks are not canceled by that operation.

Prompt rejection is weaker still: it terminalizes one prompt/request and must not mark the session or context canceled.

### Cancellation racing global DRAINING

The amended implementation contract must state that global DRAINING and session cancellation are distinct coordinator state dimensions. DRAINING closes normal task admission, but does not automatically close control/cleanup admission. If session cancellation wins before global DRAINING, its context fence/control reservation is committed; the worker processes that control state and terminalizes eligible work for that session, then continues draining normal tasks for other sessions FIFO. If global DRAINING wins first, normal admission closes, but a valid cancellation for an existing session may still be recorded until the finalization barrier. It must not reopen normal task admission.

The exact barrier is a coordinator-lock-protected transition: after normal FIFO work and admitted controls are processed, the worker may atomically close control admission and enter FINALIZING only when active tasks, in-flight normal admission reservations, admitted control reservations, unresolved cancellation markers, prompt cleanup, lease cleanup records, and required audit operations are all resolved. A cancellation reservation acquired before the barrier remains counted and must finish before the barrier is crossed. This is the linearization point after which no new control operation is accepted. A cancellation arriving after it receives controlled `rejected_closed`/shutdown feedback and is not reported as successful. If cancellation cannot be recorded or its marker/cleanup cannot complete, it is not reported successful; unresolved state prevents the barrier and dispatcher shutdown. This control lane and barrier are Gate 3 behavior still to be implemented; current Stage 5.2-I source does not provide them.

The worker may finish an active handler before processing a control item. Therefore the GUI-side context fence must be the immediate guard for any final gate not yet at RUNNING. Control priority is relevant after the active worker call returns; it cannot preempt a running Python handler.

### Cancellation acknowledgement versus completion

`CANCELLATION_ACCEPTED`/`COMMITTED` is the admission/fencing outcome: the control reservation is recorded and the context fence is committed. It can be reported while cleanup is still processing, but must be described as accepted or being processed, never as completed cancellation. `CANCELLATION_COMPLETED` is a later outcome requiring terminal outcomes for required queued-task terminalization and prompt/task cleanup, context/task lease cleanup, and required audit operations. If a handler in the canceled context had already reached RUNNING, completion also waits for that handler to reach its own terminal outcome and for its lease and post-execution audit work to resolve. A handler that completes normally retains that normal execution outcome; completion of the cancellation protocol must not relabel it as canceled. No cancellation-owned resource or cleanup record may remain unresolved. A failed request recording/fence is rejection/failure; cleanup failure after a committed fence leaves the context fenced and unresolved and blocks the finalization barrier. An already RUNNING handler is not rolled back.

## Genuine contract contradiction and amendment need

The accepted Gate contract §6.3 contains language to the effect that queued work not yet started is removed/canceled during shutdown, while Stage 5.2-I’s approved behavior is to drain all admitted tasks FIFO. Current source follows the latter. This is a genuine contradiction only if “shutdown” means normal application shutdown globally. It is resolvable without changing the accepted semantics of per-session cancellation: define global shutdown as FIFO drain and retain context-specific cancellation as a separate Gate 3 control path.

There is a second source/contract mismatch in §6.1 admission ordering. The contract says the candidate context lease is acquired before entering the coordinator admission critical section. Accepted Stage 5.2-I source instead reserves admission under the coordinator condition first, releases that lock, then calls SourceAuthority to acquire the lease; shutdown waits for the reservation to settle. This reservation-first rule closes the admission/shutdown resource-lifetime race and must be preserved. The proposed §6.1 replacement in the amendment proposal corrects the ordering without nesting the coordinator and authority locks.

The accepted contract should be formally amended before Gate 3 implementation. Until the amendment is approved, this document is analysis, not permission to select one interpretation in code.

## Proposed replacement wording for Gate contract §6.3

> **Global application shutdown:** The coordinator atomically transitions from ACCEPTING to DRAINING. The transition rejects new normal task admissions. It does not cancel or discard normal tasks admitted before the transition. The single worker completes those admitted tasks in FIFO order. DRAINING does not automatically close control/cleanup admission. A valid cancellation for an existing session may be recorded after DRAINING begins until the finalization barrier; it cannot reopen normal task admission. Return `CANCELLATION_ACCEPTED`/`COMMITTED` only after the control reservation and context fence are committed, which blocks eligible work from passing the final RUNNING gate. This means accepted/being processed, not completed cleanup. If the request cannot be recorded or the fence cannot be committed, return/report failure.
>
> **Finalization barrier:** After draining normal tasks and processing admitted controls, the worker takes the coordinator lock. It may atomically close control admission and enter FINALIZING only if active tasks, in-flight normal admission reservations, admitted control reservations, unresolved cancellation markers, prompt cleanup, lease cleanup records and required audit operations are all resolved. A cancellation reserved before the barrier remains counted and must finish before the barrier is crossed. A cancellation arriving after it receives controlled `rejected_closed`/shutdown feedback and is not reported successful. `CANCELLATION_COMPLETED` is reported only when required queued-task terminalization, prompt/task/context lease cleanup and audit operations reach terminal outcomes, and any handler already RUNNING in the canceled context has reached its own terminal outcome with its lease and required post-execution audit work resolved. If that handler completes normally, its result remains normal; the cancellation protocol does not relabel it as canceled. No cancellation-owned resource or cleanup record may remain unresolved. Dispatcher shutdown begins only after this barrier. Any active handler or unresolved item prevents shutdown and keeps the runtime DRAINING/FAILED_DRAINING.
>
> Once the barrier is committed, the worker calls `ActionDispatcher.shutdown()` and performs no further dispatcher or logger operation.
>
> **Session/context cancellation:** Explicit cancellation is separate, context-scoped and has two outcomes. `CANCELLATION_ACCEPTED`/`COMMITTED` means the request control reservation and context fence are committed; eligible work cannot pass the final RUNNING gate, but cleanup may still be pending. It does not mean `CANCELLATION_COMPLETED`. A handler already RUNNING cannot be rolled back or forcibly treated as canceled merely because its context is fenced. Cancellation completion waits for that handler's own terminal outcome and its task/lease cleanup and required audit work. If it completes normally, preserve the normal execution result and report cancellation-protocol completion separately. Gate 3 may terminalize queued tasks for the canceled context through the reserved worker control path; it must not cancel unrelated session work. Prompt rejection terminates only its prompt/request and does not cancel the session.
>
> **Drain and finalization:** The worker cannot finish dispatcher shutdown while an admitted cancellation/rejection control operation, in-flight admission reservation, active task, lease cleanup record, or required audit attempt remains unresolved. If cancellation cannot be recorded or its fence cannot be committed, report rejection/failure. If the fence is committed but subsequent cleanup or audit remains unresolved, retain the fence and accounting, report accepted/processing only, and never report `CANCELLATION_COMPLETED`. The context remains fenced and runtime remains DRAINING/FAILED_DRAINING. Logger and audit-path ownership remain available until dispatcher shutdown, worker return, queued `QThread.finished`, and `wait(0)` native-termination confirmation. If uncertain, retain resources; do not force thread termination or claim graceful closure.

This wording preserves Stage 5.2-I FIFO drain while retaining Gate 3’s stronger context-cancellation rules. It does not declare that current source already provides those Gate 3 behaviors.

## Proposed §6.1 correction to lease-admission ordering

The accepted contract currently says that a candidate lease is acquired before entering the coordinator admission critical section. Stage 5.2-I source implements a reservation-first protocol to prevent shutdown from overtaking in-flight lease acquisition. Replace that sentence with:

> Admission reserves a bounded slot under the coordinator condition while ACCEPTING, releases the coordinator lock, then calls `SourceAuthority.lease_context()`. It reacquires the condition to transfer the lease into a fully accounted queued task if admission remains open, or rejects the task and resolves candidate-lease cleanup. A reservation remains counted until release succeeds or the exact lease is retained as unresolved cleanup. Shutdown waits for all reservations. The coordinator lock is never held across SourceAuthority calls. Failed transfer, accounting insertion or cleanup fails admission and retains unresolved state; it cannot permit logger closure or audit ownership release.

## Verification boundaries and remaining assumptions

- Stage 5.2-I queue/task/lease and resource lifetime behavior exists and has passed its independent review; Gate 3 controls do not.
- The post-DRAINING control path, separate accepted-versus-completed cancellation outcomes, and finalization barrier are not Stage 5.2-I guarantees. They must be implemented and independently reviewed as Gate 3 behavior before production ingress/action cutover.
- Current production still has no gateway route or action handler and remains `BOOTSTRAP_EMPTY`.
- FIFO drain and cancellation have different observable outcomes. Tests must prove both separately: global shutdown runs all admitted normal tasks FIFO; context cancellation prevents its not-yet-RUNNING handler while unrelated admitted work remains governed by FIFO drain.
- A running handler may block shutdown indefinitely. Python cannot safely terminate an arbitrary running thread. In that case remain unresolved and keep logger/ownership resources alive.
- Audit-write failure must be surfaced and must never grant execution. The exact terminal audit outcome for each canceled queued request remains a Gate 3 implementation contract item, not a Stage 5.2-I guarantee.
- The accepted contract should be amended and independently reviewed before Gate 3 coding; no production action migration follows from this reconciliation.


# Nox Stage 5.2-I Implementation Plan

**Repository:** D:\DEV\Nox  
**Status:** Planning only; implementation requires separate authorization.  
**Boundary:** Dispatch infrastructure prerequisite only. This plan does not revise the accepted Gate 1–3 contract.

## 1. Recommendation

Implement a small runtime-composed serial dispatch substrate before Gate 1. One `DispatchCoordinator` is the sole **permission-runtime** lifecycle authority: it owns dispatcher admission state, the bounded queue, task/lease accounting, worker quiescence, dispatcher shutdown, logger closure and audit-path release. `PermissionRuntime` privately owns the dependency graph and exposes only the coordinator/runtime lifecycle facade, never the raw dispatcher. The application composition root owns the distinct final `QApplication.quit` gate; it may only observe subsystem completion and cannot duplicate permission drain/resource state. The infrastructure does not contain the interaction gateway, source-bound ingress, prompt UI, cancellation fence, or production handler profile.

The production runtime remains BOOTSTRAP_EMPTY: its handler registry is frozen empty, and no production signal submits a task. A separate test fixture assembles permission dependencies and harmless fake handlers. The fixture remains test code; it does not add a production handler-registration route or profile selector.

## 2. Verified source behavior and dependency graph

### Construction and dependencies

noxapp/main.py:27-33 creates QApplication, then PermissionRuntime, then Nox. noxapp/permissions/runtime.py:154-176 constructs SourceAuthority, issued sources, ActionRegistry, PermissionPolicy, ConfirmationManager, ActionLogger, an empty frozen ActionHandlerRegistry, and ActionDispatcher. runtime.py:198-212 verifies dependency identity and requires the handler registry frozen and empty. These permission objects are Python objects; the inspected permission modules do not subclass QObject or create Qt widgets.

ActionDispatcher validates dependency identity at construction (noxapp/permissions/dispatcher.py:218-246). Its submit path runs synchronously in the caller (dispatcher.py:254-260,269-375), including policy, confirmation, audit, and handler calls. accept/reject and plan operations are also synchronous. Its lock protects selected prompt, closed, and context bookkeeping; it is not a general lock around policy, audit or handlers.

SourceAuthority uses an RLock for issuance, recognition, lease and retirement (noxapp/permissions/models.py:130-155,173-247). PermissionPolicy uses an RLock for version and decision snapshots (policy.py:9-16,34-55). ConfirmationManager uses an RLock for records and transitions (confirmation.py:141-167 and transition methods). ActionLogger serializes operations and close with a per-resolved-path RLock (logging.py:115-140,177-185). These locks protect local state, not arbitrary concurrent dispatcher use.

PermissionRuntime.close() currently shuts down the dispatcher, closes the logger and releases audit ownership synchronously (runtime.py:228-248); it does not track worker calls. `main.py:39-57` currently closes from `aboutToQuit` and `finally`, which fits only the current synchronous/no-worker lifetime. `shell.py:84-92` currently calls `QApplication.quit()` directly; a queued drain requires a quit-request bridge so this path cannot terminate the event loop before cleanup completes.

### Application termination route audit

The repository search found these relevant routes:

- `QApplication.quit()`: the only explicit application quit call is `ShellMixin.quit_app()` in `noxapp/shell.py:84-92`. It is reached from the tray menu at `shell.py:52` and the Nox context menu at `shell.py:179`. Both must route to one composition-root quit-request signal instead of calling Qt directly.
- `app.quit()` / `QCoreApplication.quit()`: no other direct call site was found. After implementation, the only allowed direct Qt quit call is the composition root's final call after all shutdown participants report closed; a source search/test should enforce this.
- Main/Nox window close: `Nox` has no `closeEvent` today. Add a close handler that ignores/defer-closes the event and routes it to the same composition-root request; do not allow closing the overlay to bypass drain.
- Last-window behavior: `main.py:29` sets `setQuitOnLastWindowClosed(False)`. Preserve it; player/chat/auxiliary window closure must not imply application quit.
- Player window close: `noxapp/player/window.py:231-233` calls the player's `_shutdown()` and then its base close handler. It is a player-resource close only, not an application quit route. Preserve that distinction.
- `aboutToQuit`: `main.py:49` currently connects cleanup after Qt has begun quitting. This is too late to initiate asynchronous drain. After implementation it may assert/report that shutdown already completed, but it cannot be the normal drain trigger.
- `sys.exit`: `main.py:38,55` are startup-error exits and `main.py:58` exits after `app.exec()` returns. Before runtime/worker construction, a fatal startup exit has no worker to drain. If runtime construction completed or worker state is uncertain, `sys.exit` must be delayed until coordinator cleanup; it must not tear down a live QThread or release resources early. The normal post-`exec()` exit is allowed only after the final quit gate was opened by completed shutdown.
- OS/session-manager termination: no explicit `QEvent.Quit`, session-end or `QCoreApplication.exit()` handler was found. The proposed application event filter/quit gate must intercept and defer app-controlled Qt quit events where the supported Qt platform delivers an interceptable event. If a platform delivers an un-interceptable forced session termination, classify it as outside graceful shutdown and do not claim drained cleanup. Verify this behavior per supported platform.
- `os._exit`, other `exit()` calls, and additional Qt quit calls: none were found in production Python source.

All graceful, application-controlled routes must converge on one composition-root `request_application_shutdown(origin)` path. `DispatchCoordinator` remains the sole owner of permission-worker admission/drain/dispatcher/logger/audit-owner state. The composition root owns only the final application quit gate and requests subsystem closure; it does not duplicate permission drain state. Qt's final quit call occurs only after participant completion.

### Dependency and thread ownership diagram

Main and QApplication on GUI thread
  -> PermissionRuntime
     -> SourceAuthority, ActionRegistry (frozen), PermissionPolicy,
        ConfirmationManager, ActionLogger and audit path owner,
        ActionHandlerRegistry (frozen empty in production), ActionDispatcher
     -> DispatchCoordinator (sole lifecycle authority) and one DispatchWorker in QThread
DispatchCoordinator -> bounded typed task queue -> DispatchWorker
DispatchWorker -> ActionDispatcher -> Policy, ConfirmationManager,
                  Authority, Registry, frozen handlers and Logger
DispatchWorker -- queued immutable result --> DispatchCoordinator on GUI thread

All permission dependencies are constructed on the GUI thread, then operational calls are confined to the single worker. The GUI never invokes dispatcher methods. The worker receives no widget pointer. The dispatcher remains the authorization boundary; the worker is a scheduler only. Runtime is the composition owner of the dispatcher and its dependencies. The coordinator has the only shutdown state machine and performs final resource closure after worker quiescence; runtime does not maintain a competing close/drain state.

## 3. Thread-safety model and worker choice

### Construction and handoff

1. Construct permission dependencies and coordinator on the GUI thread. Preserve exact identities checked by current runtime wiring.
2. Before `start()`, under the coordinator lock record the only startup state, `STARTING`, and monotonic `startup_deadline = now + 5 seconds`. Construct one QThread subclass worker with a `threading.Event` readiness primitive. Call `start()` as a void operation; PyQt6 `QThread.start()` has no success boolean, and its return value is not evidence of success. The invocation, exception handling and final readiness adjudication are serialized on the GUI thread: the coordinator cannot commit ACCEPTING until `start()` has returned normally and the GUI startup function performs its lock-protected decision. Catch a startup exception before any Event wait/adjudication.
3. At the beginning of `DispatchWorker.run()`, after only worker-local initialization and before touching dispatcher/logger or the task queue, acquire the coordinator lock. If startup state is still `STARTING` and monotonic time is strictly before the deadline, record `ready_at` and set the Event directly, then wait on the coordinator Condition for the coordinator's final state decision. If the deadline has passed, do not set readiness and return without touching permission resources. If state is already `FAILED_DRAINING` with `startup_abandoned=True`, return without touching resources. Do not use a queued Qt signal for startup readiness because the GUI may be synchronously waiting.
4. If `start()` raises while state remains STARTING, the exception wins even if the worker has recorded `ready_at` and set the Event. Under the coordinator lock, transition `STARTING -> FAILED_DRAINING`, record startup failure and abandonment, permanently reject admission, and notify the worker Condition. The worker wakes, observes failure and exits without dispatcher/logger/task-queue access. A recorded readiness timestamp cannot override a caught start exception. If an exception is observed after a lifecycle state other than STARTING, the designed ordering has been violated: the GUI startup function is the only code allowed to adjudicate ACCEPTING and cannot do so before `start()` returns normally. Treat such a state as an invariant failure, close admission through fail-closed runtime handling and retain resources; never report successful startup.
5. After `start()` returns normally, the coordinator waits on the readiness Event for only the remaining time until the original monotonic `startup_deadline`: `max(0, deadline - monotonic_now)`. It must not start a fresh five-second wait after `start()` returns. Then, under the same coordinator lock, make exactly one transition from STARTING: to ACCEPTING only if `ready_at < startup_deadline`, `QThread.isRunning()` is true and `QThread.isFinished()` is false; otherwise to FAILED_DRAINING with `startup_abandoned=True` and a failure reason. Notify the Condition after either transition. A timeout/Event race is decided under that lock using the recorded timestamp and original deadline; readiness committed before the deadline may win even if the GUI resumes later, while no post-deadline readiness can win. No interleaving can produce ACCEPTING after abandonment.
6. Use `isRunning()` and `isFinished()` for diagnostics and the acceptance check, never as substitutes for the synchronized startup state. If the worker is already finished unexpectedly, move `STARTING -> FAILED_DRAINING`, reject admission, and still observe queued `QThread.finished` plus native join before cleanup. If it is neither running nor finished after an exception/timeout, state is uncertain: retain worker/dependencies, logger and audit ownership. Do not infer safe non-start from the void `start()` call or exception alone.
7. A worker that starts after timeout checks `FAILED_DRAINING/startup_abandoned` or the expired deadline immediately after local initialization, does not enter normal admission/execution, does not call dispatcher/logger, and returns. Coordinator retains all references until `QThread.finished` is delivered through the GUI event loop and `wait(0)` confirms native termination; only then can cleanup proceed. If that terminal state never arrives, remain unresolved and retain ownership. No synchronous dispatch fallback is allowed. If startup may have begun, do not raise out of `PermissionRuntime` construction and lose the owning references: retain a runtime object in `FAILED_DRAINING`, expose the startup failure status, register it with `ApplicationShutdownGate`, and keep the event loop alive for queued finished/join cleanup. A constructor exception is safe only when non-start is proven and rollback is complete.
8. After readiness is atomically committed, operational dispatcher, authority, policy, confirmation-manager and logger calls occur on the worker. Final logger close and audit-owner release happen only after worker run completion is observed and joined as described below. There are no existing production dispatch call sites to redirect at this stage.

### Ownership table

| Component | Thread and responsibility |
|---|---|
| DispatchCoordinator QObject | Sole permission-runtime lifecycle/shutdown authority; QObject affinity and result reception on GUI thread. One coordinator RLock/Condition protects admission, queue records, accounting, drain state and lease transfer. It does not call dispatcher, handler or logger under this lock. It owns the one transition from DRAINING through worker quiescence to dispatcher/logger/audit-owner closure. |
| DispatchWorker | One dedicated QThread. Consumes tasks serially, calls dispatcher, captures result or controlled exception, waits for synchronous audit calls to return, then completes accounting and releases a lease. Never touches UI. |
| ActionDispatcher | Operational API calls confined to worker. Existing internal locks do not imply dispatcher-wide thread safety. |
| Registry, policy, ConfirmationManager, SourceAuthority | Constructed on GUI thread; operational access confined to worker. Their own locks remain for local transitions and lease primitives. |
| ActionLogger | Constructed on GUI thread; event writes only from worker. Close only on GUI thread after worker quiescence. |
| PermissionRuntime | Composition owner and narrow lifecycle facade on GUI thread. It privately retains dispatcher/dependency references and delegates close/drain requests to DispatchCoordinator. It has no independent drain state and no supported raw-dispatcher property. |
| main.py / QApplication | GUI-thread application composition root and sole final application quit gate. It requests subsystem shutdown and waits asynchronously for completion notifications; it does not reproduce DispatchCoordinator's permission drain state or close dispatcher/logger/audit ownership itself. |
| Nox / Shell | GUI-thread UI. Tray/context Quit and Nox close requests emit to the composition-root quit gate instead of directly terminating the event loop; neither receives dispatcher access. |
| Nox and widgets | GUI thread. Stage 5.2-I adds no ingress/controller signal connection. Existing legacy routes remain unchanged. |

This uses confinement, not a claim of general thread safety. Gate 3 must separately implement and test its concurrent cancellation lane.

### Qt object affinity and destruction

`DispatchWorker` is a `QThread` object constructed on the GUI thread; its QObject affinity remains GUI-thread affinity while `run()` executes on the worker OS thread. Do not invoke GUI-affinity QObject methods from `run()` or destroy the QThread object there. The worker's readiness Event is a thread-safe Python primitive, not a queued QObject call. Coordinator/worker queue state uses the coordinator lock/condition. Result and built-in `finished` delivery use queued Qt connections.

After `QThread.finished` reaches the coordinator, use a nonblocking `wait(0)` check until native thread completion is confirmed. Only then schedule QThread QObject destruction (`deleteLater`) on its owning GUI thread. Keep the coordinator, runtime, logger and audit owner strongly referenced until this cleanup completes. Never destroy a running QThread, move a GUI-affinity object to the worker, or block the GUI event loop waiting for a queued signal.

No permission dependency inspected is a QObject with GUI affinity. The new worker/result objects have Qt affinity and must follow queued-connection rules. QApplication, Nox, chat and widgets remain on the GUI thread. Permission code must not invoke UI behavior.

### QThread subclass versus QObject.moveToThread

Choose a QThread subclass with a controlled run loop and blocking Condition/deque. Do not use a moved QObject whose task slot blocks in a queue wait: that stops its Qt event loop and prevents queued stop/drain slots from running until the slot returns. A moved QObject with nonblocking one-task slots and coalesced wake signals is possible, but introduces a second Qt event-queue scheduling path beside the bounded task queue.

The selected QThread subclass has no Qt event loop in run(). The worker sets its readiness `threading.Event` directly, then waits on the coordinator Condition, dequeues FIFO under the coordinator lock, executes one task outside the lock, then loops. Admission and drain wake it by notifying the Condition directly. Task results use immutable signals connected to the GUI coordinator with explicit `Qt.QueuedConnection`. Final completion is observed only from Qt's built-in `QThread.finished` signal, also connected with queued delivery; do not emit a custom “quiescent” signal immediately before returning and treat it as proof of thread termination. The QThread object retains GUI-thread QObject affinity; its run body and dispatcher calls execute on the worker OS thread. Worker code never touches a widget or GUI QObject.

The GUI thread never waits for work or for a queued completion signal. It keeps the event loop active so `QThread.finished` can reach the coordinator. That queued notification establishes that `run()` returned and the worker can no longer perform application dispatcher/logger calls. Because Qt may emit `finished` just before all native thread cleanup is complete, the coordinator uses a nonblocking `wait(0)` join check after delivery. If it returns false, keep resources open and schedule another nonblocking check through the GUI event loop; never perform an unbounded GUI-thread wait. Only after join is confirmed does the coordinator close the logger and release audit ownership. Shutdown wakeup is a Condition notification, not a queued worker slot, so a busy worker does not need its Qt event loop to receive drain control. Keep QApplication's event loop active through queued completion and resource closure; only then request final `QApplication.quit()`.

## 4. Typed task protocol

The following names and signatures are proposed internal types, not a public UI API.

DispatchOperation has exactly one stage-I value: SUBMIT.

DispatchTask is a frozen record with:
- task_id: internally generated opaque accounting ID
- operation: DispatchOperation.SUBMIT
- request: immutable ActionRequest
- context_lease: internal lease transferred at admission

TaskAdmission is frozen and contains accepted, task_id or None, and controlled error_code or None.

TaskResult is frozen and contains task_id, DispatchResult or None, and a controlled worker error code or None.

DispatchCoordinator(QObject) exposes only internal composition methods:
- admit_request(request: ActionRequest) -> TaskAdmission
- request_drain() -> None
- snapshot() -> CoordinatorSnapshot

DispatchWorker(QThread) sets a `threading.Event` directly from `run()` to report readiness and reports task results through Qt signals carrying immutable result objects. The coordinator observes the built-in `QThread.finished` signal for run completion; there is no custom signal that substitutes for thread termination. Proposed runtime facade methods are limited to lifecycle/status operations, for example `request_close() -> None`, `closed: bool`, and a queued `closed` notification. It has no `.dispatcher` property and no method accepting a handler or callable.

`main.py` owns a small `ApplicationShutdownGate` whose only state is whether app shutdown was requested and which registered shutdown participants remain incomplete. Its registration contract is a participant name, a GUI-thread-safe idempotent request method, and a queued completion signal. Initially the participant is PermissionRuntime; Speech E may register Speaker later. The gate invokes participants, waits asynchronously for their completion signals, and is the only component that calls final `QApplication.quit()`. It does not own participant drain/resource state. Runtime/DispatchCoordinator and Speaker remain responsible only for their own resources.

Construct the gate immediately after QApplication and before PermissionRuntime/Nox. Register PermissionRuntime as soon as its construction succeeds, then register Nox/Speaker resources before entering `app.exec()`. If later UI construction fails, route the already-constructed runtime through the same gate; do not use a synchronous `sys.exit` path while a worker's state is uncertain. If no runtime/worker was ever constructed, a pre-loop startup failure may exit normally after constructor rollback is proven.

The only normal task operation is SUBMIT with an immutable ActionRequest. No task holds a Python callable, widget, UI handle, arbitrary method name, or UI-supplied handler. A task ID is only for task accounting; this stage does not create Gate 1 submission keys or idempotency records.

WAKE, DRAIN and STOP are coordinator/worker lifecycle states, not caller-enqueueable DispatchTask operations. accept, reject, expiry sweep, prompt cleanup, context cancellation and session retirement are absent from this stage.

Coordinator admission is internal to runtime composition and later Gate 1 use. It is not injected into Nox or UI widgets. Runtime must not return raw dispatcher, handler mapping, handler registry, policy, logger, authority or confirmation manager to UI/plugins. Remove the supported `PermissionRuntime.dispatcher` property (currently runtime.py:214-218); do not retain a compatibility escape hatch. Internal composition passes the dispatcher only to the coordinator/worker. Test code that needs direct dispatcher behavior must construct a test-only dispatcher fixture rather than reach through PermissionRuntime.

### Capacity and accounting

Use a coordinator-owned deque protected by one lock/condition. Under that lock, admission verifies ACCEPTING and fewer than 32 queued tasks, inserts a frozen task and records QUEUED state with its lease. The worker pops FIFO under the same lock and changes it to ACTIVE. There is one active slot because one worker consumes serially. Capacity is 32 waiting tasks plus at most one active task.

A rejected admission creates no task record. Release its candidate lease after leaving the coordinator lock. For admitted tasks, one terminal finally path removes task accounting and releases its lease exactly once after dispatcher and synchronous audit work return. Do not emit Qt signals while holding coordinator state locks. Return accepted only after queue/accounting commit.

### Lease acquisition, transfer and release failure semantics

The current `SourceAuthority.lease_context()` (`noxapp/permissions/models.py:203-212`) returns `None` for an unavailable context, and `_ContextLease` currently has no explicit `release()` method (`models.py:80-128`). Stage 5.2-I must add a small explicit, idempotent lease-release primitive or wrapper before relying on task lease accounting; dropping a Python reference/weak-set entry is not a sufficiently explicit release acknowledgment.

- **Acquire:** acquire a candidate lease before taking the coordinator lock. If acquisition returns `None` or raises before a lease is known to exist, deny admission with a controlled lease-acquisition error and create no task. If the acquisition outcome is ambiguous (a lease may have been installed), record an unresolved candidate-lease entry and fail closed; do not discard the only reference or release audit ownership while its state is uncertain.
- **Transfer:** under the coordinator lock, the admission commit atomically stores the task, queue entry, accounting record and lease ownership. Do not acknowledge acceptance until all four are committed. If transfer/commit raises, do not leave a task partially queued or report accepted. Preserve the candidate lease in a coordinator-owned cleanup ledger; rollback only when the rollback state is proven. Otherwise move to `FAILED_DRAINING` and retain resources.
- **Rejected admission:** after leaving the coordinator lock, release the candidate lease through the explicit idempotent primitive. If release succeeds, remove its ledger entry. If release fails or the outcome is ambiguous, retain the exact lease in the cleanup ledger, report a controlled failure, stop new admission, and do not claim CLOSED or release audit ownership.
- **Task completion:** handler result and task result remain recorded exactly once even if lease release fails. Keep a `LEASE_RELEASE_PENDING`/unresolved accounting record until release is verified; do not decrement the lease/resource accounting as if release succeeded. The coordinator may retry only an explicitly idempotent release operation. Any unresolved lease prevents worker-quiescent/resource-close claims. Do not rerun a handler to recover lease cleanup.
- **Shutdown:** drain already-admitted tasks FIFO. A lease failure does not cancel or erase queued work. Continue preserving admitted-task accounting; after work is done, remain `FAILED_DRAINING` until all lease states are verified released. Logger and audit-path ownership remain held. If recovery cannot be proven, report unresolved shutdown rather than force cleanup.

Add deterministic failure-injection tests for acquire returning unavailable, acquisition exception with ambiguous ownership, transfer failure before/after task-record preparation, rejected-candidate release failure, task-final release failure, idempotent recovery, no duplicate handler execution, and logger/audit ownership retention while any lease is unresolved. Tests must prove no accepted result is returned without a committed task/lease owner and no accounting entry vanishes on an exception.

No session or ingress idempotency table exists yet. Infrastructure task IDs are not Gate 1 submission keys and make no replay guarantee.

### Task lifecycle diagram

```text
candidate request
    | acquire candidate context lease
    v
ADMISSION CHECK (coordinator lock)
    | reject: no task record; release candidate lease after unlock
    | accept: atomically append task + record QUEUED + transfer lease
    v
QUEUED (FIFO, maximum 32 waiting tasks)
    | worker pops under coordinator lock
    v
ACTIVE (one task maximum)
    | ActionDispatcher.submit(request) on worker
    | handler and synchronous audit calls finish or controlled failure
    v
TERMINAL (one accounting owner; release transferred lease once)
    | unlock, emit immutable result through queued Qt signal
    v
RESULT DELIVERED (GUI thread)
```

The candidate lease is acquired before coordinator admission to avoid acquiring the authority lock while holding the coordinator lock. If the task is rejected, the lease is released after the coordinator lock is left. If accepted, ownership transfers into task accounting before the lock is released. The worker never holds the coordinator lock while dispatching, auditing, running a handler, releasing a lease, or emitting a signal.

## 5. Test-only fake-handler composition

Production PermissionRuntime() continues to construct and validate an empty frozen handler registry. Do not add a runtime parameter accepting a handler mapping or mutable profile selector.

tests/test_permission_qt_dispatch.py may define a local fixture that directly composes SourceAuthority, registry/policy, ConfirmationManager, temporary ActionLogger, frozen ActionHandlerRegistry with harmless fake handlers, ActionDispatcher, and coordinator/worker. Fake handlers only record inputs, wait on events, return sentinels, or raise controlled exceptions. The fixture is test code, never imported by main or selected through configuration.

Use GREEN fake requests so no confirmation prompts remain pending. Test real PermissionRuntime separately for empty registry and idle worker close. If proving runtime drain with fake handlers requires dependency injection into production runtime, pause and get separate review rather than adding a publicly accessible test-handler hook.

## 6. Shutdown lifecycle

### State diagram

STARTING -> ACCEPTING when a pre-deadline readiness timestamp/Event is present
             and the coordinator verifies isRunning() and not isFinished().
STARTING -> FAILED_DRAINING when timeout/startup failure wins the same lock;
             startup_abandoned is recorded and admission remains closed.
FAILED_DRAINING + startup_abandoned -> WORKER_EXITING when a late worker sees
                                      failure and returns without resource access.
STARTING/FAILED_DRAINING remains unresolved if thread state/cleanup is uncertain.
ACCEPTING -> DRAINING when close stops admission.
DRAINING remains while an active dispatch or audit call exists.
DRAINING -> WORKER_QUIESCENT when the FIFO is empty, active count is zero,
             dispatcher.shutdown() returned, and worker run() returns.
WORKER_QUIESCENT -> THREAD_FINISHED_DELIVERED when the coordinator receives the
                    built-in QThread.finished signal through queued delivery.
THREAD_FINISHED_DELIVERED -> THREAD_JOINED when nonblocking wait(0) confirms
                             native thread completion.
THREAD_JOINED -> CLOSED when the coordinator closes logger and releases audit
                 path ownership.
DRAINING -> FAILED_DRAINING if worker does not return or cleanup is unresolved.
WORKER_EXITING -> THREAD_FINISHED_DELIVERED only after queued QThread.finished.

### Shutdown sequence

1. The DispatchCoordinator is the single shutdown authority. A runtime/UI close request delegates to it; under the same coordinator synchronization used for admission, it changes ACCEPTING to DRAINING exactly once. Tasks committed before this linearization point remain admitted; later admissions reject. Repeated requests return/observe the same drain state.
2. Drain every admitted Stage 5.2-I SUBMIT task FIFO, including queued tasks. Do not silently discard admitted work and do not describe FIFO drain as cancellation. Gate 3 cancellation/fencing remains a separate protocol.
3. Worker finishes active work, including synchronous dispatcher audit calls, releases task accounting and lease once, and continues through queued tasks. No new task is admitted.
4. When queue and active count are zero, worker calls `ActionDispatcher.shutdown()` on its thread. After that call returns, it performs no further dispatcher or logger operations and returns from `run()`. Production is empty-handler and has no task submission path; fake tests use GREEN handlers. Unexpected prompt/cleanup failure prevents a successful close claim.
5. Qt emits its built-in `QThread.finished` after `run()` returns. The coordinator observes it through queued delivery on the GUI thread. Do not use a custom signal emitted just before `run()` returns as proof that the thread terminated.
6. After `finished` delivery, coordinator checks `QThread.wait(0)`. If it is not yet joined, it leaves logger/audit ownership open and schedules another nonblocking join check; no GUI-thread wait is allowed while work or thread cleanup remains. Once join is confirmed, coordinator closes `ActionLogger`, then releases `AuditPathOwnership`. Runtime reports CLOSED only after both succeed. These final transitions belong to the coordinator; runtime and main do not run parallel cleanup state machines.
7. The composition-root `ApplicationShutdownGate` receives every graceful quit request, initiates participant shutdown before `aboutToQuit`, and keeps the Qt event loop alive until queued `finished`, join confirmation and participant cleanup finish. It then makes the sole final QApplication quit call. A direct `aboutToQuit` handler cannot initiate asynchronous drain and expect that same loop to deliver completion.
8. If worker startup is proven never to have happened, cleanup may proceed. If startup timed out after the thread may have started, ownership remains held until its actual safe terminal state is established. If a task or worker never returns, runtime stays DRAINING/FAILED_DRAINING. No timeout kills a Python thread or closes logger/ownership. Force process exit is not graceful close and must not report CLOSED.

This is infrastructure drain only. It does not set context cancellation fences, call manager cancellation markers, cancel prompts, reserve rejection slots, retire sessions, or solve Gate 3 cancellation races. It guarantees that admission stops, already admitted tasks remain accounted through synchronous audit completion, and logger/audit ownership outlives worker quiescence. Test fixtures should not create pending YELLOW prompts.

## 7. Proposed files

| File | Responsibility | Boundary |
|---|---|---|
| noxapp/permissions/qt_dispatch.py (new) | Sole lifecycle authority/coordinator, frozen task/result records, queue/accounting, one worker and drain signals; final dispatcher/logger/ownership close after quiescence | No ingress gateway, idempotency or prompt controls. |
| noxapp/permissions/runtime.py | Private composition of dependencies, dispatcher, coordinator and worker; remove public dispatcher property; delegate lifecycle to coordinator; preserve identity validation and empty registry | No production handler registration; no dependencies handed to UI. |
| noxapp/permissions/models.py | Add a narrow explicit idempotent task-context lease release primitive or wrapper, preserving existing child-capability lease semantics | No permission-policy change; lease cleanup failure remains tracked by coordinator. |
| noxapp/main.py | Connect queued coordinator-closed notification to final QApplication.quit; initiate/observe asynchronous close without waiting in GUI | No action/profile changes. |
| noxapp/widget.py | Route Nox/window close requests through a composition-owned quit-request signal; avoid owning permission components | No ingress/action migration. |
| noxapp/shell.py | Change tray/menu quit path from direct QApplication.quit to the existing/new Nox quit-request signal path | Preserve existing UI behavior; no permission access. |
| tests/test_permission_qt_dispatch.py (new) | Queue/worker/accounting/drain tests with test-only fake fixture | No real PC action. |
| tests/test_permission_runtime.py | Migrate raw dispatcher-property assertions to behavior/lifecycle assertions; extend empty-profile, no-public-dispatcher and idle drain checks | No fake handler injection into production runtime. |
| tests/test_action_dispatcher.py | No required migration: its `.dispatcher` references belong to a test-local directly composed dispatcher fixture, not `PermissionRuntime` | Keep test-only direct dispatcher tests isolated. |

Leave conversation.py, listening.py, wake.py, voice_in.py, chat.py, commands.py, pc_glue.py, dev.py, character files and review/STAGE_5_2_GATE_CONTRACT.md unchanged. `widget.py` and `shell.py` are the only legacy UI files proposed for a narrow quit-request bridge; all legacy action routes remain unchanged.

## 8. Acceptance test matrix

Use unittest, threading Events/Barriers, fake handlers and controlled audit writers. Bound every wait/join and release barriers in finally. No timing sleeps establish ordering.

| Test | Required proof |
|---|---|
| One active task | Hold first fake handler at an event; second cannot enter until release; active count never exceeds one. |
| FIFO | Admit A/B/C; handler entry order is A, B, C. |
| Capacity | Hold one active, fill 32 queued, overflow returns dispatch_queue_full with no task/lease leak or eviction. |
| Concurrent admission | Barrier release contenders at boundary; queue/accounting never exceed bounds; each admitted request has exactly one task. |
| No arbitrary callable | Unknown task type and callable payload reject; only SUBMIT plus ActionRequest admits and no supplied callable runs. |
| No UI-supplied handler | Task has no handler field; frozen dispatcher snapshot resolves the fake handler. |
| No GUI-thread dispatch | Fake handler and logger record worker thread; admission returns before blocked handler exits. |
| Worker exception | Controlled failed result; worker handles next task; exception text is not exposed; accounting/lease release once. |
| Worker starts just before timeout | Barrier-controlled worker records `ready_at < deadline`, sets Event; coordinator confirms `isRunning()`/not `isFinished()` and commits STARTING -> ACCEPTING exactly once. |
| Worker starts just after timeout | Injected monotonic clock advances beyond deadline before worker's readiness lock; worker cannot set readiness, sees failed/abandoned startup, touches no permission resources and exits. |
| Readiness/timeout race | Events/barrier release worker and coordinator at the deadline; the shared lock/deadline yields exactly one transition, STARTING -> ACCEPTING or STARTING -> FAILED_DRAINING, never both. |
| Timeout wins; worker exits later | Coordinator records startup_abandoned, rejects admission; late worker observes failure and returns without dispatcher/logger access; queued QThread.finished and wait(0) precede cleanup. |
| No admission after startup abandonment | After state becomes FAILED_DRAINING/startup_abandoned, every admission attempt rejects and no queued task is processed, even if the worker later enters run(). |
| Worker never reaches safe terminal state | Hold worker behind a controlled barrier past abandonment; state remains unresolved, no task admission, logger/audit ownership retained; test releases barrier during cleanup. |
| Readiness wins; admission possible | Pre-deadline readiness plus isRunning/not isFinished commits ACCEPTING; a queued task can then be admitted and normal later shutdown uses FIFO drain. |
| Worker startup exception | `start()` is treated as void; catch exception, inspect explicit state/isRunning/isFinished, fail closed and retain resources if non-start cannot be proven. |
| Ready recorded, then `start()` raises | A barrier lets `run()` record pre-deadline `ready_at`, set the Event and wait; the GUI-side `start()` then raises before adjudication. The exception wins under the coordinator lock, commits FAILED_DRAINING/startup_abandoned, rejects admission, notifies the worker, and proves no dispatcher/logger/queue access before safe exit. |
| Worker startup failure/readiness timeout | `threading.Event` is set directly by `run()`; no admission before ACCEPTING; a blocked GUI event queue cannot block readiness. Timeout fails closed, and uncertain thread state retains audit ownership. |
| Final worker completion | No custom pre-return signal is accepted as termination proof; coordinator processes queued built-in `QThread.finished`, confirms native join with nonblocking `wait(0)`, then closes logger and releases ownership. |
| Qt object destruction | QThread QObject is destroyed on its GUI affinity thread after join; no running QThread or GUI-affinity object is deleted/mutated from worker. |
| Queued result delivery | Result receiver runs on GUI thread through queued Qt delivery independently of the readiness Event. |
| Task accounting once | Duplicate/fault-injected completion yields one terminal transition and decrement. |
| Lease accounting once | Rejected candidate lease releases once; admitted lease releases after dispatcher/audit return; acquire/transfer/release failure remains tracked and prevents false close. |
| Lease failure injection | Failed/ambiguous acquire, transfer and release keep an explicit cleanup record, reject new admissions, and retain logger/audit ownership until verified recovery. |
| Shutdown queued work | Admission closes; admitted work drains FIFO; new admission rejects. |
| Shutdown active work | DRAINING and logger/path owner remain open until worker and audit finish. |
| Hung worker | Runtime remains DRAINING and retains resources; test cleanup releases fake barrier and joins worker. |
| Logger lifetime | Block audit after handler, request close; logger close/path release wait for barrier. |
| Empty production registry | Normal PermissionRuntime remains frozen/empty; no production request route or pilot profile is added. |
| Legacy behavior | Existing route/tests remain operational; no production signal connects to coordinator. |
| Repeated shutdown | One stop and final close; repeat calls receive current/terminal state. |
| Quit route convergence | Tray Quit, Nox context Quit, Nox close, and interceptable Qt quit requests reach ApplicationShutdownGate; only gate's completed path calls QApplication.quit. |
| Auxiliary window close | PlayerWindow close remains player-only; last-window closing stays disabled and cannot bypass the gate. |
| Startup failure shutdown | If runtime/worker exists, exception handling keeps event loop available until safe participant completion instead of sys.exit racing a live QThread. |

Run the full unittest suite only after implementation is separately authorized. This planning task did not run tests.

## 9. Risks and mitigations

- Avoid a second execution authority: coordinator admits typed tasks only; worker delegates to dispatcher. No arbitrary callback queue or raw handler resolution API.
- Avoid false accepted receipts: one lock commits capacity, task record, lease transfer and queue insertion.
- Avoid GUI blocking: no dispatcher, handler, audit write or worker wait on GUI.
- Avoid logger-close races: worker acknowledgment follows dispatcher and audit completion; logger close/path release follow.
- Do not overclaim thread safety: worker confinement is the rule; local locks do not authorize arbitrary concurrent calls.
- Keep fake handlers test-only and assert the production handler registry remains empty.
- Treat unexpected pending prompt state as failure; do not invent Gate 2 cleanup.
- Keep the event loop alive through drain completion; aboutToQuit cannot initiate and finish asynchronous drain alone.
- Prevent dual execution by adding no production signal/command connection in this stage.

## 10. Deferred responsibilities

### Gate 1
InteractionGateway, NoxInteractionController, fixed UI/voice ports, context/session generation and TTL, ingress envelope/receipt, capture/deliver, submission idempotency, signal wiring, action allowlist, structured project intent and canonical target resolution.

### Gate 2
Production confirmation presenter, prompt display, accept/reject UI, expiry rendering, stale-click behavior, chat replacement semantics and prompt task protocol.

### Gate 3
Full context cancellation fence and marker recovery, cancellation/final RUNNING gate races, prompt rejection reservation/control lane, dispatcher prompt cleanup ownership, confirmation terminal audit lifecycle, interaction retirement, cancellation/shutdown ordering and the full shutdown cancellation protocol. Stage 5.2-I supplies only generic worker/task/drain mechanics and must not claim these guarantees.

### Production behavior
No production handler registration, PROJECT_OPEN_PILOT, production dispatcher submission, project-opening migration, fallback removal, or other action/plugin/routine/chain/undo/timer/file/system/process migration. BOOTSTRAP_EMPTY remains default.

## 11. Reference audit and remaining blockers

### Decision status

Shadow has approved FIFO drain of all admitted work, asynchronous application quit after drain, and removal of supported raw dispatcher access. These are settled design inputs, not open decisions. `BOOTSTRAP_EMPTY` remains the production default.

### PermissionRuntime.dispatcher reference audit

The source search for `runtime.dispatcher` / `PermissionRuntime.dispatcher` found no production call sites. `noxapp/main.py:33` passes the runtime object to Nox; `noxapp/widget.py:64-68` stores the runtime, but neither accesses its dispatcher. The direct API is currently defined at `noxapp/permissions/runtime.py:214-218`.

Executable test references requiring migration are:

- `tests/test_permission_runtime.py:128-138` accesses `runtime.dispatcher` to submit into the intentionally empty runtime and assert `handler_unavailable`. Replace with an assertion that the empty profile exposes no dispatch method/property; dispatcher-specific no-handler behavior belongs in a test-only direct composition.
- `tests/test_permission_runtime.py:159-172` captures the raw dispatcher and submits after runtime close. Replace with runtime/coordinator lifecycle status assertions that admission is closed, without obtaining a dispatcher.
- `tests/test_permission_runtime.py:173-182` asserts the property raises after logger cleanup failure. Replace with closed/failed lifecycle and resource ownership assertions.

`tests/test_action_dispatcher.py` uses `self.dispatcher` from a test-local fixture created directly in the test class (e.g. lines 69-70); these are intentional direct dispatcher unit tests, not `PermissionRuntime` references, and need not be migrated. `review/STAGE_5_1_ACCEPTANCE_REVIEW.md:35` is historical evidence mentioning the old public property; it is not an executable call site and is outside this implementation's file list unless Shadow asks for contemporaneous review-document reconciliation.

### Remaining Stage 5.2-I blockers and future contract reconciliation

Stage 5.2-I has no unresolved architecture decision from the approved worker-ready and completion corrections. The accepted Gate 1–3 contract contains a shutdown sentence in §6.2 (around lines 343-345) saying queued work not yet started is canceled/removed on shutdown. Shadow has ruled that Stage 5.2-I drains every admitted task FIFO. Do not edit the accepted contract here; reconcile this wording before Gate 3 implementation. This future contract-reconciliation requirement is not a Stage 5.2-I blocker.

Implementation still requires separate authorization. Runtime tests must use direct test-only composition for fake handlers, not a public runtime handler-injection hook. The current production quit path calls `QApplication.quit()` in `noxapp/shell.py:84-92`; it must route through the close signal path, with Qt signal ordering and object teardown verified using a real QApplication test fixture.

## 12. Boundary

Stage 5.2-I is a separately reviewed queue/worker/runtime-lifetime foundation. It preserves the frozen empty production registry and current legacy action behavior. It does not complete Gate 1, Gate 2 or Gate 3, and does not protect any live Nox action. Wait for Shadow review and separate implementation authorization. The Gate 3 shutdown wording conflict in section 11 must be resolved before that later gate is implemented.

## 13. Correction pass: admission and cleanup invariants

The following implementation details supersede earlier admission and release descriptions above. They are Stage 5.2-I infrastructure corrections only; they do not add ingress, handlers, or production submissions.

### In-flight admission reservation

`DispatchCoordinator.admit_request()` reserves an admission under `_condition` before calling `SourceAuthority.lease_context()`. The coordinator lock is released for authority work. Queue capacity is reserved by checking `len(_queue) + len(_admission_reservations)` atomically; task insertion converts the reserved slot into a queued task under the same condition lock. A reservation is settled exactly once. The worker waits in DRAINING while any admission reservation remains. On a rejected admission, candidate lease release happens outside the coordinator lock; the reservation is removed only after release succeeds or the exact lease is stored in `_lease_ledger`. If ledger insertion itself cannot be established, the reservation retains the lease and remains unresolved, preventing worker/resource finalization.

Admission beginning before shutdown does not automatically mean task admission. If shutdown commits DRAINING before task insertion, the task is rejected, and the worker waits for candidate cleanup or a recorded unresolved lease. An insertion completed before DRAINING is an admitted FIFO task and is drained.

### Independent lease retry records

`_LeaseCleanupRecord` stores the exact lease and retry count independently of `_TaskRecord`. Cleanup is limited by `LEASE_RELEASE_MAX_ATTEMPTS` (two total attempts). A failed cleanup is retained and moves the coordinator to FAILED_DRAINING; after the bound, the worker exits without spinning, while the unresolved lease prevents logger close and audit-owner release. A release retry never re-enters the handler. A lease record may exist without a task record after task-accounting insertion failure.

### Startup-abandoned dispatcher shutdown

The abandoned worker still returns without dispatcher, logger, or task-queue access. After queued `QThread.finished` delivery and successful `wait(0)`, the coordinator confirms `ActionDispatcher.shutdown()` before logger closure if the worker did not do so. This is limited to the startup-abandoned path: the coordinator never committed ACCEPTING, so no coordinator task, prompt, or worker dispatcher operation could have been admitted. If dispatcher shutdown fails or raises, the coordinator remains FAILED_DRAINING and retains the logger and audit-path owner. The production runtime has no supported direct dispatcher accessor or submission route; direct hostile/in-process access is outside this API guarantee.

### Constructor rollback and logger confirmation

Runtime constructor rollback closes the logger before releasing audit-path ownership and verifies `logger.closed`. If dispatcher shutdown is not confirmed, logger closure is not attempted. If logger closure or owner release is uncertain, the partially constructed runtime and dependency references are retained in the runtime's unresolved-construction registry and marked FAILED_DRAINING; constructor failure is not reported as successful cleanup. If no dispatcher was constructed, tests verify that logger closure followed by owner release is sufficient. If a worker may have started, synchronous constructor rollback does not touch its dependencies; references remain retained for coordinator lifecycle handling.

### Audit-path release uncertainty

`AuditPathOwnership.release_state` distinguishes `OWNED`, `RELEASED`, `UNLOCK_UNCERTAIN`, and `CLOSE_UNCERTAIN`. An OS unlock exception is ambiguous: the OS may have changed the lock before returning the error. The stream reference and same-process path reservation are retained, but `owned` becomes false because continued cross-process ownership cannot be proven; repeated release does not issue a speculative second unlock or close. After successful unlock, a close failure is also reported as uncertain; the file reference and local path reservation remain, and a later close retry may establish `RELEASED`. In this close-failure case the OS lock was already unlocked, so another process may acquire it; local bookkeeping is not evidence of cross-process ownership. Successful release is reported only after the stream positively reports `closed`. A process crash/forced termination releases OS resources according to platform handle semantics and is outside graceful cleanup guarantees.

### Correction regression coverage

`tests/test_permission_qt_dispatch.py` covers blocked lease acquisition across DRAINING; failed candidate release and retained audit resources; concurrent admission/shutdown settlement; task-accounting insertion failure plus candidate-release failure with exactly two bounded release calls and no handler call; startup abandonment with confirmed dispatcher shutdown; and startup abandonment with dispatcher-shutdown failure retaining resources. The capacity test uses an event-owned handler release rather than a short handler timeout. `tests/test_permission_runtime.py` covers constructor logger-close failure retention, the no-dispatcher construction case, OS unlock failure, stream-close failure/retry, combined unlock/close failure, idempotent repeated release, and existing cross-process exclusion.

The accepted Gate 1-3 contract has not been edited. Its previously documented shutdown wording conflict remains deferred to Gate 3 reconciliation.


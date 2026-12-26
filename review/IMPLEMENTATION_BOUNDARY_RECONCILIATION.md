# Nox Implementation Boundary Reconciliation

**Repository:** `D:\DEV\Nox`  
**Mode:** Planning reconciliation only. No implementation, tests, playback or dependency changes were performed.  
**Plans reconciled:** [Stage 5.2-I](/D:/DEV/Nox/review/STAGE_5_2_I_IMPLEMENTATION_PLAN.md) and [Speech Lifecycle](/D:/DEV/Nox/review/CHARACTER_SPEECH_LIFECYCLE_IMPLEMENTATION_PLAN.md).

## 1. Final subsystem ownership

| Scope | Owner | Owns | Does not own |
|---|---|---|---|
| Application composition and final quit gate | Nox Core composition root in `noxapp/main.py` | Routes all graceful quit requests, requests participant shutdown, tracks only participant completion, calls final `QApplication.quit()` once all participants close | Dispatcher admission details, logger/audit ownership, Speaker backend operation state |
| Permission runtime | `noxapp/permissions/runtime.py` composing one `DispatchCoordinator` in `noxapp/permissions/qt_dispatch.py` | Frozen empty production registry, one dispatch worker, FIFO task queue, permission-runtime DRAINING state, dispatcher shutdown, task/lease accounting, logger close and audit-path ownership release | Final application quit or UI/character behavior |
| Speech Core | Codex Core: `speech.py`, `conversation.py`, `listening.py`, `widget.py` | Utterance tokens, serialized Speaker operations, producer-busy state, listening admission and truthful backend capability use | Character rendering/animation implementation or permission authorization |
| Speech backend adapter | Codex Core, behind Speaker's narrow backend interface | Platform operation handles, start/cancel linearization, producer-quiescence evidence and adapter close | UI state, application quit, or claiming acoustic silence |
| Character presentation | Claude: `art_svg.py`, `art_v2.py`, `sprites.py`, `paint.py` and Claude-owned character packages | Rendering, visual effects, expressions and presentation response to agreed events | Core utterance ownership, backend handles, microphone control, application shutdown or permission infrastructure |
| Shared presentation configuration | Jointly coordinated: `constants.py`, `theme.py` | Shared names/configuration only after explicit agreement | Independent unilateral changes that alter Core or Character contracts |

No reviewed implementation plan authorizes changes to Character-owned files. Character presentation hooks are not part of either plan. The core `widget.py` may emit a presentation event in a later separately reviewed integration, but this reconciliation does not authorize such a hook.

## 2. One application shutdown composition

The application has one composition-root quit gate. It is the only code allowed to make the final Qt quit call. Subsystems retain their local resource lifecycle, but none can terminate the application or impersonate another subsystem's completion.

```text
Tray Quit / Nox close request / accepted Qt quit request
                         |
                         v
       ApplicationShutdownGate (main.py, GUI thread)
        - idempotently stops new app-level shutdown requests
        - requests subsystem shutdown once
        - tracks participant completion only
              |                         |
              v                         v
 PermissionRuntime participant      Speaker participant
 DispatchCoordinator:               Speaker serial scheduler:
   reject new task admission          stop new speech admission
   drain admitted tasks FIFO          resolve/discard queued synthesis
   dispatcher.shutdown()              wait producer quiescence/natural end
   run returns                         close backend and worker returns
   QThread.finished + join             QThread.finished + join
   close logger / release audit        queued participant completion
   queued participant completion       |
              \                         /
               v                       v
       ApplicationShutdownGate observes all participants closed
                         |
                         v
             QApplication.quit() exactly once
                         |
                    app.exec() returns
```

`DispatchCoordinator` remains the sole owner of permission worker admission, FIFO drain, dispatcher shutdown, logger closure and audit-path release. `Speaker` owns speech operation state and backend cleanup. `ApplicationShutdownGate` does not duplicate either state machine; it only forwards shutdown requests and gates the final application quit on their completion. `aboutToQuit` is too late to initiate asynchronous shutdown and is only a final invariant check/reporting point.

### 2.1 Quit-route inventory and required routing

Verified current source behavior:

- `noxapp/shell.py:52` tray menu and `shell.py:179` context menu both call `ShellMixin.quit_app()`; `shell.py:84-92` currently calls `QApplication.instance().quit()` directly. Future behavior routes both to the application gate.
- No other production `QApplication.quit()`, `app.quit()`, `QCoreApplication.exit()`, `os._exit()` or general `exit()` call was found. The only current application quit call is the Shell path above.
- `noxapp/main.py:29` calls `setQuitOnLastWindowClosed(False)`. Preserve this so closing/hiding the overlay or auxiliary windows does not become a bypass.
- Nox currently has no `closeEvent`. A future Nox close event routes through the gate and delays accepting/finishing the close until participant completion.
- `noxapp/player/window.py:231-233` has a close event that invokes player `_shutdown()` then the base handler. This closes the player, not Nox; it is not an application quit path and must remain separate.
- `main.py:49` connects `aboutToQuit` to runtime cleanup. This existing synchronous pattern must be replaced for worker-based drain: the gate starts before aboutToQuit, and the event loop remains active until participants close.
- `main.py:38,55` startup exception `sys.exit(1)` and `main.py:58` post-`app.exec()` `sys.exit(exit_code)` are process exits. Before any runtime worker starts, startup failure can exit after ordinary cleanup. If runtime/worker construction occurred or thread state is uncertain, do not call `sys.exit` until the gate receives safe close completion. `sys.exit` after the event loop is allowed only after gate-approved final quit.
- Qt/platform session-manager or OS shutdown requests need platform validation. Route interceptable Qt quit requests through the gate. If a supported platform delivers an un-interceptable forced termination, classify it as outside graceful shutdown; do not claim participant drain or resource cleanup.

After migration, a repository check/test must enforce that only `ApplicationShutdownGate` makes a direct final Qt quit call. Direct calls from widgets, shell actions, plugins, PlayerWindow and speech code are prohibited.

## 3. QThread and lease guarantees in Stage 5.2-I

### Worker lifecycle

1. The runtime/coordinator constructs the QThread object on the GUI thread. Its QObject affinity remains the GUI thread. `run()` executes on the worker OS thread and does not call GUI-affinity QObject methods. Connect built-in `QThread.finished` to the coordinator with queued GUI-thread delivery before start.
2. Under the sole coordinator startup lock, record `startup_state=STARTING` and a monotonic five-second `startup_deadline` before invoking `QThread.start()`. PyQt6 `QThread.start()` is a void call with no success boolean. The GUI startup function invokes `start()`, catches any exception, and only then performs readiness adjudication. Because the same GUI-thread call stack owns both the call/exception handler and final decision, ACCEPTING cannot be committed before `start()` returns normally.
3. The worker performs only local initialization, then takes the same lock. If state is still STARTING and monotonic time is strictly before the deadline, it records `ready_at`, directly sets a `threading.Event`, and waits on the coordinator Condition. It performs no dispatcher/logger/task operation until the coordinator admits it. If the deadline has passed, or it observes `FAILED_DRAINING/startup_abandoned`, it exits without setting readiness or touching permission resources.
4. If `QThread.start()` raises while coordinator state remains STARTING, the exception wins even if `ready_at` and the Event were already recorded. Under the lock, move `STARTING -> FAILED_DRAINING`, record startup failure and abandonment, permanently reject admission, and notify the Condition. The waiting worker observes failure and exits without dispatcher/logger/task-queue access. A ready timestamp cannot override an exception. If an exception were observed after another state had been committed, that would violate the GUI-thread serialization invariant; fail closed, close admission through runtime failure handling and retain resources rather than report startup success.
5. Only after `start()` returns normally does the coordinator wait on the Event, for the remaining time until the original deadline (`max(0, startup_deadline - monotonic_now)`). Do not begin a fresh five-second timeout after `start()` returns. Then, under the same lock, choose exactly one transition from STARTING: `STARTING -> ACCEPTING` only if `ready_at < startup_deadline`, `QThread.isRunning()` is true and `QThread.isFinished()` is false; otherwise `STARTING -> FAILED_DRAINING`, recording startup abandonment/failure and permanently closing admission. Notify the Condition. If the Event wait times out but readiness was committed before the deadline, readiness wins; a worker entering at/after the deadline cannot set the Event. No interleaving can commit ACCEPTING after recorded abandonment.
6. The worker enters normal FIFO execution only after observing ACCEPTING under the Condition. If timeout wins and a late worker enters `run()`, it sees FAILED_DRAINING/startup_abandoned and returns without dispatch, logger or queue access. The coordinator retains worker and dependencies until safe termination; it does not destroy resources on timeout.
7. After admitted work drains FIFO, worker calls dispatcher shutdown, performs no further dispatcher/logger operation, and returns from `run()`. Coordinator observes built-in `QThread.finished` through queued delivery, then checks `wait(0)`. If not joined, it keeps the event loop active and schedules another nonblocking check. Only confirmed native termination permits logger closure and audit ownership release. Then PermissionRuntime reports closed and the application gate may count it complete. Destroy the QThread QObject only on its GUI affinity thread after join.
8. If startup raises, times out, the worker is already finished unexpectedly, or status is inconsistent, fail closed. If the worker may have started, retain a runtime object in FAILED_DRAINING and register it with the application gate so the GUI event loop can deliver finished/join cleanup. If state is uncertain or the worker never reaches safe termination, retain all resources and remain unresolved. No synchronous dispatch fallback or forced cleanup is allowed.

### Deterministic startup tests

Use Events/Barriers, an injected monotonic clock and bounded waits/joins (no arbitrary sleeps) to prove: worker entry immediately before timeout; worker entry immediately after timeout; readiness versus timeout attempting to win concurrently; readiness recorded and Event set before a subsequent `QThread.start()` exception, with the exception winning and the waiting worker exiting without dispatcher/logger/queue access; timeout abandonment followed by worker exit with no dispatcher access; no admission or task processing after abandonment; successful readiness allowing normal admission; worker never reaching safe terminal state; and logger/audit ownership staying held until queued `QThread.finished` plus confirmed `wait(0)` termination.

### Lease failures

Current `SourceAuthority.lease_context()` can return `None`, and `_ContextLease` has no explicit release method. The Stage 5.2-I plan therefore requires a narrow idempotent task-context lease release primitive/wrapper and coordinator-owned lease cleanup ledger.

- Acquire failure: deny with no task. An ambiguous acquisition remains represented in a cleanup ledger and fails closed.
- Transfer failure: no accepted result; preserve the candidate lease and partial accounting in the coordinator ledger, rollback only if proven. Otherwise fail admission and retain resources.
- Release failure: record `LEASE_RELEASE_PENDING`, do not mark accounting removed, do not admit additional work, and do not close logger/release audit ownership. Retry only an explicitly idempotent release. Never rerun an already-executed handler.
- Shutdown drains already-admitted FIFO tasks even if a lease cleanup fails. Runtime cannot report CLOSED until all lease ownership is verified released. If recovery cannot be proven, remain failed/draining.

## 4. Speech state ownership and behavior

The Speech Lifecycle plan has five stages with separate meanings:

- **Stage A — Core utterance ownership:** monotonic token and stale-callback protection; one Speaker-owned serial operation scheduler; no change to `listening.py` or microphone behavior. A canceled synthesis may finish later, but its result is discarded before playback. A newer request waits in scheduler order; old callbacks cannot mutate it.
- **Stage B — backend operation abstraction:** operation handles, exact start/cancel admission, capability validation records and producer-quiescence acknowledgment. A capability flag or installed package does not enable cancellation.
- **Stage C — adapters:** Windows `winsound` and pyttsx3 remain non-interruptible fallbacks; tracked Popen for macOS/Linux only after adapter review; sounddevice remains optional and requires a separate version-specific validation task.
- **Stage D — listening/barge-in:** after Stage A/B and relevant adapter validation, Core invalidates logical ownership immediately. Recorder capture starts only when the matching producer cannot submit more audio or ended naturally. Unsupported/unresolved operations defer capture. Stage A alone does not fix microphone behavior.
- **Stage E — shutdown participant:** Speaker stops admission, accounts synthesis/playback operations, waits for producer quiescence/natural end, closes backend resources, joins its worker, and signals participant completion. It never calls QApplication.quit().

These are not interchangeable states: logical cancellation is not synthesis completion; synthesis completion is not playback producer quiescence; either is distinct from speech queue advancement; none by itself admits microphone capture. Estimated duration and stop-request acceptance release no busy gate. Acoustic silence is never claimed.

Adapter cancellation is enabled only if an approved code-owned validation record exactly matches adapter ID/contract version, platform, relevant dependency versions, validated operation semantics and test-evidence revision. Missing/mismatched evidence disables cancellation and selects the preserved non-interruptible fallback. sounddevice package presence or microphone use alone is insufficient.

## 5. Shared files and edit coordination

| File(s) | Stage 5.2-I | Speech stages | Conflict/control |
|---|---|---|---|
| `noxapp/main.py` | Owns application quit gate and participant completion, runtime drain bridge | Stage E registers Speaker as participant; no second gate | Implement/review the gate once in Stage 5.2-I; Speech E extends participant registration only. |
| `noxapp/widget.py` | Quit request/close bridge to main | Stage A signal wiring/state initialization; Stage D deferred listening; Stage E participant notification bridge if needed | Serialize changes; one Core owner, no Character rendering edits. |
| `noxapp/shell.py` | Tray/context quit requests route to gate | No speech backend ownership | Stage 5.2-I only. |
| `noxapp/permissions/runtime.py`, `qt_dispatch.py`, `models.py` | Runtime composition, worker, explicit task lease lifecycle | No speech changes | Permission Core ownership only; no Speaker dependency. |
| `noxapp/speech.py` | No Stage 5.2-I edits | Stages A/B/C/E: scheduler, handles, adapters and participant method | Speech Core only; do not call app quit or own audit resources. |
| `noxapp/conversation.py` | No Stage 5.2-I edits | Stage A token state; Stage D listening coordination | Core-owned; no Character drawing hooks. |
| `noxapp/listening.py` | No Stage 5.2-I edits | Stage D only | Preserve existing behavior until Stage D is independently authorized. |
| `noxapp/paint.py`, `art_v2.py`, `sprites.py`, Character packages | No edits | No edits | Claude-owned; outside both plans. |
| `noxapp/constants.py`, `theme.py` | No edits | No edits | Shared; explicit coordination required for any later contract change. |
| Permission and speech test files | Stage 5.2-I new/extended queue, lifecycle and lease tests | Speech lifecycle, scheduler, adapters, listening and shutdown tests by stage | Keep fake handlers/audio only; no real PC actions or playback. |

The preferred implementation order is sequential, not parallel, for files shared by plans. Complete/review Stage 5.2-I's main/widget quit bridge before Speech Stage A edits widget; Stage E must use that existing `ApplicationShutdownGate`. Speech Stage A does not edit listening behavior, allowing its token/state tests to pass independently.

## 6. Dependency ordering and stage entry gates

1. **Independent review and separate authorization:** neither plan itself authorizes implementation. Shadow must authorize each implementation stage after reviewing the relevant plan.
2. **Stage 5.2-I infrastructure:** establishes the bounded dispatch worker, task/lease accounting, empty runtime and application quit gate. BOOTSTRAP_EMPTY remains default; no production action submission/handler is introduced. Its tests must demonstrate FIFO drain, startup/finished delivery, lease failure handling, and retained audit ownership.
3. **Speech Stage A:** may begin after shared `widget.py` composition work is merged/reviewed (or an explicit coordinated edit order is approved). It requires fake-only tests for token ownership, the one serial Speaker scheduler, canceled synthesis followed by a newer request, exactly-once completion and normal `min_end` behavior. It does not modify listening or claim barge-in.
4. **Speech Stage B:** depends on A. It must freeze operation ID, start/cancel, terminal result and validation-record contracts. No adapter advertises cancellation from a boolean/package probe.
5. **Speech Stage C:** depends on B. Each adapter is independently validated. sounddevice specifically requires a prior version-specific callback/stop/abort/close/thread-safety validation task and evidence record. No optional package installation is part of this plan.
6. **Speech Stage D:** depends on A and B, plus the validated status of each adapter it may interrupt. It may safely defer listening on all non-interruptible backends; immediate listening is enabled only for validated producer-quiescent cancellation.
7. **Speech Stage E:** depends on Stage 5.2-I's `ApplicationShutdownGate`/participant contract and all active speech operation state being tracked. It registers Speaker into that gate; it does not create another application shutdown authority.
8. **Permission Gate 1 and later:** remain separately authorized. Stage 5.2-I does not activate `PROJECT_OPEN_PILOT` or protect production actions. The existing Gate 1–3 contract's shutdown wording conflict must be reconciled before Gate 3 implementation, but does not block Stage 5.2-I's approved FIFO drain foundation.

## 7. Unresolved decisions and limitations

- Platform/session-manager quit interception must be verified on supported operating systems. If a platform cannot defer a forced OS quit, that event is not a graceful shutdown and must not be represented as one.
- Popen direct-child reaping establishes operation quiescence only if exact executable behavior is validated as single-process; otherwise the adapter must control/confirm relevant descendants or remain unresolved. Hardware buffering is not acoustic silence.
- sounddevice/PortAudio cancellation is unvalidated and optional. Until a matching evidence record exists, no sounddevice cancellation capability is enabled.
- Non-interruptible or hung backend calls can keep speech and application shutdown pending indefinitely. No timeout or thread kill may counterfeit completion.
- The Gate 1–3 contract says queued work may be canceled on shutdown while Shadow approved FIFO drain for Stage 5.2-I. Preserve the accepted contract unchanged in this task; reconcile its text before Gate 3 implementation. This is a future contract task, not a Stage 5.2-I blocker.

## 8. Explicit authorization gates

- **Current status:** planning only. No source changes, test changes, playback experiments, package installs or production behavior changes are authorized by these documents.
- **Stage 5.2-I:** requires separate Shadow implementation authorization after independent review of the revised plan. Production remains BOOTSTRAP_EMPTY.
- **Speech A–E:** each stage requires separate authorization and its preceding stage's acceptance criteria. Backend capability claims require evidence before enabling cancellation.
- **Character integration:** requires its own API/ownership review. No character package integration or renderer change is authorized here.
- **Production action migration / permission Gate 1–3:** remains outside these plans and requires its own explicit authorization and contract reconciliation.

## 9. Work record

This document and the two plan updates are documentation only. No source code, tests, configuration, user data, dependency manifests, Character-owned files or accepted Gate 1–3 contract were changed. No tests were run.

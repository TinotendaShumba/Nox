# Nox Stage 5.2 Gate Dependency Proposal

**Repository:** `D:\DEV\Nox`  
**Status:** Proposal for Shadow review; no implementation authorization requested here.

## 1. Executive recommendation

Adopt **Approach B: re-sequence a narrowly scoped coordinator/worker infrastructure prerequisite before Gate 1**. This prerequisite is the implementation content of Approach A, but making it an explicit reviewed stage prevents Gate 1 from absorbing forbidden Gate 3 work. A useful label is **Stage 5.2-I: Dispatch Infrastructure Foundation**; the label is only a proposal and does not change the accepted contract.

The prerequisite should provide the one bounded serial worker, task admission/accounting, task-scoped context leases, worker result delivery, and a drain-safe runtime lifecycle. It must contain no production handler, no pilot profile activation, and no production action route. Then Gate 1 can implement the gateway and make `capture_event()` atomically place an ingress task into the already-existing coordinator queue. Gate 2 can own prompt presentation and acceptance/rejection UI. The remaining Gate 3 work can complete the cancellation/control lane and lifecycle integration against the worker foundation.

This recommendation preserves the contract’s guarantees. It does **not** authorize production use of `PROJECT_OPEN_PILOT`, handler registration, or migration of `project.open_code`.

## 2. Precise technical dependency

### Accepted contract requirement

The accepted contract makes `capture_event()` the single admission linearization point. Under coordinator synchronization, it must reserve an idempotency slot, validate session and shutdown state, reserve capacity, and insert one immutable `DispatchTask` into bounded queue and task accounting before returning an admitted receipt (§§4.2, 6.1; especially contract lines 153, 267–281). A single worker must consume that admitted task asynchronously; `deliver(envelope)` is lookup-only (contract lines 240–247, 271–283). Normal capacity is 32 queued tasks plus one active task, with fail-closed overload receipts.

This is coupled to lifecycle requirements: task admission retains a context lease; session close defers context retirement until queued/active tasks and their audit work finish; runtime logger and audit ownership remain live until drain completes (contract §§4.3, 6.1–6.3, 8). These conditions cannot be implemented by an ingress facade alone.

### Current repository behavior

- `noxapp/permissions/runtime.py:154-176` constructs authority, registry, policy, confirmation manager, logger and dispatcher. It freezes an empty `ActionHandlerRegistry` before dispatcher construction (`runtime.py:172-175`).
- `noxapp/permissions/runtime.py:198-212` validates wiring, including that the handler registry is frozen and empty. `BOOTSTRAP_EMPTY` behavior is therefore the current production baseline.
- `noxapp/permissions/dispatcher.py:254-260` invokes submission synchronously in the caller’s thread. Its submit path performs audit and confirmation work synchronously (`dispatcher.py:269-375`). `accept()` and `reject()` are also direct synchronous entry points (`dispatcher.py:377-435`).
- `noxapp/permissions/dispatcher.py:461-506` closes admission and cleans prompts/contexts synchronously, and explicitly says it does not implement asynchronous worker draining (`dispatcher.py:464-466`).
- `noxapp/permissions/runtime.py:228-248` closes the dispatcher, then logger, then audit ownership, without tracking external active dispatch calls.
- Existing tests in `tests/test_permission_runtime.py` cover empty-handler startup, handler-unavailable denial, dependency wiring and synchronous idempotent close. `tests/test_action_dispatcher.py` exercises dispatch and races using direct calls/threads, but does not test a runtime-owned bounded Qt worker queue or queue-drain lifecycle.

There is no coordinator/worker that can consume a task after Gate 1 capture. A queue-only implementation has no consumer and would strand admitted tasks. Calling `ActionDispatcher.submit()` in `capture_event()` would violate the contract and execute synchronous audit/permission work on GUI ingress. Enqueuing later from `deliver()` violates the lookup-only guarantee. Therefore a worker/coordinator prerequisite is unavoidable if the accepted semantics remain unchanged.

## 3. Evaluation of the three approaches

### Approach A — infrastructure prerequisite

**Description:** First implement the minimum runtime-owned bounded queue, serial worker and accounting needed by contract §§6.1–6.3. Do not create Gate 1 sessions or connect production ingress yet. After independent review, implement Gate 1 on top of this foundation.

**Advantages:** It directly resolves the missing dependency and keeps infrastructure review separate from ingress identity and target-resolution review. It allows deterministic worker, overload, exception and drain tests before ingress can submit tasks.

**Risks:** If called “Gate 1 groundwork,” scope can silently expand into all Gate 3 behavior. The worker also needs typed task operations and a safe test seam; a generic callback queue would violate the contract’s prohibition on arbitrary callables. Runtime ownership changes must not register handlers or activate ingress.

**Assessment:** Technically viable and necessary, provided Shadow separately authorizes it and the task vocabulary remains limited to contract-defined operations (`submit`, later `accept`/`reject`, context cleanup), not arbitrary callables.

### Approach B — re-sequence gates

**Description:** Establish an explicit Stage 5.2-I infrastructure prerequisite (the narrow work in Approach A), then proceed with Gate 1, Gate 2 and remaining Gate 3 integration. Keep the current contract text authoritative until Shadow accepts a sequencing amendment; this proposal itself does not revise it.

**Advantages:** It is the clearest project-control answer. It acknowledges that the accepted Gate 1 semantics depend on worker infrastructure without pretending that worker implementation is Gate 1. It provides an independent acceptance boundary before the gateway depends on it. Gate 1 remains focused on trusted identity, sessions, capture/idempotency and project intent validation.

**Risks:** The contract’s current numbering and some Gate 3 tests overlap with the prerequisite. Shadow must decide which worker lifecycle guarantees move into Stage 5.2-I and which cancellation/control-lane requirements remain for Gate 3. Until then, no source change should start.

**Assessment:** **Recommended.** This is the safest and smallest sequence in governance terms. Its implementation scope is Approach A, but the explicit stage boundary avoids a hidden contract change.

### Approach C — revise Gate 1 to avoid the worker

**Possible variants considered:**

1. Let `capture_event()` synchronously call the dispatcher. Rejected: violates the worker ownership contract and places synchronous audit/dispatcher work on the GUI thread.
2. Let capture record a receipt and let `deliver()` enqueue later. Rejected: violates the contract that capture is the only admission decision and `deliver()` is lookup-only; it also makes the original receipt ambiguous and can turn a recorded queue-full result into later execution.
3. Have capture append to an ingress-side queue with no worker yet. Rejected: creates admitted tasks with no consumer and no defined completion, lease release or audit lifecycle.
4. Return “accepted” as a reservation, then enqueue in Gate 3. Rejected under the accepted contract: capture must return only after a task is actually inserted and accounted for, and acceptance must not be acknowledged without task admission.

A truly different design could make Gate 1 create only *validated, non-admitted drafts* and defer task admission until a later gate. That would change the established receipt/admission semantics, idempotency record meanings, queue-full behavior, and event-boundary guarantee. It would require explicit Shadow approval and a revised contract; it is not a compliant workaround.

**Assessment:** Not acceptable while preserving the accepted guarantees. Approach C does not remove the dependency without weakening or changing the contract.

## 4. Recommended minimum infrastructure prerequisite

The prerequisite should be a small coordinator, not a general-purpose job framework.

### Components and responsibilities

1. **`DispatchCoordinator`** — owns the bounded normal queue, queue reservations, task accounting, session admission state, idempotency table, prompt-control reservations when introduced, and shutdown phase under one coordinator lock. It admits immutable typed task data only. It does not evaluate permission policy or invoke arbitrary callback functions.
2. **One runtime-owned `QThread` worker** — consumes already-admitted task records serially. For the foundation stage it supports only an internal typed operation protocol and a fake-handler/test profile. The worker invokes the existing dispatcher API for authorized operation types; it never contains a second authorization implementation.
3. **Task record and lease accounting** — each admitted task has one internal task key, one immutable payload, one session/context generation, and one task-scoped authority lease. Admission transfers lease ownership exactly once; queue rejection releases the untransferred candidate lease. Completion, pre-dispatch cancellation and exceptions release task accounting exactly once.
4. **Queued result channel** — immutable result/status objects return to the GUI thread through Qt queued signals. The worker receives no widget pointer.
5. **Runtime drain state** — runtime stops admission, drains/cancels queued work according to the accepted contract, observes worker completion, and only then permits dispatcher shutdown, logger close and audit-path ownership release. If a running handler does not return or a required cleanup is unresolved, remain DRAINING; never close audit resources underneath it.
6. **Test-only composition factory/profile** — tests can construct a coordinator with fake handlers and controlled audit storage. Normal application composition continues to use `BOOTSTRAP_EMPTY`; no phrase/config/file-existence selector is added.

### Explicit non-goals for this prerequisite

- No `project.open_code` production handler or handler registration.
- No switch from `BOOTSTRAP_EMPTY` and no pilot activation.
- No connection of real user signals to an action-producing gateway.
- No replacement of the existing confirmation UI.
- No plugin, routine, chain, undo, file, process or other action migration.
- No cross-process logger redesign; preserve existing runtime audit-path ownership behavior and keep its owner alive through worker drain.

## 5. Staged sequence and acceptance criteria

### Stage 5.2-I — Dispatch infrastructure foundation (requires separate authorization)

**Likely changes:** add `noxapp/permissions/qt_dispatch.py`; adjust `noxapp/permissions/runtime.py` to own the coordinator/worker lifecycle; adjust `noxapp/main.py` only as needed for nonblocking worker completion and final close. Tests use an explicit fake/test composition and temporary audit paths. `BOOTSTRAP_EMPTY` remains the normal/default profile.

**Acceptance criteria:**

- Exactly one worker executes one admitted task at a time.
- At most 32 normal tasks are queued, plus one active task; the bound is enforced atomically, with no silent replacement or partial admission.
- Worker task types are controlled immutable data; no public arbitrary callable execution route is added.
- Task accounting and context leases are acquired/transferred/released exactly once on success, denial, exception, queue rejection and queued cancellation.
- UI-facing submission cannot invoke dispatcher synchronously; worker results return via queued Qt delivery.
- New work is rejected after DRAINING linearizes.
- Runtime/logger/audit ownership do not close until worker and all audit attempts are finished. A stuck handler leaves runtime in DRAINING; no unsafe thread termination or timeout-based close.
- Empty production profile, existing legacy route behavior, configuration and user data are unchanged.
- Tests prove the above with barriers/events and fake handlers/writers, not sleeps or real PC actions.

### Gate 1 — Trusted ingress and interaction sessions

Build the runtime-owned gateway, fixed UI/voice ports, opaque sessions, source-bound capture, immutable envelopes/receipts, bounded idempotency, generation/TTL and strict project intent/target validation on top of the reviewed coordinator. `capture_event()` atomically enqueues through the coordinator; `deliver()` remains lookup-only.

**Acceptance criteria:** all Gate 1 tests in contract §11 pass, including exact one-capture wiring, duplicate/replay receipts, admission saturation, session/cancellation races, path containment/symlink rejection, `BOOTSTRAP_EMPTY`, and no handler activation. Do not make a production action route call the new path unless a separate migration is approved.

### Gate 2 — Confirmation UI

Only after Gate 1 review, connect prompt view and opaque prompt decisions to Qt. The dispatcher/manager remains authoritative for policy, expiry and authorization. UI timers never authorize. No replacement of legacy prompt flows should occur until the exact action path is selected and old/new ownership cannot both execute it.

### Remaining Gate 3 — cancellation, task and shutdown integration

Complete the accepted prompt rejection/control reservation, fast cancellation fence and marker recovery, context retirement, task drain, unresolved cancellation and shutdown state machine. Some lifecycle primitives are necessarily present in Stage 5.2-I; Gate 3 must finish and independently verify the cross-component behavior rather than duplicating the worker.

### Production action migration and activation

This remains later and separate. Registering a handler, switching production profile, routing the legacy project-open phrase into the dispatcher, and removing its direct fallback require explicit review/approval. `BOOTSTRAP_EMPTY` stays the default until then.

## 6. Exact likely file map

| File | Proposed stage and change |
|---|---|
| `noxapp/permissions/qt_dispatch.py` (new) | Stage 5.2-I: bounded coordinator, typed task records, one serial worker, queued result delivery, tracked drain state. |
| `noxapp/permissions/runtime.py` | Stage 5.2-I: own infrastructure lifecycle; preserve empty handler registry and existing dependency identity validation; close logger/ownership only after safe drain. Later Gate 1 adds gateway and ports. |
| `noxapp/main.py` | Stage 5.2-I: minimal worker completion/drain hook only if required by Qt lifecycle. Keep profile explicitly empty. |
| `noxapp/permissions/ingress.py` (new) | Gate 1: gateway, session facade, source-bound ports, immutable ingress records and project target resolver. |
| `noxapp/widget.py` | Gate 1 controller injection/wiring only after reviewed design confirms it does not duplicate or redirect live legacy action execution. |
| `noxapp/listening.py`, `noxapp/wake.py`, `noxapp/voice_in.py` | Gate 1 signal-origin wiring if existing signals cannot express source origin; all speech origins map to trusted `voice`. |
| `noxapp/permissions/registry.py`, `noxapp/permissions/handlers.py` (new) | Only a later approved pilot profile/action migration; do not change/register in Stage 5.2-I or Gate 1 foundation. |
| `noxapp/chat.py`, `noxapp/conversation.py`, `noxapp/commands.py`, `noxapp/pc_phrases.py`, `noxapp/pc_glue.py`, `noxapp/dev.py` | Gate 2/UI and later action migration only. Do not alter legacy project execution during the infrastructure prerequisite. |
| `tests/test_permission_qt_dispatch.py` (new) | Stage 5.2-I worker, capacity, accounting, Qt responsiveness and drain tests. |
| `tests/test_interaction_gateway.py` (new) | Gate 1 session, ingress identity, envelope/idempotency, intent and project resolution tests. |
| `tests/test_permission_runtime.py` | Extend empty-profile and drain-safe runtime lifecycle tests without enabling handlers. |
| `tests/test_project_open_integration.py` (new) | Only after pilot migration authorization; fake-handler integration and no-fallback proof. |

This is a likely, not final, file list. It should be reduced during implementation planning; no Character-owned or unrelated action-family files are in scope.

## 7. Required test plan

### Infrastructure prerequisite tests

- Capacity boundary: exactly 32 queued plus one active is admitted; next normal task gets `dispatch_queue_full`, no task record, no dispatcher call, and no loss/replacement of prior tasks.
- Concurrent admission barrier: many contenders at the boundary never exceed queue/task-accounting bounds; each issued idempotency key maps to one immutable result.
- Worker serialization: barrier-controlled fake handlers prove no overlap and FIFO consumption of admitted queue order.
- No GUI blocking: hold fake audit I/O on worker, then prove GUI-thread heartbeat/event delivery and coordinator cancellation marker responsiveness.
- Task lease accounting: lease transfer, queue rejection, pre-dispatch cancellation, handler exception and completion each release once; context cannot retire while task or audit is active.
- Failure injection: worker startup failure, task decoding failure, dispatcher exception, result-signal failure, logger failure, close request during active work, close with queued work, and cleanup-marker failure.
- Shutdown: verify DRAINING rejects admission, active handler remains tracked, logger and audit ownership remain open until worker completion, and unresolved work never produces a false closed result.
- Empty profile: default runtime has no handlers and cannot execute an action; infrastructure construction does not change `BOOTSTRAP_EMPTY` or legacy behavior.
- No arbitrary callable surface: only controlled task operations can be enqueued; no caller can register a callable or reach raw handler mappings.

### Gate 1 tests after prerequisite review

Run the Gate 1 list in contract §11. In particular, test capture enqueues once; duplicate `deliver()` never enqueues; queue-full receipt remains immutable after capacity frees; duplicate Qt signal wiring is prevented; same text from independent emissions gets distinct submission keys; and session generation/expiry/capacity fail closed.

### Gate 2/remaining Gate 3 tests

Retain the contract’s tests for atomic Yes reservation/decision claims, reserved No under full normal capacity, prompt terminal ownership, cancellation fence versus final RUNNING, marker retry/unresolved state, context retirement, and drain-safe shutdown. These do not move into Gate 1 merely because their shared coordinator substrate exists earlier.

## 8. Security risks and mitigations

| Risk | Mitigation / acceptance evidence |
|---|---|
| Infrastructure stage becomes an alternate execution path | Typed internal task protocol only; no arbitrary callback queue or UI access to dispatcher; fake test handlers only. |
| Queue admission acknowledged before actual enqueue | One coordinator lock owns capacity, task accounting, receipt finalization and queue insertion; result returned only after complete commit. |
| Duplicate delivery re-admits a task | Bounded idempotency table is independent of task accounting; lookup-only replay returns the original receipt, including queue-full. |
| Context closes while queued task holds authorization | Task-scoped lease is transferred at admission; context retirement waits for queued/active records and audit completion. |
| GUI blocks on audit or handler | All dispatcher/handler/audit calls happen only on the one worker; GUI does bounded in-memory admission and queued signal handling. |
| Shutdown closes logger under worker | Runtime drain owns logger/OS lock until worker completion and cleanup audits return; unresolved state stays DRAINING. |
| Empty profile accidentally changes to pilot | Explicit enum default remains `BOOTSTRAP_EMPTY`; no config, phrase or file-presence selection; tests assert no registered production handler. |
| New gateway and legacy route both process a project command | Do not connect action-producing ingress to production legacy signals until a separate migration changes the caller and removes direct fallback. Test no double-dispatch at that migration. |
| Thread safety is inferred from existing locks | Existing dispatcher/manager locks protect selected state only. Add coordinator-owned state and explicitly supported concurrent APIs; do not claim dispatcher-wide thread safety. |

## 9. Explicitly deferred functionality

- Production `project.open_code` registration, profile activation, route migration and removal of legacy fallback.
- Gate 2 confirmation presenter/accept/reject UI replacement.
- Gate 3’s full cancellation control lane, prompt rejection reservation, cancellation-marker recovery and final drain review beyond the minimum runtime infrastructure needed to keep audit resources alive.
- All other production actions, plugins, routines, chains, undo, timers and process/file/system execution routes.
- External project allowlisting and any change to the approved root policy.
- Cross-process audit locking changes or claims beyond existing runtime ownership of its resolved path.

## 10. Shadow review questions and decision requested

1. Approve or reject **Approach B**, with Stage 5.2-I as a separately authorized prerequisite before Gate 1 implementation.
2. Confirm the Stage 5.2-I boundary: coordinator/worker/task accounting/lease tracking/drain-safe runtime only, with no gateway, production signal routing, handler registration or pilot activation.
3. Confirm which cancellation and prompt-control requirements remain in Gate 3 after shared queue/drain substrate is established.
4. Confirm that production UI/voice signal wiring remains disconnected from action-producing ingress until a separately approved migration can preserve legacy project behavior without dual execution.

No source or test changes are proposed by this document, and no implementation is performed here. The accepted contract is not edited by this proposal.

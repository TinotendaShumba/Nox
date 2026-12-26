# Stage 4: Central ActionDispatcher proposal

**Architecture approved and implemented for fake handlers only. No production action or legacy execution path is changed by Stage 4.**

## Current implementation status

Stage 4 provides a fake-handler-only dispatcher. It is not connected to production PC actions, commands, routines, gallery chains, plugins, undo or timers. This is an incremental authorization scaffold, not complete mediation of Nox.

- `ActionRequest` freezes its parameters and stores the issued source name used in its fingerprint. `TrustedSource` rejects normal mutation; authority recognition also checks the originally issued name. Context IDs used by the dispatcher are opaque values issued by `SourceAuthority`.
- `ActionRegistry` validates source, exact parameter keys and validators. `PermissionPolicy` assigns GREEN/allow, YELLOW/confirm or RED/deny, and exposes synchronized registry/policy version checks.
- `ConfirmationManager` issues one-use GREEN and YELLOW authorization, reserves it, and atomically enters RUNNING after `execution_ready` is persisted. It validates request fingerprint, complete decision properties, context cancellation and registry/policy versions. It does not accept or call a handler callback.
- `ActionHandlerRegistry.freeze()` captures an immutable mapping snapshot. The supported registry API does not return handler callables. The dispatcher captures that snapshot and version at construction and rechecks the binding before the final gate. This is an application integrity boundary, not a sandbox against hostile Python code manipulating internals in-process.
- `ActionContext` prevents ordinary mutation of context identity and trusted source. Child submissions use the same issued context and source and are rejected after context cancellation.
- `ActionLogger` validates controlled action/source metadata and issued contexts. New events include a SHA-256 request fingerprint and lifecycle writes check request correlation, allowed transitions and event-specific reason codes. Old valid records remain readable; their lifecycle cannot be extended when they lack the fingerprint. Corrupt files remain untouched and fail explicitly.
- Audit request, confirmation acceptance and `execution_ready` writes are required before the final gate. Immediately before handler invocation the dispatcher captures the handler-entry timestamp; it persists `execution_started` after the handler returns or throws with that captured time. This keeps blocking I/O out of the gate-to-handler interval, but process termination during the handler can prevent that event from being persisted.

No claim is made that all existing production action routes pass through this dispatcher. The legacy pathway inventory below remains a migration plan.

## Proposed component diagram

```mermaid
flowchart LR
    UI[Chat / voice / command adapters] --> D[ActionDispatcher]
    R[ActionRegistry snapshot] --> D
    P[PermissionPolicy] --> D
    C[ConfirmationManager] <--> D
    L[Central ActionLogger] <--> D
    H[Dispatcher-owned handler map] --> D
    D -->|registered handler only| H
    H -->|child ActionRequest| D
    D -->|UI prompt/result| UI
```

Within this fake-handler scaffold, the dispatcher is the only supported route from `ActionRequest` to a registered handler. Production pathways still bypass it.

## Proposed interfaces and data models

The interfaces below describe the Stage 4 implementation and its intended use.

### `ActionDispatcher`

```python
class ActionDispatcher:
    def __init__(self, registry, policy, confirmations, logger, handlers, authority,
                 max_pending_prompts=1024): ...
    def submit(self, request: ActionRequest) -> DispatchResult: ...
    def accept(self, handle: str, request: ActionRequest) -> DispatchResult: ...
    def reject(self, handle: str) -> DispatchResult: ...
    def cancel_context(self, context_id: str) -> int: ...
    def submit_plan(self, plan: ActionPlan) -> DispatchResult: ...
```

It validates and classifies, resolves only an application-registered handler, coordinates confirmation, records audit events, obtains the final execution claim, invokes the handler outside all permission/registry/policy locks, and records terminal status. It never accepts a handler callable, caller-selected permission level, force flag, reusable approval boolean, or legacy direct-execution fallback.

### Handler registration

```python
Handler = Callable[[ActionRequest, ActionContext], HandlerResult]

class ActionHandlerRegistry:
    def register(self, action_id: str, handler: Handler) -> None: ...
    def freeze(self) -> None: ...
    def supports(self, action_id: str) -> bool: ...
```

Registration occurs only at the trusted application composition root before dispatcher construction. Duplicate IDs, unknown IDs, and missing handlers fail closed. The key is `action_id`; freeze captures an immutable snapshot and later public registration is rejected. Runtime handler reload/replacement is not supported. Plugins do not register handlers.

`ActionContext` is dispatcher-created and immutable: request ID, context ID, parent action ID, trusted source, cancellation handle, and a child-submission method. Child submission creates a new request and repeats registry/policy/audit/gate checks. It never exposes a host object or raw handler map.

### Results

```python
@dataclass(frozen=True)
class DispatchResult:
    status: Literal["completed", "confirmation_required", "denied", "cancelled",
                    "expired", "stale", "audit_failed", "handler_unavailable",
                    "failed", "partial"]
    request_id: str | None
    action_id: str
    permission_level: PermissionLevel | None
    value: object | None
    error_code: str | None       # controlled code only; no raw exception text
    children: tuple["DispatchResult", ...] = ()
```

Only a trusted caller receives a handler's result. UI adapters render status without receiving tokens, claims or mutable authorization internals. Exceptions are mapped to controlled error codes for logging/results; exception strings are not logged by default.

### Plan types

```python
@dataclass(frozen=True)
class ActionPlan:
    plan_id: str
    context_id: str
    parent_action_id: str | None
    steps: tuple[ActionRequest, ...]  # fixed order, fully materialized before any effect
    fingerprint: str

@dataclass(frozen=True)
class PlanDecision:
    level: PermissionLevel          # max of child decisions
    child_decisions: tuple[PermissionDecision, ...]
    plan_fingerprint: str
```

The dispatcher validates the entire ordered plan and all child handlers before the first child effect. A RED child denies the plan. A composite prompt enumerates the real operations in order. Approval binds the exact plan fingerprint and child fingerprints/versions. Acceptance produces independently usable, single-use child authorizations; every consequential child still passes its own execution claim. Any plan/parameter/order/version change invalidates the approval. If execution stops partway through, the result carries per-child completion and a `partial` status; already-completed child effects are not described as rolled back.

## Execution and audit sequence

```mermaid
sequenceDiagram
    participant A as Adapter
    participant D as ActionDispatcher
    participant R as Registry / Policy
    participant L as ActionLogger
    participant C as ConfirmationManager
    participant H as Registered handler
    A->>D: submit immutable ActionRequest
    D->>R: validate source, action, params; decide level
    D->>D: resolve registered handler; deny if absent
    D->>L: record_requested (required durable write)
    alt audit failure
        D-->>A: audit_failed; no prompt or handler
    else RED / invalid / unknown
        D-->>A: denied (denial audit already recorded)
    else YELLOW
        D->>C: request exact request/fingerprint
        C-->>D: single-use prompt token
        D-->>A: confirmation_required with prompt
        A->>D: accept token + same request
        D->>C: atomically accept and return authorization
        D->>L: record_confirmation accepted (required)
        D->>L: record execution-ready/preflight (required)
        D->>C: final claim/start gate with exact request and versions
        C-->>D: one-use execution claim
        D->>H: invoke outside all manager locks
        H-->>D: result or exception
        D->>L: record observed execution start, then completion/failure
        D-->>A: controlled DispatchResult
    else GREEN
        D->>C: obtain immediate one-use authorization (new API required)
        D->>L: record execution-ready/preflight (required)
        D->>C: final claim/start gate
        C-->>D: one-use execution claim
        D->>H: invoke outside all manager locks
        H-->>D: result or exception
        D->>L: record observed execution start, then completion/failure
        D-->>A: controlled DispatchResult
    end
```

The implemented order is: reserve, persist required `execution_ready` outside manager locks, then call the atomic `start_execution()` gate. That gate rechecks cancellation, expiry, fingerprint, decision properties and current versions before entering RUNNING. The handler is invoked immediately after it returns. No persistence runs in this interval. The dispatcher captures a wall-clock entry timestamp just before the call and persists `execution_started` after handler return/exception using that timestamp, then writes completion/failure. Since the start record is post-execution, it may be absent after a process crash during the handler; it is not claimed to be durable before execution. Informational write failures are reported separately. Required request, confirmation acceptance and `execution_ready` failures prevent execution.

## Authorization sequence and invariants

1. Adapter creates a request using an application-issued `TrustedSource`; adapters cannot provide a level or choose a handler.
2. Policy evaluates the full immutable request using a consistent registry/policy snapshot. Unknown IDs, source mismatch, invalid keys/types and RED decisions deny.
3. Dispatcher resolves the exact registered handler from a frozen handler map. Missing binding denies before execution.
4. `record_requested()` must succeed before a confirmation is shown or a handler can run. Failure produces `audit_failed` and no execution authority.
5. YELLOW acceptance and GREEN authorization are single-use and bound to request fingerprint, context, full decision properties, expiry and registry/policy versions.
6. Authorization cannot be caller-forged or reused. Final claim checks exact request fingerprint plus current registry/policy versions, expiry and context status.
7. All required pre-execution audit writes complete before the final start gate. Persistence is outside ConfirmationManager, registry and policy locks.
8. Final gate atomically permits at most one execution. Cancellation before RUNNING wins. Cancellation after RUNNING does not roll back a handler; child submissions use the same context and are rejected after cancellation.
9. Handler execution happens outside all permission and registry/policy locks. Handler exceptions are terminal, sanitized and not retried through replay.
10. Every nested consequential operation is submitted as a child request with its own action ID, exact params, `parent_action_id`, policy decision, audit and final claim.
11. Undo is a new request, classified and logged independently; it does not inherit its original action's permission.
12. `ActionLogger` records facts only. Logger results never mutate decisions or grant permission. A required write failure fails the dispatcher precondition.

Registry/policy versions are checked by the manager under synchronized version guards at acceptance, reservation and final start. Those guards are never held across audit I/O or handlers. The dispatcher captures the handler snapshot/version and checks that binding before the final gate. Once RUNNING, policy/registry changes do not retroactively revoke an already-started handler; nested child requests evaluate current versions again.

## Legacy pathway migration table

| Current pathway / evidence | Current execution behavior | Eventual dispatcher routing |
|---|---|---|
| Text/voice commands: `commands.py:83-94, 195-222, 375-430`; `conversation.py:105-165` | `Reply.action` lambdas directly call host methods. `run_reply()` invokes them. Confirmation is UI-level `Reply.confirm` plus a 20-second pending callback, not a permission token. | Command parser returns an intent/request description. Conversation submits it and renders dispatcher prompt/results. Preserve command wording and confirmation text through an adapter, but do not retain action lambdas for consequential work. |
| PC intent dispatch: `commands.py:206`; `pc_glue.py:30-40` | `do_pc(name,arg)` resolves `_pc_<name>` with `getattr` and calls it. It catches errors and writes the legacy `actionlog`; its methods can be called directly. | Map each canonical PC intent to a registry action ID/typed parameters. Convert `_pc_*` bodies into registered handler implementations in small groups. Make legacy `do_pc` an adapter that submits only; remove direct lookup/invocation after parity coverage. |
| Direct feature actions: `commands.py` many `Reply(action=...)`; `actions.py` | Callables include launch, notes/memory, clipboard, screen, timer, system and app close. `actions.py` methods perform effects directly, with some workers, timers and direct subprocess calls. | Keep harmless read/UI actions outside the PC permission boundary where reviewed. Consequential effects get explicit IDs and handlers. Route nested launch/close/paste/system operations through dispatcher child requests instead of calling another host method. |
| Routines: `pc_glue.py:419-430, 462-555`; `routines.py` | `routine.run` starts a mutable run record. QTimer callbacks invoke step methods which directly launch, type, change volume/media, open URI, or call other legacy features. A routine-level UI confirm does not authorize each concrete step. | Compile full routine to an immutable ordered plan, validate all concrete child requests and handler bindings before effects, summarize exact operations for confirmation, then dispatch each child under a plan-bound grant. Timer continuations carry context/parent IDs and re-enter dispatcher. Track completed/failed steps accurately. |
| Gallery chains: `commands.py:221`; `conversation.py:168-186`; `chains.py:96-139, 160-280` | `run_chain()` validates some app names, then dynamically calls `_step_<kind>`. Steps can copy, save, favourite, open, play, close, launch or paste; async callbacks advance directly. Chain actions can perform multiple effects without per-effect permission checks. | Compile ordered steps into child ActionRequests; validate full plan before first effect. Prompt describes actual operations. Each consequential child passes a fresh check/claim; async callbacks resume only by submitting the next child. Preserve partial completion and undo metadata. |
| Plugin commands: `plugins.py:28-46, 48-83`; `commands.py:209` | Plugins execute in-process and receive unrestricted `api.host`; plugin callback can call host methods directly. Current plugin registry has no action-handler confinement. | Plugin callback receives a narrow capability object with request-building/submit only plus presentation methods. Dispatcher source is the plugin's trusted registered identity. Plugin cannot register handlers or access raw dispatcher internals. In-process hostile plugins remain unsandboxed; process isolation is separate future work. |
| Undo: `chains.py:282-...` and `pc_glue.py` undo stack production | Undo pops and directly executes effects such as `os.remove`, `shutil.move`, favourites operations, window snapshots and paste reversal. | Convert each undo effect into a new `undo.execute` child/action with exact effect/target parameters and independent classification, audit, confirmation and claim. Do not pop recoverable undo state until authorization/start succeeds; report partial undo accurately. |
| Timers and delayed callbacks: `actions.py:161-179, 326-340`; `pc_glue.py:143-180, 462-475`; `chains.py:42-53` | QTimer and worker callbacks can perform later actions using captured closures. Existing callbacks generally carry no authorization token, context cancellation handle or request fingerprint. | Scheduled consequence is a new submission at firing time, bound to original context/parent and current request parameters. Do not persist/reuse a short-lived approval token across an arbitrary delay. Cancellation invalidates not-yet-started children. Completion callbacks may update UI but cannot directly perform PC effects. |
| Worker-backed effects: `actions.py:78-126, 309-372`; `pc_glue.py:212-218, 280-295, 356-390`; `worker.py` | Worker callable executes direct effects; UI callback receives completion. | Dispatcher authorizes and claims before worker start. Worker receives a fixed handler invocation, not a general action surface. Any follow-on effect is a child request. Cancellation cannot stop a RUNNING worker unless that operation has an explicit cooperative cancellation contract. |
| Intent/AI path: `conversation.py:168-213`, `ai_glue.py` | Model intent output can reach PC parsing, actions and chains through existing conversation routing. | Treat parsed intent as untrusted request data. It goes through the same allowlist, source identity, parameter validation and dispatcher; model output never selects an executor or supplies permission level. |
| Low-level platform/helper calls: `winctl.py`, `sysctl.py`, `fileops.py`, `dev.py`, `actions.py` | Functions themselves can cause effects and are callable directly by legacy mixins. | These remain implementation primitives behind registered handlers. Migration is not complete while any command, plugin, timer, routine, chain or UI path invokes a consequential primitive without dispatcher authorization. Avoid wrapping every helper as a public action; expose narrow action-level handlers. |

Not every timer/worker/UI callback is a PC action. Speech, display refresh, chat state, diagnostics and read-only lookups may remain ordinary callbacks after review. The key rule is that callbacks which can cause consequential effects must re-enter the dispatcher rather than capture a privileged host method.

## Failure scenarios and mitigations

| Failure/race | Required behavior |
|---|---|
| Unknown action or malformed/source-forged request | Policy deny, bounded denial audit if request metadata can be safely recorded; never resolve a handler. |
| Known action with no handler | Controlled `handler_unavailable`; no fallback to `do_pc`, direct method, plugin handler or shell. Audit controlled failure. |
| Initial required audit write fails | Return `audit_failed`; no prompt, authorization or handler call. |
| Confirmation accepted, acceptance audit fails | Revoke that authorization/claim; do not start. No reusable confirmation boolean. |
| Preflight audit write fails | Abort RESERVED/CLAIMED state; do not enter RUNNING. |
| Concurrent accept/reject/cancel/expire/claim | ConfirmationManager lock establishes one deterministic transition winner; only one final claim. No logger I/O or callback under that lock. |
| Parameters, parent, source, plan order, registry or policy changed | Fingerprint or version mismatch invalidates token/authorization at accept/final gate. |
| Cancellation races final start | Cancellation before RUNNING wins. After RUNNING, no rollback promise; reject new child actions and let current handler report completion/failure. |
| Handler throws or times out | Mark one terminal failure; no token/claim replay. Timeout does not imply cancellation of an operation already running. |
| Partial plan failure | Stop according to declared plan policy; result lists completed/current/not-started child statuses. Never claim rollback unless explicit undo succeeded. |
| Completion audit write fails | Action has already run; return an audit failure marker alongside its execution status, preserve error reporting, and do not relabel the action as not executed. Alert/diagnose according to app logging policy. |
| Process crash between atomic writes | Existing log remains valid up to last replaced file; a missing post-event is possible. Pre-execution required events must be durable before start. |
| Two processes write one JSONL path | Current logger lock is process-local. Stage 4 must either enforce a single process owner or separately design cross-process locking/storage before claiming multi-instance safety. |
| Hostile in-process plugin calls private host methods or Python internals | Capability API reduces supported access only; it is not a sandbox. Process isolation and IPC authorization are separate future work. |

## Test strategy

Build a dispatcher test module with fake handlers, in-memory prompt UI and temporary logger paths. No Ollama, microphone, PyQt event loop, network or real PC actions.

1. Handler registration: duplicate/unknown IDs, absent handler, caller-supplied callable/level/force fields, source forgery; assert no invocation.
2. Policy routing: GREEN immediate path, YELLOW pending/accept/reject/expiry, RED/unknown deny, malformed params and parameter-sensitive classification.
3. Audit fail-closed ordering: inject failures at requested, confirmation accepted, preflight and claim-adjacent writes; assert no handler invocation before each required write succeeds and verify exact event order/request ID.
4. Fingerprint/version integrity: mutate parameters, context, source, parent, plan order, handler registry, policy or action registry between request, acceptance and final gate; assert stale denial.
5. Concurrency: concurrent accept, cancel, expiry, claims; exactly one final start and handler invocation. Slow handler must not block unrelated request/cancel; no lock held across handler or logger I/O.
6. Nested actions: handler submits child through dispatcher; child independently classified/logged/claimed. Cancelled contexts reject child; child cannot inherit a lower parent level.
7. Composite plans: complete prevalidation before effects; RED/missing-handler child prevents initial execution; aggregate prompt lists exact ordered operations; parameter/order substitution invalidates; partial completion and failure results are precise.
8. Plugin boundary: plugin API cannot access `host`, register handler, or execute primitives; plugin action submission is attributed to its issued identity. Include a test/documentation assertion that this does not sandbox arbitrary in-process Python.
9. Undo and timers: undo gets a new action ID/request and independent decision. Delayed callback submits a new child and cannot directly invoke handler or reuse expired approval.
10. Exceptions/results: sanitized controlled codes, terminal failure, no replay; completion-log failure clearly distinguishes executed effect from audit failure.
11. Keep all existing model, confirmation and logger tests. Add a migration inventory test only where it can inspect explicit wiring without depending on private implementation details.

## Recommended implementation sequence

1. **Resolve Stage 4 interfaces:** agree on handler binding (`executor_key` vs action ID), GREEN one-use authorization, logger preflight event, and ConfirmationManager RESERVED/CLAIMED/RUNNING lifecycle. Define public dispatcher result/status vocabulary.
2. **Core dispatcher with fake handlers only:** frozen handler registry, request validation, audit ordering, GREEN/YELLOW/RED routes, no production handler changes. Prove fail-closed ordering and concurrency.
3. **Migrate a small low-risk slice:** one or two simple actions (for example system settings/read-only app lookup after confirming actual effect), retain legacy voice wording with adapter tests.
4. **Migrate action families incrementally:** app/window, files, system, developer tools; remove each corresponding direct route only after its dispatcher tests pass.
5. **Composite and asynchronous work:** plan compiler for routines/chains, child action requests, cancellation context propagation, partial result reporting.
6. **Plugins and undo:** remove `api.host` from supported API, convert undo effects into independent actions; retain current in-process trust limitation in docs.
7. **Close bypasses:** repository-wide route inventory and tests; search direct host/platform invocations. Only then may the architecture claim every consequential route passes through the dispatcher.

At every step preserve command phrases, current confirmation wording where practical, and use the legacy implementations as temporary adapters only. There must be no period in which a migrated action falls back to direct execution after dispatcher denial or logger failure.

## Stage 4 implementation and operational limits

1. GREEN requests receive manager-issued single-use authorization and cross reserve, `execution_ready`, and final RUNNING gates.
2. `execution_ready` is the required pre-gate audit event. The dispatcher performs no blocking persistence between the final RUNNING transition and handler invocation. `execution_started` is persisted after handler invocation has been observed; a failure is reported separately and cannot undo execution.
3. Handler registrations use `action_id`, reject duplicates, and freeze into an immutable mapping before dispatcher creation. There is no supported public callable-resolution API.
4. Exact ordered plans produce child authorizations; each child independently crosses its own final gate. Request parameters, order and versions are checked against the approved fingerprints.
5. `DispatchResult.audit_failures` reports informational start/completion failures without relabeling handler execution.
6. Stage 5.1 adds an application-owned sibling-file OS lock before logger construction. It enforces one owner for the same canonical path, not for path aliases or hostile replacement.
7. The dispatcher, permission policy and confirmation manager must share the same registry, authority and policy instances. The logger binds once to that authority and controlled action-ID set.

The scaffold is not a security boundary for live Nox actions until every consequential production route has been migrated and independently reviewed. In-process Python code is not sandboxed by private attributes or capability-shaped APIs. Audit-path ownership and trusted composition-root setup are operational assumptions.

## Targeted Stage 4 remediation notes

- The composition-root handler registry exposes action IDs and support checks, not callable resolution. Dispatcher construction captures a `MappingProxyType` handler snapshot, then clears the registration object's callable references. The dispatcher continues resolving from that captured snapshot; post-freeze registration is rejected. This prevents supported API substitution, but Python introspection or hostile code in the same process is not sandboxed.
- Handler `ActionContext` exposes a narrow child-submission capability only. It does not contain the dispatcher or authority. The capability accepts an action ID and parameters; the dispatcher supplies the original parent request, source and context and assigns the parent request correlation ID. Context cancellation blocks new children. This is an API boundary for cooperating handlers, not a hostile in-process plugin sandbox.
- Root requests cannot provide parent attribution. Child audit records carry both parent action ID and parent request ID; the logger requires an existing parent record with matching action, source and context. Persisted histories are checked for lifecycle order, metadata consistency, fingerprints and valid parent correlation on every read. Valid older records without fingerprints can be read but cannot be extended.
- Retention evicts complete terminal request groups and their parent/child correlation component. If a new lifecycle event cannot fit without dropping the beginning of an active lifecycle, the write fails with `retention_limit`; the existing file remains unchanged. Expired, cancelled and stale final-gate results are recorded after `execution_ready` when the audit write succeeds. Failure to record them never grants execution.
- ConfirmationManager removes expired pending, authorized and reserved records during lifecycle operations, keeps a bounded terminal replay cache, and bounds cancelled-context markers. RUNNING work is not reclaimed. The composition root should retire finished contexts with `close_context`; context retirement is an operational lifecycle responsibility.
- `PermissionPolicy.registry` and `.authority` are read-only properties. The dispatcher rechecks policy/registry/authority/ConfirmationManager identity before decisions and execution admission; same-version object replacement is not accepted as identity. Normal registry changes still use version invalidation.
- Dispatcher prompt handles are swept on ordinary dispatch operations. Expired handles are removed under a short dispatcher lock, while clock checks, ConfirmationManager cleanup and audit I/O run outside that lock. Active handles remain available until their own operation or expiry. The dispatcher and ConfirmationManager each enforce a configurable 1,024-prompt default bound under their own lock. The dispatcher reserves capacity before manager record creation; the manager independently bounds direct requests and composite plans. Capacity exhaustion fails closed, does not evict existing prompts, and does not leave an orphaned manager record. Expired entries are cleaned on lifecycle operations. These bounds are per instance.
- SourceAuthority contexts use an inactivity TTL and a configurable maximum retained count (defaults: 24 hours and 10,000). Confirmation records lease contexts while active. Child capabilities are usable while their handler is running and receive a fixed 24-hour post-handler grace period, independent of use; the deadline begins immediately after return or exception. Submission admission atomically checks revocation and expiry and increments an in-flight count under the lease lock. Admission before expiry may proceed through the usual child authorization and final gate after the deadline; admission at or after expiry is rejected. Context retirement revokes leases. Abandoned unleased contexts expire on later context/dispatch activity; if all slots are still live, issuance fails explicitly rather than evicting a live authorization context. Explicit `close_context()` cancels outstanding work and invalidates retained child capabilities. Stage 5.1 connects runtime shutdown to `aboutToQuit`; comprehensive production context ownership and asynchronous worker draining are not implemented.
- Stage 5.1 constructs the runtime before `Nox`, freezes an empty production handler registry, closes dispatcher/logger admission during shutdown and releases the OS audit lock last. Production actions remain unintegrated and direct routes remain active.

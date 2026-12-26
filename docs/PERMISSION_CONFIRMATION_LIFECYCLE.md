# Permission confirmation and dispatch lifecycle

Stage 4 implements a fake-handler-only `ActionDispatcher`. No production PC action is migrated through it.

## States

```text
YELLOW: PENDING -> AUTHORIZED -> RESERVED -> RUNNING -> COMPLETE / FAILED
GREEN:              AUTHORIZED -> RESERVED -> RUNNING -> COMPLETE / FAILED
                      \-- cancel / expire / stale before RUNNING -> terminal
```

`ConfirmationManager.request()` evaluates a YELLOW request. `accept()` consumes its token and rechecks the exact request fingerprint, context cancellation, expiry, complete decision properties, and synchronized registry/policy versions. `authorize_green()` issues an equivalent single-use authorization without a prompt. Plan approval binds the ordered child fingerprints and returns independent child authorizations.

The dispatcher reserves authorization, persists required `execution_ready` outside manager locks, then calls the atomic final start gate. That gate checks cancellation, expiry, request fingerprint, decision properties and current registry/policy versions while holding the manager's synchronized state. The dispatcher uses the frozen handler snapshot captured at construction. There is no callback-shaped manager execution API and no public handler resolver.

After the final transition to RUNNING, the dispatcher immediately invokes the captured handler without audit I/O. Immediately before invocation it captures a wall-clock handler-entry timestamp; after the synchronous handler returns or throws it persists `execution_started` with that captured timestamp, then persists completion/failure. This preserves the no-blocking-I/O interval between the final gate and handler invocation while making the event timestamp describe the observed handler entry. Persistence is post-execution: process termination during the handler can prevent `execution_started` from being durably recorded. The system does not claim otherwise. These informational write failures do not change the execution result.

## Cancellation and races

- Cancellation before acceptance, reservation, or the final RUNNING transition prevents execution.
- Acceptance, cancellation, expiry and final start serialize through ConfirmationManager state. Authorization and claims are single-use.
- Cancellation after RUNNING does not wait for, interrupt or roll back the current handler. It prevents new child requests using the cancelled context. Nested requests take source and context from the immutable dispatcher-created `ActionContext`.
- Handler contexts contain a restricted child-submission capability, not a dispatcher or `SourceAuthority`. Child action ID and parameters are supplied by the handler; parent request identity, trusted source, context and parent correlation ID are taken from the dispatcher-held request. The capability checks cancellation and routes through the dispatcher for independent policy, audit and final-gate checks. Root submissions with caller-supplied parent fields are rejected.
- Context and issued source identities reject ordinary mutation. This is an in-process integrity measure; it does not sandbox hostile Python code capable of manipulating object internals.
- Required request, confirmation-acceptance and `execution_ready` audit writes must succeed before the final gate. Logger I/O never runs under confirmation locks.
- Handler execution and audit persistence both run outside permission manager locks.
- If cancellation or expiry wins after YELLOW `confirmation_accepted` but before `execution_ready`, the dispatcher attempts `confirmation_cancelled` or `confirmation_expired`. Failure to persist that terminal event is reported; the handler remains unexecuted.

`DispatchPrompt` contains a dispatcher handle and user-facing text, not manager tokens or authorization objects. The dispatcher captures an immutable handler mapping snapshot and version. The dispatcher, policy, confirmation manager, registry and source authority must be composed with matching object identities.

Expired non-running confirmations/authorizations/reservations are cleaned during confirmation lifecycle operations. The replay-terminal cache and canceled-context marker cache are bounded. The trusted composition root should call `close_context()` after an interaction is finished; it cancels outstanding work and retires the context identity. Running work is not reclaimed by expiry or cancellation.

## Composite plans

The dispatcher validates the full ordered plan, each child request and each handler before any child effect. RED, invalid or missing-handler children deny the plan. The prompt describes ordered operations. Parameter, order and version changes invalidate approval. Each child has an independent authorization and crosses its own final gate. A later child failure yields `partial` when earlier children completed; the result does not imply rollback.

## Scope and limits

Production commands, PC handlers, routines, gallery chains, plugins, undo and timers remain unintegrated and retain legacy direct routes. The Stage 4 scaffold is not complete mediation. Private Python attributes and a capability-shaped API are not a security sandbox.

At application startup, `PermissionRuntime` acquires an operating-system lock on a sibling lock file for the resolved audit path. A second runtime using that same resolved lock path is denied while the first owns it. This is runtime-level ownership, not a cross-process guarantee supplied by `ActionLogger`: a logger constructed independently has only its in-process path lock and must not be used concurrently by multiple processes unless its caller establishes ownership. The runtime lock does not protect distinct path aliases that do not resolve to the same lock path, hostile filesystem modification or replacement, compromised filesystem permissions, or audit-log tampering.

Plan rejection cancels the plan token and records terminal confirmation outcomes for its child requests. Calling the single-request prompt API for a plan, or the plan API for a single prompt, returns a controlled wrong-prompt-type result and leaves the pending prompt available for its correct operation.

## Dependency and retention lifecycle

`PermissionPolicy.registry` and `PermissionPolicy.authority` are read-only after construction. Dispatcher authorization checks confirm that its registry and authority still match the policy and that ConfirmationManager still uses that policy. Object identity is checked directly; version equality alone does not establish dependency identity.

Expired UI prompt handles are swept during normal submit/accept/reject/cancel operations. Expiry checks, manager cleanup and audit writes run outside the dispatcher lock. Invalid acceptance payload types do not consume the handle or manager token.

Pending confirmation prompts have a configurable capacity, defaulting to 1,024 in both `ActionDispatcher` and `ConfirmationManager`. The dispatcher reserves a slot under its lock before asking the manager to create a single or composite prompt; the manager independently enforces its bound under the manager lock, including direct manager requests and plan prompts. Concurrent admission cannot exceed either bound. At capacity, the request fails closed with `capacity_exhausted`; existing prompts are not evicted. Rejected admission creates no manager token/plan record, and the dispatcher attempts to close the already-written request audit lifecycle as cancelled. Expired records and prompt handles are still swept on lifecycle operations, allowing later admission. The bound is per dispatcher/manager instance, not a global cross-process limit.

Issued contexts expire after 24 hours of inactivity by default and are capped at 10,000 retained IDs. The composition root can configure these bounds. Pending/authorized/running confirmation records lease their contexts until those records reach terminal state. A child-submission capability remains valid while its handler is running; immediately after the handler returns or raises, it receives a fixed 24-hour grace period, independent of use. Each submission has one atomic admission point under the lease lock: it checks expiry and revocation and records an in-flight admission together. A submission admitted before the deadline may finish its normal independent dispatcher checks after the deadline; a call that reaches the admission point at or after expiry is rejected. Explicit context retirement revokes capabilities, while ConfirmationManager cancellation prevents not-yet-running actions from passing the final gate. Releasing a capability cannot cancel a method call already holding it; after release, the lease is reclaimed when no in-flight call or other context owner retains it. At capacity, issuing another context fails explicitly rather than evicting a live authorization context. A running handler is not rolled back, but its context is retired and it cannot submit further children.

`PermissionRuntime` constructs and owns the dispatcher, and the application composition root owns the runtime lifecycle. Production interaction flows have not yet been migrated to issue and manage dispatcher contexts; consequently, production interaction lifecycle code does not yet call `close_context()` for dispatcher-issued contexts. Context cleanup and ownership integration remain Stage 5.2 requirements. Audit-path ownership is enforced by the Stage 5.1 runtime during application startup for the same resolved lock path; the independently constructed logger does not provide that guarantee. The filesystem and tampering limitations above remain.
# Stage 5.1 runtime lifecycle note

The production composition root owns a `PermissionRuntime`, calls dispatcher shutdown, closes logger admission and releases audit ownership during application shutdown. Stage 5.1 has no production handlers; it does not migrate `Reply.action`, PC actions, routines, chains or async workers. Prompt/context cleanup in the bootstrap applies to dispatcher-owned records only. Production task draining and comprehensive context ownership remain future work.


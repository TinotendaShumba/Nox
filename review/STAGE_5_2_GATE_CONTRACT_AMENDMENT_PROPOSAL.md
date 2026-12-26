# Nox Stage 5.2 Gate Contract Amendment Proposal

**Status:** Proposed wording only. The accepted `STAGE_5_2_GATE_CONTRACT.md` remains unchanged and authoritative until the user approves an amendment.  
**Purpose:** Reconcile Gate sequencing with the accepted Stage 5.2-I FIFO-drain implementation and separate test-only Gate 1 evidence from production cutover.

## Authority and evidence labels

The current accepted contract is [STAGE_5_2_GATE_CONTRACT.md](STAGE_5_2_GATE_CONTRACT.md). This file proposes replacement wording for affected passages; it does not amend that contract. Verified implementation facts are cited to current source. Proposed lifecycle behavior remains unimplemented unless explicitly marked otherwise.

The Stage 5.2 architecture plan and sequencing reconciliation support a staged route, but neither changes the accepted contract. The [Stage 5.2-I final acceptance record](STAGE_5_2_I_FINAL_ACCEPTANCE_RECORD.md) records Shadow’s independent PASS for the infrastructure-only stage.

## Exact conflict and narrow amendment

The contract currently places actual Qt production signal wiring in Gate 1 (§§4.1–4.2 and §11 Gate 1 tests), while the accepted production boundary keeps the handler registry empty and forbids action submissions/migration during Stage A. Existing live input still reaches the legacy conversation callback, including the direct project-open path. A production capture connection added beside that route would create parallel consumers; routing project intents through the dispatcher before removing the old path could leave direct execution in place. The sequencing reconciliation identifies this conflict in detail.

There is also a shutdown wording conflict: Stage 5.2-I drains already admitted tasks FIFO when entering DRAINING, while the current Gate contract’s §6.3 describes removal/cancellation of queued work during shutdown. FIFO drain and cancellation are distinct semantics. The proposed correction is in [Gate 3 shutdown reconciliation](STAGE_5_2_GATE_3_SHUTDOWN_RECONCILIATION.md).

## Proposed replacement wording

### Replace the relevant scope text in §1 with

> Stage 5.2 is sequenced as Gate 1 infrastructure with test-only ingress, followed by separately implemented and independently accepted Gates 2 and 3, followed by a Stage B single-route `project.open_code` cutover with pilot handler/profile code available for test composition only, and finally a separately approved Stage C production activation. During Stage B, normal production startup remains `BOOTSTRAP_EMPTY` with a frozen empty production handler registry. Project-open requests receive visible unavailable feedback and never use the removed legacy direct route. Gate 1 test-composition coverage does not claim that production UI or voice actions are protected. No production action is protected merely because the dispatch infrastructure exists.

### Replace §4.1’s production signal-connection paragraphs with

> **Stage A (Gate 1):** implement the runtime/gateway/session and fixed-source ingress boundaries without constructing a production interaction gateway or connecting production UI/voice signals. Tests may compose trusted fake UI and voice signals with fixed, composition-owned adapters. These tests verify port binding and capture mechanics only within the test composition; they do not prove production connection count or production action mediation. Normal application startup remains `BOOTSTRAP_EMPTY`, has no production gateway submissions, and preserves the current legacy route until the explicitly authorized Stage B cutover.
>
> **Stage B:** only after Gates 1, 2, and 3 have each passed independent review may the approved single-route project-open migration occur. Stage B may build and test the project handler/profile composition, but normal production startup remains `BOOTSTRAP_EMPTY`; its production handler registry remains frozen and empty. Stage B removes the legacy direct project-open execution route. Project-open requests therefore produce visible unavailable feedback in production and never fall back to that legacy route. A handler registered in a test composition is not a production handler and does not activate the pilot. Production must not route Stage B project requests to a dispatcher with a production pilot handler. Signal origin assigns `ui` or `voice`; transcript text and wake-word text never select authority. Push-to-talk and wake-listener input both use the fixed voice port.
>
> **Stage C:** only after separate explicit user approval may normal production composition select the pilot profile and register its project handler before freezing that profile’s handler registry. No recognized phrase, mutable user configuration, file presence, or implicit default may select or activate the profile.

> UI widgets receive only controller/presenter-facing data and signals; they never receive raw dispatcher, authority, registry, policy, confirmation manager, logger, handler mapping or context-factory access. In-process API restrictions are not a sandbox against hostile Python code.

### Replace the production-signal portion of §4.2 (including current §4.2 Qt event boundary) with

> Gate 1 tests use test-owned signals and a test-only composition adapter. For every test signal emission the trusted adapter synchronously calls `capture_event()` once before it queues any worker delivery, retains the immutable envelope and original receipt, and uses `deliver(envelope)` only for a retry of that already captured event. Re-delivery is lookup-only. Equal text on two distinct emissions creates two independent keys. These properties prove the ingress algorithm and its idempotency behavior in the fixture; they do not prove actual Qt production signal wiring.
>
> No production gateway, production signal connection, submission key or production dispatcher task is created in Stage A. Production project-intent routing is deferred to the Stage B single-route cutover, never installed as an observer beside the legacy action callback. Before Stage B, existing production input behavior is unchanged. At Stage B, project-open phrases are intercepted once and the former direct project-open effect is removed. The production registry remains frozen and empty; a project-open request is visibly unavailable and cannot launch. Stage B may exercise a handler only in a test composition. Only Stage C, after separate explicit user approval, may select the production pilot profile and register its handler before registry freeze. The current text-only Qt signals cannot distinguish duplicate raw controller invocations before capture; no text-based or caller-key deduplication is claimed. Capture-once applies per observed signal emission at the single connected adapter boundary.

> All remaining session-generation, idempotency-record, queue admission, immutable receipt, source authenticity, parameter validation, expiration, and ownership requirements in this section remain unchanged.

### Add to §4.3 lifetime table (without changing its existing definitions)

> **Stage A production boundary:** the table’s interaction-session and request lifetimes are exercised only in a test composition. Production creates no Stage A gateway session or context through that gateway. **Stage B:** production sessions begin only after Gate 2 and Gate 3 acceptance and trusted signal cutover; a terminal request does not close an otherwise live session. Session close/replacement/expiry/shutdown retires its context only after the task and cleanup leases required by the accepted contract have settled.

### Replace the relevant §5.3 migration paragraph with

> The existing `Reply.action` route for project-open phrases remains unchanged through Stage A and the Gate 2/Gate 3 review prerequisites. At Stage B, project-open phrases are intercepted as structured intents by the one trusted production ingress route. The legacy `_pc_project` direct effect is removed for those phrases in the same cutover; there is no dispatcher-failure or inactive-profile fallback to `dev.open_in_code()`. Other command/action families retain their existing routes and are not represented as centrally mediated.

### Add the following subsection to §6.3, replacing any conflicting global queued-task shutdown sentence

> **Normal application shutdown and context cancellation are distinct.** On normal application shutdown, the coordinator atomically enters DRAINING and rejects new normal task admission. Every normal task already admitted is processed FIFO; DRAINING does not cancel queued tasks. DRAINING does not automatically close control/cleanup admission. A valid cancellation for an existing session may still be recorded after DRAINING begins and before the finalization barrier; it cannot reopen normal admission. Return `CANCELLATION_ACCEPTED`/`COMMITTED` only after the control reservation and context fence are committed, so eligible work cannot pass the final RUNNING gate. This acknowledges acceptance/processing only, not completed cleanup. If the request cannot be recorded or the fence cannot be committed, report rejection/failure and do not claim acceptance.
>
> **Finalization barrier:** after draining normal tasks and processing admitted controls, the worker takes the coordinator lock. It may atomically close control admission and enter FINALIZING only when active tasks, in-flight normal admission reservations, admitted control reservations, unresolved cancellation markers, prompt cleanup, lease cleanup records and required audit operations are all resolved. A cancellation reserved before the barrier remains counted and must finish before the barrier is crossed. This is the linearization point after which no new control operation is accepted. A cancellation arriving after it receives controlled `rejected_closed`/shutdown feedback and is not reported successful. `CANCELLATION_COMPLETED` requires terminal outcomes for all cancellation-owned queued tasks and prompts, any already-RUNNING handler in the context, that task's lease and post-execution audit work, and all other required context/task cleanup and audit operations. If a running handler completes normally, record its actual execution outcome; do not label that handler canceled. No cancellation-owned resource or cleanup record may remain unresolved. Dispatcher shutdown begins only after this barrier. Any active handler or unresolved item prevents shutdown and keeps the runtime DRAINING/FAILED_DRAINING.
>
> After the barrier is committed, the worker calls `ActionDispatcher.shutdown()` and performs no further dispatcher or logger operation. The logger and audit-path owner remain alive until all task and cleanup work is quiescent, the worker has returned, queued `QThread.finished` is observed, and `wait(0)` confirms native termination.
>
> Explicit session/context cancellation is a separate Gate 3 operation. `CANCELLATION_ACCEPTED`/`COMMITTED` means only that its control reservation and context fence are committed; it is not `CANCELLATION_COMPLETED`. The fence prevents a task that has not passed the final RUNNING gate from entering a handler. A handler already RUNNING cannot be rolled back or treated as canceled solely because the fence was set. `CANCELLATION_COMPLETED` must wait for that handler to reach its own terminal outcome and for its task/lease cleanup and required post-execution audit work to reach terminal outcomes. If the handler completes normally, report that normal execution result; report completion of the cancellation protocol separately, without relabeling the handler as canceled. Queued tasks bound to the canceled context may be marked terminal and removed only under the independently reviewed Gate 3 cancellation protocol; unrelated queued tasks remain unaffected. After global DRAINING, this control path stays open only until the finalization barrier. If subsequent prompt/task/lease cleanup or required audit work fails or remains unresolved, retain the fence and unresolved accounting, do not report `CANCELLATION_COMPLETED`, and do not cross the barrier, retire the context, shut down the dispatcher, or close the logger/release audit ownership. If cancellation cannot be recorded or its fence cannot be committed, report failure, not acceptance.

> Race order is decided by the coordinator’s single admission/shutdown state lock. A task admitted before normal DRAINING remains accounted and is drained FIFO unless a separately committed context-cancellation fence makes that specific task ineligible before RUNNING. A committed fence may be reported as CANCELLATION_ACCEPTED/COMMITTED while cleanup remains pending; only verified terminal cleanup permits CANCELLATION_COMPLETED. A cancellation that cannot be recorded or fenced is rejected, and one whose cleanup fails remains unresolved rather than successful. Prompt rejection remains prompt-scoped, not session cancellation.

### Replace the conflicting lease-admission paragraph in §6.1 with

> To prevent shutdown from overtaking lease acquisition, admission first reserves a bounded admission slot under the coordinator condition while the coordinator is ACCEPTING. It then releases the coordinator lock before calling `SourceAuthority.lease_context()`. After the call, it reacquires the condition and either transfers the lease into a fully accounted queued task if admission remains open, or rejects and releases the candidate lease. A reservation remains counted until lease release succeeds or the exact lease is retained in explicit unresolved cleanup accounting. Shutdown waits for every reservation to settle. The coordinator lock is never held while calling SourceAuthority. If task insertion, lease transfer, cleanup-ledger insertion, or release cannot be confirmed, admission fails closed and the unresolved reservation/lease prevents worker and logger finalization. This reservation-first sequence is the Stage 5.2-I accepted implementation; the current contract paragraph that says lease acquisition occurs before entering the admission critical section must be updated before Gate 3 implementation.

### Replace §11 Gate 1 test wording that requires production signal wiring with

> Gate 1 acceptance uses a test-only composition and test-owned UI/voice signal adapters. Tests must prove fixed source binding, capture-before-delivery, one capture per fixture signal emission, immutable envelope retention/replay, idempotency, independent keys for distinct emissions (including identical text), ownership and lifecycle, validation, capacity bounds, and that the production runtime remains `BOOTSTRAP_EMPTY` with no production gateway submission. These tests do not claim actual production Qt connections, production action protection, or legacy-route removal. Production connection cardinality and exactly-one route are Stage B acceptance tests performed after Gates 2 and 3 are independently accepted.

### Add to §12 (implementation boundaries) and §14 (readiness boundary)

> **Production sequencing condition:** no production gateway construction, production signal wiring or ingress-generated action submission is included in Stage A. Before Stage B, Gate 1 infrastructure plus Gates 2 and 3 must each be independently accepted. Stage B may build and test the project handler/profile composition and performs the coherent `project.open_code` single-route migration, including removal of its legacy direct effect. Stage B does not register the handler in the normal production registry: normal startup remains `BOOTSTRAP_EMPTY` with a frozen empty production registry, and migrated project-open requests return visible unavailable feedback without fallback. Test-composition handler availability is not production activation. Stage C requires separate explicit user approval; only then may production composition select the pilot profile and register its handler before registry freeze. Profile choice cannot come from recognized phrases, mutable user configuration, file presence, or implicit defaults.

## Required project target and profile language preserved

The existing target rules remain: exact/unique unambiguous resolution; deny missing, ambiguous, fuzzy-only, outside-root, symlink-escape and implicit-default targets; bind the canonical absolute target to the request fingerprint; revalidate immediately before launch; show the resolved target in confirmation; use argument-separated launch with `shell=False`. Under Stage B `BOOTSTRAP_EMPTY`, return visible unavailable feedback and never invoke the old direct route. Only Stage C may explicitly activate the pilot after independent review and separate approval.

## Document-authority table

| Document / decision | Authority status | Treatment |
|---|---|---|
| `review/STAGE_5_2_GATE_CONTRACT.md` | Current accepted Gate contract; remains authoritative until an amendment is approved | Do not edit as part of this proposal. This proposal does not itself authorize implementation. |
| Shadow’s Stage 5.1 and Stage 5.2-I acceptance decisions | Independent review decisions, as stated by the project owner | Stage 5.1 is accepted with conditions; Stage 5.2-I is accepted with explicit PASS. Later decisions supersede older status notes. |
| `review/STAGE_5_2_I_FINAL_ACCEPTANCE_RECORD.md` | New record of the accepted Stage 5.2-I decision and evidence | Supplemental acceptance record; does not enlarge the scope. |
| `review/STAGE_5_2_I_IMPLEMENTATION_PLAN.md`, `STAGE_5_2_ARCHITECTURE_PLAN.md`, `IMPLEMENTATION_BOUNDARY_RECONCILIATION.md`, and `STAGE_5_2_GATE_SEQUENCING_RECONCILIATION.md` | Plans/reconciliations, not amendments to the accepted contract | Use as implementation context only where consistent with accepted decisions and later approval. |
| Correction reports, bundles, embedded review notes and historical audit reports | Historical evidence at their creation time | Preserve unchanged. Pre-PASS “not accepted” wording is superseded by Shadow’s later explicit PASS; it is not erased or silently rewritten. |
| This amendment proposal and `STAGE_5_2_GATE_3_SHUTDOWN_RECONCILIATION.md` | Proposed wording / analysis only | Require user approval and any required independent review before the accepted contract is changed. |

## Approval and implementation gate

Until the user approves a formal amendment (or issues a superseding accepted contract), the current accepted contract remains in force. No proposed text here authorizes Stage A, production wiring, Stage B route migration, or Stage C activation. The recommended next action is Shadow’s review of this wording, followed by user approval of a controlled contract amendment. Only then may Gate 1 test-only implementation be separately authorized.

## Change log

- **Control admission during DRAINING:** clarified that DRAINING stops normal tasks but not valid existing-session cancellation controls; defined the coordinator-lock finalization barrier and separated `CANCELLATION_ACCEPTED`/`COMMITTED` from `CANCELLATION_COMPLETED`. This is proposed Gate 3 behavior, not a Stage 5.2-I guarantee.
- **Stage B versus Stage C:** clarified that Stage B may build/test the project handler composition and remove the legacy route while production remains `BOOTSTRAP_EMPTY`, frozen-empty and visibly unavailable; only separately approved Stage C may register the production handler before freeze.


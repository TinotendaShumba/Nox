# Nox Stage 5.2 Gate 1 Implementation Plan

**Repository:** `D:\DEV\Nox`  
**Scope:** Trusted ingress and interaction sessions only  
**Status:** Planning complete; implementation stopped at a Gate 3 dependency.

## 1. Contract and source review

Reviewed the accepted `review/STAGE_5_2_GATE_CONTRACT.md` and inspected the runtime/composition, current Qt signal paths, project helpers, action registry, and existing permission/runtime tests.

Verified source points:

- `noxapp/permissions/runtime.py:154-176,198-218`: runtime constructs the authority and trusted sources, registry/policy/confirmation/logger, freezes an empty handler registry, then constructs the dispatcher. The public runtime surface currently exposes the dispatcher; there is no gateway or supported root-request/session API.
- `noxapp/main.py:27-58`: the composition root constructs `PermissionRuntime`, passes it directly to `Nox`, and closes it from `aboutToQuit`/`finally`.
- `noxapp/widget.py:64-68,230-237`: `Nox` stores `permission_runtime`; typed chat, voice transcription, and mic signals are wired directly to legacy methods.
- `noxapp/chat.py:43,78-101,110`: `submitted` carries only `str`; `answered` carries `bool`; the current widget owns the legacy confirmation row.
- `noxapp/voice_in.py:89`, `noxapp/wake.py:101`: transcription and wake signals carry only text. `noxapp/listening.py:143-152` and `noxapp/wake.py:206-212` route into the existing conversation path.
- `noxapp/conversation.py:105-166`: legacy command routing and callback-based confirmations remain active.
- `noxapp/permissions/dispatcher.py:254-375,377-410,461-510,676-790`: dispatcher admission/execution is synchronous; there is no worker-backed bounded task queue.
- `noxapp/permissions/registry.py:202-203`: the existing `project.open_code` definition is GREEN and accepts a text path from source `pc`; it is not the proposed pilot definition.
- `noxapp/dev.py:14-61,82-87`: project enumeration reads mutable user configuration and lookup is fuzzy/first-match; process launch is already argument-separated with `shell=False`.
- `tests/test_permission_runtime.py`: tests cover empty-handler runtime construction, fail-closed startup, dispatcher-without-handler denial, idempotent close and main bootstrap. Existing tests do not cover ingress sessions or source-bound Qt ingress.

## 2. Proposed Gate 1 files and responsibilities

This is the intended file map if the cross-gate dependency is resolved. No production code files were changed during this planning step.

| File | Planned Gate 1 responsibility | Dependencies / scope boundary |
|---|---|---|
| `noxapp/permissions/ingress.py` (new) | Frozen `UserIntent`, `IngressEnvelope`, `IngressReceipt`, idempotency records, opaque interaction sessions, source-bound UI/voice ports, coordinator-owned session state, monotonic TTL, fail-closed bounded ingress admission, and strict `project.open_code` parameter/target resolution helpers | Needs trusted authority/source issuance from runtime. Its `capture_event()` must use the coordinator admission/queue contract described below; it must not invoke handlers or alter legacy action routes. |
| `noxapp/permissions/runtime.py` | Runtime-owned gateway construction and fixed source ports while preserving empty frozen handlers and existing identity checks | Must not activate a profile or register a handler. Constructing the required ingress admission/worker ownership depends on Gate 3. |
| `noxapp/main.py` | Composition-root construction/injection of the controller/gateway boundary while keeping `BOOTSTRAP_EMPTY` explicit | The normal production profile remains empty; no pilot selection. Full shutdown/drain integration is Gate 3 and is not included in Gate 1. |
| `noxapp/widget.py` | Single composition-owned signal adapter connections and controller boundary; UI receives no runtime/dispatcher/authority objects | Must preserve legacy conversation and project-opening behavior until separately migrated. Replacing confirmation UI is Gate 2 and excluded. |
| `noxapp/listening.py`, `noxapp/wake.py`, `noxapp/voice_in.py` | Carry typed signal origin into the controller without making text or caller values authoritative | Current signals contain only text; the accepted limitation is one capture connection per source signal and no pre-capture duplicate guarantee. Avoid unrelated audio changes. |
| `tests/test_interaction_gateway.py` (new) | Gateway/session/idempotency/target unit tests, using temporary directories and fake runtime dependencies | Standard-library `unittest`; no dispatcher handler, PC action, live Qt UI, network, or filesystem side effects outside temporary directories. |
| `tests/test_permission_runtime.py` | Extend runtime ownership/default-profile checks only if the Gate 1 runtime integration is authorized | Existing tests must remain intact. |
| `tests/test_*` Qt ingress coverage (new or focused existing file) | Verify exactly one trusted capture connection and UI/voice source binding with harmless Qt signals | Requires PyQt test environment; no UI confirmation redesign. |

Files deliberately excluded: `noxapp/conversation.py`, `noxapp/commands.py`, `noxapp/pc_glue.py`, and `noxapp/dev.py` legacy execution behavior; action handlers and registry profile activation; confirmation presentation; dispatcher cancellation/retirement; character, plugins, routines, chains, and unrelated actions.

## 3. Planned implementation sequence

1. Define immutable ingress/session/result types and validation helpers in `permissions/ingress.py`.
2. Bind fixed `ui` and `voice` source ports inside runtime-owned composition; keep authority, source issuers, dispatcher, registry, policy, confirmation manager, logger, and handlers inaccessible to widgets.
3. Make coordinator-owned session admission state (generation and monotonic expiry) the sole admission authority; keep session/UI metadata as a non-authoritative mirror with no nested gateway/coordinator locks.
4. Implement the bounded idempotency table and project target resolver: canonical `APP_DIR.parent` containment only, unique exact normalized resolution, strict existence/directory checks, and symlink-escape rejection. Never read mutable roots as approval or change user configuration.
5. Wire exactly one capture adapter per trusted signal. Capture once per observed emission, retain its envelope/receipt, and permit only lookup-only replay through `deliver()`.
6. Add deterministic unit and signal-boundary tests. Preserve all existing tests and legacy action behavior.

## 4. Blocking Gate 3 dependency

**Gate 1 implementation cannot safely proceed under the current scope restriction.** The accepted contract explicitly requires that `capture_event()` atomically insert an admitted `DispatchTask` into the coordinator's 32-slot queue and task-accounting table, after which the single worker consumes it asynchronously (§§4.2 and 6.1). It also requires coordinator-owned queue/session/idempotency state and deterministic admission races. The current repository has no such coordinator or worker; `ActionDispatcher.submit()` is synchronous.

Creating only an ingress-side list or receipt table would leave an admitted task with no consumer and would contradict the accepted contract. Calling the dispatcher directly from `capture_event()` would violate the required asynchronous worker ownership and could expose synchronous audit/handler work on the GUI thread. Adding the queue, task accounting, and worker now would implement Gate 3, which is explicitly forbidden. Therefore this is a hard dependency, not a separable implementation detail.

There is a secondary contract boundary: the proposed `InteractionSession` surface includes prompt acceptance/rejection, while the current application uses `ChatBox.answered(bool)` and callback confirmations. Replacing those behaviors is Gate 2 and is excluded. Gate 1 can define an opaque session boundary without wiring prompt presentation, but it cannot complete the accepted task lifecycle without the Gate 3 admission/worker owner above.

## 5. Planned test matrix

If authorized after the dependency is resolved:

- Source authority is fixed by composition wiring: typed UI maps to `ui`; push-to-talk and wake-word map to `voice`; payload text cannot select source.
- One signal emission reaches exactly one capture adapter; identical text in separate emissions gets distinct keys. Replaying a captured envelope returns the exact stored receipt and does not create a task or call the dispatcher.
- Session/context identity is opaque; generation replacement, cross-session use, closure, cancellation, and a fake monotonic 30-minute expiry reject admission. The coordinator lock determines cancellation versus task admission.
- Idempotency returns original successful and `dispatch_queue_full` receipts; bounded-table saturation issues no key, latches the session, and never evicts an open-session record.
- Intent validation accepts only `project.open_code` with the approved structured schema; malformed, unexpected, empty, and wrongly typed values fail closed.
- Project resolution uses temporary directories to verify exact unique matching, ambiguity denial, missing/non-directory denial, outside-root denial, symlink containment, and escaping-symlink rejection.
- Runtime composition remains `BOOTSTRAP_EMPTY` by default, with no production handler registration or pilot activation. Existing legacy project-opening behavior remains callable and unchanged.

## 6. Stop decision

No source, test, runtime, configuration, or user-data implementation changes were made. No test suite was run. The only file created for this authorized planning step is this plan document. Implementation must wait until the Gate 3 worker/coordinator dependency is separately authorized or Shadow revises the contract to permit a Gate 1-only capture path that does not promise task enqueue/worker consumption.

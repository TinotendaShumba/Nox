# Nox Stage 5.2 Gate Sequencing Reconciliation

**Mode:** Read-only analysis. No source, test, configuration, or accepted contract changes were made for this report.

## Executive recommendation

The current Gate 1 contract cannot be implemented as a production signal integration while simultaneously preserving the explicit no-action-migration boundary and the existing legacy command path. The safe sequence is to split Gate 1 infrastructure from production ingress activation:

1. **Stage A — Gate 1 infrastructure, test-only ingress:** Build and review the runtime-owned gateway, session/context lifecycle, fixed-source ports, envelope/receipt and bounded admission logic. Exercise it with test-only signal adapters and test-only handler compositions. Keep real UI/voice signals connected only to the current legacy path. Keep production `BOOTSTRAP_EMPTY` and do not introduce production submissions.
2. **Gate 2 and Gate 3 — complete and independently review the production interaction lifecycle:** Implement prompt presentation and the approved task/cancellation/shutdown behavior against test compositions. These are prerequisites for a production signal route that can create confirmation-required requests and safely retire sessions.
3. **Stage B — project action integration, inactive profile:** In one coherent change, add the explicit `PROJECT_OPEN_PILOT` composition profile and its handler factory, structured project-intent routing, confirmed request presentation, and removal of the legacy project-open execution branch. Connect trusted UI/voice signals as the single route for action intents. Keep normal startup on `BOOTSTRAP_EMPTY`; when the pilot profile is not explicitly selected, the migrated project action reports a controlled unavailable/denied result and never falls through to the legacy action.
4. **Stage C — explicit activation:** Only after independent review and separate activation approval, change the deliberate composition-root profile selection to `PROJECT_OPEN_PILOT`. Verify the complete source-to-handler path. Do not select the profile from user configuration, recognized phrases, or installed-file presence.

This sequencing preserves the current application behavior through Stage A. Stage B intentionally changes the project-opening route to fail closed while the pilot remains inactive; that change is necessary to prevent the old direct execution route from surviving beside the dispatcher. Stage C is the only stage that permits the dispatcher handler to launch VS Code in production.

The proposal therefore needs a narrow formal amendment to the Gate 1 contract: actual production signal wiring is a **Stage B activation boundary**, not a Gate 1 prerequisite. Gate 1 acceptance must allow test-only adapters to prove the same capture contract without claiming that production input is protected.

## 1. Exact conflict

The accepted contract places actual production signal wiring and synchronous capture in Gate 1, then says capture atomically creates and queues a `DispatchTask` for the worker to submit to the dispatcher. The implementation authorization simultaneously says not to migrate `project.open_code` or any other production route, not to register a production handler, and to preserve the legacy project-opening behavior until the complete migration is separately reviewed.

Current input signals already have one production receiver each:

- `ChatBox.submitted` connects to `Nox.on_chat_submit` in [widget.py](/D:/DEV/Nox/noxapp/widget.py:230).
- `Transcriber.heard` connects to `Nox.on_voice_heard` in [widget.py](/D:/DEV/Nox/noxapp/widget.py:235).
- `WakeListener.heard` connects to `Nox.on_wake` in [wake.py](/D:/DEV/Nox/noxapp/wake.py:200).
- `on_voice_heard()` and `on_wake()` call the common legacy `on_chat_submit(..., voice=True)` path in [listening.py](/D:/DEV/Nox/noxapp/listening.py:143) and [wake.py](/D:/DEV/Nox/noxapp/wake.py:206).
- `on_chat_submit()` asks `Commands.handle()` for a `Reply`; `run_reply()` invokes `reply.action()` directly in [conversation.py](/D:/DEV/Nox/noxapp/conversation.py:105) and [conversation.py](/D:/DEV/Nox/noxapp/conversation.py:129).

Adding a second production capture connection leaves two consumers of the same emission. If capture submits `project.open_code`, the worker reaches the currently empty production handler registry and cannot launch the action; meanwhile the legacy `Reply.action` can still call VS Code directly. That is duplicate routing and leaves the consequential effect outside permission enforcement. Suppressing the legacy action for that input would be the prohibited project action migration. Leaving the new gateway unconnected avoids the duplicate but does not meet the current Gate 1 wording requiring real signal wiring.

The production runtime is currently intentionally empty: [runtime.py](/D:/DEV/Nox/noxapp/permissions/runtime.py:223) builds dependencies, [runtime.py](/D:/DEV/Nox/noxapp/permissions/runtime.py:234) freezes an empty handler registry, and [runtime.py](/D:/DEV/Nox/noxapp/permissions/runtime.py:236) constructs the dispatcher. Stage 5.2-I provides the worker/coordinator, but there is no interaction gateway or production capture route. Its plan explicitly defers ingress and production submissions ([Stage 5.2-I plan](/D:/DEV/Nox/review/STAGE_5_2_I_IMPLEMENTATION_PLAN.md:295), [same](/D:/DEV/Nox/review/STAGE_5_2_I_IMPLEMENTATION_PLAN.md:306)).

## 2. Verified lifecycle and dependency map

### Current legacy route

```text
Typed ChatBox.submitted ─┐
PTT Transcriber.heard ───┼─> Nox conversation/listening slots
WakeListener.heard ──────┘       |
                                 v
                      on_chat_submit(text, voice hint)
                                 |
                                 v
                         Commands.handle(text)
                                 |
                    parse_pc(text, routines_map)
                                 |
                         Reply(action=...)
                                 |
                                 v
                       run_reply() calls action
                                 |
            Nox.do_pc -> _pc_project -> dev.open_in_code
```

`parse_pc()` recognizes project-open phrases and returns the `project` operation; its relevant patterns include “open/start/work on/show … project/repo/repository” and “open/edit … in VS Code/Code” ([pc_phrases.py](/D:/DEV/Nox/noxapp/pc_phrases.py:147)). `Commands.handle()` wraps parsed PC results in a `Reply.action` call to `host.do_pc()` ([commands.py](/D:/DEV/Nox/noxapp/commands.py:204)). The PC route resolves the project then calls `dev.open_in_code()` ([pc_glue.py](/D:/DEV/Nox/noxapp/pc_glue.py:331), [pc_glue.py](/D:/DEV/Nox/noxapp/pc_glue.py:341)); `dev.open_in_code()` invokes argument-separated `Popen` directly ([dev.py](/D:/DEV/Nox/noxapp/dev.py:82)).

The normal intent path is therefore **signal → conversation parser → direct Reply callback → process helper**, without dispatcher submission. A repository search in the accepted architecture plan found no application `dispatcher.submit` call outside the permission subsystem ([architecture plan](/D:/DEV/Nox/review/STAGE_5_2_ARCHITECTURE_PLAN.md:23)). The only current Qt coordinator submission call is the worker invoking its internal dispatcher for an already admitted task ([qt_dispatch.py](/D:/DEV/Nox/noxapp/permissions/qt_dispatch.py:317)).

### Required migrated route

```text
One composition-owned source signal connection
  -> NoxInteractionController selects fixed ui/voice port
  -> bounded parser/project resolver creates immutable intent
  -> gateway capture: idempotency + session validation + task admission
  -> one worker submits immutable request to dispatcher
  -> dispatcher policy/audit/confirmation/final execution gate
  -> explicitly registered project handler revalidates canonical target
  -> shell=False VS Code launch
  -> queued controlled result to UI
```

The gateway/worker path is not a substitute permission system: policy, confirmation, audit, and final execution remain dispatcher responsibilities. The capture flow is already explicit in [Gate contract §4.2](/D:/DEV/Nox/review/STAGE_5_2_GATE_CONTRACT.md:153); it is not implemented in current source.

## 3. What can be done without production signal wiring

Gate 1 can establish most of its security-critical **infrastructure** with test-only ingress adapters:

- Runtime-owned gateway/session objects and fixed source-bound ports.
- Opaque session facade, generation, monotonic 30-minute expiry, close/replacement behavior, and context issuance/retirement ownership.
- Immutable intent, envelope, receipt, and internal submission key construction.
- Bounded idempotency accounting, queue admission and lookup-only `deliver()` semantics.
- Project-intent shape validation and canonical target resolution in isolated tests.
- Tests using fake UI/voice signals, controlled clocks and test-only composition.
- Negative tests proving UI-facing facade objects cannot obtain dispatcher/authority/registry references.

The test adapter must model the production signal boundary and be composition-owned by the fixture. Test results must be labeled as **test-composition coverage**. They cannot prove actual Qt production signal connection count, production route convergence, or that legacy callbacks are unreachable.

For Stage A, production must continue to have its present connections and behavior: no gateway production signal connection, no production action submission, no production handler, and `BOOTSTRAP_EMPTY`. The runtime may own an unexposed, inert gateway only if construction itself does not create sessions, admit requests, or change startup behavior. Otherwise gateway construction remains test-composition-only until the later integration stage; that choice should be settled in the Gate amendment.

## 4. When real signal wiring must occur

Real signal wiring must occur at the same cutover that removes the corresponding legacy action route. It must not be added as an observer beside `on_chat_submit()`.

For project intents, the production event router must ensure exactly one outcome:

1. Recognized project intent is captured once by the fixed UI/voice ingress port; the legacy `_pc_project` callback is not created or called.
2. Non-project commands follow explicitly retained legacy behavior and do not gain a claim of permission coverage.
3. Invalid, unavailable, queue-full, or denied project intent returns controlled visible failure and does not call `dev.open_in_code()` as fallback.

Because the existing signal carries only text, single-connection wiring and capture happen synchronously at this boundary as required by [Gate contract §4.2](/D:/DEV/Nox/review/STAGE_5_2_GATE_CONTRACT.md:155). PTT and wake source classification must be provided by signal origin, not transcript content. Test-only adapter success in Stage A does not authorize production wiring.

## 5. `project.open_code` migration and activation

### Legacy origin and aliases

- `pc_phrases.parse_pc()` recognizes the project forms at [pc_phrases.py](/D:/DEV/Nox/noxapp/pc_phrases.py:147) and returns `("project", name, None)` at line 150.
- `Commands.handle()` applies `parse_pc()` at [commands.py](/D:/DEV/Nox/noxapp/commands.py:204), wrapping the result as `host.do_pc()` at line 206.
- `_pc_project()` resolves through `_project()` and directly calls `dev.open_in_code()` at [pc_glue.py](/D:/DEV/Nox/noxapp/pc_glue.py:331) and line 341. The no-name path defaults to `current_project` or `APP_DIR`, so migration must explicitly decide whether that implicit target remains valid; the Gate target contract favors exact, unambiguous resolution and should not silently inherit fuzzy/implicit behavior.
- `dev.open_in_code()` is the process launch helper at [dev.py](/D:/DEV/Nox/noxapp/dev.py:82). The generic `app.open` route, routine/chain app opens, plugin routes and other launch callers are explicitly outside the pilot and must remain separate.

The first-party project phrase patterns above are the command aliases to migrate. Additional voice phrase aliases must be obtained from tests and repository search during Stage B; do not assume a model/transcriber prompt is an execution alias. Generic “open VS Code” remains a separate action family.

### Safe migration sequence

1. Before routing production signals, complete and review Gate 2 prompt ownership/presentation and Gate 3 task, context-cancellation, and drain semantics. Gate 1 alone cannot safely process YELLOW confirmation or shutdown races: the contract assigns prompt accept/reject to Gate 2 and full cancellation/final-gate/retirement behavior to Gate 3 ([Stage 5.2-I plan](/D:/DEV/Nox/review/STAGE_5_2_I_IMPLEMENTATION_PLAN.md:300)).
2. Add a distinct explicit `PROJECT_OPEN_PILOT` profile factory that registers the project handler **before** freezing its registry. Retain `BOOTSTRAP_EMPTY` as the runtime default. The contract already specifies the profile ordering and forbids mutable config or implicit activation ([Gate contract §8](/D:/DEV/Nox/review/STAGE_5_2_GATE_CONTRACT.md:385)).
3. Build project intent from bounded structured input. Resolve only unique exact normalized project names under the canonical built-in root; deny ambiguous/fuzzy-only, nonexistent, external and escaping-symlink targets. Bind canonical path and display identity into the immutable request fingerprint. Revalidate the same canonical target immediately before launch. Confirmation must identify that resolved target. These behaviors are specified in [Gate contract §7](/D:/DEV/Nox/review/STAGE_5_2_GATE_CONTRACT.md:374).
4. At the production cutover, route project-open phrases through the controller only and remove the legacy `_pc_project` effect for those phrases. No dispatcher error, profile absence, audit failure, target change, confirmation rejection, or queue overload may fall back to `dev.open_in_code()`.
5. Before activation, if production still uses `BOOTSTRAP_EMPTY`, the migrated project-intent branch returns a visible controlled `feature_unavailable`/denied result and does not launch. This is a deliberate temporary feature outage, not authorization. Do not preserve old direct launch to mask pilot inactivity.
6. After independent review and separate approval, select `PROJECT_OPEN_PILOT` explicitly at the composition root. Confirm request source support and YELLOW classification in the registry; the current entry is GREEN and PC-only ([registry.py](/D:/DEV/Nox/noxapp/permissions/registry.py:202)), so those fields must be deliberately reviewed in Stage B rather than silently assumed compatible.

### Failure and rollback

- **Before Stage B cutover:** rollback means no production wiring/profile change; existing legacy route stays untouched.
- **During/after Stage B but before activation:** feature is visibly unavailable; legacy project launch remains blocked for project phrases. Rollback may restore the previous release as a whole only under the project's normal release process, but must not add an in-process direct fallback.
- **After Stage C activation:** dispatcher, audit, target, confirmation or handler failure denies launch. It must not try the old callback. Deactivation returns the explicit profile to `BOOTSTRAP_EMPTY`, producing controlled unavailability.
- A failed startup/profile construction must fail closed before exposing a usable gateway. The runtime must retain its existing dependency identity, audit ownership and shutdown guarantees.

## 6. Assessment of the proposed A/B/C sequence

| Proposed stage | Assessment | Required refinement |
|---|---|---|
| **A: test-only trusted ingress/session infrastructure** | Safe and useful; does not need production signal wiring or a production handler. | This is Gate 1 infrastructure only, not proof of production signal integration. Formal Gate contract amendment is needed because current §4.1 and §4.2 explicitly place real signal wiring/capture in Gate 1. Keep production runtime inert/empty. |
| **B: project action handler, confirmation, legacy removal, trusted real signal route** | Safe only after Gate 2 and Gate 3 guarantees are complete and reviewed. Handler registration and route cutover belong together to prevent old/new parallel execution. | Keep profile inactive and startup on `BOOTSTRAP_EMPTY`. Project phrases must fail visibly with no fallback until Stage C. Treat this as an intentional production behavior change and authorize it explicitly. |
| **C: explicitly activate production profile** | Correct separation: activation is a deliberate composition-root decision after review. | Requires separate approval and evidence that only the pilot profile/handler is active and every project phrase is intercepted exactly once. |

The original Architecture Plan already sequences trusted ingress, then bounded prompt/task/shutdown handling, then handler registration and only then replacement of legacy project phrases ([architecture plan §8](/D:/DEV/Nox/review/STAGE_5_2_ARCHITECTURE_PLAN.md:86)). This supports the broad A-before-B ordering, but it does not resolve the later contract's demand for real signal wiring within Gate 1. It also calls for enabling only after Gates 1–3 are reviewed ([architecture plan](/D:/DEV/Nox/review/STAGE_5_2_ARCHITECTURE_PLAN.md:141)).

## 7. Required Gate contract amendments

Do not edit the accepted contract as part of this analysis. Before implementation resumes, Shadow should approve an amendment or superseding sequencing decision covering:

1. **Gate 1 test/production distinction:** allow test-only ingress signal adapters to prove the fixed-source and capture semantics; defer real Qt production signal connection until Stage B's no-fallback project route cutover.
2. **No production submissions during Gate 1:** state that Gate 1 infrastructure tests may enqueue test tasks, but production remains `BOOTSTRAP_EMPTY`, has no ingress-generated dispatcher submissions, and does not change legacy behavior.
3. **Gate 2/3 prerequisite:** production signal routing must wait until confirmation UI and cancellation/task/shutdown guarantees are implemented and independently reviewed.
4. **Stage B inactive-profile behavior:** once a project phrase is removed from legacy execution, inactive `BOOTSTRAP_EMPTY` returns a visible controlled unavailable result; it must never call legacy `dev.open_in_code()`.
5. **Activation authority:** preserve profile default and require separate explicit code-level activation approval after Stage B review.
6. **Boundary wording:** distinguish ingress infrastructure coverage from complete mediation. Gate 1 acceptance with test-only adapters must not say live typed/voice actions are protected or that production UI/voice has migrated.

The contract's no-fallback language in §5.3 is compatible with Stage B, but its present location and “For `project.open_code`” language can be read as authorizing earlier route replacement. Amendments should state the exact stage at which that replacement occurs.

## 8. Stage boundaries and acceptance criteria

### Stage A — Gate 1 infrastructure, test-only

**Allowed:** gateway/session/context lifetime primitives; fixed source-bound ports; immutable intent/envelope/receipt; idempotency/admission logic; canonical target resolver as pure/testable logic; test-only adapter and fake handler composition.

**Not allowed:** production signal connections, production handler registration, project phrase interception, project-open launch, profile activation, Gate 2 presenter, or full Gate 3 cancellation protocol.

**Acceptance tests:** trusted UI/voice port identity and spoof rejection; transcript/source separation; source/context issuance ownership; fake signal wired once in fixture; capture before worker delivery; replay lookup only; identical-text independent events; idempotency and queue saturation; controlled clock/session generation/expiry; close/replacement and deferred lease cleanup; malformed/foreign facade and receipt rejection; target ambiguity/existence/containment/symlink rules; test fixture cannot obtain internal authority; production runtime remains empty and receives no submissions.

### Gate 2 and Gate 3 prerequisites

Implement and review prompt display/accept/reject/expiry and the complete task/cancellation/drain integration specified by their accepted scopes. Test all paths against fake handlers, especially cancellation/acceptance/final-gate races, exactly-once terminal records, shutdown during pending/active work, and logger lifetime. Do not add production action handling or route cutover in these prerequisite gates.

### Stage B — first production action integration, inactive profile

**Allowed only after Gates 1–3 prerequisite review:** explicit pilot profile factory and pre-freeze handler registration; `project.open_code` YELLOW/source/schema updates; structured project intent parser; single real UI/voice signal route; project alias interception; legacy fallback removal for that effect; target resolution/revalidation; prompt/result UI wiring; controlled unavailability under `BOOTSTRAP_EMPTY`.

**Not allowed:** selecting the pilot profile in normal startup or extending mediation to generic VS Code, routines/chains, plugins, undo, other file/system/process actions.

**Acceptance tests:** every alias routes to exactly one structured request; legacy `_pc_project` and `dev.open_in_code` are not called for migrated phrases; generic app launch remains explicitly distinct; exact target appears in confirmation; reject/expiry/audit/queue/profile failures produce no launch; changed/symlink-escaped/out-of-root target denies; handler missing/frozen registry mismatch fails closed; boot default remains empty; no handler activation from config/phrase/file presence; subprocess uses argv and shell false.

### Stage C — explicit production activation

Requires separate authorization. Change only the deliberate composition-root selection to `PROJECT_OPEN_PILOT`, after the Stage B bundle is reviewed. Acceptance proves normal launch selects the approved profile only, logger ownership is acquired, registry is frozen with exactly the approved handler, and one end-to-end fake/controlled integration test plus safe mocked process invocation covers the full UI/voice-to-dispatch path. Existing legacy alias tests remain and prove no alternate direct route.

## 9. Security implications

- Test-only Gate 1 is not system-wide authorization and cannot be described as protecting real input.
- Wiring real signals before legacy suppression risks duplicate processing and direct fallback execution.
- Removing the legacy route before the pilot profile is active creates temporary unavailability; this is the safe result. It must be explicit and visible.
- Activating a profile before confirmation, task ownership, context cancellation and audit shutdown are complete can expose requests to incomplete lifecycle guarantees. Hence Gate 2/3 review precedes Stage B.
- `BOOTSTRAP_EMPTY` alone does not disable legacy callbacks. Complete mediation requires the Stage B parser/route cutover.
- The existing registry's `project.open_code` risk/source fields are not yet aligned with the pilot plan. Stage B must classify it as YELLOW and explicitly support trusted UI/voice source according to policy; caller input cannot lower that risk.
- The pilot controls Nox's request to launch VS Code, not behaviors VS Code subsequently performs. Generic app launch, routines, chains and plugins remain outside the boundary.

## 10. Unresolved decisions for Shadow

1. Approve the proposed amendment that separates Gate 1 infrastructure tests from later production signal wiring.
2. Confirm whether Stage A constructs an inert runtime-owned gateway in production or confines gateway construction to test composition until Stage B. Either choice must preserve the Stage 5.1 runtime's empty default and expose no new UI API.
3. Confirm that Stage B may intentionally make project-open phrases unavailable under `BOOTSTRAP_EMPTY`, with no fallback, before Stage C activation.
4. Confirm Gate 2 and Gate 3 completion/review are mandatory prerequisites to Stage B real signal routing and handler registration.
5. Confirm the precise parser treatment of unrecognized project-like wording and the existing implicit `current_project`/`APP_DIR` default; ambiguous or implicit resolution should fail closed unless specifically approved.

Until these points are decided and the Gate contract is formally reconciled, the safe stop remains: no production signal wiring, handler registration, action migration or activation.

## Evidence scope

Reviewed: the accepted Gate contract, the Stage 5.2 architecture plan, the Stage 5.2-I implementation plan, the implementation boundary reconciliation, current `main.py`, runtime/coordinator/dispatcher, widget/conversation/listening/wake, command/project phrase parsing, PC glue, dev launch helper, and project-opening references. Source observations are distinguished above from the recommended sequencing and amendments.

# Nox Execution Roadmap

**Baseline:** [NOX_MASTER_BASELINE_2026-12-23.md](/D:/DEV/Nox/review/NOX_MASTER_BASELINE_2026-12-23.md)  
**Prepared:** 2026-12-23 13:33 UTC  
**Status:** Recommendation only. No implementation authorization is created by this roadmap.

## 1. Engineering principles

1. Preserve the current runnable application and current legacy behavior until a reviewed cutover is ready.
2. Keep `BOOTSTRAP_EMPTY` as normal production startup until explicit activation approval.
3. Make one production action migration at a time, with exactly one execution route and no direct fallback.
4. Test contracts and negative properties with fake handlers/controlled clocks before wiring real signals.
5. Keep audit ownership and context/lease lifetimes explicit through shutdown. Uncertain cleanup stays unresolved.
6. Retain the existing character as fallback until a package adapter is runtime-tested and approved.
7. Never describe a test scaffold as complete mediation, a validator as a sandbox, or in-process plugins as sandboxed.

## 2. Recommended sequence

### Milestone 0 — Resolve governance and contract prerequisites

**Purpose:** Make implementation authority and Gate boundaries unambiguous before source work.

**Work:**

- Ask Shadow to reconcile the Stage 5.2 Gate contract with the current [sequencing reconciliation](/D:/DEV/Nox/review/STAGE_5_2_GATE_SEQUENCING_RECONCILIATION.md): Gate 1 may build/test trusted ingress with test-only adapters; actual production signal capture waits until the action route can be cut over without a legacy duplicate.
- Reconcile the contract’s Gate 3 queued-task shutdown wording with the approved Stage 5.2-I FIFO drain implementation.
- Record Shadow’s Stage 5.2-I acceptance decision in a current review artifact. User reports acceptance, but current archived bundle note says it is evidence rather than an acceptance decision, and the correction report says not accepted.
- Confirm the temporary inactive-profile behavior: after the project route is migrated, `BOOTSTRAP_EMPTY` returns visible unavailable/denied feedback and never falls back to direct VS Code launch.

**Acceptance:** Approved amended contract/decision record; Stage 5.2-I status resolved; no code changes required.  
**Owner/authorization:** User authorizes documentation proposal; Shadow reviews architecture; user approves contract changes and implementation scope.  
**Blocker removed:** Prevents Gate 1/production-wiring contradiction and ensures shutdown criteria are consistent.

### Milestone 1 — Stage A: Gate 1 infrastructure, test-only ingress

**Purpose:** Add trusted root ingress primitives without altering production input routes or action behavior.

**Scope:** Runtime/gateway-owned session and context lifecycle, fixed UI/voice source-bound ports, opaque session facade, request and `UserIntent` validation, event envelope/receipt, generated idempotency keys, bounded admission integration, monotonic 30-minute TTL, canonical project intent resolution, and context/task lease handling. Use test-only adapters for signal origin and test-only handler compositions.

**Production state:** Keep `BOOTSTRAP_EMPTY`, no handlers, no production signal capture, no production action submission, and the current project action route unchanged. Test fixture signals must prove source selection by connection origin, not a user-provided source.

**Likely files:** `noxapp/permissions/ingress.py` (new), `noxapp/permissions/runtime.py`, narrowly required coordinator/model modules, new/extended ingress and runtime tests. Do not change `conversation.py`/`commands.py` to route production project actions in this milestone. Do not modify `main.py` production profile selection.

**Acceptance tests:**

- Fake typed/UI and voice/wake-origin signals get fixed `ui`/`voice` identities; transcript text cannot spoof source.
- Session owner, generation, TTL and close/replacement behavior; context is not retired while lease/task cleanup is outstanding.
- Capture exactly once at the test adapter boundary; receipt replay returns original outcome; `deliver()` is lookup-only.
- Equal text from distinct emissions receives distinct keys; queue and idempotency capacity fail closed without evicting live entries.
- Foreign/expired/cross-session session, receipt and envelope objects are rejected.
- Project intent tests cover exact match, ambiguity, missing target, external path and symlink escape.
- Production runtime still has zero registered handlers and zero production task submissions.

**Review gate:** Independent source/security review of Stage A before Gate 2 or any production signal change.

### Milestone 2 — Gate 2: confirmation presentation against test composition

**Purpose:** Present dispatcher-owned prompts safely without authorizing through the UI.

**Scope:** A Qt presenter owns only opaque prompt handles and controlled prompt display data. Dispatcher/ConfirmationManager remain authoritative for decision, request fingerprint, context and expiry. Yes/No delivery, stale clicks, replacement, close and result rendering use the approved worker/coordinator protocol.

**Production state:** No production action handler or project-route migration. Use fake `YELLOW` test handlers and temporary audit storage.

**Likely files:** New presenter/adaptor module as needed; `noxapp/chat.py`, `noxapp/widget.py`, possibly `conversation.py` only at the controlled UI seam; permission coordinator changes only if required by approved contract; confirmation UI and integration tests. Do not wire the pilot yet.

**Acceptance tests:** Prompt text is actual operation description; duplicate/stale clicks cannot replay; queue saturation preserves reserved rejection; rejection ends only that request; expiry does not cancel the interaction; worker-to-GUI signals are queued; UI closes while prompt/task remains correctly accounted.

**Review gate:** Independent UI-thread, authorization and lifecycle review.

### Milestone 3 — Gate 3: full task, cancellation and shutdown protocol

**Purpose:** Complete the remaining cancellation/fencing/retirement lifecycle before real signal/action cutover.

**Scope:** Reconcile FIFO drain versus cancellation wording first. Implement only the approved cancellation fence, marker-failure recovery, control lane, task accounting, interaction retirement, audit ordering and application shutdown semantics. Do not introduce a general job framework or migrate actions.

**Likely files:** `noxapp/permissions/qt_dispatch.py`, `dispatcher.py`, `confirmation.py`, `models.py`, `runtime.py`, `main.py`, focused permission tests and relevant lifecycle docs.

**Acceptance tests:** Deterministic races for submit/accept/reject/expire/cancel/final gate/shutdown, marker failure and recovery, control-capacity saturation, no logger close while task or cleanup can write, deferred context retirement, no deadlocks, single owner for terminal audit. Confirm one serial worker, capacity 32, FIFO drain and exactly-once accounting.

**Review gate:** Independent adversarial concurrency review. Do not proceed on test success alone.

### Milestone 4 — Stage B: `project.open_code` production cutover, inactive profile

**Prerequisite:** Stages A, Gate 2 and Gate 3 accepted; contract amendments recorded; separate implementation authorization.

**Purpose:** Make the first production action have one route through trusted ingress and dispatcher, while keeping activation off by default.

**Scope:**

1. Add an explicit `PROJECT_OPEN_PILOT` profile factory and register the one handler before the handler registry freezes. Keep `BOOTSTRAP_EMPTY` default and unchanged.
2. Review and update action schema/source/risk: project open must be YELLOW; support intended UI and voice sources; callers cannot select/lessen risk. The current registry entry is GREEN and PC-only (`noxapp/permissions/registry.py:202-203`).
3. Parse approved project-open phrases into structured intents. Resolve exact unique names under the canonical built-in root only; deny fuzzy/ambiguous, missing, external, non-directory and escaping symlink targets. Bind canonical target into the immutable fingerprint and confirmation display. Revalidate same target immediately before argument-separated launch.
4. In one cutover, connect real source-origin signals to the controller for action intents and remove the project effect from the legacy `Reply.action`/`_pc_project` route. Maintain ordinary unrelated legacy commands outside the pilot.
5. Ensure missing profile, denial, rejection, expiry, audit error, stale target, queue full or handler failure is visible and never calls `dev.open_in_code()` as fallback.

**Likely files:** `noxapp/permissions/runtime.py`, profile/handler module (new), `widget.py`, `main.py` composition wiring, `commands.py`, `conversation.py` or dedicated intent router, `pc_phrases.py`, `pc_glue.py`, `dev.py` only if the handler needs a shared safe launch helper, plus parser/dispatch/integration tests and permission docs. Keep generic `app.open`, routines/chains, plugins and other process routes explicitly outside this pilot.

**Acceptance tests:** All aliases are inventoried and test-routed once; no legacy helper call for project aliases; generic app open stays distinct; source identity is from the signal connection; canonical target/fingerprint and immediate revalidation; exact confirmation; all failure paths no launch; argument list with `shell=False`; inactive default feedback and zero handler activation; startup profile identity/freeze tests.

**Rollback:** Before the cutover, revert by leaving old production wiring untouched. After the cutover but before activation, retain project phrases as visible unavailable/denied requests—never restore a hidden direct fallback. A release rollback may return to a previous complete build under normal release controls, but no mixed in-process dual route.

**Review gate:** Independent end-to-end route review and user approval for the production behavior change.

### Milestone 5 — Stage C: explicit pilot activation

**Prerequisite:** Stage B independently reviewed; separate user authorization.

**Scope:** Change only the deliberate composition-root profile selection to `PROJECT_OPEN_PILOT`. Do not permit user config, phrase recognition, environment file presence or installed handler detection to select it.

**Acceptance:** Exactly one approved handler registered before freeze; default tests still prove `BOOTSTRAP_EMPTY`; production composition selection is explicit; trusted UI/voice reaches confirmation and dispatcher; failures fail closed; no legacy action execution path; audit ownership and shutdown stay valid.

**Rollback:** Revert explicit profile selection to `BOOTSTRAP_EMPTY`; migrated project action becomes unavailable. Never reinstate direct fallback as a runtime alternate.

### Milestone 6 — Core speech lifecycle remediation

**Status:** Planned, not implemented. Keep separate from permission pilot stages unless Shadow chooses an explicit shared release gate.

Implement from [speech lifecycle plan](/D:/DEV/Nox/review/CHARACTER_SPEECH_LIFECYCLE_IMPLEMENTATION_PLAN.md) and [backend feasibility](/D:/DEV/Nox/review/SPEECH_BACKEND_FEASIBILITY.md): monotonically increasing utterance tokens, serialized scheduler, operation identity, separate logical speaking/backend producer-busy state, token-checked callbacks/timers, honest producer-quiescence acknowledgement, staged platform capabilities, and shutdown participation through the existing application shutdown gate. No claim of acoustic silence. Windows winsound and pyttsx3 remain non-interruptible unless specifically validated; `sounddevice` stays optional and capability-gated.

**Acceptance:** Deterministic fake-backend barrier tests for stale callbacks, synth/playback races, duplicate completion, queue advance once, cancellation failures and shutdown; then separately validated platform adapters. Microphone capture only after matching natural completion or proven producer quiescence. Do not wire Character INTERRUPTED/ERROR effects until Core ownership is correct.

### Milestone 7 — Character API host adapter and Prime integration decision

**Status:** API/validator exist; host adapter and importer do not. Current PaintMixin/Sprites renderer remains the fallback. Prime ZIP validates statically but has not been integrated.

After a separate product/architecture review, implement a narrow GUI-thread host adapter, callback queue and lifecycle tests. Require package static preflight, compatible minor and runtime capability checks; never import a package solely because `compatible=True`. The currently delivered Prime 0.3 ZIP must not be integrated as-is: its completion callback is invoked with zero arguments and its `ON_COMPLETE_REASONS` includes cancellation/shutdown, both contrary to the official API 1.1 D1/callback contract. Preserve the old ZIP and require a separately versioned correction, then test it against the official host adapter. Review package code as trusted in-process Python, not sandboxed. Stage an import/rollback workflow only after the adapter is proven. Retain current renderer until successful integration and rollback are demonstrated.

## 3. Dependency diagram

```mermaid
flowchart TD
  C[Shadow reconciles Gate contract + records Stage 5.2-I status]
  A[Stage A: Gate 1 infrastructure, test adapters]
  G2[Gate 2: prompt UI lifecycle]
  G3[Gate 3: cancellation, task and shutdown lifecycle]
  B[Stage B: one project.open_code cutover, inactive profile]
  R[Independent route/security review]
  C1[Stage C: separately approved pilot activation]
  S[Core speech lifecycle stages]
  H[Character host adapter + package decision]
  C --> A --> G2 --> G3 --> B --> R --> C1
  S --> H
  A -. no production action route .-> G2
  G3 -. required lifecycle .-> B
```

Speech and Character work can proceed as separately authorized tracks, but Character interruption/error hooks depend on corrected Core speech lifecycle. Neither track changes permission authorization. Avoid shared `widget.py`/`main.py` edits without an explicit change plan and a single shutdown owner.

## 4. Cross-stage acceptance and authorization table

| Stage | Production effect allowed? | Default profile | Required independent review | New user authorization |
|---|---|---|---|---|
| Contract reconciliation | No | N/A | Shadow architecture review | User accepts amended contract |
| Stage A | No; test fakes only | `BOOTSTRAP_EMPTY` | Gate 1 infrastructure/security | Stage A implementation authorization |
| Gate 2 | No; test fakes only | `BOOTSTRAP_EMPTY` | Prompt/UI/security | Gate 2 authorization |
| Gate 3 | No; test fakes only | `BOOTSTRAP_EMPTY` | Race/lifecycle/security | Gate 3 authorization after drain wording reconciliation |
| Stage B | No, until activation; project route is migrated and unavailable under empty profile | `BOOTSTRAP_EMPTY` | End-to-end cutover/security review | Explicit production cutover authorization |
| Stage C | `project.open_code` only | Explicitly selected pilot | Final activation review | Separate activation authorization |
| Speech stages | No change to permission actions | N/A | Backend/lifecycle reviews per stage | Speech implementation authorization |
| Character adapter | No privilege or permission integration | N/A | API/package/runtime review | Character integration authorization |

No acceptance criterion in this table is implied by passing `unittest` alone. Each review must inspect current source, failure paths, and exact production call graph.

## 5. Main risks and mitigations

| Risk | Severity | Mitigation / release gate |
|---|---|---|
| New ingress observer plus legacy handler causes duplicate or unprotected execution | Critical | No dual wiring. Stage A fake adapters only; Stage B switches the exact action route and removes fallback in one reviewed change. |
| Stage contract still requires real Gate 1 signal wiring | High | Obtain formal amendment before implementation. Do not silently reinterpret accepted text. |
| Gate 3 drain/cancellation wording conflict | High | Reconcile contract before Gate 3; preserve actual FIFO worker behavior unless Shadow authorizes a change. |
| Handler profile accidentally enabled from mutable config/phrase/file presence | Critical | Explicit code-level composition choice only; default and tests remain empty. |
| Project path changes after prompt | High | Canonical fingerprint target and same-target prelaunch revalidation; stale denial, no fallback. |
| Legacy generic VS Code, plugin, routine/chain or other action is mistaken as covered | High | Scope tests/reporting by exact action ID and callsite; no broad “Nox is permission protected” claim. |
| Logger closes while worker/cancellation/lease cleanup can write | Critical | Keep one coordinator as lifecycle owner; test unresolved cleanup and never force cleanup. |
| Speech stop request mistaken for physical cancellation | High | Track producer quiescence; non-interruptible backends defer mic capture, never claim silence from estimate. |
| Prime code treated as safe because validator accepts | High | Review/in-process trust decision; API capability runtime checks; no automatic import/installer; retain legacy fallback. |
| Plugin receives broad host authority | High when enabled | Keep disabled unless explicitly reviewed; capability API is not a hostile-code sandbox; process isolation is separate work. |
| Tests pass while GUI/thread affinity is wrong | Medium/High | Add real QApplication integration tests for signal threading/queued delivery and quit lifecycle, still with fake handlers. |
| No reproducible dependency manifest or Git history | Medium | Separate release engineering task; capture dependency versions and create repo metadata only after user approval. |

## 6. Exact next implementation task

**Do not start source implementation yet.** The exact next task is a Shadow-reviewed, user-approved amendment to `review/STAGE_5_2_GATE_CONTRACT.md` (or a formally superseding contract) that:

1. Defines Stage A Gate 1 as test-only ingress/admission and explicitly prohibits production signal capture/dispatcher submissions there.
2. Moves actual production signal wiring to the Stage B no-fallback action cutover after Gate 2 and Gate 3 are independently accepted.
3. Defines visible `feature_unavailable`/denied behavior under default `BOOTSTRAP_EMPTY` after route cutover and before Stage C activation.
4. Reconciles FIFO drain and queued-task cancellation wording.
5. Reaffirms explicit activation approval and that no current action is protected.

After that decision, request separate implementation authorization for **Stage A only**. This ordering preserves current Nox while avoiding a duplicate execution path.

# Nox Stage 5.2: Gate 1–3 Implementation Contract

Repository: `D:\DEV\Nox`  
Status: amended design contract; no implementation is authorized by this document.

## 1. Purpose and evidence labels

This contract defines the sequenced project.open_code pilot. Stage A is Gate 1 infrastructure using test-only ingress. Gates 2 and 3 must be implemented and independently accepted before Stage B production signal migration. Stage B performs a single-route project-open cutover with the pilot inactive and removes the legacy direct route. Stage C is separate production activation requiring explicit user approval. The contract does not claim current production actions are protected.

The labels below distinguish evidence from design:

- **Verified current behavior** describes source inspected for this contract.
- **Proposed contract** describes required Stage 5.2 behavior, not behavior that exists today.
- **Assumption / Shadow decision** identifies a choice that needs confirmation before implementation.

Relevant verified source includes `noxapp/main.py`, `noxapp/widget.py`, `noxapp/chat.py`, `noxapp/conversation.py`, `noxapp/listening.py`, `noxapp/wake.py`, `noxapp/permissions/runtime.py`, `dispatcher.py`, `models.py`, `confirmation.py`, `registry.py`, `noxapp/pc_glue.py`, and `noxapp/dev.py`.

## 2. Verified current behavior and constraints

1. `main()` creates `QApplication`, constructs `PermissionRuntime`, then constructs `Nox`; it closes the runtime from `aboutToQuit` and again idempotently in `finally` (`noxapp/main.py:27-58`). Runtime construction creates the authority and source identities, default action registry, policy, confirmation manager, audit logger, an **empty frozen** handler registry, and dispatcher (`noxapp/permissions/runtime.py:154-176`). Wiring validation requires that the registry is frozen and empty (`runtime.py:198-212`). This fail-closed Stage 5.1 default must remain.
2. Runtime has no supported method for issuing a trusted root request or interaction context. It exposes a dispatcher property while the source authority and issued sources remain internal runtime fields (`runtime.py:161-163, 214-218`). `SourceAuthority` has an `RLock`, a default 24-hour idle context TTL and 10,000-context capacity (`models.py:142-155`); it issues, leases, prunes and retires contexts (`models.py:173-247`). These operations must remain behind the gateway, not become a UI-facing source/context factory.
3. Dispatcher accepts immutable `ActionRequest` through `submit`, checks dependency identity, parent linkage, source and context recognition, policy, handler availability and required audit; prompt acceptance and final execution are separate dispatcher/confirmation-manager operations (`dispatcher.py:254-375, 377-410, 676-790`; `confirmation.py:332-427`). Direct `submit` requires an already issued request. It does not constitute a safe public root-ingress API.
4. `Nox` stores `PermissionRuntime` (`widget.py:64-68`). Chat typed submission and boolean answers connect directly to conversation methods (`widget.py:230-231`). The current ChatBox displays generic “Are you sure?” and emits Yes/No as `answered(bool)` (`chat.py:78-101`). Conversation stores a `Reply` callback with a local 20-second deadline, then invokes it on Yes (`conversation.py:105-166`). That legacy flow is not dispatcher authorization.
5. Voice transcription invokes `on_chat_submit(..., voice=True)` (`listening.py:143-152`); wake-word follow-up also enters that path (`wake.py:206-212`). The `voice` boolean is an internal routing hint, not a trustworthy caller-supplied permission identity. Trusted origin must be captured at the application signal boundary.
6. Dispatcher execution is synchronous in the calling thread. Its `shutdown()` rejects/cancels known pending work and retires active contexts, but it does not provide general worker creation or an asynchronous drain (`dispatcher.py:461-510`). `PermissionRuntime.close()` shuts dispatcher, closes logger, then releases audit-path ownership (`runtime.py:228-248`). A handler already past RUNNING cannot be rolled back.
7. Existing target routing is `pc_phrases` → `commands` → `Reply.action` → `pc_glue._pc_project` → `dev.find_project` / `dev.open_in_code` (`pc_phrases.py:146-150`, `commands.py:204-206`, `pc_glue.py:331-348`). `find_project()` uses fuzzy/first-match lookup and `list_projects()` reads user configuration (`dev.py:14-38, 45-61`); no separate trusted external-project allowlist was found. `open_in_code()` uses an argument list with `shell=False` (`dev.py:82-87`). The permission registry currently classifies `project.open_code` GREEN, permits source `pc`, and accepts a text path (`permissions/registry.py:202-203`). The accepted pilot requires revisiting that definition deliberately; it does not authorize silently retaining it.

## 3. Shared types and ownership vocabulary

The following are **proposed** public types. Names may change only if the implementation preserves these semantics and Shadow reviews the change.

```python
from dataclasses import dataclass
from enum import Enum
from typing import Mapping, TypeAlias
from typing import Literal

JsonValue: TypeAlias = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]

class IngressKind(str, Enum):
    TYPED_UI = "typed_ui"
    PUSH_TO_TALK = "push_to_talk"
    WAKE_WORD = "wake_word"

class SessionState(str, Enum):
    OPEN = "open"
    CANCELLED = "cancelled"
    CLOSED = "closed"

@dataclass(frozen=True)
class UserIntent:
    action_id: str
    params: Mapping[str, JsonValue]

@dataclass(frozen=True)
class IngressTicket:
    event_key: str                # locally generated; coordinator registration is separate

@dataclass(frozen=True)
class IngressEnvelope:
    event_key: str                # same registered event identity
    session_key: str              # opaque coordinator identity
    session_generation: int       # prevents replacement-session reuse
    intent: UserIntent

@dataclass(frozen=True)
class IngressReceipt:
    event_key: str
    status: Literal["admitted", "dispatch_queue_full", "denied", "event_capacity", "dependency_capacity"]
    task_key: str | None = None   # present only when a task was actually admitted
    error_code: str | None = None

@dataclass(frozen=True)
class EventReceipt:
    event_key: str
    status: str
    ingress: IngressReceipt | None = None

@dataclass(frozen=True)
class CoordinatorEventRecord:
    session_key: str
    session_generation: int
    state: Literal["registered", "replacement_linked", "interpretation_recorded", "finalized", "unresolved"]
    receipt: IngressReceipt | None
    dependency_key: str | None

@dataclass(frozen=True)
class CoordinatorSessionState:
    session_key: str
    generation: int
    admission_open: bool
    event_exhausted: bool
    expires_at_monotonic: float

class InteractionSession:
    def accept(self, prompt: "PromptReceipt") -> "GatewayResult": ...
    def reject(self, prompt: "PromptReceipt") -> "ControlAdmission": ...
    # Ingress close only; it is not a Gate 3 cancellation guarantee.
    def close(self) -> None: ...

class _BoundIngressPort:
    # Internal capability bound by composition to one fixed source.
    def new_ticket(self) -> IngressTicket: ...
    def register_event(self, ticket: IngressTicket, session: InteractionSession) -> EventReceipt: ...
    def link_replacement(self, ticket: IngressTicket, session: InteractionSession) -> EventReceipt: ...
    def record_interpretation(self, ticket: IngressTicket, intent: UserIntent | None) -> EventReceipt: ...
    def finalize_event(self, ticket: IngressTicket) -> IngressReceipt: ...
    # Re-delivery of a finalized event is lookup-only.
    def deliver(self, envelope: IngressEnvelope) -> IngressReceipt: ...

class InteractionGateway:
    # Internal service: no caller-provided IngressKind/source parameter.
    def _open_interaction(self) -> InteractionSession: ...
    def _bind_ingress(self, fixed_kind: IngressKind) -> _BoundIngressPort: ...
    def _acquire_task_lease(self, session: InteractionSession) -> "_TaskContextLease | None": ...

class NoxInteractionController(QObject):
    def on_typed_chat_submit(self, text: str) -> None: ...
    def on_push_to_talk_transcript(self, text: str) -> None: ...
    def on_wake_word_transcript(self, text: str) -> None: ...
    def on_prompt_accept(self, prompt_key: str) -> None: ...
    def on_prompt_reject(self, prompt_key: str) -> None: ...
    def on_chat_closed(self) -> None: ...
```

Do not accept a source name, source object, context ID, request ID, parent ID, permission level, policy version, handler, confirmation token, or authorization object in any UI/plugin-facing session method. The session facade is bound to one bounded chat interaction/context and exposes only accept/reject/close. `close()` closes ingress and is not a Gate 3 cancellation guarantee. It does not expose submit, a source selector, context property, dispatcher, or authority. Only the controller holds the fixed source-bound ingress ports and may submit through them. Prompt receipts are opaque correlation handles, not credentials: the session must validate ownership and current state on every use.

## 4. Gate 1 — trusted ingress and interaction sessions

### 4.1 Proposed interface and trusted creation path

Stage A Gate 1 uses a test-only composition: only its application-owned test controller creates bounded interactions through the gateway and fixed UI/voice ports. No production gateway is constructed, and no production signal is connected to it. After Gates 1, 2 and 3 have each been independently accepted, Stage B may wire the trusted production origins as part of the single-route project-open cutover described in §5.3. Ordinary UI components cannot choose ingress kind; signal origin assigns `ui` or `voice`.

```python
@dataclass(frozen=True)
class PromptReceipt:
    prompt_key: str                  # opaque gateway/UI correlation key

@dataclass(frozen=True)
class GatewayResult:
    status: str                      # controlled result status
    action_id: str | None = None
    request_id: str | None = None
    prompt: "PromptView | None" = None
    error_code: str | None = None   # controlled code; no user/exception text

@dataclass(frozen=True)
class PromptView:
    prompt: PromptReceipt
    text: str                        # dispatcher-provided confirmation description
    expires_at: float                # display hint only; dispatcher is authoritative

```

In Stage A, test-owned signals exercise the typed UI, push-to-talk and wake-word source bindings; this proves behavior only within the test composition. In Stage B, after Gates 1–3 are independently accepted, one composition-owned adapter per verified production source signal is connected as part of the project-open route cutover. Signal origin establishes authority; text or a boolean cannot select it. Both voice origins use the fixed voice port. UI widgets receive only presenter data/signals, not sessions, ports, or permission internals.

Gateway and bound-port construction/injection is restricted to test composition during Stage A. Production construction and signal wiring are deferred until Stage B after Gate 1, Gate 2 and Gate 3 independent acceptance. UI widgets and plugins never receive dispatcher, authority, registry, policy, confirmation manager, logger, handler map, context factory, or raw request factory. This is a supported-API boundary, not a sandbox against hostile in-process Python.

### 4.2 Session and identity rules

- Bound ports map actual signal origin to a fixed source: `ChatBox.submitted → ui`; push-to-talk transcript → `voice`; wake-word transcript → `voice`. The mapping is fixed during composition, not selected by ChatBox, transcript text, or a caller-supplied enum. Wake-word origin is non-authoritative metadata only.
- Gateway internally obtains the opaque context from the runtime-owned authority; each fixed ingress port owns its issued source. The controller retains one context-bound interaction session while open. Callers never receive a mutable authority or context issuance method. Each root `ActionRequest` gets the source from the selected fixed port, the interaction’s context, no parent IDs, and a fresh request identity/fingerprint generated by the existing model contract.
- A session represents one bounded chat interaction tree and has the approved **30-minute inactivity TTL** measured by a monotonic clock. The same session/context may be reused for sequential user commands while open, but each command is a new request and requires a new policy/authorization lifecycle. A terminal request result does **not** close an otherwise active session. A prompt retains the exact request/session binding; acceptance cannot replace its request. The session closes after explicit chat/session close, explicit interaction cancellation, inactivity expiry, chat replacement, or application shutdown. Pending prompt expiry remains the dispatcher’s shorter authoritative deadline.
- Each newly observed trusted signal emission causes its fixed, composition-owned adapter to create one opaque `IngressTicket` locally. The key identifies that event but grants no authority and is not yet registered with the coordinator. Only the coordinator can register it, bind it to the verified source/session generation, reserve a bounded event record, perform replacement, or admit work. A caller cannot supply or alter an event key. Equal text from separate signal emissions always receives separate keys.
- Root intent validation allows only `project.open_code` in this pilot. Unknown IDs fail before dispatch. Gateway accepts only a bounded mapping of JSON-like values, copies it into immutable request parameters, rejects unexpected keys/types/oversize strings, and never accepts caller-provided permission level, context, source, parent, or handler. The action-specific validation is stricter (section 7); generic shape validation is not sufficient.
- Only explicit session cancellation, chat closure/replacement, inactivity expiry, and application shutdown mark a session/context non-admitting and cancel its pending confirmations. Rejecting a prompt or expiring one request does not cancel the session. Session close is terminal and idempotent. The coordinator-owned session record is the sole authority for admission state, generation, and monotonic expiry; the gateway/session lock protects UI/session metadata and prompt ownership only. Every task admission validates coordinator state, session key, and generation. Expired, closed, and cross-session facades/receipts fail closed. There is no context-ID substitution or session rebinding. Root requests with a parent field are rejected.
- Child submissions remain available only through the existing restricted, parent-bound handler capability. The gateway cannot manufacture child authority. A child is bound by dispatcher-held parent request, request ID, source and context, and gets independent policy, audit, confirmation and final execution gate. A canceled/closed parent context rejects child admission.

**Event-ticket lifecycle and registration authority:** the trusted adapter locally creates the ticket, then its fixed bound port calls coordinator registration for that ticket/session exactly once for the observed signal emission. Ticket states are `UNREGISTERED`, `REGISTERED`, `REPLACEMENT_LINKED`, `INTERPRETATION_RECORDED`, `FINALIZED`, and `UNRESOLVED`. `UNREGISTERED` means only that a local key exists; it cannot trigger prompt replacement, task admission, or dispatcher calls. Under the coordinator condition lock, registration validates the bound port’s fixed source and session generation and reserves one event-record slot before recording `REGISTERED`. Duplicate registration of the same key looks up and returns its original registration/event result without consuming another slot. A different signal emission has a different key and receives an independent registration attempt.

Event records are bounded at 4,096 per open session and 65,536 globally. If a session is closed/expired/replaced, or a bound is exhausted, registration returns a controlled terminal denial and performs no replacement or task admission. On capacity exhaustion, the coordinator latches the session `event_exhausted`; later unknown tickets for that session receive the same controlled event-capacity denial without consuming a slot, even if capacity later changes. The adapter retains the returned denial for that local ticket’s lifetime. This denial latch is not an event record and cannot authorize work. A lost or uncertain coordinator response is recovered by `lookup_event(ticket)` only. If lookup cannot establish whether registration committed, the event becomes `UNRESOLVED`, remains non-executable, and is not blindly re-registered. Registered records remain until the owning session is closed and all associated task, dependency, prompt, lease, and audit processing is terminal; only then may the coordinator reclaim them. A closed-session event that still owns a dependency reference must first store a terminal denial receipt, then release the reference.

After interpretation has been recorded, `finalize_event(ticket)` is the only operation that can make the initial root-task admission decision. It validates the registered event and current session/shutdown/queue state, stores an immutable `IngressReceipt`, and, when admitted, atomically transfers the event’s reserved dependency reference to exactly one `DispatchTask` and task-accounting record before returning. The single worker later consumes that already-enqueued task asynchronously. If queue capacity is exhausted, the immutable receipt is `dispatch_queue_full` and there is no task. Invalid input or parser failure stores a controlled denial receipt and creates no task. `deliver(envelope)` only looks up an already-finalized event; if its exact session generation remains open and admissible it returns the exact stored receipt, otherwise it returns a controlled stale/closed denial. It never performs registration, interpretation, replacement, admission, queue reservation, or dispatcher calls. Unknown, unregistered, or mismatched envelopes return a controlled denial with no side effects. An uncertain finalization response is resolved through lookup of the same ticket; it is never retried as new admission. A valid duplicate delivery while the session is admissible returns the original receipt and never dispatches twice. A stale session cannot obtain a valid admission receipt through replay.

**Qt event identity boundary:** Gate 1 tests use a test-owned signal adapter that creates one ticket and calls `register_event()` once synchronously per fixture signal emission before worker delivery, then retains the ticket and immutable event/ingress receipt. An uncertain response is resolved by lookup of that same ticket. These tests do not prove production Qt wiring. Production has no gateway capture connection during Stage A. At Stage B, exactly one composition-owned adapter per verified source signal is connected in the same cutover that removes the legacy project-open effect. Current text-only signals cannot distinguish duplicate raw invocations before ticket creation; no text-based or caller-key deduplication is claimed. A new physical/signal emission is a new event.

### 4.3 Explicit lifetime model

| Object/lifetime | Starts | Ends | Effect on the other lifetimes |
|---|---|---|---|
| **Interaction session/context** | Controller opens one chat interaction and authority issues one opaque context | User closes chat/session; session is replaced; 30-minute inactivity expires; or application shutdown | Multiple sequential requests may use it. A single request reaching completed/denied/rejected/expired does not retire it. Closing stops new root submissions and cancels its pending confirmations. |
| **Individual request** | A fixed ingress port creates one immutable root `ActionRequest` from one event | One terminal dispatcher result (denied, rejected, expired, cancelled, stale, completed, failed, etc.) | Every new command is a new request with its own fingerprint, policy evaluation, audit lifecycle and (if YELLOW) prompt. Terminal request completion alone does not close the session. |
| **Confirmation prompt** | Dispatcher publishes a `DispatchPrompt` bound to one request and session and the coordinator reserves one prompt-control slot | Accept/reject/expiry, or explicit session/context cancellation, replacement, or shutdown | Exactly one decision attempt may consume it. The current `ConfirmationManager` default prompt TTL is 20 seconds (`confirmation.py:149-150`); the UI timer only mirrors it. Rejection/expiry ends only that request’s prompt; the interaction session remains available for later independent requests. A new chat submission replaces the current prompt only after its event record and all required dependency/reference capacity are reserved; if reservation fails, the open prompt remains unchanged. |
| **Dispatch task** | Coordinator atomically admits a task into the 32-slot queue or active slot and retains an authority context lease | Worker returns after dispatcher handler and post-execution audit attempts finish, or a queued task is terminalized before dispatch under the independently reviewed context-cancellation protocol. Global application shutdown does not cancel admitted normal tasks; it drains them FIFO. | The coordinator task record holds the lease from admission through the complete dispatcher call. Session close marks it canceled/non-admitting, but authority retirement is deferred until all admitted tasks for the context have returned/been removed. |

On task admission, the gateway/coordinator obtains a task-scoped lease through a narrow runtime-owned lease operation and stores it in the task record before the task can wait in the queue. If no valid lease can be obtained, admission is rejected without dispatch. On session close, the controller first marks the session non-admitting. It cancels each still-pending prompt and prevents new root/child authorization. If a task is queued or active, its context remains issued until that task is removed/returns; for active work, retain the task lease until the full dispatcher call returns. Cancellation prevents child submissions and any request not yet past the final gate, but cannot roll back a RUNNING handler. After the last active dispatcher call (including completion/failure audit attempts) is accounted and canceled queued tasks have released their leases, the gateway retires the context exactly once. If no task is admitted, retirement follows cancellation immediately. Authority capacity is therefore not freed by evicting an active context.

### 4.4 Voice-origin evidence and contract

Verified current path: `ChatBox.mic_down/up` connect to `ListeningMixin.on_mic_down/up` (`widget.py:232-233`; `listening.py:30-35`). Push-to-talk sets `listen_mode="hold"`; `stop_listening()` sends audio through `self.stt.transcribe(audio)` (`listening.py:47-68, 78-96`). `Transcriber.heard` currently emits only `str` (`voice_in.py:88-90, 161-187`) and `Nox` connects that signal to `on_voice_heard` (`widget.py:235-237`); the shared signal also serves automatic listening. Wake is already distinguishable: `WakeListener.heard(str)` connects to `on_wake`, then `on_wake` directly calls `on_chat_submit(..., voice=True)` (`wake.py:100-103, 200-210`).

Proposed minimal origin preservation: add `VoiceOrigin(str, Enum)` with `PUSH_TO_TALK` and `AUTOMATIC`; change `Transcriber.heard` to `pyqtSignal(str, str)` and `transcribe(audio, *, origin: VoiceOrigin)`. `stop_listening()` captures the current mode before starting asynchronous transcription and passes the fixed origin; `on_voice_heard(text, origin)` forwards it to the matching controller slot. The existing distinct `WakeListener.heard(str)` path sends `WAKE_WORD` directly to the controller. Map all three to the same `voice` trusted ingress port; this metadata only selects presentation/source trace and cannot alter permission level. Do not infer PTT from transcript text or mutable later UI state.

### 4.5 Access table

| Component | May receive | Must never receive |
|---|---|---|
| Application composition root (`main.py`) | Stage A: test-only runtime/gateway composition. Stage B: approved migration composition after independent Gate 1, 2 and 3 acceptance. Stage C: only after separate explicit approval, production pilot-profile selection and construction | Caller-selected profile or source from ordinary UI input |
| Trusted `InteractionGateway` | Stage A: test-composition runtime’s narrow issuer and dispatcher facade. Stage B: production gateway dependencies only as part of the approved cutover | Publicly returned raw handler map or UI-selected source |
| `NoxInteractionController` | Stage A: test-owned signals and fixed test UI/voice ports. Stage B: verified production Qt signals and fixed UI/voice ports, after independent Gate 1, 2 and 3 acceptance | Authority, registry, policy, confirmation manager, handler map |
| `Nox` / ChatBox / presenter | Controller/presenter signal surface, prompt text and opaque prompt key | `PermissionRuntime`, gateway, session, ports, dispatcher, source/context IDs, tokens, authority |
| Speech transcription and wake components | Stage A: test-owned text signals. Stage B: text on verified, pre-wired voice-origin connections | Gateway, authority selectors, request identity parameters |
| Action handler | Immutable request and restricted child capability | Dispatcher/authority/registry/logger or arbitrary root-submit API |
| Plugin code | No gateway in this pilot | Privileged host objects; in-process Python is not sandboxed |

## 5. Gate 2 — confirmation UI integration

### 5.1 Ownership and signal contract

The dispatcher owns the pending dispatch prompt and its single-use lifecycle. The interaction controller/gateway owns the `PromptReceipt`-to-session, generation, event and dependency mappings. A Nox-owned Qt presenter receives only immutable `PromptView` data, opaque prompt handles, UI state and signals; it never receives an `InteractionSession`, `ConfirmationContext`, `ActionRequest`, dispatcher reference, or permission internals. The confirmation manager remains authoritative for token validity, request fingerprint, versions, context, cancellation and expiry. UI state never grants authorization.

Proposed typed Qt signals (names illustrative):

```python
class PermissionPresenter(QWidget):
    accept_requested = pyqtSignal(str)  # opaque prompt_key only
    reject_requested = pyqtSignal(str)
    prompt_expired = pyqtSignal(str)    # asks coordinator to reject/clear
    result_ready = pyqtSignal(object)   # immutable GatewayResult

    def show_prompt(self, view: PromptView) -> None: ...
    def clear_prompt(self, prompt: PromptReceipt) -> None: ...
    def clear_all_prompts(self) -> None: ...
```

The presenter does not hold a callback or `Reply.action`. On Yes it emits the opaque prompt key; on No it emits the same key for rejection. The controller resolves the owning session; Yes is admitted as a normal accept task, while No claims the pre-reserved prompt rejection-control slot. The dispatcher returns the actual prompt description (including the resolved project target); the UI displays it verbatim after safe text rendering.

### 5.2 Lifecycle cases

- **Display / expiry:** `PromptView.expires_at` is display-only. A Qt timer may update the countdown and request rejection, but it cannot accept or create an authorization. While expiry/rejection is pending, keep a non-actionable status visible until the worker reports the terminal result; do not imply rejection completed merely by hiding the row. The dispatcher expires and removes pending records on its own clock/operations. Timer lag or early firing does not alter authorization outcome.
- **Duplicate click / stale handle:** Presenter disables Yes/No immediately after first click. Coordinator atomically removes or marks the UI association before gateway call. Dispatcher remains final arbiter; duplicate or stale receipt returns controlled `unknown_prompt`/terminal status and never executes twice. The UI can render that status without retrying.
- **New command / replacement:** For each new event, the adapter creates a stable ticket and the coordinator registers it before any replacement decision. The coordinator reserves the event record and every required dependency/reference under its lock before it may claim the old prompt’s reserved rejection operation. If that capacity reservation fails, the event receives a controlled denial and the open prompt is unchanged. If the prompt is visible, the first replacement event claims its one rejection operation. If rejection is already `REJECT_QUEUED`, a later event attaches to that operation without claiming another slot, creating another rejection task, or acquiring another audit owner. If Yes already won the prompt decision slot and normal queue reservation, the new event depends on that admitted accept operation. The event is interpreted and finalized once under its same ticket; if its dependency is unresolved, its admitted task keeps its normal FIFO position but is ineligible to start until the dependency reaches its required terminal processing boundary. Invalid input or parser failure still leaves the old prompt rejected if replacement had already won, then records a terminal denial for the new event. If queue capacity is full at finalization, the new event gets its original `dispatch_queue_full` receipt; an already-claimed old-prompt rejection continues under its single owner. An uncertain coordinator response is resolved by ticket/dependency lookup, never by re-running replacement or admission. A new command cannot overtake its dependency, and delayed results for older prompt generations cannot overwrite newer UI state.
- **Chat closure:** Closing the chat cancels the pending prompt, cancels and closes the associated interaction context/session, and clears the presenter. It cannot leave a hidden live Yes button/prompt receipt. Reopening creates a new session/context.
- **Context retirement:** A terminal action result, prompt rejection, or prompt expiry does not retire a still-active chat interaction. Explicit chat/session close, replacement, inactivity expiry, and application shutdown stop new admissions and cancel pending prompts. A registered event with a dependency reference that becomes session-closed first receives a committed terminal denial receipt; only after that receipt is stored may its reference be released. If a dispatch task is active, retain its context lease until the complete dispatcher call, including post-execution audit writes, returns; then retire the context. Child actions use the same parent context and their own independent gates.
- **Worker-to-UI:** Worker results use Qt signals connected with queued delivery to the GUI thread. Widgets and presenter state are mutated only on the GUI thread. Worker code receives immutable request/session correlation data and a narrow gateway/coordinator call, never a widget pointer or raw authority.
- **UI shutdown:** Presenter first disables ingress and buttons; coordinator cancels pending prompt/context and clears UI associations. Late worker results are ignored by generation/session key after shutdown, while worker completion is still observed by the owner so logger lifetime is maintained.

### 5.3 Existing-flow replacement

For `project.open_code`, the `Reply.action` direct effect remains unchanged through Stage A and until Gates 1–3 are independently accepted. Stage B performs the single-route migration: project phrases become structured intents on the trusted route and the legacy `_pc_project` effect is removed for those phrases. There is no direct fallback. During Stage B, normal production remains `BOOTSTRAP_EMPTY` with a frozen empty registry, so project-open requests receive visible unavailable feedback and do not launch. Handler/profile code may be built and tested in test compositions, but that is not production registration. Only Stage C, after separate explicit user approval, may select the production pilot profile and register the handler before freeze.

## 6. Gate 3 — tracked dispatch and shutdown

### 6.1 Smallest viable task owner and thread ownership

**Proposed:** use one runtime-owned bounded dispatch coordinator backed by one `QThread` worker for this pilot, rather than introducing a generic job framework. The reason is concrete: dispatcher audit persistence is synchronous and may include durable filesystem I/O; running it on the Qt thread can stall input and prompt updates. One serial worker gives bounded normal-operation concurrency and makes interaction ordering, prompt lifecycle and shutdown tractable. It must not become an alternate authorization implementation.

```python
@dataclass(frozen=True)
class DispatchTask:
    task_key: str                    # internally generated; duplicate-delivery key
    session_key: str
    operation: Literal["submit", "accept", "reject"]
    payload: object                  # immutable UserIntent or opaque prompt receipt

class DispatchCoordinator(QObject):
    result = pyqtSignal(object)      # GatewayResult, delivered to GUI thread
    task_finished = pyqtSignal(str)

    def register_event(self, ticket: IngressTicket, port: "BoundIngressPort",
                       session: InteractionSession) -> EventReceipt: ...
    def lookup_event(self, ticket: IngressTicket) -> EventReceipt | None: ...
    def finalize_event(self, ticket: IngressTicket) -> IngressReceipt: ...
    # Lookup-only; registration/finalization enqueue work, not deliver.
    def deliver(self, envelope: IngressEnvelope) -> IngressReceipt: ...
    def accept_prompt(self, session: InteractionSession, prompt: PromptReceipt) -> "TaskAdmission": ...
    def reject_prompt(self, session: InteractionSession, prompt: PromptReceipt) -> "ControlAdmission": ...
    def cancel_session(self, session: InteractionSession) -> "CancellationReceipt": ...
    def stop_admission(self) -> None: ...
    def begin_drain(self) -> None: ...
    def drained(self) -> bool: ...

@dataclass(frozen=True)
class TaskAdmission:
    status: Literal["accepted", "rejected"]
    task_key: str | None = None
    error_code: Literal["dispatch_queue_full"] | None = None

@dataclass(frozen=True)
class CancellationReceipt:
    status: Literal["marked", "already_marked", "rejected_closed"]
    cleanup_pending: bool

@dataclass(frozen=True)
class ControlAdmission:
    status: Literal["accepted", "already_terminal", "rejected_closed"]
    prompt_key: str
    error_code: str | None = None
```

The normal queue has the approved bounded capacity: at most **32 queued tasks**, plus at most one executing task. Capacity rejection is fail-closed and visible; it does not drop or replace an already accepted task. Acceptance is a normal task; rejection uses a prompt-scoped control reservation. For Yes, the coordinator lock atomically checks session admission, shutdown phase, normal queue capacity and the prompt decision slot: it reserves a queue slot and claims the decision slot in one critical section, or does neither. If all 32 queued slots are occupied, Yes returns `dispatch_queue_full`, creates no task and consumes no decision slot; the prompt remains actionable and its reserved No path remains available. No claims the decision slot and its control reservation under that same coordinator lock, independent of normal capacity. If the queue has room, whichever of Yes/No first completes its atomic admission/claim wins. Rejecting a prompt terminates only that prompt/request; it does not cancel the interaction session or context, which remains usable for subsequent independent commands.

**Single admission linearization point:** the coordinator’s `RLock` protects `CoordinatorSessionState.admission_open`, session generation, monotonic expiry, global shutdown phase, event registry/registration reservations, dependency/reference reservations, queue reservations, and per-prompt decision slots. Registration, replacement linking, finalization, Yes admission, explicit session cancellation/close, inactivity expiry, session replacement, and shutdown all change/check these coordinator-owned fields under this same lock. A register/finalize/accept that acquires the lock after its session has been closed, expired, replaced, or after DRAINING begins is rejected without task admission or accepted acknowledgement. A task admitted first is inserted into task accounting and owns its lease before the lock is released; a later cancellation sees that admitted work and sets the context fence, so the task remains subject to the existing pre-RUNNING denial and post-RUNNING non-rollback rules.

`register_event()` reserves the event record and records identity only; it does not enqueue a task or invoke the dispatcher. After replacement linking and interpretation recording, `finalize_event()` makes the admission decision. In its coordinator critical section, an admitted outcome inserts exactly one `DispatchTask` into the bounded normal queue and task-accounting table, transfers the event’s dependency reference to that task if one exists, and records the immutable receipt. The single worker consumes that already-enqueued task asynchronously. The adapter reports admission only from the finalized receipt. `deliver(envelope)` is strictly a lookup and never enqueues, wakes, or retries a task. A `dispatch_queue_full` receipt has no task for the worker to consume.

To preserve the no-nested-lock rule and prevent shutdown overtaking lease acquisition, admission first reserves a bounded slot under the coordinator condition while ACCEPTING, releases that lock, then calls SourceAuthority.lease_context(). It reacquires the condition and either transfers the lease into a fully accounted queued task if admission remains open, or rejects and resolves candidate-lease cleanup. The reservation remains counted until release succeeds or the exact lease is retained as unresolved cleanup. Shutdown waits for all reservations. The coordinator lock is never held during SourceAuthority calls. Failed transfer/accounting/cleanup fails closed and retains unresolved state, preventing logger closure and audit-ownership release.

The gateway/session lock is not a second admission authority. It protects UI-facing metadata, facade/prompt association, and mirrors of coordinator generation/state only. The controller snapshots that metadata under the gateway lock, releases it, then calls the coordinator with the opaque session key/generation; the coordinator revalidates them and decides admission. On close/replacement, the coordinator first atomically closes the old session admission (and opens the new generation, if any); only after releasing the coordinator lock does the controller update UI/session metadata, set the old context fence, and attempt its manager marker. A temporarily stale UI mirror can only cause a coordinator rejection, never admission. No gateway/session and coordinator locks are nested. Inactivity deadline checks and updates used for admission are coordinator-owned; the gateway mirror cannot extend the 30-minute TTL.

When all 32 queued slots are occupied, `finalize_event()` records `IngressReceipt(status="dispatch_queue_full", task_key=None)`; Yes returns `TaskAdmission(status="rejected", error_code="dispatch_queue_full", task_key=None)`. Neither creates a task record or calls the dispatcher. For a new root event, UI presents exactly: **“Nox is busy. This request was not submitted. Please try again.”** For Yes, it keeps the same prompt actionable, displays **“Nox is busy. Your confirmation is still available.”**, and leaves No enabled through the reserved rejection path. It must not acknowledge either operation as submitted unless a task slot and task record were actually admitted. This result is distinct from a task later denied by policy. If a prompt replacement was already claimed after all event/dependency reservations succeeded, later queue-full finalization does not undo that one rejection; the event receives its queue-full receipt and the rejection completes under its sole owner.

**Event idempotency is separate from task accounting.** Each registered ticket has one coordinator-owned event record. It stores the original registration/replacement/interpreted outcome and, when finalized, the immutable original ingress receipt including `dispatch_queue_full`; an admitted record identifies exactly one task key. Repeated registration or lookup of the same ticket returns the recorded result and never creates a second replacement, task, rejection operation, or dispatcher call. A genuinely new signal event has a different ticket. A queue-full event has an event record but no dispatch-task record.

The hard event-record bounds are **4,096 per open session and 65,536 globally**. Dependency resources are separately bounded at **65,536 dependency records globally**, **4,096 references per dependency**, and **65,536 dependency references globally**. Because each event owns at most one reference, the event limits also bound references at 4,096 per session and 65,536 globally. Use coordinator-configured constants and test smaller injected limits. Never evict or overwrite an event record while its session remains open. Keep records until the session is closed, every associated admitted task and post-execution audit attempt is terminal, every dependency is terminal, and its context is retired; then reclaim eligible records. On event-record capacity exhaustion, the coordinator returns a controlled denial and latches the session against later new registrations for the remainder of that session; the adapter also retains the denial for the locally generated ticket’s lifetime. The UI says **“Nox cannot safely track more requests in this chat. Start a new chat to continue.”** Existing registered tickets still return their original results, and already-visible prompts retain their normal accept/reject rules. This fail-closed latch prevents an unregistered ticket from later becoming executable after capacity changes. A new interaction/session is required for new event registration.

**Dependency/reference accounting:** a registered event owns at most one reserved dependency reference. A dependency record represents one prompt decision operation and may be referenced by at most 4,096 events. Before an event is allowed to initiate replacement, the coordinator atomically reserves its event record and the dependency record/reference it needs under the coordinator lock. If any required dependency capacity is unavailable, the event is finalized with a controlled capacity denial, no replacement claim is made, and an otherwise open prompt is unchanged. A rejection already claimed by another event proceeds independently. When `finalize_event()` admits a task, the event’s reference is atomically transferred to that task record under the same coordinator lock; no second reference is created and no temporary double-count occurs. A denied event retains its reference until its denial receipt is committed, then releases it. An admitted task releases the transferred reference only after the dependency reaches its terminal processing boundary and the task’s required handler outcome, cleanup, lease, and audit work are terminal. Counts are decremented exactly once. If task accounting, receipt commit, cleanup, or audit ownership is unresolved, retain the reference and enter/retain `FAILED_DRAINING`; never infer completion from a timeout.

If multiple events attach to one already-queued rejection, they reuse its single control operation and terminal audit owner, while each owns one independently reserved reference. A repeated delivery of one ticket cannot add another reference. If the 4,096-reference dependency limit or global 65,536-reference limit is reached, the next event is denied before prompt replacement. The 65,536 dependency-record bound is independent of the event and reference bounds. A dependency record is reclaimed only after its producer has a verified terminal outcome, all event/task references have been released, and required result/audit/cleanup ownership has completed. No unbounded control operation is created: a published prompt has one reserved rejection slot, while attached events add bounded references to that existing operation. Shutdown cannot pass its finalization barrier while any dependency or reference is unresolved.

Do not expose arbitrary callables to this coordinator. Tasks are data describing a gateway operation. Ticket registration, event lookup, intent interpretation recording, finalization, and lookup-only delivery use bounded coordinator operations and do not call the dispatcher, handler, or logger on the GUI thread. The worker consumes admitted tasks and runs `ActionDispatcher.submit`, `accept`, expiry sweep, and prompt publication/reconciliation serially. **Prompt rejection is separate from session cancellation.** On No, the GUI thread atomically claims the prompt decision slot and queues a prompt-scoped rejection control item; it does not change session admission or the context cancellation marker. The rejection-control lane is bounded by the dispatcher’s existing `max_pending_prompts` limit (currently default 1024; `dispatcher.py:221-249`), with one reserved control slot per published prompt. Reserve the slot before exposing the prompt as actionable UI and release it exactly once when that prompt becomes terminal. Thus every visible prompt has room for one rejection even when all 32 normal task slots are occupied. This does not increase normal queue capacity or add a worker. If a control reservation cannot be made, the prompt is not published as actionable.

For replacement ordering, event registration and every required dependency/reference reservation precede any prompt decision claim. If the old prompt is still visible, the first replacement event atomically claims its existing reserved rejection operation. If it is already `REJECT_QUEUED`, later registered events attach to that exact operation and do not claim a second slot, enqueue another rejection, or create another terminal audit owner. If Yes has already atomically claimed the decision slot and normal queue capacity, replacement cannot relabel or cancel that decision; the new event depends on the admitted accept operation and cannot start until its dispatcher processing and required audit/accounting boundary completes. Confirmation acceptance remains distinct from the action’s actual execution outcome. A task is never replayed because of replacement.

Dependency terminal outcomes are `REJECTION_COMPLETED`, `ACCEPT_OPERATION_COMPLETED`, `REJECTION_FAILED`, `ACCEPT_OPERATION_FAILED`, `SESSION_CLOSED`, and `SHUTDOWN_REJECTED`. A dependent task may be finalized and occupy one accounted normal-queue position while its dependency is unresolved, but it is ineligible to start. `REJECTION_COMPLETED` and `ACCEPT_OPERATION_COMPLETED` make it eligible for the normal final policy/session/context checks; they do not authorize execution. `ACCEPT_OPERATION_COMPLETED` means the accepted dispatcher operation reached its terminal processing/audit/accounting boundary, regardless of whether the handler’s preserved result was success or failure. `REJECTION_FAILED` and `ACCEPT_OPERATION_FAILED` mean required processing/cleanup could not be verified and terminalize the dependent event/task as failed closed with its required receipt/result. If session closure or shutdown wins before event finalization, store a terminal denial `IngressReceipt` before releasing the event-owned reference. If closure occurs after atomic transfer to a task, preserve the original admitted `IngressReceipt`, record a separate terminal task denial/result, and retain the task-owned reference through its required cleanup/audit boundary. `SESSION_CLOSED` and `SHUTDOWN_REJECTED` therefore cannot rewrite an already committed receipt. An unresolved outcome never permits execution. A dependency-blocked task remains accounted but is skipped by worker selection; the worker chooses the oldest eligible normal task, preserving relative FIFO among eligible work and the finite control-burst rule. Blocked work cannot prevent unrelated eligible tasks from running. Its queue/event/reference accounting remains bounded. During global DRAINING, all admitted normal tasks are drained FIFO; a dependency that cannot resolve keeps the system DRAINING and blocks successful drain/finalization.

While rejection is pending, the UI disables Yes and No and shows **“Rejecting…”**; it must not clear the prompt or imply rejection succeeded before receiving the worker result. If delayed behind an active handler or audit write, it may show **“Rejection is waiting for the current action to finish.”** The worker performs manager rejection, dispatcher prompt-map cleanup and relevant audit writes; none run on the GUI thread. Yes admission does not consume the prompt unless normal queue capacity was reserved atomically with its decision-slot claim. If Yes fails only because of queue saturation, the decision slot remains free and No can still claim it. Once Yes is admitted, No is stale; once No claims first, Yes is stale. Expiry may win later at the manager transition. Session cancellation/shutdown racing either decision sets the context fence and owns context cleanup; it prevents handler entry regardless of which prompt decision was queued. Exactly one path makes the prompt terminal, removes its dispatcher mapping and owns the terminal audit. A later operation is stale/expired and cannot execute. Context cancellation or shutdown may invalidate the whole context; their stronger cleanup subsumes a pending prompt rejection, and reservations are each released exactly once without emitting contradictory terminal records. Rejection never marks the whole session/context canceled.

For the cancellation/shutdown race, the coordinator lock also checks that the session is OPEN and shutdown is not DRAINING while it reserves normal capacity and claims Yes. If cancellation/shutdown state wins that lock first, Yes is rejected without admission. If Yes task admission wins first, it may be acknowledged only as admitted-for-processing; a subsequent context fence prevents handler entry until the dispatcher final gate. Expiry is manager-authoritative and may terminalize the prompt before the admitted accept task reaches the worker; in that case the task returns expired and never runs the handler. A queue-full Yes is never acknowledged as admitted.

Session/context cancellation has two phases and is not queued behind normal tasks: the GUI thread performs only the session non-admission transition, sets a context cancellation fence, and attempts a minimal manager cancellation-marker transition; a high-priority context-cleanup control item is then recorded for the dispatch worker. The marker returns a `CancellationReceipt(status="marked", cleanup_pending=True)` only after commit; it does not wait for prompt-map cleanup or audit persistence.

The manager transition is a new `ConfirmationManager.mark_context_cancelled(context_id)` operation. It acquires only the manager `RLock`, performs the constant-time marker insert/update, and returns. It does not expire/sweep records, iterate prompts/plans, call dispatcher, call authority retirement, or write audit. Final execution and acceptance already consult canceled-context state under the manager lock (`confirmation.py:332-427, 472-499`), so a successful marker is immediately authoritative. Manager code must continue to hold no lock across logger I/O or user callbacks. The marker may serialize briefly with an in-memory manager transition, including the final gate, but cannot wait behind handler execution, logger I/O, prompt-expiry sweep, or queued dispatch work. The GUI releases the session and coordinator locks before acquiring the manager lock; no locks are nested across this call.

**Marker failure is not cancellation success.** Before calling the manager marker, the GUI thread sets a context-wide cancellation fence under a short-lived fence lock. The final execution gate holds that same fence lock while checking the fence and committing `ConfirmationManager.start_execution()`. The cancellation path takes the fence lock, sets the fence, releases it, then attempts the manager marker. Therefore one order wins: if RUNNING commits first, cancellation is post-start and cannot roll back; if the fence is set first, no pending prompt or already-authorized request can enter a handler even if the manager marker raises or returns failure. Child admission checks the same fence. A failed marker returns/reports `cancellation_marker_failed`; the session remains non-admitting, the fence remains set, and the worker cleanup reservation remains owned. The worker performs exactly one manager-marker retry from the reserved control lane, after the GUI call has returned; it does not busy-loop or hold a manager lock while auditing. UI wording is **“Cancellation could not be fully recorded. Execution is blocked while cleanup is pending.”** The system must not report successful cancellation.

**Verified terminal cleanup** requires all of the following: (a) the context fence remains committed; (b) the manager cancellation marker has succeeded, including the worker retry; (c) the worker has confirmed that every pending/authorized/reserved record for that context is terminal and no dispatcher prompt-map entry remains; (d) no queued or pre-RUNNING task for that context can invoke a handler, and every already-RUNNING task has returned with its post-execution audit attempts complete; (e) all task-scoped context leases and cancellation/prompt control reservations for the context are released exactly once; and (f) cancellation/terminal audit attempts have returned with each success or explicit failure result captured. A failed audit is surfaced and must not be described as a persisted event, but it does not erase the fence or create execution authority. Only after these conditions may the worker retire the context. If the retry fails or any condition cannot be verified, leave the cancellation reservation unresolved, keep the context fenced/non-admitting, report `cancellation_cleanup_unresolved`, and remain DRAINING. Do not retire the context, shut down the dispatcher, close ActionLogger, or release audit-path ownership. If the fence itself cannot be committed, stop all runtime dispatch admission and take the same unresolved path. No automatic timeout or repeated retry may declare cleanup complete; safe process termination is the only fallback while unresolved.

The dispatch worker emits immutable results; GUI widgets are touched only through queued Qt delivery. Session bookkeeping is protected by a gateway/session `RLock`; task queue, deduplication, active-task count, admitted-cancellation count, prompt-decision reservations, control queue, and shutdown phase are protected by a coordinator `RLock`. Neither lock is held while acquiring a permission lock, calling dispatcher, writing audit, invoking a handler, emitting a signal, or waiting for a thread. The context fence has a short-lived lock used only to order cancellation against the final gate; it is never held across handler execution or I/O. The separate control queue is bounded and accounted independently of the 32 user-task slots. After the active worker call returns, the worker may process a finite control burst; when eligible normal work is waiting, the implementation must choose and test a finite burst limit, then service the oldest eligible normal task before another control batch. Normal tasks retain their relative admission FIFO order, and continuous control arrivals cannot starve eligible normal work; ineligible canceled-context tasks must not block unrelated eligible normal tasks. Rejection capacity is reserved per published prompt; context cancellation owns one reserved cleanup item per issued session. This reuses the existing one worker; no additional general-purpose worker is proposed.

**Verified concurrency baseline:** `ConfirmationManager` protects records, terminal states, canceled contexts and token transitions with its own `RLock` (`confirmation.py:149-160, 174-200, 332-427, 453-490`). `ActionDispatcher` has an `RLock` for closed/prompt/reservation/context-count bookkeeping (`dispatcher.py:247-252, 437-506, 718-765`); its handler and audit work run outside that lock. `ActionLogger` serializes same-process writes/close with its path lock (`logging.py:118-151, 177-184, 264-276`). `PermissionRuntime.close()` currently shuts dispatcher then closes logger/releases ownership without tracking external dispatch calls (`runtime.py:228-248`). These primitives support some races but do **not** establish a documented whole-dispatcher thread-safety or drain contract.

**Required minimal concurrency change:** make dispatcher context cancellation a documented, explicitly supported concurrent operation for the controller while one worker call may be inside dispatch. The context-fence lock is the cancellation-vs-RUNNING linearization point; the manager marker is the confirmation-state transition that follows. The final gate must check the fence and call `start_execution()` while holding the fence lock (`confirmation.py:400-427, 472-499`), so a manager-marker failure cannot leave an authorized request runnable. The current dispatcher calls `_sweep_expired_prompts()` before its manager cancellation marker (`dispatcher.py:437-447`); that sweep can perform audit writes (`dispatcher.py:857-885`). The GUI thread must not call that full dispatcher method. It sets the fence and attempts only the marker, before any sweep/audit and independent of the normal dispatch queue. The worker later performs prompt/record cleanup from the reserved control lane. If marker commit fails, the worker makes one retry and cleanup ownership remains reserved until all verified-terminal-cleanup conditions hold; otherwise shutdown remains blocked.

Separate cancellation from retirement. `ActionDispatcher.cancel_context()` must revoke pending/authorized work and reject child admission but must not retire the authority context while a dispatch task can still be using it. The worker cleanup path removes only prompt-map entries for the target context; it must not begin with a global expiry sweep. Add an internal final-retirement operation, callable only after gateway/coordinator active-task accounting proves zero queued/active work for that context. The dispatcher active-context decrement currently occurs in handler `finally` before `execution_started`/`execution_finished` audit writes (`dispatcher.py:756-787`); move that decrement to the complete dispatch-call exit path. The gateway additionally tracks pre-handler tasks that do not yet appear in dispatcher active counts. After cancellation, clean prompt-map entries under dispatcher lock; the thread that removes each exact entry is the sole owner of its terminal confirmation audit. Then write those audit events outside locks. Only after all task/cancellation calls and their audit writes complete may authority retirement revoke leases and remove the context (`models.py:236-247`).

Preserve canceled-context state until final retirement. Today `ConfirmationManager` bounds `_cancelled_contexts` by evicting the oldest marker (`confirmation.py:472-480`). Immediate authority retirement currently makes that safe because the context then fails `SourceAuthority.recognizes_context()`. If retirement is deferred while a task lease is active, evicting that still-live marker could let an already-admitted root/child path miss cancellation. The smallest safe change is to retain canceled markers for every still-issued context, bounded by `SourceAuthority`’s existing maximum issued-context count, and add an internal `forget_retired_context(context_id)` that is called only after `SourceAuthority.retire_context()` succeeds. Never evict a canceled marker for a non-retired context. Add a deterministic test with a small injected marker capacity that cancels an active context, applies capacity pressure, and proves the final gate/child submission still sees cancellation until retirement; then verify the marker is reclaimed after retirement.

Dispatcher prompt-map cleanup and authority retirement must remain synchronized, and cancellation must never wait while holding gateway/task locks. The GUI call records a cancellation cleanup reservation under the coordinator lock before taking the manager lock, then releases all locks, commits the manager marker, and enqueues the cleanup control item. If marker commit fails, the session stays non-admitting, result is controlled failure, and shutdown still owns the reserved cleanup item. All handler-capable dispatcher calls and all persistence cleanup run on the one dispatch worker. Current source proves manager record transitions are locked, but it does not establish a tested concurrent contract for dispatcher cancellation against every `submit`/`accept`/shutdown path; explicit cross-thread regression tests are a Gate 3 prerequisite. If review finds a race in dispatcher active-context accounting or shutdown closure versus cancellation, fix only that narrow path before opening this gate; do not claim general thread safety by adding a lock around handler/audit calls.

The coordinator lock protects task admission/accounting and decision/control reservations. The GUI thread marks a session non-admitting only for explicit context-level cancellation/closure/replacement/expiry/shutdown; it reserves the required control item, sets the context fence and attempts the manager marker. It does not call the dispatcher’s full `cancel_context()` or perform prompt rejection/audit cleanup. The dispatch worker later removes queued tasks, performs prompt-map/manager-record cleanup, persists cancellation and rejection audit events, updates task/control counts, and retires contexts when eligible. The worker is never synchronously awaited while the GUI event loop is needed to process its completion signal. Prompt rejection claims a reserved prompt control slot but does not change session state. The serial worker performs no GUI callback while holding a permission lock.

### Lock ownership and lock order

- GUI/controller session lock: UI-facing session metadata and prompt-to-session ownership only; it is not an admission authority and does not own task/idempotency state. GUI event handlers never nest it with the coordinator lock. The coordinator is updated first for cancellation/closure/replacement/expiry/shutdown; the UI mirror is updated afterward. Prompt rejection does not take the session non-admission transition.
- Coordinator lock: authoritative session admission/generation/expiry state, shutdown phase, queue capacity/reservations, event registry and event-ticket idempotency, dependency records/references, per-prompt decision slots, active-task count, prompt-rejection reservations, and context-cancellation cleanup reservations. The GUI registers tickets, closes session admission, and reserves prompt/context control/dependency capacity under this lock; the worker completes and decrements each reservation exactly once. Never hold it while taking a permission lock, writing audit, invoking a handler, emitting a signal, or waiting for a thread.
- Dispatcher lock: `_closed`, pending prompt map/reservations and active context counts. Prompt-map removal under this lock selects exactly one cleanup owner. No audit I/O under it.
- ConfirmationManager lock: pending/authorized/reserved/running/terminal records, canceled-context marker, prompt tokens and plan records. This lock owns manager accept/reject/expiry transitions; the context-fence lock orders session cancellation against final RUNNING.
- SourceAuthority lock: issued contexts/leases and retirement. Each context lease has its own lock for active/revoked/admission state. Never retire a context while an active task’s lease is still needed.
- ActionLogger path lock: persisted lifecycle sequence and close/write exclusion. The dispatcher and coordinator must not hold their locks while calling logger methods.

Thread ownership is fixed: (1) **GUI thread:** event-ticket creation, bounded coordinator registration/lookup/finalization operations, and lookup-only `deliver()`; session non-admission only for explicit context cancellation/closure/replacement/expiry/shutdown; prompt-accept task and prompt-rejection control admission; context-cleanup reservation; context-fence set; constant-time manager marker attempt; shutdown phase transitions; and final `PermissionRuntime.close()` after worker exit. Prompt rejection on the GUI thread only claims its reserved control slot and updates visible state; it does no manager, dispatcher or audit work. (2) **Single dispatch QThread:** consumption of admitted queue tasks; `ActionDispatcher.submit`/accept/reject, expiry sweep, handler invocation, dispatcher prompt-map cleanup, full confirmation-record cleanup, cancellation/rejection audit writes, final per-context retirement, `ActionDispatcher.shutdown()`, and completion of cancellation/task/dependency counters. (3) **No additional thread:** no cancellation-only worker, pool, timer thread, or general job system. Existing audio/transcription threads do not receive permission objects. The marker call may block only while acquiring the manager lock behind a finite in-memory manager transition; no manager lock may cover a handler, audit call, sweep, filesystem operation, or other I/O. It is therefore independent of worker blockage and logger contention.

Required lock order is sequential rather than nested: GUI session/coordinator state is updated and unlocked; manager marker is committed under manager lock and released; dispatch worker later cleans manager records, then removes dispatcher prompt-map entries under dispatcher lock and releases it; audit writes occur outside both locks; authority retirement occurs last and only if no task/lease remains. Existing `_run_authorized()` currently takes dispatcher lock while calling `start_execution()` (dispatcher.py:718-725), which takes policy/registry/manager locks. The GUI marker must never hold manager lock while trying to acquire dispatcher lock; it returns before worker prompt-map cleanup. This avoids reverse nested order. Tests must exercise the critical overlap.

### Deterministic race outcomes and transition owners

| Race | Linearization point / owner | If cancellation wins | If dispatch wins |
|---|---|---|---|
| Session cancellation vs root task admission | Coordinator `RLock` over the authoritative session state and task queue reservation | `admission_open=False` wins; a controlled denied receipt may be recorded, but no dispatch task is admitted or acknowledged as accepted and no dispatcher call occurs. | Task plus lease/accounting record is inserted first; cancellation sees it as admitted work, then the context fence applies before the final gate. |
| Context fence vs final execution gate | Fence lock serializes the fence transition with `start_execution()`; successful manager marker is then committed under manager lock (`confirmation.py:174-223, 400-427, 472-490`) | Fence becomes set; final gate is denied even if manager marker persistence fails. | If RUNNING commits before the fence, cancellation is post-start and cannot roll back. |
| Session cancellation vs prompt acceptance | Context fence is set first; manager lock serializes `accept()` with the manager cancellation marker (`confirmation.py:332-366, 472-490`) | Accept returns canceled/terminal and cannot pass final gate. | Acceptance may yield AUTHORIZED first, but final gate checks the fence; if RUNNING already won before cancellation fence, cancellation is post-start. |
| Prompt rejection vs acceptance | Coordinator lock claims the per-prompt decision slot; worker/manager single-use transition is the terminal arbiter | No claims the slot first: Yes is rejected as stale and the worker rejects the prompt exactly once. | Yes claims first: No is stale; acceptance proceeds only through the dispatcher final gate. Queue saturation cannot prevent a claimed No from reaching its reserved control slot. |
| Prompt rejection vs expiry | Worker serial order and manager prompt state | Rejection terminal transition wins; expiry becomes a no-op. | Expiry wins; rejection returns expired/stale. Exactly one mapping removal and terminal audit owner. |
| Session cancellation vs final execution gate | Context fence lock around fence check plus `start_execution()` (`confirmation.py:400-427, 472-490`) | Fence wins; final gate returns canceled and handler is not called, regardless of manager-marker failure. | RUNNING wins first; cancellation cannot claim rollback. Child submissions are still rejected after context fence. |
| Cancellation vs context retirement | Gateway session lock controls idempotent close; SourceAuthority lock controls retirement (`models.py:183-208, 224-247`) | Mark session non-admitting and cancel manager state first. If no active task, retire context. If active, defer retirement until that task and audit completion. | A context already retired cannot admit new requests; all stale session calls fail closed. Active work must have retained its lease before retirement is allowed. |
| Session admission/replacement vs shutdown | Same coordinator `RLock` orders session close/open-generation, task admission and transition to DRAINING | DRAINING or old-session close wins; root/Yes admission is rejected without acknowledgement. | An already admitted task is accounted and drained; shutdown closes admission afterward and its context fence governs pre-RUNNING work. Replacement gives the new session a distinct generation/context; old-session deliveries fail coordinator validation. |
| Cancellation vs dispatcher shutdown | Coordinator shutdown phase/active-control count orders public gateway calls. Dispatcher `_closed` is set under dispatcher lock (`dispatcher.py:461-480`). | A cancellation operation accepted before shutdown is counted and must finish before dispatcher final shutdown. Context marker wins or final-gate RUNNING wins under manager lock. | Once shutdown closes admission, later submissions/accepts fail. The controller may still cancel existing contexts during drain; no new task is admitted. |
| Shutdown vs active cancellation | Coordinator tracks active cancellation calls under its task lock; dispatcher shutdown is postponed until this count reaches zero | Cancellation finishes manager transition, prompt cleanup, authority action and audit attempt before shutdown proceeds. | If shutdown phase is set first, later cancellation is a session-control operation only; it is idempotently folded into the shutdown cancellation set, not run against a closed logger. |

The table describes the required linearization and coordinator protocol; it is not a claim that today’s dispatcher has been stress-tested for concurrent calls.

Cancellation audit consistency is separate from authorization state. The manager’s canceled marker itself is not an audit event. Under the dispatcher lock, whichever path removes a specific prompt-map entry owns its terminal confirmation audit; if `accept()` has already removed the entry, its worker path owns the accepted/terminal lifecycle records. `ActionLogger`’s per-resolved-path `RLock` serializes append/close (`logging.py:137-139, 177-184, 271-280`), while the coordinator prevents logger close until all worker and cancellation audit attempts return. A failed cancellation audit remains an explicit diagnostic; it never clears the manager canceled marker or grants execution. Pending-task accounting is decremented exactly once by the queue operation that transitions that task to canceled/completed; active-task accounting is decremented only at full dispatcher-call return.

### 6.2 Cancellation and execution semantics

- **Queued normal task, not started:** global application shutdown drains every admitted normal task FIFO and does not cancel or remove it. Explicit session/context cancellation is separate: its fence prevents a not-yet-RUNNING task in that context from entering a handler, and Gate 3 may terminalize/remove that context-specific queued task through the reserved control path. Unrelated tasks remain eligible for FIFO drain. Prompt rejection is prompt-scoped and does not cancel a task/session context.
- **Prompt rejection while normal queue is full:** the per-prompt reserved control item remains admissible independently of the 32 normal slots. UI stays disabled/“Rejecting…” until worker result. Acceptance and No race at the coordinator decision slot; expiry and the winning decision serialize at the manager transition.
- **Dispatched, before final RUNNING gate:** explicit session cancellation sets the context fence and attempts the manager marker. If the fence wins before `start_execution()`, the final gate rejects and the handler is not invoked even if marker commit fails. If final start wins first, the request is RUNNING and cancellation cannot roll it back. A prompt rejection affects only its request and has no session-level fence effect.
- **After RUNNING:** cancellation cannot roll back or forcibly mark the handler canceled. `CANCELLATION_COMPLETED` waits for an already-RUNNING handler in the canceled context to reach its own terminal outcome and for its task/lease cleanup and required post-execution audit work to resolve. If it completed normally, preserve that normal execution result and report completion of the cancellation protocol separately. The launched VS Code process is not implicitly killed by closing a prompt/session.
- **Active accounting:** the coordinator increments task ownership atomically at admission and decrements exactly once after worker method return, all dispatcher post-execution audit attempts, and result capture. The dispatcher’s active-context count currently decrements in the handler `finally` before completion audits (`dispatcher.py:756-765`); Stage 5.2 must move or supplement this accounting so the context lease is retained through the complete dispatch call. Session close cannot retire while the coordinator reports active work for that context. The runtime logger and audit path ownership remain live until active count is zero and the worker has exited.
- **Handler never finishes:** Python cannot safely terminate an arbitrary in-process handler thread. There is no timeout that permits logger close or audit-lock release while active work may still write. The visible application state is **“Nox is waiting for an action to finish. Audit storage remains open.”** The user may choose **Keep waiting** (graceful shutdown continues; pending work stays canceled) or **Force quit process** after this acknowledgement: **“Force quit may interrupt the action. Its effects may be partial, and final audit events may not be written. Continue?”** Force quit terminates the process at the OS level without calling `ActionLogger.close()` or intentionally releasing the ownership lock while the task can write; OS process teardown releases handles. It is an unrecoverable process termination, not successful `PermissionRuntime.close()`. The runtime stays `DRAINING` indefinitely if the user keeps waiting and the handler never returns.

### 6.3 Exact shutdown sequence

1. On the GUI thread, the composition root enters `DRAINING` under the coordinator lock before requesting Qt quit. This closes normal task admission but does not automatically close control/cleanup admission. Already admitted normal tasks remain accounted and drain FIFO. The Qt event loop stays alive; `aboutToQuit` is too late to initiate asynchronous drain alone.
2. On the GUI thread, presenter disables controls and clears visible prompts. The coordinator closes existing sessions to new normal submissions and reserves one cancellation-cleanup control item per context, then commits each context fence and attempts the manager marker. A cancellation is reported `CANCELLATION_ACCEPTED`/`COMMITTED` only after its reservation and fence commit; this is accepted/processing, not completed cleanup. If recording or fence commit fails, report rejection/failure. A failed manager marker remains unresolved and prevents finalization.
3. The worker uses a separate, bounded and accounted control lane for prompt rejection and context-cancellation cleanup. After its current call returns, it may process eligible control operations before taking the next eligible normal task. When eligible normal work is waiting, control processing has a finite burst limit; the implementation must select and test that finite limit. Once the limit is reached, the worker must service the oldest eligible normal task before processing another control batch. No continuous arrival of control operations may starve eligible normal work. Normal tasks retain their original relative admission FIFO order. Context cancellation may terminalize or prevent execution only for eligible tasks belonging to the canceled context; unrelated tasks remain eligible in their original FIFO order. Ineligible tasks from a canceled context must not block unrelated eligible normal tasks. Global DRAINING still drains all admitted normal tasks FIFO. Dependency-blocked tasks remain accounted and are skipped in favor of the oldest eligible normal task; they cannot bypass an unresolved dependency or block unrelated eligible work. A prompt rejection has one control operation, one terminal audit owner, and one terminal outcome. Events attaching to an already-queued rejection add only bounded dependency references. A dependency reference is released only after its producer outcome is terminal and, for a denied event, its denial receipt is committed; an admitted event transfers that reference atomically to its task. For a GUI marker failure, the worker makes the one specified marker retry before cleanup. It then cancels pending manager records, removes corresponding dispatcher prompt-map entries, writes terminal cancellation audit events, and decrements cleanup reservations exactly once only after terminal-cleanup conditions are verified. If a handler or audit write is still active, the context fence is already visible; the worker does not need to be interrupted.
4. Keep the Qt event loop alive while the worker finishes the active dispatch, post-execution audit writes, and all cancellation cleanup. If an active task finishes while cleanup is pending, task accounting is decremented, but context retirement and dispatcher shutdown wait until cleanup reservations reach zero. No retirement occurs while a context lease/task is active.
5. The worker may atomically close control admission and enter FINALIZING under the coordinator lock only after normal FIFO work is drained and no active task, in-flight registration/finalization/admission reservation, registered unfinalized event, control reservation, unresolved marker, prompt cleanup, dependency record/reference, lease cleanup, or required audit operation remains. This is the finalization barrier; after it, no new control operation is accepted. A cancellation accepted before the barrier must complete its required queued-task terminalization, prompt/task/context lease cleanup and audit outcomes. Any already-RUNNING handler must first reach its actual terminal outcome and its lease/post-execution audit cleanup must resolve; its normal result is not relabeled as canceled. If any cancellation-owned or dependency-owned work/resource remains unresolved, do not report `CANCELLATION_COMPLETED`, retire the context, or call dispatcher shutdown.
6. Worker emits `shutdown_complete` and exits. The GUI thread observes the signal and worker termination; only then closes gateway/session bookkeeping. No worker or admitted cancellation operation can still call dispatcher or logger.
7. Only then does the GUI thread call `PermissionRuntime.close()`. Runtime closure is permitted exactly after worker termination and proof that no admitted task, cancellation cleanup, callback or audit attempt can write. Runtime then idempotently closes `ActionLogger` and releases `AuditPathOwnership`.
8. Permit Qt event-loop exit after runtime close result is captured. If work never returns, remain draining; do not fake successful shutdown or close logger/ownership to satisfy a timer.

Race outcomes are explicit:

- **Cancellation begins immediately before shutdown:** its control reservation is committed under the coordinator lock. If the context fence commits, report `CANCELLATION_ACCEPTED`/`COMMITTED`; cleanup remains pending until verified. Shutdown sees the reservation and cannot cross the finalization barrier until required work settles.
- **Shutdown begins before cancellation:** normal admission is closed, but a valid cancellation for an existing session may still reserve the control path until the finalization barrier. It cannot reopen normal admission. After the barrier, return controlled `rejected_closed`/shutdown feedback, not success.
- **Manager marker fails after fence commit:** session remains non-admitting, final gates and child admission reject, and the worker cleanup reservation remains outstanding. Worker makes one marker retry. If that retry and the terminal-cleanup checks succeed, it may finish cleanup, audit, and later retirement; if retry or verification fails, it reports failure, keeps the reservation unresolved and remains DRAINING without retiring context or closing dispatcher/logger/audit ownership. If the fence also failed, runtime-wide dispatch stops and only safe process termination remains.
- **Marker committed, cleanup incomplete:** final gate and accept already observe cancellation. Prompt map may still contain a stale opaque handle, but no operation can authorize from it; UI has cleared it. Cleanup/audit remain pending on the control lane, and logger/dispatcher stay open.
- **Active task finishes during cleanup:** record the task's actual outcome, including normal completion if that is what occurred, plus its required post-execution audit result. Do not label the handler canceled. CANCELLATION_COMPLETED and context retirement wait for its lease/audit cleanup and all cancellation reservations to resolve.
- **Session closes with an event-owned dependency reference:** terminalize the event with a denial and commit its immutable terminal receipt before decrementing/releasing the reference. If the reference has already transferred to a task, preserve the original admission receipt, record the task’s terminal denial/result separately, and retain the reference through terminal task cleanup. If receipt/result commit or reference cleanup fails, retain the event/task/dependency accounting, remain `FAILED_DRAINING`, and prevent finalization.
- **DRAINING races registered events:** transition to DRAINING and event registration/finalization are serialized by the coordinator lock. A new registration or normal admission that loses to DRAINING receives a `SHUTDOWN_REJECTED` denial. An already registered event with a dependency reference is terminalized with a committed denial receipt before that reference is released; unresolved event/dependency accounting blocks the finalization barrier.
- **Dependency producer outcome:** `REJECTION_COMPLETED` or `ACCEPT_OPERATION_COMPLETED` may release the dependency gate for a fresh dependent-event finalization; they do not themselves authorize execution. `REJECTION_FAILED` or `ACCEPT_OPERATION_FAILED` fails the dependent event closed. `SESSION_CLOSED` and `SHUTDOWN_REJECTED` require a terminal denial receipt. A dependency with no verified terminal producer outcome remains unresolved, retains its bounded references, and blocks successful drain, dispatcher shutdown, logger closure, and audit-path ownership release.
- **Shutdown vs cancellation marker:** both transitions occur on GUI thread and are serialized by the coordinator/session state. Once final worker shutdown begins, all contexts have already been marked and all cleanup reservations are zero; no later cancellation can access dispatcher/logger.

**`QThread.wait()` rule:** do not call blocking `wait()` on the GUI thread while worker work or queued GUI completion is outstanding; doing so can freeze the event loop and deadlock a completion handshake. Prefer a nonblocking shutdown state machine driven by the worker’s `finished` signal. If a final `wait()` is used, it may occur only after `finished` has been observed and the worker no longer requires GUI-thread service, or on a non-GUI join owner. The proof point for logger closure is zero queued tasks, zero active tasks, worker termination observed, and no callback path capable of re-entering dispatcher/logger.

## 7. `project.open_code` target contract

1. Ingress resolves a user’s project name against a snapshot of explicit configured projects and the canonical built-in `APP_DIR.parent` root. Exact normalized name matches may resolve only if unique. Ambiguous, fuzzy-only, empty, nonexistent and non-directory matches are denied; do not reuse `dev.find_project()`’s first-match/fuzzy behavior without a uniqueness check. For the initial pilot, only targets contained under canonical `APP_DIR.parent` are in scope. User-configured `dev.roots` entries outside that root and `dev.projects` targets outside it are not promoted to approved roots.
2. Resolve with `Path.resolve(strict=True)` to a canonical absolute path. Reject missing targets and any target outside the canonical built-in root. The inspected project helpers read mutable user settings (`dev.py:14-38`) and provide no separate trusted external-path allowlist. Therefore the initial pilot denies **all** external project paths, including explicitly configured paths and configured roots outside the built-in root. Defer external allowlisting until a separately reviewed trusted policy source exists; do not modify user configuration or invent a trust mechanism in this stage.
3. Resolve symlinks before containment checks. Allow a symlink only when its final canonical target remains under an approved canonical root; reject escaping symlinks and resolution errors. Do not compare unnormalized path strings. The initial pilot has no external-path exception.
4. The root action schema accepts only the canonical path plus a stable display name if needed. The immutable request fingerprint covers the canonical target and all behavior-affecting parameters. Caller text/name is not used by the handler to retarget after confirmation.
5. Before process launch, handler resolves the stored path again with `strict=True`, verifies it is still a directory, is the same canonical path, and remains allowed by the current project configuration/root policy. A missing, changed, escaped or no-longer-allowed target returns stale/denied and does not launch. It never substitutes a newly resolved project with the same spoken name.
6. Confirmation text must identify the project and canonical target path (subject to UI display constraints), not merely say “Open project in VS Code.” The exact request shown is the one accepted; target/config changes while prompt is pending invalidate acceptance or fail the immediate pre-launch revalidation. The safe behavior is deny with a controlled stale-target result and require a new user submission.
7. Launch uses argument-separated invocation equivalent to `subprocess.Popen([executable, canonical_path], shell=False, ...)`. Never concatenate a shell command. Nox authorizes its own request to start VS Code for this directory; it does not authorize, inspect or control all extensions, tasks, terminals, workspace hooks or user actions that VS Code subsequently performs.
8. This pilot does not silently cover generic `app.open` of VS Code, routine/chain app launches, plugins, terminals, file/system actions, undo, or other process routes. Either keep these clearly out of scope or obtain a separate migration decision. No direct legacy fallback for the project-open phrase may remain once migrated.

## 8. Runtime composition and ownership

The composition root must select a handler profile explicitly. Proposed signature:

```python
class RuntimeProfile(str, Enum):
    BOOTSTRAP_EMPTY = "bootstrap_empty"       # default and Stage 5.1 behavior
    PROJECT_OPEN_PILOT = "project_open_pilot" # explicit opt-in only

class PermissionRuntime:
    def __init__(self, audit_path: Path | None = None,
                 *, profile: RuntimeProfile = RuntimeProfile.BOOTSTRAP_EMPTY) -> None: ...
    def begin_shutdown(self) -> None: ...
    def close(self) -> RuntimeCloseResult: ...

@dataclass(frozen=True)
class RuntimeCloseResult:
    state: str  # "draining", "closed", or controlled cleanup failure
    failures: tuple[str, ...] = ()
```

`BOOTSTRAP_EMPTY` remains the normal production default. It builds and freezes an empty production `ActionHandlerRegistry`, exposes no usable root action, and preserves fail-closed behavior. During Stage B, the project handler and pilot-profile composition may be constructed and tested in isolated test compositions; that does not register a handler in the production runtime. Stage B production startup continues to select `BOOTSTRAP_EMPTY` with a frozen empty registry, so migrated project-open requests return visible unavailable feedback and do not execute a direct fallback.

Only during Stage C, after separate explicit user approval, may normal production composition select `PROJECT_OPEN_PILOT` and register its handler before that profile’s handler registry is frozen. Profile selection must not come from mutable user configuration, recognized phrases, file presence, or an implicit default. The selected profile must retain the existing dependency-identity checks, validate its handlers against policy, and fail startup closed on invalid or incomplete wiring.

Both profiles use current audit-path ownership acquisition before opening the logger. The selected handler profile cannot replace or independently construct its logger, authority, registry, policy, confirmation manager, or dispatcher. Existing dependency identity validation remains mandatory. Shutdown is idempotent, but after a coordinator is attached, `close()` is permitted to close logger/release ownership only after coordinator drain proves no task or callback can write (section 6.3). If the runtime has no coordinator, the Stage 5.1 close path remains valid because its handler registry is empty; it must not claim that this protects production actions.

If `close()` is requested before drain completes, it returns `state="draining"` and leaves dispatcher, logger and audit ownership open; it does not memoize a false terminal close result. The composition root finalizes closure after the worker completion notification. After closure reaches `state="closed"`, repeated calls return the same terminal result without repeating cleanup. Cleanup failures are explicit and never change a permission decision or imply handler completion.

## 9. Ownership and dependency diagram

```mermaid
flowchart TD
    Main[main.py composition root] --> Runtime[PermissionRuntime]
    Main --> Nox[Nox Qt widget]
    Runtime --> Authority[SourceAuthority: private issuance]
    Runtime --> Registry[ActionRegistry + selected handler profile]
    Runtime --> Policy[PermissionPolicy]
    Runtime --> Confirm[ConfirmationManager]
    Runtime --> Logger[ActionLogger + audit path ownership]
    Runtime --> Dispatcher[ActionDispatcher]
    Runtime --> Gateway[InteractionGateway: proposed]
    Main --> Controller[NoxInteractionController]
    Runtime --> Controller
    Chat[ChatBox] --> Controller
    STT[Listening / wake ingress] --> Controller
    Controller --> Ports[Fixed UI and voice ports]
    Ports --> Gateway
    Controller --> Tasks[Bounded DispatchCoordinator]
    Tasks --> Gateway
    Gateway --> Dispatcher
    Dispatcher --> Policy
    Dispatcher --> Registry
    Dispatcher --> Confirm
    Dispatcher --> Logger
    Dispatcher --> Handler[project.open_code handler]
    Handler -. child-only capability .-> Dispatcher
```

The handler registry profile is built by trusted composition before dispatcher construction/freeze. Default construction remains empty and fail-closed. A selected production profile must be explicit, validated against action definitions and source policy, and must not mutate a live frozen dispatcher.

## 10. Gate failure behavior

| Boundary | Failure | Required result |
|---|---|---|
| Startup/composition | Runtime/audit ownership unavailable, invalid selected profile, missing handler, wiring mismatch | Startup fails closed; no direct fallback or partial usable gateway |
| Ingress | Invalid session, unsupported action, malformed params, stale context, queue full | Controlled denial; no request reaches a handler; audit where a valid request lifecycle exists |
| Target resolution | Ambiguous, missing, escaped, symlink-escaping or changed target | Deny without launch; do not guess another project |
| Confirmation | Reject, expire, stale/duplicate receipt, canceled context | Terminal controlled result; no handler unless dispatcher has already passed its final gate |
| Required audit | Any required pre-execution write fails | No handler invocation; report audit failure separately from policy outcome |
| Worker | Task exception or unexpected gateway error | Convert to controlled failure, preserve consumed authorization, emit sanitized diagnostic; never retry handler automatically |
| Shutdown | New task after stop, pending prompt, active task does not finish | Reject new work, cancel pending work, remain DRAINING until active work exits; do not close logger/ownership while active worker may persist audit |
| Post-execution audit | Completion/started record write fails | Report audit failure separately; never relaunch/retry an already executed action |

## 11. Proposed tests by gate

### Gate 1 tests

- Typed ChatBox ingress creates source `ui`; push-to-talk and wake-word ingress create source `voice`; transcript text cannot select source.
- Typed and voice submissions within the same open bounded chat interaction use the same opaque context but independently bound `ui` and `voice` source identities.
- Only `NoxInteractionController` receives the fixed ingress ports; a ChatBox/widget has no API to select or open a different source-bound port.
- Gateway rejects forged source/context/parent/request IDs, permission level, action ID outside allowlist, invalid parameter type, extra keys and oversized path/name.
- Gate 1 tests instrument a test-only trusted signal adapter: exactly one fixture capture slot creates one unregistered ticket and calls `register_event()` once per observed test signal emission. Prove unregistered tickets cannot replace prompts or admit tasks, successful registration reserves one event slot, and duplicate registration/lookup returns the original event result without another slot. This does not prove production Qt connection cardinality; production signal wiring is a Stage B test after Gates 1–3 are independently accepted.
- Replay a retained registered/finalized event through lookup-only `deliver()` and prove the exact original receipt is returned with no second registration, replacement, queue insertion or dispatcher call. An uncertain registration/finalization response is recovered by lookup of the same ticket only; an unresolved lookup cannot be retried as admission.
- Emit identical text in two distinct test signal emissions and prove each fixture adapter creates a distinct ticket, independently registers/finalizes, and gets an independent admission result. This does not prove production signal wiring or deduplicate duplicate raw calls before ticket creation.
- Exhaust per-session and global event-record capacity. Prove a registration denial is latched for that ticket/session, repeated registration does not consume another slot or later become admissible, and no prompt replacement or task occurs. Prove event records are reclaimed only after closed-session task, dependency, lease, and audit processing is terminal.
- Document/test the raw pre-capture limitation: because current source signals carry only `str`, duplicate calls before envelope creation cannot be identified as the same physical event. The pilot wiring has exactly one capture connection; a test that invokes the raw adapter twice observes two event captures, not text-based deduplication.
- Barrier-controlled session-cancel/task-admission race proves both coordinator-lock orderings: cancellation first yields a denied receipt/no task/no dispatcher call; submission first yields one accounted task, then cancellation fence blocks it if it has not reached RUNNING.
- Barrier-controlled prompt-accept/session-cancel race proves cancellation-first cannot reserve/acknowledge an accept task, while accept-first is counted as admitted work and remains subject to the context fence/final gate.
- Barrier-controlled session replacement/shutdown races prove coordinator generation and DRAINING ordering: old-generation submissions cannot enter after replacement, and no admission is acknowledged after shutdown wins.
- Duplicate delivery of a queue-full envelope after queue capacity becomes available returns the exact original `dispatch_queue_full` receipt and creates/calls no task; a genuinely new event with a new key gets an independent admission attempt.
- Duplicate delivery after successful admission returns the original receipt/task key and never creates a second task or handler invocation.
- Successful `finalize_event()` returns only after exactly one `DispatchTask` is present in coordinator queue/accounting; a worker barrier proves it consumes that task asynchronously. `register_event()` alone creates no task. The adapter does not call `deliver()` to enqueue it, and repeated `deliver()` calls leave task/queue/dispatcher counts unchanged.
- Direct `deliver()` tests prove it performs only an idempotency lookup: task count, queue reservations and dispatcher-call count do not change. An unknown/mismatched envelope is denied without key creation, admission or dispatch.
- With injected small event-record limits, registration saturation returns `event_capacity`, latches that session against later new registrations, and cannot become admissible merely because capacity later changes. Existing registered tickets are not evicted while the session is open; existing prompt accept/reject remains available.
- Idempotency records for queue-full and admitted events remain stable through the open session and are reclaimed only after close, task/audit completion, and context retirement.
- A terminal first request does not retire a still-open chat session; a second request uses the same context and a new fingerprint/request ID.
- Delivery of a retained receipt after explicit close, expiry, replacement, or cross-session use returns a controlled stale/closed denial while the record remains retained; replay during a valid open session returns the exact original receipt and does not dispatch again. Prompt acceptance is bound to the original session, request fingerprint and context.
- At the 30-minute inactivity boundary, a session rejects; its prompt receipts cannot be replayed in a new session or after context retirement.
- Root requests with parent attribution fail. Child requests use dispatcher-issued parent capability, preserve parent source/context, have independent policy/confirmation/final gates, and fail after parent cancellation.
- Name resolution rejects ambiguous aliases and fuzzy-only matches; containment and symlink escape tests use temporary directories; target changes while pending do not retarget.
- Stage 5.1 default runtime still has zero handlers; failed selected-profile construction closes logger/releases ownership and exposes no usable gateway.
- Normal production startup remains `BOOTSTRAP_EMPTY` with a frozen empty registry through Stage B. A Stage B test composition may explicitly construct/freeze the project handler profile for testing, but this does not register or activate it in production. Only after separate explicit Stage C user approval may normal production composition select the pilot profile and register its handler before freeze; no phrase, mutable configuration, file presence or implicit default activates it.
- External configured project paths are denied even if names appear in `dev.projects`; canonical in-root targets are accepted; symlinks resolving outside roots are denied.

### Gate 2 tests

- Prompt text is dispatcher-produced and includes the canonical target; UI does not derive permission from text or timer.
- Yes/No route by opaque handle to gateway accept/reject; duplicate clicks and stale handles do not execute twice.
- UI timer expiration only requests reject/hide; advancing dispatcher clock independently proves expired acceptance is denied.
- New command replacement, chat close, context close and shutdown clear prompt mapping and cancel the exact dispatcher prompt.
- Any new submission, including ordinary chat text, replaces the previous prompt only after the event record and all required dependency/reference capacity are reserved; capacity failure leaves the open prompt unchanged. Interpretation/finalization follows the established event-ticket sequence.
- Deterministic replacement test proves ordering `register event → reserve all dependency/reference capacity → claim/attach replacement → interpret → finalize`; capacity failure returns a controlled denial and leaves an open prompt unchanged.
- Duplicate delivery of one event ticket performs one replacement transition and one finalization at most. A different ticket with identical text is an independent event. An uncertain response is resolved by lookup, never a blind replacement/admission retry.
- If replacement sees `REJECT_QUEUED`, it attaches to that exact operation: one rejection control owner, one terminal audit owner, one producer outcome, and no second rejection task. Simultaneous No and replacement have deterministic coordinator-lock order.
- If Yes has already reserved normal capacity and claimed the prompt decision, replacement cannot relabel it. The new event cannot begin until the accepted operation’s required dispatcher and audit/accounting boundary completes; tests preserve the accept operation’s actual action outcome and prove no replay.
- Invalid/unrecognized input and parser failure after a committed replacement produce a terminal denial for the new event while the old prompt rejection continues exactly once. Queue-full finalization stores its original receipt and does not repeat dispatch on replay.
- Rejecting a prompt reaches the worker-owned prompt-control lane when all 32 normal task slots are full; UI remains disabled/“Rejecting…” until a terminal result and no manager/audit operation runs on the GUI thread.
- Prompt rejection and prompt expiry terminate only that request; a later independent command succeeds in the same open session/context.
- Prompt-control reservation exists before each visible prompt; all reserved rejection slots stay within the configured `max_pending_prompts` bound and release exactly once on accept, reject, expiry, session cancellation, or shutdown.
- Worker result reaches presenter on Qt GUI thread; late result after session generation changes is ignored; widget close cannot leave an actionable hidden prompt.
- Queue-full response is exactly `rejected/dispatch_queue_full`; no task or dispatcher call is created and UI displays “Nox is busy. This request was not submitted. Please try again.”
- For a Yes click at full capacity, `dispatch_queue_full` leaves the prompt decision slot unclaimed, creates no task, and restores an actionable prompt with No still available; the UI says “Nox is busy. Your confirmation is still available.”
- Barrier-controlled simultaneous Yes/No proves the coordinator lock atomically orders capacity reservation and decision-slot claim: full-queue Yes loses without claiming, No can then win; with capacity available, whichever valid decision claims first wins and the other is stale.
- Two simultaneous prompt requests are correlated with the correct request/target and each has its own receipt.

### Gate 3 tests

- Audit I/O and fake handler execute off GUI thread; fake slow audit does not block GUI event processing.
- Queue bound rejects overflow without dropping accepted tasks or creating partial prompts; duplicate delivery key creates one worker dispatch.
- Queued cancellation prevents dispatch; cancellation before final gate prevents handler; cancellation after RUNNING does not claim rollback.
- Prompt rejection is not session cancellation: after No and its worker terminal result, the same session accepts a later independent request.
- When all 32 normal slots are occupied, a barrier-controlled No still owns a reserved rejection-control item; after the active worker barrier opens, the prompt is rejected, no action executes, and the session remains open.
- At capacity, Yes returns `dispatch_queue_full` without consuming the decision slot; assert no task/dispatcher call and that the same prompt remains actionable for No. With one slot available, assert queue reservation and Yes decision claim are atomic.
- Concurrent accept/reject is serialized at the prompt decision slot; one terminal result and one terminal audit owner win, and handler runs at most once. Test both coordinator decision-slot orderings, a full-queue Yes racing with No, and expiry winning/losing at the manager transition.
- Event-ticket tests cover `UNREGISTERED`, `REGISTERED`, `REPLACEMENT_LINKED`, `INTERPRETATION_RECORDED`, `FINALIZED`, and `UNRESOLVED`; capacity failure before replacement leaves the prompt unchanged, duplicate registration consumes no event slot, and lookup recovers uncertain responses without admission retry.
- Dependency tests exercise all six outcomes (`REJECTION_COMPLETED`, `ACCEPT_OPERATION_COMPLETED`, `REJECTION_FAILED`, `ACCEPT_OPERATION_FAILED`, `SESSION_CLOSED`, `SHUTDOWN_REJECTED`) and prove unresolved outcomes never permit execution.
- Capacity tests enforce 4,096 event records/session, 65,536 event records globally, 65,536 dependency records globally, 4,096 references/dependency, and 65,536 references globally using smaller injected bounds. They prove an event-to-task reference is transferred atomically without temporary double-counting, denial receipt commit precedes release, and repeated delivery cannot add a reference.
- Multiple events attaching to one `REJECT_QUEUED` operation preserve one rejection task/control reservation and one terminal audit owner, while each reference is counted and released once. At reference/dependency capacity, the next event is denied before replacement and the old prompt remains unchanged.
- Dependency-blocked scheduling chooses the oldest eligible normal task, preserves relative FIFO among eligible tasks and finite control-burst fairness, does not let blocked work block unrelated work, and remains bounded under repeated blocked arrivals.
- Session closure of an event that owns a dependency reference commits a terminal denial receipt before reference release. Inject receipt-commit and release failures and prove accounting remains retained, `FAILED_DRAINING` persists, and shutdown/logger/audit ownership cannot close.
- Cancellation racing with submit, accept, final gate, and context retirement has a deterministic fence/manager-lock order; cancellation winning before final RUNNING prevents handler entry, while cancellation after RUNNING is documented as non-rollback.
- Inject `mark_context_cancelled()` failure while a prompt is pending and while an authorization is accepted but not RUNNING. Use barriers to pause the worker at the final gate, commit the GUI context fence, force manager-marker failure, then resume; assert handler-entry count remains zero, result is `cancellation_marker_failed`, cleanup ownership remains outstanding, and shutdown/logger closure cannot overtake it.
- Marker recovery test: fail the GUI marker once, allow the worker’s single retry to succeed, then prove all context prompt/authorization records are terminal, audit attempts returned, leases/control reservations are released, retirement occurs only afterward, and runtime shutdown can close normally.
- Unresolved-marker test: fail both the GUI attempt and the one worker retry; assert fence remains set, handler entry stays zero, result is `cancellation_cleanup_unresolved`, context is not retired, dispatcher shutdown/logger closure/audit-path release do not occur, and runtime remains DRAINING.
- Inject context-fence commit failure separately; assert runtime-wide admission stops, no success is reported, logger/ownership remain open, and the system remains DRAINING until safe recovery/termination.
- Canceled-context markers remain present for all still-issued contexts under capacity pressure and are reclaimed only after successful authority retirement; a fake small bound reproduces the current marker-eviction hazard.
- Deterministic barrier tests cover both orders for each race: context fence before/after submit authorization; context fence before/after manager accept; cancel before/after final RUNNING; cancel versus final context retirement; cancellation admitted before/after shutdown stop; rejection versus accept/expiry/session cancellation/shutdown; and shutdown while an already admitted cancellation or rejection is in progress.
- Prompt-map cleanup races with acceptance/shutdown and proves exactly one path owns the terminal audit event; manager token cancellation with failed cleanup remains denied and visible.
- A slow unrelated expired-prompt audit cannot delay the context-cancellation linearization point; the regression test holds/fails that audit path and proves cancellation is visible to the final gate first.
- While the dispatch worker is barrier-blocked in an unrelated audit write immediately before final RUNNING, GUI-thread cancellation commits the manager marker; after the audit barrier is released, the final gate denies and the handler-entry counter remains zero.
- While cancellation audit cleanup is barrier-blocked on the worker, a queued GUI heartbeat/input event is processed; the test proves no cancellation audit persistence runs on the GUI thread.
- Shutdown cannot overtake a cancellation cleanup reservation admitted immediately before DRAINING; logger and dispatcher remain open until the worker acknowledges cleanup completion.
- If an active task finishes while cancellation cleanup is blocked, context retirement remains absent until both task accounting and cleanup accounting reach zero; then retirement occurs once.
- Cancellation and shutdown are tested in both event orderings with barriers/events and bounded joins: cancellation reserved before shutdown, and shutdown phase committed before a later cancellation request. Neither path deadlocks or touches a closed logger/dispatcher.
- Task accounting remains exact under queue rejection, queued cancellation, worker exceptions, cancellation while active, and completion-signal delivery.
- Shutdown prevents new sessions/tasks, cancels queued/pending work, drains active work, and does not close logger/release path ownership until the worker has returned and all post-execution audit attempts are complete.
- Global DRAINING preserves FIFO for admitted normal tasks. An unresolved dependency/reference prevents successful drain, dispatcher shutdown, logger close and audit-path ownership release. A terminal dependency permits only fresh eligibility checks; it does not itself authorize a handler.
- `QThread.wait()` is not called on the GUI thread while work or a required queued completion remains; shutdown keeps the Qt loop responsive until worker completion.
- Handler exception is terminal and not retried; post-execution audit failure is visible but does not invoke handler again.
- Hung-handler test uses a controllable fake and verifies the runtime remains DRAINING with logger and ownership open; release occurs only after the fake exits. No timeout path may close them early.
- Forced quit requires an acknowledgement and does not report graceful close; no in-process logger close or ownership release occurs while the fake handler remains active.

## 12. Expected production file changes (future implementation only)

No files in this list are changed by this design task.

| Stage | File | Expected responsibility in implementation |
|---|---|---|
| Stage A — Gate 1, test-only | `noxapp/permissions/ingress.py` (new) | Test-composition source-bound UI/voice ports, session issuance, action allowlist, parameter validation and session retirement |
| Stage A — Gate 1, test-only | `tests/test_interaction_gateway.py` (new) | Test-only identity, session, allowlist, receipt and target-validation coverage |
| Gates 2–3 — before Stage B | `noxapp/permissions/qt_dispatch.py` | Confirmation bridge, bounded task lifecycle, cancellation/control lane and shutdown behavior, subject to independent review |
| Gates 2–3 — before Stage B | `tests/test_permission_qt_dispatch.py` | Confirmation and task/cancellation lifecycle regressions |
| Stage B — migration, production remains inactive | `noxapp/permissions/handlers.py` (new) | Build and test the `project.open_code` handler/profile composition; production registration remains absent until Stage C |
| Stage B — migration, production remains inactive | `noxapp/permissions/registry.py` | Define the project-open action risk, source and parameter policy for the pilot composition |
| Stage B — route cutover | `noxapp/widget.py` | Connect the approved single-route project intent flow after independent Gate 1–3 acceptance; do not expose permission internals |
| Stage B — route cutover | `noxapp/chat.py` | Present controlled unavailable feedback while production remains `BOOTSTRAP_EMPTY`; support prompt presentation only under the accepted Gate 2 contract |
| Stage B — route cutover | `noxapp/conversation.py` | Convert migrated project commands to structured intent, remove the project-open direct callback route, and handle controlled status |
| Stage B — route cutover | `noxapp/commands.py`, `noxapp/pc_phrases.py` | Preserve command wording/aliases while producing structured project intent |
| Stage B — route cutover | `noxapp/pc_glue.py` | Remove the direct project-open execution route for migrated phrases |
| Stage B — target validation | `noxapp/dev.py` | Provide canonical project resolution/revalidation without fuzzy retargeting; preserve argument-separated launch |
| Stage B — signal cutover | `noxapp/listening.py`, `noxapp/wake.py`, `noxapp/voice_in.py` | Carry actual source origin into the single trusted signal route; wake input remains voice authority |
| Stage B — test coverage | `tests/test_project_open_integration.py` (new) | Test-composition handler tests and production-route no-fallback/unavailable behavior |
| Stage C — separate explicit production activation | `noxapp/main.py`, `noxapp/permissions/runtime.py` | Only after separate approval, select `PROJECT_OPEN_PILOT` in production and register its handler before registry freeze; preserve `BOOTSTRAP_EMPTY` otherwise |
| Stage B/C as applicable | Existing dispatcher/runtime/permission tests | Verify Stage B empty production default and Stage C explicitly selected profile behavior, audit and shutdown requirements |

Exact file set may be reduced after source-level implementation design, but any changed execution caller/helper must be in the review diff. No character API, character renderer, Claude package, plugin enablement or unrelated action family is in scope.

## 13. Shadow Decisions Incorporated

The following decisions are now part of the design baseline:

1. One context belongs to one bounded chat interaction. Typed and voice root requests share that interaction context but obtain source identity from their own fixed signal-bound ingress port; sequential requests are independently authorized.
2. Session inactivity TTL is 30 minutes, measured monotonically.
3. Ambiguous and fuzzy-only project resolution is denied.
4. The initial pilot’s only approved project root is canonical `APP_DIR.parent`; all external paths are denied. User-configured roots/projects do not expand it. No external-path allowlist is added; any future exception needs a separately reviewed trusted policy source.
5. Any new chat submission, including ordinary conversational text, replaces the pending prompt only after its event record and all required dependency/reference capacity are reserved. Capacity failure leaves an open prompt unchanged.
6. Dispatch uses one serial worker with a maximum of 32 queued tasks, plus one active task.
7. `project.open_code` is YELLOW; trusted sources are UI and voice.
8. Wake-word ingress is voice. Additional origin metadata is non-authoritative.
9. Generic VS Code application launches remain a separate, explicitly unprotected action.
10. No shutdown timeout may authorize logger closure while an active task can still write. If active work does not finish, the runtime remains DRAINING; it cannot claim graceful close.

### Remaining blockers requiring Shadow review

1. **Implementation authorization:** Gate 1–3 code changes remain unauthorized; the required cancellation/retirement split, worker tracking and shutdown drain must be implemented and reviewed before selecting the pilot profile.
2. **Production activation:** even after implementation review, changing normal `main.py` composition from `BOOTSTRAP_EMPTY` to `PROJECT_OPEN_PILOT` requires a separate deliberate approval. Until then ordinary startup remains empty-handler/fail-closed.

No initial-pilot decision remains open for external paths, voice authority, queue capacity, or overload feedback: external paths are denied, all voice origins map to `voice`, the queue is one worker plus 32 queued tasks, and full admission returns the exact controlled result/message above. A future external allowlist or revised force-quit copy would be a separate review, not a Stage 5.2 prerequisite.

## 14. Readiness boundary

Stage A uses test-only ingress infrastructure. Before Stage B production signal migration, Gates 1, 2 and 3 must be implemented and independently accepted. Stage B performs one coherent project-open route migration and removes the legacy direct route while normal production remains `BOOTSTRAP_EMPTY` with an empty frozen registry and visible unavailable feedback. Stage C requires separate explicit user approval before production profile selection and handler registration. Existing Nox actions and other action families are not thereby protected.

# Character Speech Lifecycle Implementation Plan

**Repository:** `D:\DEV\Nox`  
**Status:** Planning only; no source edits, tests, playback experiments, installations or dependency changes were performed.  
**Decision basis:** Shadow's Speech Backend Feasibility decision record.  
**Scope:** Core speech ownership, playback operation tracking, listening/barge-in and shutdown. Character rendering and permission/action routes are out of scope.

## 1. Recommendation and guarantees

Implement the work in five separately reviewable stages. Stage A changes Core utterance ownership only; it does not change microphone behavior. Core logical cancellation must be immediate, but Stage D recording and another playback operation must wait until the old operation is known to be unable to submit more audio. The guarantee is **producer quiescence**, not acoustic silence. Hardware/device buffers may continue to emit samples after a backend producer has stopped.

The public status must distinguish:

- `speaking`: Core still presents the current utterance as logically active.
- `backend_busy`: a playback producer may still submit audio, or its terminal state is not yet confirmed.
- `operation_pending`: synthesis or backend cleanup remains active even if no audio producer was admitted.
- `listening`: recorder capture has actually started.

No duration estimate, stop-request acceptance, stale callback, or UI transition may clear `backend_busy`. Only a matching natural completion or backend producer-quiescence acknowledgment can do that. Unsupported or unconfirmed cancellation defers microphone capture. No implementation may claim physical silence.

## 2. Verified current behavior

- `noxapp/speech.py:97-105` uses synchronous `winsound.PlaySound` on Windows, `subprocess.run(["afplay", path])` on macOS, and `subprocess.run(["aplay", "-q", path])` elsewhere. These paths expose no per-utterance operation handle.
- `Speaker.speak()` starts a daemon thread per utterance (`speech.py:139-140`). Piper synthesis and playback happen in `_run()` (`164-194`). The speaker's `started` signal currently carries `(env, duration)` and `finished` carries no identity (`108-111`).
- `Speaker.stop()` only attempts `winsound.PlaySound(None, SND_PURGE)` on Windows and returns no result (`speech.py:142-148`). It cannot cancel synthesis and is not an acknowledgment tied to the current utterance.
- `_pyttsx3()` creates a local engine and calls `runAndWait()` without an exposed stop handle (`speech.py:196-212`). `pyttsx3` is optional and remains a fallback.
- `ConversationMixin.say()` sets `speaking`, stores a two-field pending tuple and calls Speaker or schedules a voice-disabled timer (`conversation.py:28-45`). Started, finished and `_speech_done()` callbacks update shared UI fields without utterance identity (`46-68`). `queue_say()` and `pump_say_queue()` use a list (`97-103`).
- `ListeningMixin.start_listening()` calls `speaker.stop()` and clears queued speech when `speaking`, then starts the recorder without waiting for backend acknowledgment (`listening.py:47-76`).
- `Nox` connects Speaker signals in `widget.py:93-96`, initializes speech fields around `101-118`, and runs the update timer at `298-303`.
- No project dependency manifest was found in the inspected repository. `sounddevice` is used as an optional microphone dependency (`voice_in.py`, `wake.py`); its presence does not prove suitable playback cancellation. `pyttsx3` remains optional. The prior feasibility inspection found it installed on this host, but that is not a deployment guarantee.

## 3. State ownership and state machines

### 3.1 Core utterance lifecycle

Core allocates a strictly increasing token for every accepted utterance. A token is never reused during the process lifetime. A queued line receives its token only when it becomes the active accepted utterance; interruption clears queued lines without creating tokens for them.

```text
ACCEPTED(token)
    -> SYNTHESIZING
    -> PLAYBACK_PENDING
    -> PRODUCER_ACTIVE
    -> BACKEND_TERMINAL
    -> VISUAL_MIN_END_PENDING (if normal smoothing deadline remains)
    -> COMPLETE

Any nonterminal state --interrupt--> LOGICALLY_CANCELLED(token)
    -> (no playback admitted: Core terminal; operation may still be pending synthesis discard)
    -> (producer may exist: WAITING_FOR_QUIESCENCE)
    -> backend terminal only after matching quiescence/natural completion
```

`COMPLETE` and `LOGICALLY_CANCELLED` are terminal for Core's logical ownership. Backend operation lifetime is separate: canceled synthesis may remain `operation_pending` until it returns and its output is discarded; admitted playback remains `backend_busy` until matching quiescence/natural completion. A late callback for either token may only reconcile the matching backend operation's physical state; it cannot restore speaking, change the bubble/envelope/state of a newer utterance, or advance the speech queue twice.

Normal completion is the conjunction of two facts: matching backend terminal completion and expiry of the captured `min_end` deadline. If the backend finishes first, preserve current visual duration smoothing until `min_end`. If the estimate expires first, remain logically/physically gated until the backend reports terminal. On interruption, invalidate logical ownership immediately and do not wait for the old `min_end` timer. Stale timers are harmless because they carry and validate the token.

The five transitions are intentionally distinct: (1) **logical utterance cancellation** immediately revokes Core UI ownership; (2) **synthesis operation completion** means synthesis returned and canceled output was discarded, but says nothing about already-admitted playback; (3) **playback producer quiescence** means the matching producer can no longer submit audio; (4) **speech queue advancement** is a Core scheduling decision, performed once after normal logical completion and safe operation ordering, never by a stale callback; and (5) **microphone capture admission** is a Stage D listening decision, allowed only with no producer admitted or after matching natural completion/quiescence. Advancing a UI token or expiring `min_end` cannot imply (2), (3), or (5).

### 3.2 Backend operation lifecycle

Speaker allocates a separate monotonically increasing `SpeechOperationId` and installs its one-to-one mapping to the Core token before scheduling work that could emit a signal. `speak()` returns that ID only after the mapping and work item are committed. A token and operation ID are both present in every signal/event. The backend handle is internal to Speaker/adapter and is never exposed to UI code.

```text
CREATED -> SYNTHESIZING -> READY -> START_ADMITTED -> PRODUCER_ACTIVE
    -> PRODUCER_QUIESCENT -> TERMINAL

Cancellation before START_ADMITTED:
    cancel fence wins -> discard synthesis output -> TERMINAL (no producer)

Cancellation after START_ADMITTED:
    stop unsupported/failed/unconfirmed -> remain active or UNRESOLVED
    producer quiescence confirmed -> PRODUCER_QUIESCENT -> TERMINAL
    matching natural completion -> PRODUCER_QUIESCENT -> TERMINAL
```

`STOP_REQUEST_ACCEPTED` is an intermediate result, never a terminal state. `STOP_UNSUPPORTED`, `STOP_FAILED` and `UNRESOLVED` retain the physical busy gate. A process exit/reap or adapter's documented callback cessation can establish producer quiescence; neither establishes acoustic silence.

### 3.3 Ownership and synchronization

- **Core/UI thread:** owns utterance generation, current token record, `speaking`, `listening`, envelope/bubble/deadline, queued lines and deferred-listen intent. Qt callbacks/timers update these only on the GUI thread.
- **Speaker operation lock:** a short-held lock protects operation-ID allocation, operation map, cancellation fence, start-admission transition, published backend handle and exactly-once terminal claim. It is not held during synthesis, playback, `wait()`, process reaping or UI callbacks.
- **Backend adapter:** owns its operation handle and producer state. It must document the precise linearization point for `start` versus `cancel`; the Speaker lock alone cannot make a backend cancellable if the adapter can emit samples after acknowledging quiescence.
- **No cross-lock waits:** callbacks return to Core through Qt signals. Core must not block the GUI thread waiting for backend completion. Backend code must not call widgets or Core mutation methods directly.

Start/cancel ordering is explicit. If cancellation changes `READY -> CANCELLED_BEFORE_START` first, adapter start is forbidden and later synthesized output is discarded. If start admission wins, the operation ID and backend handle/state are published as `STARTING` under the same operation synchronization; a racing cancel is recorded and applied to that exact handle once available. There must be no check-then-start gap. Each adapter's implementation and tests must prove the contract; unsupported adapters do not claim this race is cancellable.

### 3.4 Single Speaker operation scheduler

Replace the current daemon-thread-per-utterance pattern with one Speaker-owned serial operation scheduler: one long-lived worker thread, a condition-protected FIFO of immutable operation records, and at most one operation executing synthesis/playback at a time. This is a narrow speech scheduler, not a general job framework. `speak()` allocates the operation ID, installs its token mapping, and enqueues the record atomically before returning. It never starts a second synthesis/playback thread per call.

The worker checks cancellation before synthesis, after synthesis and at the backend start-admission boundary. If a canceled synthesis is still running when Core requests a newer utterance, the newer operation is enqueued behind it. When old synthesis returns, the worker discards the old output, emits only that old operation's terminal record, and then processes the newer operation. The stale terminal record cannot clear the newer token, emit its started state, mutate its bubble/envelope, or advance its queue. Thus concurrent synthesis completions cannot independently admit overlapping playback: there is one worker and one start-admission owner. Stage C adapters must also ensure one producer per scheduler slot and not leave an old producer active when the next operation starts.

An operation canceled before playback may remain scheduler-pending while synthesis returns, but `backend_busy` remains false unless a producer was admitted. A new operation may be logically accepted, yet its playback cannot overtake the old operation's discard/terminal path. Shutdown closes scheduler admission and tracks the worker; it never kills the thread.

## 4. Stage A: Core utterance ownership

### Scope and proposed changes

Add token-safe Core lifecycle and a minimal Speaker operation identity/cancellation fence without changing microphone behavior or claiming new backend capabilities.

- `noxapp/conversation.py`: allocate tokens; store a token-bound pending utterance; validate identity in started/finished/min-end callbacks; separate logical state from backend-busy/operation-pending flags; make completion idempotent; advance `say_queue` once; preserve normal `min_end` smoothing.
- `noxapp/speech.py`: allocate operation IDs; pass the Core token through work and events; prevent a canceled synthesis result from later reaching playback; report current backends as non-interruptible; expose operation status rather than treating `stop()` as proof.
- `noxapp/widget.py`: initialize fields before any greeting/timer can call `say()` and connect the revised typed Speaker signals. Do not add Character presentation hooks.
- New `tests/test_speech_lifecycle.py`: deterministic Core/fake-Speaker ownership tests.

`noxapp/listening.py` is deliberately unchanged in Stage A. Tests exercise Core cancellation methods and fake Speaker events directly without constructing or starting a microphone recorder. Stage A does not claim to fix the current barge-in behavior; microphone admission remains a Stage D change.

### Current-backend behavior in Stage A

Windows `winsound`, current macOS/Linux synchronous subprocess calls, and `pyttsx3` remain **non-interruptible**. They may report matching natural operation completion when their synchronous call returns; no immediate stop capability is advertised. The Windows purge call is not used as evidence of operation-specific producer quiescence. Voice-disabled QTimer speech is a logical simulated utterance with no physical backend producer, but every timer captures its token and is subject to the same stale/duplicate checks.

Cancellation during synthesis immediately invalidates Core ownership. Synthesis is not forcibly killed; if it later returns, its result is discarded before backend start. If a newer utterance is requested first, its Core token is independent and its Speaker operation waits in the serial scheduler behind the canceled operation. The old operation's completion cannot change the newer utterance; the scheduler then synthesizes/plays the newer record in FIFO order. Pending synthesis is not mislabeled physical playback busy. A canceled line never waits on its original `min_end` deadline.

### Stage A acceptance invariants

1. Every accepted utterance has one unique token and every voice operation has one unique mapped operation ID.
2. No started, finished or timer callback without the current matching token changes Core UI state.
3. Cancel-before-start prevents any later playback admission for that operation.
4. Duplicate completion produces one terminal transition and one queue advance.
5. Normal uncanceled speech retains current duration smoothing.
6. Logical cancellation is immediate; unsupported physical cancellation leaves backend busy until matching natural completion.
7. Stage A does not start, stop or otherwise change microphone capture; only Stage D changes listening behavior.

## 5. Stage B: Backend operation abstraction

### Proposed interface

Introduce a narrow backend contract, preferably in new `noxapp/speech_backend.py` (or a small module within `speech.py` if review finds a separate file unnecessary):

```python
@dataclass(frozen=True)
class BackendCapabilities:
    backend_id: str
    per_operation_cancel: bool
    producer_quiescence_ack: bool
    validation_record_id: str | None

@dataclass(frozen=True)
class AdapterValidationRecord:
    record_id: str
    backend_id: str
    adapter_contract_version: str
    platform_id: str
    dependency_versions: tuple[tuple[str, str], ...]
    validated_operations: tuple[str, ...]
    evidence_suite_revision: str
    approved: bool

class PlaybackOperation(Protocol):
    operation_id: SpeechOperationId

class PlaybackBackend(Protocol):
    def capabilities(self) -> BackendCapabilities: ...
    def start(self, operation: PlaybackOperation, audio: PreparedAudio) -> StartResult: ...
    def request_cancel(self, operation_id: SpeechOperationId) -> CancelResult: ...
    def close(self) -> BackendCloseResult: ...
```

The final signatures may use typed event signals/callback registration rather than a synchronous return, but they must preserve operation identity and distinguish request acceptance from later `PRODUCER_QUIESCENT`. The `BackendCapabilities` object is descriptive and cannot enable cancellation by itself. A cancellation capability is effective only when the selected adapter has a code-owned, approved `AdapterValidationRecord` whose backend ID, adapter contract version, platform, dependency/library versions, validated operations and evidence-suite revision match the active runtime. The record is created/updated only after reviewed deterministic adapter tests for that exact matrix pass; it is not user configuration. At selection/startup, mismatch, missing record or failed runtime prerequisites disables cancellation and selects the existing non-interruptible fallback (or reports unavailable if no fallback can safely serve). Package presence alone never enables cancellation. An adapter that cannot provide operation-specific cancellation advertises it as unsupported and can still report natural completion.

The backend owns the operation handle until terminal producer state and all required process/stream cleanup are complete. Core owns its token record until Core completion; Speaker owns the token-to-operation mapping until terminal reconciliation. Both sides use exactly-once terminal guards.

### Stage B acceptance criteria

- Backend start/cancel admission is linearizable with operation identity.
- Cancellation result values cannot be confused with quiescence acknowledgment.
- Missing completion or failed cleanup remains unresolved and blocks reuse/closure.
- No estimated-time release, arbitrary thread termination, or acoustic-silence claim exists.
- A capability flag without a matching approved adapter/version validation record cannot enable cancellation.
- Fake adapters cover both start/cancel orderings and dropped terminal notifications.

## 6. Stage C: Backend adapters

### Windows `winsound`

Keep it as a non-interruptible fallback unless a separately validated adapter is approved. Its current `PlaySound` return is the natural producer-completion boundary for the call, not an operation-specific stop acknowledgment or proof of silence. Do not promote `SND_PURGE` to supported immediate cancellation.

### macOS `afplay` and Linux `aplay`

Replace synchronous `subprocess.run` only in a reviewed adapter change with tracked `Popen` using an argument list and `shell=False`. Store the process handle under the operation ID. Cancellation sends terminate and then waits/reaps; an explicitly reviewed escalation may use kill then wait. Do not release busy on signal delivery. A successful direct-child reap is sufficient only if the exact executable/version is validated not to leave an audio-producing descendant. Otherwise, the adapter must control and confirm the relevant process group/tree; if that cannot be established, the operation remains unresolved. Reap does not prove device buffers are acoustically silent.

If terminate/reap fails or completion cannot be observed, retain the child handle and unresolved operation. Do not start overlapping output or microphone capture. No Python dependency is required, but `afplay`/`aplay` availability remains an OS deployment assumption and must fail in a controlled way.

### `pyttsx3`

Preserve the current fallback behavior. Treat it as non-interruptible until it is adapted to an operation-scoped backend with validated cancellation and producer-quiescence semantics. `runAndWait()` return can mark natural operation completion; a stop request or method presence alone cannot.

### Optional `sounddevice`

Keep it optional and capability-gated. Do not infer playback cancellation from microphone use or installed package presence. Before implementing an adapter, perform a separate validation task for the exact installed/selected sounddevice and PortAudio versions, callback concurrency, stream `stop`/`abort`/`close` semantics, completion callbacks, error behavior and thread-safety. Tests must show that after the adapter's quiescence acknowledgment no callback can submit further application samples. The guarantee remains producer quiescence, never acoustic silence.

Record the exact approved sounddevice, bundled/system PortAudio and adapter contract versions in `AdapterValidationRecord`. A mismatch removes cancellable capability and falls back to the existing non-interruptible path without silently deleting the pyttsx3 fallback. The validation record must name the test evidence revision and explicitly limit its claim to producer quiescence.

No mandatory dependency is added. pygame is not selected merely because it exists on the development host.

### Producer-quiescence meaning by backend

| Backend/path | Evidence sufficient to release the producer gate | Not established |
|---|---|---|
| Windows `winsound` | The matching synchronous `PlaySound` call returns naturally. | `SND_PURGE` return is not operation-specific acknowledgment; acoustic silence is not established. |
| macOS current `afplay` / future Popen adapter | Current path: matching `subprocess.run` returns naturally. Future adapter: matching direct child is reaped and exact executable behavior is validated as single-process, or all audio-producing descendants are controlled and confirmed ended. Terminate request alone is insufficient. | If descendant behavior is unverified, quiescence is not confirmed; device buffers are not acoustically silent. |
| Linux current `aplay` / future Popen adapter | Current path: matching `subprocess.run` returns naturally. Future adapter: matching direct child is reaped and exact executable behavior is validated as single-process, or all audio-producing descendants are controlled and confirmed ended. Terminate request alone is insufficient. | If descendant behavior is unverified, quiescence is not confirmed; ALSA/device buffers are not acoustically silent. |
| `pyttsx3` fallback | Matching `runAndWait()` returns naturally. | Current Speaker cannot confirm operation-specific stop. |
| Optional `sounddevice` adapter (future, after separate validation) | Adapter-specific proof that no callback can submit further samples and the stream has reached the validated stopped/closed state. | Hardware buffers/acoustic silence. |
| Voice-disabled timer/no-audio path | No audio producer was admitted; token-checked timer completion is only logical UI completion. | It is not evidence about any other outstanding backend operation. |
| Piper synthesis before playback admission | No playback producer exists. Canceled output must be discarded before any adapter start. | Synthesis-thread completion is not playback completion if a producer was already admitted separately. |

## 7. Stage D: Listening and barge-in integration

Stage D depends on Stage A's token-safe callbacks, Stage B's operation identity/state contract, and Stage C's per-adapter truthful capabilities. It may proceed with non-interruptible adapters by deferring recorder capture until natural completion; immediate barge-in is enabled only for an adapter that passed its validation record and operation-specific tests.

`start_listening()` follows this order:

1. Check microphone readiness and existing listening/transcribing state without changing speech ownership.
2. If there is no active logical utterance **and** no producer may still submit audio (including no unresolved start/cancel operation), proceed to recorder start normally. If Core ownership was already canceled but its backend operation remains busy, attach a deferred listen intent to that existing operation rather than assuming the UI's `speaking=False` means audio is safe.
3. Otherwise atomically invalidate the active Core token, mark the utterance logically canceled, clear queued speech and invalidate its min-end timer callbacks.
4. Request cancellation for the exact mapped operation ID. Never wait synchronously on the GUI thread.
5. If start had not been admitted, confirm no producer can start and proceed. If a matching natural completion or producer-quiescence acknowledgment already exists, proceed. Otherwise defer microphone capture and give the user truthful feedback that listening is waiting for speech to finish/stop.
6. Once the matching operation becomes quiescent, start the recorder on the GUI thread if the deferred listen intent is still valid. A newer user cancellation/disable/close clears that intent.
7. If recorder startup fails, report the microphone error; the old token remains canceled, old speech is not restored, and queued old speech stays cleared.

If cancellation is unsupported or unresolved, the user can retry or wait; Nox does not claim that recording began. A non-interruptible backend may finish naturally before listening begins. No new playback starts while the physical backend gate remains busy.

## 8. Stage E: Shutdown

### Speaker participant contract

Speaker is a shutdown **participant**, never an application shutdown authority. Its proposed public-to-composition methods are `request_shutdown() -> None` (idempotently closes Speaker admission) plus one queued `shutdown_finished(result)` notification. Speaker does not call `QApplication.quit()`, close PermissionRuntime, release audit ownership, or decide that the application is closed.

1. The Stage 5.2-I `ApplicationShutdownGate` in `main.py` requests shutdown from Speaker and `PermissionRuntime`. It records each participant's completion independently and requests final Qt quit only after all participants report closed. It owns only application quit admission/barrier state; it does not duplicate PermissionRuntime's internal worker/dispatcher/logger lifecycle or Speaker's operation state machine.
2. Speaker stops admitting new speech operations, marks queued-not-started work canceled, and tracks every active/pending operation ID. It requests backend cancellation only when the active adapter has an effective, validated operation-specific capability.
3. Its one serial worker finishes/discards synthesis, waits for producer quiescence or natural completion, closes backend resources and returns from its worker loop. Speaker's GUI-affinity owner observes the worker's built-in `QThread.finished`, confirms join nonblockingly, then emits the queued participant completion. No pre-return signal stands in for actual worker completion.
4. Keep Speaker/backend resources alive until every operation is terminal and the worker has returned/joined. Synchronous non-interruptible backends reach terminal state only on natural return.
5. A missing callback, unreaped process or unresolved adapter state keeps Speaker in `DRAINING`/`UNRESOLVED`; no timeout releases resources or reports graceful close. The app quit gate remains pending while any participant is unresolved.
6. Do not block the GUI thread waiting for queued completion delivery and do not terminate arbitrary Python threads. An explicitly acknowledged forced process exit is outside graceful shutdown and cannot claim operation cleanup.

`noxapp/speech.py` owns Speaker operations and exposes an idempotent shutdown request plus one queued terminal notification; `noxapp/widget.py` bridges the Speaker's GUI-visible participant signal if required; `noxapp/main.py`'s existing `ApplicationShutdownGate` is the only application quit gate. This stage registers Speaker with that gate and must not add another application coordinator or direct quit path.

## 9. Migration sequence and file ownership

| Stage | Proposed files | Review boundary |
|---|---|---|
| A: ownership | `noxapp/conversation.py`, `noxapp/speech.py`, `noxapp/widget.py`; new `tests/test_speech_lifecycle.py` | Core token and state correctness with fake Speaker/scheduler; `listening.py` and microphone behavior stay unchanged; current backends stay non-interruptible. |
| B: abstraction | new `noxapp/speech_backend.py` or reviewed narrow `speech.py` change; new `tests/test_speech_backend.py` | Operation handles, capabilities, start/cancel linearization and terminal acknowledgments. |
| C: adapters | `noxapp/speech.py` and likely new `noxapp/speech_backends.py`; adapter-specific tests | Popen adapter first where appropriate; Windows/pyttsx3 remain fallback; sounddevice only after separate feasibility validation. |
| D: barge-in | `noxapp/listening.py`, `noxapp/conversation.py`, `noxapp/widget.py`; extend lifecycle tests | Defer capture until quiescence/natural completion; no UI adapter gets backend internals. |
| E: shutdown | `noxapp/speech.py`, `noxapp/widget.py`, `noxapp/main.py`; new shutdown tests | Speaker participates in the existing composition-root shutdown barrier; it cannot create a second application quit authority. Keep resources until quiescence; unresolved stays visible and non-graceful. |

`paint.py`, `art_v2.py`, `sprites.py`, `constants.py`, `theme.py`, character packages, permission modules, command/action routes and configuration are not part of this plan. No Character presentation hooks are wired. Existing voice and pyttsx3 fallback behavior is preserved unless a later separately reviewed adapter decision changes which backend can be selected; unsupported cancellation never silently removes a fallback.

## 10. Deterministic test matrix

Use fake backends, `threading.Event`/barriers, injected monotonic clocks and bounded waits/joins. Do not use arbitrary sleeps, live audio devices or real playback. Rows explicitly involving recorder start/microphone admission are Stage D tests and are not part of Stage A's independent acceptance suite.

| Test | Invariant demonstrated |
|---|---|
| Interrupt during synthesis | Token invalidation prevents later playback admission; synthesis is not forcibly terminated. |
| Canceled synthesis then newer request | Hold old synthesis at a barrier, cancel it, enqueue newer token, release old synthesis; old output is discarded, newer operation is next, old callback cannot mutate it. |
| Serial scheduler concurrency | Block the first operation and submit several records; at most one synthesis/playback operation is active and playback admission order follows scheduler FIFO. |
| Interrupt after start | Exact operation receives cancel; logical speaking ends immediately; physical busy remains until quiescence. |
| Both start/cancel lock orderings | Cancel-first prevents start; start-first publishes the matching handle and cancellation targets it. |
| Late `started` after interrupt | Old token cannot restore talking state, envelope, bubble or speaking. |
| Old `finished` after a newer utterance | Old operation reconciles only itself; new utterance remains unchanged. |
| Old min-end timer after a newer utterance | Captured stale token is ignored. |
| Duplicate finished/terminal | Exactly one terminal state and queue advance. |
| Queue advancement once | Advancement waits for safe backend completion and occurs once despite duplicate callbacks. |
| Normal min-end smoothing | Uncanceled speech does not finish visually before its deadline. |
| Cancel bypasses old min-end | Canceled Core ownership ends immediately; timer cannot delay next safe transition. |
| Voice-disabled timers | Token-bound timer, duplicate and stale-timer protections match voice path. |
| Cancellation before synthesis return | Late synthesis output is discarded. |
| Cancel request accepted without acknowledgment | Busy gate remains set and microphone does not start. |
| Unsupported/failed cancellation | No false stop/silence claim; defer listening until natural matching completion. |
| Recorder failure after quiescence | Old utterance stays canceled, queue remains cleared, listening stays false. |
| Windows winsound fallback | Purge return is not treated as operation-specific quiescence; natural call return is. |
| pyttsx3 fallback | Stop remains unsupported; matching `runAndWait()` completion releases the producer gate. |
| Popen cancellation | Terminate alone is insufficient; wait/reap is required; timeout retains unresolved handle. |
| Popen spawn/cancel race | Either cancellation prevents spawn or cancellation receives the exact published child handle. |
| Missing completion event | Operation and shutdown remain unresolved; no gate/resource release occurs. |
| Shutdown during operation | No graceful close until all tracked operations are terminal. |
| Sounddevice adapter (only after separate validation) | Callback cannot submit samples after quiescence ack; stream close and missing-callback cases remain honest; no silence assertion. |
| Validation record absent/mismatched | A capability flag or installed package without an exact approved adapter/version record cannot enable cancellation; fallback capability remains non-interruptible. |
| Application shutdown participant | ApplicationShutdownGate waits for Speaker and PermissionRuntime completion; Speaker cannot invoke QApplication.quit; unresolved Speaker keeps final quit pending. |

## 11. Explicit limitations and unsupported behavior

- No supported backend proves acoustic silence. Producer quiescence is the only guarantee in this plan.
- Windows `winsound` and `pyttsx3` do not offer a trusted operation-scoped stop through current Nox code; they remain non-interruptible fallbacks.
- Current macOS/Linux `subprocess.run` calls are not cancellable through a retained process handle. A future `Popen` adapter can confirm direct-child reaping, subject to descendant/device-buffer limits.
- `sounddevice` playback semantics remain unvalidated and optional. No platform advertises immediate barge-in until its selected backend passes adapter-specific tests.
- A hung non-interruptible call or missing terminal event can leave speech/shutdown unresolved indefinitely. Do not fake completion to restore UI availability.
- Synthesis cancellation is logical: Python synthesis threads are not forcibly killed. Their output must be discarded before playback admission.

## 12. Shadow decisions incorporated

1. Required guarantee is producer quiescence, not acoustic silence.
2. `sounddevice` stays optional and capability-gated; package presence and microphone use do not imply cancellation support.
3. Platform-specific interruption capability is acceptable and must be explicit.
4. Unsupported/unconfirmed cancellation defers microphone capture until the matching operation naturally finishes or producer quiescence is confirmed.

No implementation is authorized by this plan. Stop for Shadow's independent review before source or test changes.

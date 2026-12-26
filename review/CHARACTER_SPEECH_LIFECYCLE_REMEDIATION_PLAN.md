# Character Speech Lifecycle Remediation Plan

**Repository:** `D:\DEV\Nox`  
**Status:** Read-only plan; no implementation or test execution was performed.  
**Purpose:** Repair Core speech ownership and barge-in before Character Track A wires an INTERRUPTED presentation hook.

## 1. Finding and decision

The current barge-in bug is confirmed. `ListeningMixin.start_listening()` calls `Speaker.stop()` and clears queued speech, but does not invalidate the current utterance or clear its Core state (`noxapp/listening.py:47-76`). `Speaker.stop()` purges Windows `winsound` playback only and is otherwise a no-op; it cannot cancel synthesis (`noxapp/speech.py:139-148`). `Speaker.started` and `finished` carry no utterance identity (`speech.py:108-111`). The callbacks in `ConversationMixin` unconditionally write envelope, deadline, bubble, speaking and state (`noxapp/conversation.py:28-68`). A finished callback schedules `_speech_done()` after `min_end`, even if playback was interrupted (`conversation.py:59-68`).

Use a monotonically increasing utterance token, with separate logical ownership and physical playback status. Invalidating a token makes all later callbacks for that token inert. Physical playback cancellation is reported independently; unsupported or failed stop must not be described as successful. Barge-in can start recording only after the active backend confirms playback has stopped, or if no playback was admitted. If stop cannot be confirmed, keep a separate backend-busy condition, show a controlled status, and defer recording/new speech until that token’s physical completion is observed. Do not leave the UI’s logical `speaking` flag true merely to represent an uncancellable backend.

This plan does not define or wire `trigger_interrupt()`, ERROR hooks, animation state, preview names, render cadence or any permission/action dispatch change.

## 2. Proposed token and state ownership

### 2.1 Token allocation and propagation

Core owns a monotonic integer generation on the `Nox`/conversation object:

- Initialize `_speech_generation = 0` and `_active_speech_token = None` during `Nox.__init__`, before any greeting or timer can call `say()` (`noxapp/widget.py:64-68, 89-120, 300-303`).
- Each accepted `say()` increments `_speech_generation`, assigns that value as the new active token, and stores the pending utterance as a token-bound immutable record (text, wave flag, token). A rejected `say()` while another logical utterance owns the UI does not allocate a token.
- Pass the token to `Speaker.speak(text, token)` for voice-enabled speech. Both `Speaker.started` and `Speaker.finished` emit the token with their data.
- The voice-disabled path passes the same token explicitly to `_on_audio_started(token, None, duration)`, `_on_audio_finished(token)`, and its `QTimer.singleShot` closure. A timer must capture the token at scheduling time; it must never call a tokenless callback.
- `_on_audio_started`, `_on_audio_finished`, and `_speech_done` first check that the token is still the active token and in a permitted state. Stale or duplicate callbacks return without changing any Nox field.
- Interruption invalidates the token by clearing `_active_speech_token` (or moving the token to a terminal canceled state) before any asynchronous stop request. A future utterance receives a strictly greater generation, so token reuse is impossible during one process lifetime.

Use a small per-token lifecycle record/state enum rather than relying only on a growing set of every completed token. Keep the current active token plus backend-owned active/terminal tokens; reclaim terminal records once no callback/timer can reference them. If explicit terminal records are retained for exactly-once diagnostics, bound their retention and never reuse generations.

### 2.2 Logical and physical states

Recommended token states:

`CREATED → SYNTHESIZING → PLAYBACK_ADMITTED → PLAYING → FINISHED`

Cancellation may move any nonterminal logical token to `CANCELLED`. Physical backend status is tracked separately as `NOT_STARTED`, `STARTING`, `PLAYING`, `STOPPED`, `FINISHED`, `UNSUPPORTED`, or `STOP_FAILED` (names are proposals).

- Logical `speaking` means the token still owns speech presentation and is eligible to update `env`, mouth, bubble, state and completion. It becomes false immediately when that token is canceled or completes.
- A separate backend busy/status value means physical playback may still be active. `pump_say_queue()` and new speech admission must not overlap a token whose backend is unresolved or confirmed playing.
- `env` and `env_t0` are cleared immediately when logical ownership is invalidated. `min_end` is cleared/reset for that canceled token and is never consulted by its cancellation completion.
- A later backend-finished notification can resolve physical busy for its token, but cannot change UI state or finish a newer token.

This separation avoids a false talking/busy UI while also avoiding overlap or a false claim that uncancellable audio stopped. If Core chooses not to add a backend status field, it needs an equivalent explicit gate; `speaking` alone cannot safely represent both meanings.

## 3. Speaker cancellation and playback admission

### 3.1 Current behavior

`Speaker.speak()` starts an untracked daemon thread (`noxapp/speech.py:139-140`). `_run()` may synthesize before it emits `started`, emits `started` before calling `play_wav`, and emits `finished` at the end (`speech.py:164-194`). Current `stop()` has no token and no acknowledgment (`speech.py:142-148`). Windows `play_wav()` uses synchronous `winsound.PlaySound(path, SND_FILENAME)`; other platforms call `subprocess.run()` for `afplay`/`aplay` (`speech.py:97-105`). Consequently the GUI cannot determine if an utterance is still synthesizing, admitted to playback, or physically stopped.

### 3.2 Required synchronized boundary

Add a speaker-owned lock and per-token cancellation/admission record. The worker’s “begin physical playback” and Core’s cancellation request must have one serialized admission point:

1. After synthesis, the worker asks the backend to admit playback for token `T` while holding the speaker state lock. It must atomically verify `T` is not canceled and record playback admission before any backend start can be committed.
2. Cancellation for `T` takes the same lock. If it wins before playback admission, it marks `T` canceled; the worker discards the synthesized output, emits a token-tagged canceled/terminal event, and never invokes playback.
3. If playback admission wins first, cancellation requests backend stop for that admitted playback. The API returns a structured result (`stopped`, `not_started`, `unsupported`, `failed`, or equivalent) and never a bare success boolean that overstates physical behavior.
4. Do not hold the speaker state lock through a blocking whole-utterance playback call. The backend adapter must have a nonblocking/controllable start-stop pair or expose an atomic start admission primitive. If it cannot provide that, report the backend as not safely interruptible and do not claim immediate barge-in.

The critical requirement is eliminating the “worker checked not canceled, paused, cancellation returned, then worker starts playback” gap. A check followed by an unlocked backend start is insufficient. The implementation must define backend start admission as the synchronized boundary and include a barrier test that pauses exactly between synthesis and that boundary.

### 3.3 Platform behavior

- **Windows:** `winsound.SND_PURGE` is currently used by `Speaker.stop()`, but the current code has no proof that it cancels a worker that has not started playback or that a successful call means the specific utterance stopped. The new backend must distinguish pre-admission cancellation from admitted playback cancellation and return an explicit outcome. Prefer a nonblocking playback handle/operation identity if available; do not assume global purge proves one-token cancellation.
- **macOS/Linux:** current `afplay`/`aplay` `subprocess.run()` calls are synchronous and have no retained process handle. A cancellable backend would need a tracked process/handle with terminate/stop plus confirmed exit. If the platform adapter does not implement that safely in this milestone, return `unsupported` and apply the conservative behavior below.
- **Unsupported or unsuccessful stop:** cancellation still invalidates logical token ownership and clears its visual state. It returns a status saying physical stop is not confirmed. Do not start microphone capture while old output may still be audible, do not start overlapping new speech, and display a neutral status such as “Speech is still finishing; try listening again in a moment.” When the backend’s matching finish event arrives, release its physical busy state and permit a new listen/speech attempt. Do not call `trigger_interrupt()` or claim an interrupted presentation in this case unless Core explicitly defines that event to include an unconfirmed physical interruption.

Synthesis cancellation does not require forcibly killing a Python thread: invalidation makes its eventual result discardable before playback. Threads must remain bounded/observable or be otherwise prevented from launching playback after invalidation. Do not use unsafe thread termination.

## 4. Exact barge-in ordering

Refactor `start_listening()` into an explicit begin-listening flow. Validate the ordinary preconditions (`not listening/transcribing`, mic enabled and backend available) first (`noxapp/listening.py:47-55`). Then:

1. Snapshot the current active token. If none, proceed to recorder start normally.
2. Invalidate the active token on the GUI thread first. This is the logical ownership linearization point. Mark it canceled exactly once so all queued Qt callbacks and timers become stale immediately.
3. Clear `speaking`, `env`, `env_t0`, `min_end`, and token-bound pending speech state for that token. Preserve the last bubble only according to an explicit UI policy; old started callbacks must not replace it. Remove any delayed speech-completion ownership for the token; Qt timers need not be physically canceled if their callback is token-checked.
4. Clear `say_queue` exactly once for an accepted barge-in, matching existing behavior (`listening.py:56-58`). Do not discard a queue on a request rejected before cancellation is admitted.
5. Request speaker/backend cancellation for the token and receive a structured physical outcome. This request occurs after token invalidation, so racing `started`/`finished` callbacks cannot regain UI ownership.
6. If physical playback is confirmed stopped or was never admitted, call `recorder.start()`. On success, initialize listening fields and set `listening=True`, `listen_mode`, timestamps, activity, sleep and state (`listening.py:60-76`). Only after this success should any future UI interruption event be reported as a successful barge-in.
7. If cancellation is unsupported/failed, do not call `recorder.start()` while playback may continue. Leave `listening=False`, preserve cleared logical speaking/envelope state, keep backend busy for the canceled token, and report the controlled status. When its token-tagged physical finish arrives, the user can retry; do not silently auto-start a microphone later.
8. If recorder start raises after playback was stopped, keep `listening=False`, retain the already invalidated speech token, clear speech envelope/deadline, restore a stable non-talking state, and surface the existing mic-unavailable message. Do not restore the canceled utterance or replay cleared queued speech.

Whether queue clearing happens before or after the stop request must be fixed as above so it cannot accidentally clear messages queued by unrelated failure handling. All operations are GUI-thread serialized except speaker worker transitions protected by the speaker lock. No GUI state is written directly from the speaker worker; signals deliver tokenized events to the GUI thread.

## 5. Completion semantics

- `_speech_done(token)` completes only the currently active token and only once. First claim the terminal transition, then clear `speaking`/envelope/deadline for that token, restore state only if the current state still belongs to speech (and not a newer listening/interaction state), and permit queue pumping.
- A normal `finished(token)` may schedule the existing duration smoothing delay `max(0, min_end - now)`. The scheduled callback captures `token`; it can only complete that token. Preserve current non-canceled `min_end` behavior for voice and simulated speech unless tests show an independent defect.
- A canceled token never waits for `min_end`. Logical speech ownership and its envelope/deadline clear immediately at invalidation. Physical backend busy may last longer, but it is not represented as logical speaking and blocks only overlapping audio/new listening as above.
- Duplicate `finished` or duplicate timer callbacks are no-ops after the token’s terminal claim. Old callbacks must not clear a newer token, set its state to idle, change bubble, clear its envelope, or advance its queue.
- Queue advancement is owned by one GUI-thread completion path. It occurs exactly once for normal completion. Cancellation clears the existing queued utterances as today and does not pump the discarded queue. A future new queue can advance only after backend overlap is safe. Do not make both `finished` and `_speech_done` independently pump the queue.
- `Speaker.finished` after a failed synthesis/fallback path still has a token. If no `started` callback occurred, it must resolve the token without installing stale talking state; it may complete through an explicit no-audio/fallback outcome.

## 6. Ownership and likely files

| File | Core-owned methods likely to change | Responsibility |
|---|---|---|
| `noxapp/conversation.py` | `say`, `_on_audio_started`, `_on_audio_finished`, `_speech_done`, `pump_say_queue` | Allocate/validate utterance tokens; gate all callback writes; preserve normal `min_end`; make completion idempotent and queue advancement single-owner. |
| `noxapp/listening.py` | `start_listening` | Exact invalidation/queue-clear/stop/record ordering; fail-safe recorder and unsupported-stop behavior. |
| `noxapp/speech.py` | `Speaker.started/finished`, `speak`, `stop`, `_run`, playback backend helpers | Propagate tokens; synchronize cancel against playback admission; expose truthful physical stop outcome; discard canceled synthesized output. |
| `noxapp/widget.py` | initialization only, likely around speaker wiring and speech fields | Initialize generation/active/backend state before signals or queued greeting; adjust signal signatures/connections if needed. Avoid unrelated widget or presentation changes. |
| `tests/test_speech_lifecycle.py` (new) | Test-only fake speaker/backend, controlled event loop and barriers | Deterministic races and observable invariants. Extend another focused Core test file only if project layout requires. |

Do not modify `paint.py`, `art_v2.py`, `sprites.py`, `constants.py`, or `theme.py`. Do not edit Character-owned files. Do not wire ERROR or INTERRUPTED visuals. Do not change action/permission routing, commands, plugins, routines, chains, or legacy project opening.

## 7. Deterministic test plan

Use `threading.Event`, barriers and a fake backend with explicit hooks at synthesis-complete, playback-admission, playback-started and playback-finished. Every wait/join is bounded; tests release all barriers in `finally`. Tests must assert externally visible callback/state/backend outcomes rather than only private method calls.

1. **Voice-enabled interruption before synthesis completes:** pause synthesis, interrupt, then release it. Assert token is canceled; no playback admission/start occurs; no old started callback changes state/bubble/env; recorder may start after the backend confirms `not_started`.
2. **Interruption after playback admission/start:** pause at confirmed playback-started, interrupt, and assert backend stop result is checked. For a cancellable fake, verify stop acknowledgment precedes recorder start; for unsupported/failed fake, assert recorder does not start and visible status reports playback unconfirmed.
3. **Stale started callback after interruption:** enqueue/deliver old `started(token)` after invalidation and after listening begins; assert state remains listening, speech env/deadline remain clear, and bubble ownership is unchanged.
4. **Stale finished callback after a newer utterance begins:** complete/cancel token A, admit token B, then deliver `finished(A)`; assert B remains active, its env/state/bubble are intact, and its completion is not claimed.
5. **Stale completion timer after a newer utterance begins:** schedule A’s normal `min_end` timer, invalidate/complete A, start B, fire A’s captured timer; assert no state or B field changes.
6. **Duplicate completion:** deliver `finished(T)` and `_speech_done(T)` multiple times; assert one terminal transition and one queue-advance signal/effect.
7. **Queue advancement exactly once:** queue two items, complete first with duplicate signals/timer; assert second `say()` is invoked exactly once and a stale callback cannot consume the next item.
8. **Recorder-start failure:** fake `recorder.start()` raises after confirmed playback cancellation. Assert speech token stays canceled, `speaking=False`, `env=None`, deadline cleared, listening false, stable state/status, and queued old speech is not restored.
9. **Voice-disabled QTimer path:** capture the scheduled token and invoke start/finish timer callbacks out of order after cancellation/new utterance. Assert identical token guards and exactly-once completion.
10. **Cancellation before playback-admission race:** barrier worker immediately before synchronized admission; race cancellation both ways. If cancellation wins, no backend start; if admission wins, cancellation must receive backend result and follow its stop/unsupported behavior. No stale start can appear after a confirmed stop.
11. **Backend unsupported and unsuccessful outcomes:** verify the result is surfaced distinctly, no false “stopped” claim occurs, recorder/new speech admission stays blocked while physical activity is unresolved, and a matching terminal finish releases the gate once.
12. **Normal duration smoothing:** for non-canceled utterances, `finished` before `min_end` delays completion by the remaining duration; `finished` after deadline completes once. A canceled utterance bypasses that delay.
13. **Late callback after failed synthesis:** no started event followed by finished for token A cannot mutate a newer token B or leave `speaking=True` indefinitely.

No test uses arbitrary sleeps for ordering. A synthetic clock may be used for `min_end`; Qt timer callbacks should be captured/invoked explicitly or driven through a controlled event loop.

## 8. Acceptance criteria

The remediation is ready for Character Track A’s interruption hook only when tests demonstrate all of these invariants:

1. Every accepted utterance has one unique monotonically increasing token; voice and simulated paths propagate it to every asynchronous callback.
2. Once canceled/terminal, a token never regains logical ownership. A callback with a stale token cannot alter `speaking`, state, `env`, `env_t0`, `min_end`, bubble, or queue.
3. Barge-in makes logical `speaking` false and clears speech envelope/deadline immediately at the invalidation point, without waiting for original `min_end`.
4. Cancellation and physical playback admission have a synchronized boundary: cancellation that wins prevents playback start; playback admission that wins receives a truthful stop outcome.
5. If physical stop is unsupported or not confirmed, UI never claims audio stopped and microphone/new audio does not start while playback could still overlap. Once matching playback terminal status arrives, admission recovers once.
6. Recorder-start failure cannot resurrect the old utterance or create a talking state. It reports the microphone problem while preserving canceled-token state.
7. Normal duration smoothing still works for non-canceled speech, completion is idempotent, and queued speech advances exactly once.
8. Both voice-enabled threaded and voice-disabled timer-driven paths satisfy the same callback identity and terminal semantics.
9. No stale callback from token A changes token B or listening state, regardless of callback ordering.

## 9. Required review sequence and unresolved decisions

1. Core reviews and approves the token/API shape between `ConversationMixin` and `Speaker` before source edits.
2. Core chooses the physical-stop implementation per platform and confirms its acknowledgment semantics. Windows `SND_PURGE` and current macOS/Linux `subprocess.run()` do not yet establish per-utterance stop acknowledgment. If a backend cannot support reliable stop, keep the conservative “not confirmed, do not start listening yet” behavior.
3. Add deterministic lifecycle tests and land the Core fix before any visual interruption hook.
4. Run the complete existing unittest suite plus new speech tests; perform a manual audio check on supported platforms only after deterministic tests pass.
5. Independently review the implementation and test report. Only then may Character Track A’s presentation plan proceed to a separately approved phase.

The unresolved implementation choice is which playback backend/API provides a reliable token-scoped stop acknowledgment across Windows, macOS and Linux. No current code supplies that guarantee. Until resolved, the plan’s safe fallback is to report unconfirmed cancellation and defer microphone/new playback admission while the old physical token remains unresolved.

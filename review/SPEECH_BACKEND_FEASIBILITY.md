# Nox Speech Backend Feasibility

**Repository:** D:\DEV\Nox  
**Mode:** Read-only investigation. No playback experiment, package installation, source edit or test execution was performed.  
**Recommendation:** Adopt a unified operation-handle interface and staged platform support. Current paths do not provide reliable cross-platform per-utterance cancellation.

## 1. Scope and current behavior

Read the Core lifecycle plan and current speech, conversation, listening and widget files. Searched project dependency/use references for winsound, subprocess playback, pyttsx3, sounddevice, pygame and related audio modules.

Current flow:

- Nox connects Speaker.started and Speaker.finished to ConversationMixin callbacks in noxapp/widget.py:93-96.
- ConversationMixin.say() marks speaking, stores pending text, then calls Speaker.speak() or schedules the voice-disabled QTimer path (noxapp/conversation.py:28-45).
- Speaker.speak() creates a daemon thread per utterance (noxapp/speech.py:139-140). _run() synthesizes Piper WAV if available, otherwise emits estimated start and may run pyttsx3, then emits finished (speech.py:164-194).
- WAV playback dispatches to synchronous winsound.PlaySound on Windows, subprocess.run(["afplay", path]) on macOS, or subprocess.run(["aplay", "-q", path]) elsewhere (speech.py:97-105).
- Speaker.stop() only attempts winsound.PlaySound(None, SND_PURGE) on Windows; elsewhere it returns without action (speech.py:142-148). It has no token/operation argument or result.
- Piper synthesis failure can fall through to pyttsx3; otherwise the worker emits an estimated start and finishes without audio (speech.py:164-194). _pyttsx3() owns a local engine and exposes no stop handle (speech.py:196-212).
- ListeningMixin.start_listening() checks microphone availability before barging in, then calls stop and clears queued speech, but does not wait for playback-stop acknowledgment (noxapp/listening.py:47-76).
- This host is Python 3.12.10, PyQt 6.12.1 / Qt 6.12.0, Windows 11 build 10.0.26300. Module discovery found piper, pyttsx3, sounddevice, pygame and numpy; simpleaudio, pyaudio and soundfile were absent. This describes this environment only, not app dependency guarantees. No root requirements manifest was found. sounddevice is an optional microphone dependency in voice_in.py and wake.py; pygame is not used by speech.

“Producer quiescent” below means the playback API/process cannot submit more output. It does not prove acoustic silence: device buffers, mixer latency and room sound may remain.

## 2. Platform comparison

| Platform/path | Per-utterance stop today? | Trustworthy acknowledgment today? | Start/cancel race | Completion observation | Stop failure and overlap | Dependency |
|---|---|---|---|---|---|---|
| Windows, winsound WAV | No operation handle. SND_PURGE is invoked without utterance identity. | No. Return is not tied to a token or proof of silence. | Worker emits started before PlaySound. Purge can occur before the worker starts PlaySound, then stale playback begins. No shared admission lock/handle. | PlaySound is synchronous, so worker return follows call return; finished then emits. This is not a separate token-specific playback status. | Current code continues recording without stop confirmation. It may affect broad winsound playback. | Standard library; Windows only. |
| Windows, hypothetical Popen | Only if an external player executable is selected; none is specified or verified in the project. | wait can confirm child process exit, not silence in the device buffer. | Serialize process creation and handle publication under operation lock. Cancellation wins first and prevents spawn; spawn wins first and publishes handle before cancel can terminate it. | Retain Popen and wait/reap. | Terminate then wait; optionally kill then wait. If not reaped, keep unresolved. Producer overlap can be prevented after reaping, acoustic overlap cannot be proven absent. | Standard library plus undeclared external player. |
| macOS, current afplay | Can be tracked after converting run to Popen; current run has no stop handle. | Current implementation has none. Popen wait confirms process exit, not physical silence. | Lock across short process creation/handle publication, not playback wait. | Current run returns at process exit; Popen worker can wait/reap. | Terminate, wait, optionally kill/wait. Timeout or failed reap leaves gate unresolved. | Standard library plus system afplay, assumed by current code but not guaranteed. |
| Linux, current aplay | Can be tracked after converting run to Popen; current run has no stop handle. | Current implementation has none. Popen wait confirms process exit, not ALSA/device buffer silence. | Same Popen publication synchronization as macOS. | Current run returns at child exit; Popen worker can wait/reap. | Terminate, wait, optionally kill/wait. Unreaped child stays busy/unresolved. | Standard library plus system aplay, assumed by current code but not guaranteed. |
| pyttsx3 fallback, all platforms | Not through current Speaker API. Engine is local to _pyttsx3(). | No token or stop result reaches Core. | Engine may be speaking while interruption has no handle. | runAndWait returns, then Speaker.finished emits. | Current stop cannot stop it. Mark unsupported until adapted or routed to an approved audio backend. | Optional pyttsx3, present here only. |
| sounddevice/PortAudio candidate | Potentially, with an operation-specific stream/callback and cancellation state. | Could acknowledge stream/callback cessation at software level after stop/abort and close; not acoustic silence. Verify thread-safety and API-version semantics before relying on it. | Stream state/cancel flag and playback admission need one operation boundary. No check-then-start gap. | Callback/stream-finished plus explicit close/stop; missing callback remains unresolved. | Prevents more application samples and overlapping producers; hardware buffers may remain. Unknown status never releases gate. | Installed here and already used as optional microphone dependency, not guaranteed where voice input is absent. |
| pygame mixer candidate | Channel objects may scope software play/stop; not used by current speech. | Channel stopped/busy is software state, not physical silence. | A channel lock can bind token, but global mixer lifecycle adds another owner. | Mixer channel state or callback, subject to tests. | Can serialize app producers; audio buffers may remain. | Installed here, not a project dependency guarantee. Not recommended implicitly. |

No current backend can honestly return “physical silence confirmed.” A process/API completion only establishes producer state, not acoustic silence.

## 3. Tracked subprocess feasibility

The current macOS/Linux synchronous calls can use Popen with argument lists and shell=False, retaining each child handle. Cancellation sends terminate, waits/reaps, and may escalate to kill followed by wait. Do not release output-busy on the signal request alone. If wait times out, retain unresolved state.

The process-start race is manageable: under a short operation lock, check cancellation, create the child and publish the handle. If cancel wins first, no process starts; if spawn wins, cancel sees the published handle. Do not hold the lock through process wait.

This gives per-utterance process ownership and prevents overlapping child processes after reap. It does not prove acoustic silence, and a selected binary may spawn descendants. If so, process-group/job ownership must be designed or the limitation documented. Windows Popen has no playback engine in the project; do not assume ffplay or another external player exists.

## 4. Recommended abstraction and API

Use one backend abstraction around each playback operation, not platform conditionals in ConversationMixin.

Conceptual API:

- Speaker.speak(text: str, utterance_token: int) -> SpeechOperationId
- Speaker.request_stop(operation_id: SpeechOperationId) -> StopRequestResult
- Signals: playback_started(token, operation_id, envelope, duration); operation_changed(token, operation_id, state, backend_code); playback_finished(token, operation_id, terminal_result).

Core creates the monotonic utterance token. Speaker creates a separate monotonically increasing operation ID and maps exactly one operation ID to one Core token. Every start, stop-result and finish event carries both. Speaker validates the mapping; Core independently rejects stale tokens.

request_stop() is nonblocking. Its return says only whether the request was accepted for processing. A later event reports producer quiescent, unsupported, failed or unresolved. Never make a GUI-thread call wait synchronously for process/device termination.

Backend lifecycle controls start, stop, wait-for-quiescence and close. It exposes an opaque operation handle, not UI callbacks or handler references. Completion is emitted exactly once per operation. The operation handle remains owned until matching terminal status and worker reaping.

A sounddevice adapter is a candidate for decoded PCM/WAV output across platforms, with one serial operation owner and stream callback state tied to operation ID. This is not proven by package presence: sounddevice is optional, and hardware stop remains producer-quiescence, not silence. Popen is a reasonable no-new-Python-dependency adapter for afplay/aplay.

## 5. Cancellation and acknowledgment state machine

Operation lifecycle:
CREATED -> SYNTHESIZING -> READY -> START_ADMITTED -> PRODUCER_ACTIVE -> PRODUCER_QUIESCENT -> FINISHED.

Cancellation in CREATED/SYNTHESIZING/READY marks the token canceled before playback admission. Eventual synthesized output is discarded; one terminal result is emitted and playback is never called.

Cancellation after START_ADMITTED targets the exact backend operation. Results are:
- STOP_REQUEST_ACCEPTED: request accepted only; remain busy.
- PRODUCER_QUIESCENT: backend callback/child can no longer submit output.
- STOP_UNSUPPORTED: no safe per-operation stop.
- STOP_FAILED: request failed or process/stream did not confirm quiescence.
- UNRESOLVED: terminal acknowledgment did not arrive; retain busy state/resources.

Only PRODUCER_QUIESCENT or matching natural FINISHED releases the application output-busy gate. Timed estimates never convert unsupported/failed/unresolved to success.

Playback admission and cancellation share one synchronization boundary. If cancellation linearizes first, start is prevented. If start admission wins, cancellation targets the published handle and the gate remains busy until producer quiescence. For Popen, lock only around process creation and handle publication. For callback audio, state synchronization must work with callback-thread access and must not be held across blocking stream wait.

## 6. Failure and recovery

- Synthesis still running at cancellation: invalidate Core token immediately. When synthesis returns, discard output before playback. Do not kill arbitrary Python threads.
- Stop request accepted but no terminal event: keep unresolved/busy, prohibit another output operation and microphone capture where overlap/echo may occur, and show a controlled “speech stop could not be confirmed” status.
- Popen terminate failure: retain handle; apply reviewed kill escalation and wait. If not reaped, stay unresolved.
- winsound purge returns: record only that the API call returned. Do not label it acoustic silence or token-specific STOPPED absent adapter evidence.
- sounddevice stream failure: retain busy until API proves stream stopped/closed; a lost callback does not release the gate.
- pyttsx3 without a stop handle: unsupported; track until matching runAndWait completion.
- Shutdown: stop new operations, request stop if supported, and wait for worker/backend terminal state. If completion is missing, remain draining; no timeout closes the backend or frees the gate.
- Core logical state: invalidate token immediately and clear speaking/envelope/deadline. A distinct backend-busy state prevents overlap.

## 7. Required deterministic tests

Use fake backend handles, barriers/events, synthetic min_end clock and bounded joins. No arbitrary sleeps or real playback.

1. Cancel before synthesis completes; release synthesis and prove no playback admission/start and one terminal result.
2. Cancel after playback admission; prove exact handle receives stop and busy remains until quiescence event.
3. Force both start/cancel lock orderings; cancellation-first prevents start, start-first targets the published handle.
4. Deliver stale started after cancellation and after a later token/listening state; no Core field changes.
5. Deliver stale finished from operation A after B begins; B remains intact.
6. Fire A’s captured min_end timer after B begins; B is unchanged.
7. Deliver duplicate terminal events; one completion and one queue advance.
8. No-audio/failed synthesis followed by finish cannot leave Core busy or alter a newer token.
9. Popen fake process: terminate alone does not release gate; reap does. Test timeout/kill escalation and unresolved case.
10. Popen spawn/publication barrier race proves cancellation prevents spawn or receives exact handle.
11. winsound mock proves purge return is not labeled acoustic silence/token-specific stop.
12. sounddevice fake stream proves cancellation prevents later sample submission and completion waits for stream stop/close acknowledgment; explicitly assert silence is unverified.
13. Unsupported/failed backend reports honestly, prevents overlapping output/listening, then matching finish releases gate once.
14. pyttsx3 fake fallback reports unsupported and remains tracked to matching completion.
15. Shutdown remains draining while operation is active; missing completion stays unresolved.
16. Voice-disabled QTimer callbacks carry Core token and stale/duplicate callbacks cannot complete newer utterances.
17. Recorder-start failure after confirmed producer quiescence leaves speech canceled/listening false and old queue discarded.
18. Normal uncanceled min_end smoothing remains; canceled token does not wait for min_end.
19. Duplicate callback/timer ordering advances the queue once only, after overlap is safe.

## 8. Staged recommendation

A reliable physical-silence guarantee is not feasible from the current code and libraries. Producer-quiescence tracking is feasible, but not with every current backend.

1. First add Core utterance tokens and stale-callback protection. Keep backend status truthful; unsupported stop must not free the backend gate.
2. Evaluate sounddevice/PortAudio as the cross-platform operation-scoped PCM/WAV adapter. It is installed here and supports the optional microphone path, but may be absent where microphone dependencies are not installed. Pin and verify callback/abort semantics; define acknowledgment as producer quiescence.
3. Add tracked Popen for macOS/Linux afplay/aplay. This adds no Python package but retains binary availability and device-buffer limitations.
4. Keep Windows winsound as non-interruptible fallback or defer barge-in on that backend. If Windows must have equal barge-in, approve and test an operation-handle backend such as sounddevice or a native waveOut implementation.
5. Keep pyttsx3 fallback non-interruptible until it is converted to audio routed through an approved backend or has a tested operation-specific cancellation handle.

Capability/status must be visible because barge-in availability may vary by active backend. If product requires equal immediate barge-in on all three platforms, a backend/dependency decision must precede implementation.

## 9. Unresolved decisions

1. Is the required guarantee producer quiescence, or does product require acoustic silence? Existing APIs cannot prove acoustic silence.
2. May sounddevice become a required playback dependency, or remain a capability-gated adapter?
3. Is platform-specific barge-in acceptable, or must Windows/macOS/Linux meet one operation-level guarantee before enabling?
4. Is it acceptable to defer listening when cancellation is unsupported/unconfirmed, with a clear retry status?

Until resolved, no implementation should label a successful stop call as proof of physical silence or release the busy gate on estimated duration.


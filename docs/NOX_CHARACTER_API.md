# Nox Character API 1.1

## Purpose and boundary

The character package owns presentation: animation selection, expressions, transitions, and drawing. Nox owns conversation, speech, listening, permissions, PC actions, and application lifecycle. A character receives no Nox window object, command parser, memory store, automation helper, or permission engine.

The current implementation remains the production fallback: `Nox.paintEvent()` from `PaintMixin` paints the bubble and sprite using `Sprites`, which rasterizes the project’s generated SVG layers through QtSvg. This API is a preparation boundary; current painting is not switched over.

## Runtime API

Import `Character`, `CharacterEvent`, `AnimationPriority`, and `CHARACTER_API_VERSION` from `noxapp.character_api`.

```python
class MyCharacter(Character):
    api_version = "1.1"

    def attach(self, host, viewport_size): ...
    def play(self, event: CharacterEvent) -> bool: ...
    def set_expression(self, name: str, transition_ms: int = 160) -> bool: ...
    def set_state(self, name: str) -> bool: ...
    def tick(self, monotonic_seconds: float) -> None: ...
    def paint(self, painter, viewport, monotonic_seconds: float) -> None: ...
    def shutdown(self) -> None: ...

    # API 1.1 additive extensions; older implementations inherit safe defaults.
    def cancel(self, name=None, priority=None, transition_ms=None) -> bool: ...
    def set_speech_level(self, level: float | None) -> None: ...
    def capabilities(self) -> frozenset[str]: ...
```

`host` only exposes `request_repaint()`, `schedule_callback(delay_ms, callback)`, and `cancel_callback(handle)`. Painter and viewport are Qt objects supplied by the future adapter; the character must not keep or destroy them.

### Events, priority, transitions

`CharacterEvent` contains `name`, `priority=STATE`, `transition_ms=160`, `loop=None`, `one_shot=False`, and `callback=None`. API 1.1 adds `on_end=None` after the existing fields, preserving API 1.0 positional field order. Priorities are `IDLE=0 < STATE=10 < EXPRESSION=20 < USER_EVENT=30 < SYSTEM_EVENT=40`. A character should not replace a higher-priority active one-shot with a lower-priority event. A same-or-higher priority event may interrupt. `loop=None` means package-defined default.

The API 1.0 `callback` field remains `Callable[[str], None]`; the string is the accepted event's name. It is called exactly once for `COMPLETED` or `INTERRUPTED`, and receives no reason argument. API 1.1 `on_end` is `Callable[[CompletionReason], None]` and is called exactly once for every ending. Completion reasons are `COMPLETED=0`, `INTERRUPTED=1`, `CANCELLED=2`, `SHUTDOWN=3`. If both callbacks apply, `callback(event.name)` runs before `on_end(reason)`. Thus cancellation and shutdown call `on_end` only. Zero-argument callbacks are not the supported API signature; implementations must not infer callback arity at runtime.

These are runtime contract requirements; the current Nox API module only defines types and abstract methods, and no production character adapter or callback dispatcher implements them yet. The concrete character implementation owns event-ending detection, reason selection, per-event exactly-once state, and FIFO notification queueing because it owns animation state. It marks an event ended before queueing notifications. A callback generated during delivery is appended to the same FIFO queue; the outermost drain delivers queued items synchronously before its public call returns. The implementation calls `callback(event.name)` before `on_end(reason)`, catches each callback exception independently, logs it through Python's logging system, and continues the queue.

The future Nox host adapter owns GUI-thread enforcement: it must call character methods on the GUI thread and implement `schedule_callback()` so scheduled work is delivered there. The interface does not marshal or verify threads by itself. Natural completion is reported at the end of the `tick()` that reaches the event's end, after event state is final. Rejected or unsupported `play()` calls produce no callbacks.

The host must call `shutdown()` on the GUI thread. A concrete character marks itself closed, stops accepting events, ends active events with `SHUTDOWN`, drains notifications, and releases its resources before returning. If shutdown is called reentrantly during callback delivery, it must drain the shared queue before the nested shutdown call returns; already-running callback code may finish its current stack, but no new callback invocation may begin after shutdown returns. The adapter cancels host-scheduled callbacks and invalidates their handles during shutdown. Repeated shutdown is a no-op after the first completed shutdown. These guarantees still require an implementation and adapter tests.

Canonical names are lowercase ASCII, dot-separated only when namespacing is useful: `idle`, `listening`, `thinking`, `talking`, `happy`, `confused`, `wave`, `celebration`, `sleep`. Packages may document additional names. Names are events/states, not Nox intelligence instructions.

`set_state()` represents persistent semantic state. `play()` represents a transient or explicitly requested animation. Packages own their internal state and transition blending; Nox owns the semantic input and calls `tick()` / `paint()` from its UI event loop.

### Lifecycle and performance

- `attach()` is called once after construction. Do not start unbounded threads or timers.
- `tick()` and `paint()` run on the GUI thread, must return quickly, and must not perform I/O, network calls, model inference, or PC automation.
- Cache decoded assets and use bounded memory. Avoid per-frame allocation where practical; target smooth 60 Hz rendering on a typical integrated GPU/CPU and degrade gracefully.
- Callbacks must be delivered on the GUI thread by the host adapter and at most once. Cancel package-owned scheduled callbacks at `shutdown()`.
- `shutdown()` is idempotent. Release owned Qt objects, file handles, timers, and caches. Never quit the application from this method.

## API 1.1 extensions

`CompletionReason` is an `IntEnum` with the values above. `cancel(name=None, priority=None, transition_ms=None)` requests release of the active event and returns whether it was accepted. A refused request changes nothing. `priority=None` is a cooperative ownership convention, not caller identity verification. `transition_ms=None` uses the active event's transition; zero requests an immediate cut. `set_speech_level(level)` accepts a finite normalized scalar from 0 to 1, or `None` to signal no speech level. It conveys no audio data. `capabilities()` returns a `frozenset` of implemented feature IDs. Initial standard IDs are `event.cancel`, `event.on_end`, and `speech.level`; a character may report `state.<name>` for supported states. IDs are append-only; unknown IDs are ignored. Package-private IDs start with `x.`. The base defaults return `False`, do nothing, and return an empty `frozenset`, respectively.

API 1.1 does not include theme/accessory or motion-budget APIs; those remain future proposals and must not be advertised as standard capabilities.

## API versioning

Manifest `api_version` is `major.minor`. API 1.1 is additive and keeps API 1.0 package implementations usable on a 1.1 host: the new event field is appended, and new base methods have safe defaults. An API 1.0 host does not support API 1.1 features and must not call them merely because a package has major version 1. `CharacterEvent.callback` keeps its one-string API 1.0 contract.

API version components must be 1–6 ASCII decimal digits. The package validator reports malformed or oversized `api_version` metadata as `api_version_invalid` without converting unbounded numeric input. The manifest is the authoritative package declaration. A concrete class should declare `api_version` explicitly for diagnostics; the inherited base-class value is not evidence that an older implementation supports API 1.1.

The validator's `compatible` field means same-major preflight compatibility only. `minor_compatible` is true when the package minor is no newer than the host minor under the backward-compatible minor policy. Neither field proves individual runtime features. Future activation must require a valid static preflight, `minor_compatible=True`, and runtime capability checks for every optional API feature the host will call. Host adapters must not treat `compatible=True` alone as activation approval or activate a package whose manifest minor is newer than the host contract unless an independently verified fallback path exists.

## Error handling

Return `False` for a missing animation or expression. Raise an exception only for package-internal faults; the future adapter must catch and report it, disable the faulty package instance, and keep the legacy character available. Do not swallow failures silently or call application actions as recovery.


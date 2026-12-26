# Animation reference — Nox Prime 0.3 (API-conformance release; animation set identical to 0.2)

Names are lowercase ASCII (case-insensitive on input). Anything unlisted returns `False`, never raises.

## Persistent states — `set_state(name)`
| name | enter | loops | what you see |
|---|---|---|---|
| `idle` | 180 ms | ambient | breathing, hover, tail/ribbon sway, gaze drift, blinks (some double), ear flicks, twinkling stars |
| `listening` | 140 ms | ambient | ears perk, brighter eyes, sound-wave arcs at the headphones |
| `thinking` | 200 ms | ambient | narrowed eyes, gaze up/aside, floating holo panels, right hand swung in front |
| `talking` | 120 ms | speech | mouth follows `set_speech_level` (or the procedural fallback) |
| `happy` | 140 ms | ambient | ^ ^ eyes, open smile, ears up, small bounce, extra sparkle |
| `confused` | 200 ms | ambient | asymmetric ears, wavy mouth, head tilt, wandering gaze, floating "?" |
| `sleep` | 700 ms | ambient | yawn → eyes close → ears droop; slow deep breathing; rising "z"s; blinks/gaze/ear flicks off |
Leaving `sleep` plays a **650 ms wake-up** (flutter, eyes open ≥ 250 ms to 95 %, stretch, ears perk). `wave`, `celebration` → `False` until M3.

## Expressions — `set_expression(name, transition_ms=160)`
`neutral content happy sleepy surprised sad angry confused wink`; `auto` releases the override. An expression **replaces the face group**
(eyes, lids, mouth shape, blush) and **adds offsets** to ears/tilt/gaze; the state keeps its pose, effects and ambient life. While `talking`,
speech still owns mouth-open.

## Events — `play(CharacterEvent)`
| name | duration | loops by default | normal priority | class |
|---|---|---|---|---|
| `blink` | 0.18 s | no | IDLE | nominal |
| `ear_flick`, `.left`, `.right` | 0.38 s | no | IDLE | nominal |
| `startle` | 0.80 s | no | USER_EVENT | hop (≤ 9 units, inside the nominal box) |
| `happy` | 1.60 s | no | USER_EVENT | nominal |
| `confused` | 1.40 s | no | USER_EVENT | nominal |
| `idle` | — | — | — | **release request** (package convention, not an official 1.0 name; capability `x.release_via_idle`): shares `cancel()`'s path but returns `True` when nothing is active; never starts an event, so it has no callbacks. See API_NOTES §1.1 |

`loop=True` (or `one_shot=False` with `loop=None`) repeats until cancelled/interrupted.

## Cancel — `cancel(name=None, priority=None, transition_ms=None)`
`True` iff the active event matched and was authorised; else `False` (a refused call changes nothing, including a fading event). Fades out over `transition_ms` (default: the event's own); `0` = hard cut and, when nothing is active, also drops a fading event. Callbacks are delivered before `cancel()` returns (API_NOTES §1.3); `on_complete` for `CANCELLED` is open decision D1. `priority=None` = ownership convention, not identity verification.

## Priority, interruption, callbacks
`IDLE < STATE < EXPRESSION < USER_EVENT < SYSTEM_EVENT`. Lower priority than the active event → rejected `False`. Same/higher → accepted; old event
cross-fades out; reports once (`INTERRUPTED`). `set_state` never shortens an event `>= STATE`; `IDLE` events yield. Natural end → `COMPLETED`;
`shutdown()` → `SHUTDOWN`. `on_complete()` keeps its 1.0 behaviour for completed/interrupted endings (no args, once); `on_end(reason)` follows it. Delivery rules: API_NOTES §1.3 (CB-1…CB-11).

## Speech — `set_speech_level(level | None)`
0..1, ≈60 Hz, GUI thread. Dead-zone 0.04, √ curve, attack 40 ms / release 90 ms; stale > 250 ms → closes; `None`/no input → deterministic procedural flap.

## Capabilities
`event.cancel, event.on_end, speech.level, state.idle, state.listening, state.thinking, state.talking, state.happy, state.confused, state.sleep, x.release_via_idle`

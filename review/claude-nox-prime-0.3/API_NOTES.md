# Nox Character API — approved contract (1.1), amendments A–H, conformance revision

**Revision: API-conformance pass after the Milestone 2 review.** Supersedes the previous `API_NOTES.md`.
Companion documents: `API_CONFORMANCE_CHECKLIST.md` (every symbol/signature/field/callback/priority/compat requirement, with IDs and tests)
and `CONFORMANCE_REPORT.md` (what was corrected, what is still assumed, which tests need the official API).

Nothing here modifies the official Nox API implementation. The **official API owner must verify and implement** the contract.
Nox Prime implements against this document; the harness module `noxapp/character_api.py` is a **mock**, not the official module, so every
"verified" below names what it was verified *against*. Evidence labels used throughout:

| Label | Meaning |
|---|---|
| **[1.0 doc]** | stated in the official 1.0 documents (`NOX_CHARACTER_API.md`, `CHARACTER_PACKAGE_SPEC.md`, `CHARACTER_INTEGRATION_GUIDE.md`) |
| **[1.1 approved]** | approved at the API-proposal review (with amendments A–H) — not yet implemented by the official owner |
| **[package convention]** | behaviour Nox Prime chose; not in any official document |
| **[ASSUMED]** | needed by the package but defined by no document |
| **[OPEN]** | an explicit decision for the API owner |

Package versions: `nox-prime-0.1` (M1, `api_version "1.0"`) and `nox-prime-0.2` (M2, `"1.1"`) are **frozen, byte-identical** to their deliveries
(SHA-256 in `releases/CHECKSUMS.sha256`). `nox-prime-0.3` is the conformance release: M2 behaviour, **no new animation or visuals** (rendered
pixel-identical to 0.2), plus the corrections listed in `CONFORMANCE_REPORT.md`.

---------------------------------------------------------------------------------------------------------------------

## 0. Approval record (unchanged)
Approved for 1.1: event cancellation; `CompletionReason` + optional `on_end`; normalised speech level; persistent states vs transient events; layered
model; logical 200×210 space; high-DPI; optional theme/accessory extension points; runtime capability discovery.
Amendments: A (preserve `on_complete` exactly) §1.3 · B (`priority=None` is a convention) §1.2 · C (urgent host transitions) §1.4 ·
D (`motion_bounds` names the class) §7.1 · E (standard capability IDs) §5 · F (T0 default, T1/T2 experimental) §7.2 · G (single module) §8.1 ·
H (themes/accessories extension points only) §6.

---------------------------------------------------------------------------------------------------------------------

## 1. Cancellation, release and completion callbacks

### 1.1 `cancel()` and the `play("idle")` release request — two different calls with two return contracts
```python
def cancel(self, name=None, priority=None, transition_ms=None) -> bool          # [1.1 approved]
```
Targets the **active** event; `name` given → must match. Works on looping and one-shot events. The event keeps being evaluated while its weight eases
1→0 over `transition_ms` (default: the event's own `transition_ms`); `0` = hard cut. At most one event fades; a newer one supersedes it.

**`play(CharacterEvent("idle", priority, transition_ms))` is a *release request*, not an alias of `cancel()`.** [package convention — "idle" is a
canonical *state* name in the 1.0 docs; using it as a release event was introduced by Nox Prime 0.1 and is **not** an official 1.0 behaviour. The
official 1.0 behaviour for an event name a package does not support is `play()` → `False`.] Nox Prime advertises it as `x.release_via_idle`.
It shares `cancel()`'s code path and differs only in what it *returns* when there is nothing to cancel:

| Situation | `cancel(None, p, ms)` | `play("idle", p, ms)` |
|---|---|---|
| nothing active | `False` | **`True`** — request satisfied, the character is already idle |
| active event matched and authorised (`p ≥ event.priority`) | `True` | `True` |
| refused: `p < event.priority` | `False`, nothing changes | `False`, nothing changes |
| `name` given and differs | `False` | n/a (a release request has no name) |
| `ms == 0`, nothing active, a fading event exists | `False`, **fading event dropped** | `True`, **fading event dropped** |
| `ms == 0`, refused (priority/name) | `False`, **fading event untouched** | `False`, **fading event untouched** |

Effects are identical when both succeed: same fade, same callbacks (reason `CANCELLED`). The "idle" request is never itself an event: it starts nothing,
so **its own `on_complete`/`on_end` are never called**. Hosts that know `event.cancel` is advertised should use `cancel()`; `play("idle")` exists for
hosts that only speak 1.0.

### 1.2 Amendment B — `priority=None` is an ownership convention
`priority=None` means "act with the target event's own priority", so whoever started an event can always end it. The character **cannot verify the
caller**: any in-process caller may pass `SYSTEM_EVENT` and cancel anything. Real access control is the host adapter's job. An explicit priority
below the active event's is refused (`False`).

### 1.3 Completion callbacks — the single delivery contract
Terms. *Ending*: an event stops being the **active** event (and, if a clip, begins fading or finishes). *Public call*: `play`, `cancel`, `set_state`,
`shutdown`, `tick`. *Outermost call*: a public call not made from inside a callback.

| ID | Rule |
|---|---|
| **CB-1** | An ending is **queued at the instant it happens**, inside the public call that causes it; the character's own state is already final for that call (CB-4). |
| **CB-2** | The queue is flushed **synchronously, on the caller's thread (the GUI thread), before the outermost public call returns**. There is no deferral to a later tick or timer. (`cancel()` → callbacks have run when it returns; `play()` that interrupts → the interrupted event's callbacks have run when it returns; a natural end → delivered at the **end of the `tick()` whose timestamp reached `t0 + duration`**.) |
| **CB-3** | **Order:** FIFO by ending time. For one event: `on_complete()` first (if policy fires it, CB-11), then `on_end(reason)`. |
| **CB-4** | **State is final before any callback runs.** Inside a callback `ch.cancel()`/`play()` observe the post-change character (e.g. after a cancel there is no active event and the fade is installed; after an interrupting `play()` the new event is already active). |
| **CB-5** | **Re-entrancy:** callbacks may call `play`, `cancel`, `set_state`, `set_expression`, `set_speech_level`, `capabilities`, `shutdown`. Such nested calls **execute immediately and return their normal values** (never deferred). Endings they cause are **appended to the same queue** and delivered, FIFO, by the outer flush **before the outermost call returns**; a nested call never starts a second flush. `shutdown()` from a callback is allowed: everything already queued, plus its own `SHUTDOWN` reports, is still delivered. `tick`/`paint`/`attach` from a callback are **undefined** (the host owns them). |
| **CB-6** | Each callback is delivered **at most once** per event (references are cleared when queued); repeated `cancel()`/`shutdown()` never re-deliver. |
| **CB-7** | **Exceptions** are logged (`logging`, logger `nox.character`, ERROR) and contained. A raising `on_complete` does not stop its `on_end`; a raising callback does not stop later callbacks or the calling method. |
| **CB-8** | **No callbacks** for: a `play()` that returns `False` (unknown or priority-rejected), a `play("idle")` release request, states, expressions, internal yawn/wake sequences. |
| **CB-9** | After `shutdown()` nothing new is delivered (there is nothing left to end). Anything queued before it **is** delivered (CB-5). |
| **CB-10** | `on_complete` takes **no arguments**; `on_end` takes exactly one `CompletionReason`. |
| **CB-11** | Which endings call `on_complete` is decision **D1** (§1.5). `on_end` is called for **every** ending. |

`t0` is the timestamp of the first `tick()` after the `play()` that started the event.

**What was ambiguous before and is now fixed:** the previous revision said both "queued and flushed after the current call" (§1.3) and "delivered
before `cancel()` returns" (§1.4). The binding wording is CB-1…CB-5: queued at the cause, flushed before the outermost call returns, nested endings
appended and delivered by the outer flush.

### 1.3.1 Completion reasons and what is unchanged vs new
```python
class CompletionReason(IntEnum): COMPLETED = 0; INTERRUPTED = 1; CANCELLED = 2; SHUTDOWN = 3     # [1.1 approved]
CharacterEvent.on_end: Optional[Callable[[CompletionReason], None]]                              # [1.1 approved], additive
```
| Ending | Delivered when | `on_complete()` | `on_end(reason)` | Status of `on_complete` for this ending |
|---|---|---|---|---|
| natural end | end of the completing `tick()` | called | `COMPLETED` | **UNCHANGED 1.0** [1.0 doc: "complete … report completion once"] |
| replaced by a same/higher-priority `play()` | inside that `play()` | called | `INTERRUPTED` | **UNCHANGED 1.0** [1.0 doc: "or be interrupted"] |
| `IDLE`-priority event yields to `set_state` | inside that `set_state()` | called | `INTERRUPTED` | **UNCHANGED 1.0** (an interruption) |
| `cancel()` accepted | inside `cancel()` (not after the fade) | **[OPEN] D1** | `CANCELLED` | **NEW 1.1** — `cancel()` does not exist in 1.0 |
| `shutdown()` with an active event | inside `shutdown()` | **[OPEN] D1** | `SHUTDOWN` | **NOT DEFINED by 1.0**; Nox Prime 0.1/0.2 happened to call it |

Amendment A holds in full for the three unchanged rows: no arguments, once, same timing, GUI thread, same contain-exceptions behaviour. A 1.0 host
that supplies no `on_end` sees no difference.

### 1.4 Amendment C — urgent host transitions
```python
character.cancel(None, AnimationPriority.SYSTEM_EVENT, 0)   # SYSTEM authority outranks every event; 0 ms = hard cut
character.set_state("listening")                            # nothing is left to defer it
```
Both calls are synchronous and ordered. Guarantees: the event layer contributes **nothing** from the next frame (active event gone, any fading event
dropped); the cancelled event's callbacks have been delivered when `cancel()` returned (CB-2). `cancel(None, SYSTEM_EVENT, 0)` with nothing active also
drops a fading event (returns `False`). Not skippable: leaving `sleep` always plays the wake-up (§3.4), so an urgent `listening` after sleep needs
≈ 260 ms before the eyes look open. Without cancelling first `set_state` is still safe and never shortens an event `>= STATE` (§3.3).

### 1.5 [OPEN] Decision D1 — does `on_complete()` fire for `CANCELLED` and `SHUTDOWN`?
Owner: **API owner.** Status: **open.** Nox Prime 0.3 implements option A as a *placeholder*, behind one constant
(`ON_COMPLETE_REASONS` in `character.py`); both options are covered by tests.

| | Option A — fire for all four reasons (0.3 default) | Option B — fire only for `COMPLETED`, `INTERRUPTED` |
|---|---|---|
| `on_complete` meaning | "this event is over, for whatever reason" | "this event ended the 1.0 way" |
| 1.0 semantics | unchanged for the 1.0 endings; extended to new endings | frozen exactly at what 1.0 documents |
| host that cleans up in `on_complete` | never hangs | must also use `on_end` for cancel/shutdown |
| host that treats `on_complete` as "finished normally" | must distinguish via `on_end` | correct without `on_end` |
| vs Nox Prime 0.1/0.2 at shutdown | same | **differs** (0.1/0.2 fired it) |
| change cost | — | edit one constant; re-run tests |

Non-binding observation: A avoids silent leaks for hosts that cannot use `on_end` (every 1.0 host); B keeps the old callback's *meaning* pure. The contract
must pick one and say so in the official 1.1 text.

---------------------------------------------------------------------------------------------------------------------

## 2. Speech input [1.1 approved] — unchanged from the previous revision
`set_speech_level(level: Optional[float]) -> None`. 0.0–1.0, clamped; NaN/inf/unparseable → 0; `None` = no signal. Only moves the mouth while the state is
`talking`. Dead-zone 0.04, √ curve, attack 40 ms, release 90 ms. No update for 250 ms while talking → treated as 0. Procedural fallback when there is no numeric
input, after `None`, and when `talking` is entered with numeric input older than 250 ms **[package clarification]**. While talking, speech owns mouth-open. A call
before the first `tick()` is stamped on that tick. The character never receives audio, engines or devices.

---------------------------------------------------------------------------------------------------------------------

## 3. States, layers, transitions [1.1 approved] — unchanged from the previous revision
States `idle listening thinking talking happy confused sleep`; `happy`/`confused` are both a state and a burst event; `sleep` is state-only (the Integration Guide's
`play("sleep")` row should read `set_state("sleep")`). Layers: ambient → state → expression override (face only; additive ear/tilt/gaze offsets) → internal
yawn/wake sequence → events → speech. `set_state` is priority `STATE`: never cancels/shortens an event `>= STATE`; `IDLE` events yield (reported `INTERRUPTED`);
does not clear an expression override. Enter times: idle 180, listening 140, thinking 200, talking 120, happy 140, confused 200 ms; sleep 700 ms (yawn → eyes close);
wake-up 650 ms (eyes ≥ 250 ms to 95 % open, retarget during wake-up does not restart it). All 42 ordered pairs verified pop-free (mock harness).

---------------------------------------------------------------------------------------------------------------------

## 4. Coordinates, viewport, high-DPI [1.1 approved] — unchanged
Logical 200×210, origin top-left, +y down; uniform scale `min(vw/W, vh/H)`; centred horizontally, bottom-anchored; clipped to the viewport; painter state restored;
viewport may change per frame; zero/negative ignored; vector drawing in logical units, no DPR assumptions. Anchors listed in the previous revision are unchanged.

## 5. Capability identifiers [1.1 approved, Amendment E] — proposed text for the official API document
`capabilities() -> frozenset[str]`; IDs are lowercase `[a-z0-9_.]`, dot-namespaced, **append-only**; a character reports an ID only if it implements it completely; hosts
ignore unknown IDs; package-private IDs start with `x.`; discovery is runtime-only.

| ID | Meaning | Nox Prime 0.3 |
|---|---|---|
| `event.cancel` | `cancel()` per §1.1–1.2 | yes |
| `event.on_end` | honours `CharacterEvent.on_end` / `CompletionReason` per §1.3 | yes |
| `speech.level` | `set_speech_level()` per §2 incl. fallback | yes |
| `state.idle` … `state.sleep` (7) | persistent state supported | yes (all 7) |
| `motion.budget` `motion.bounds` `motion.velocity` | §7 | no |
| `theme.palette` `accessory` | §6 | no |
| `anchor.query` | `anchor(name)` | no |
| `x.release_via_idle` | package-private: `play("idle")` release request per §1.1 | yes |

0.3 reports exactly: `event.cancel, event.on_end, speech.level, state.{idle,listening,thinking,talking,happy,confused,sleep}, x.release_via_idle`.

## 6. Themes and accessories — extension points only [1.1 approved, Amendment H]
`set_theme(mapping) -> bool`, `set_accessory(name|None) -> bool`, palette = the 15 v1.7 `DEFAULT_COLORS` keys. **Not implemented**: inherited base defaults (`False`), not advertised.

## 7. Movement preparation [1.1 approved; nothing implemented]
### 7.1 Amendment D
`motion_bounds(animation: Optional[str] = None) -> Optional[Margins]` — `animation` is a class id (`nominal hop jump glide celebrate stunt`) or an event name; `None` → aggregate;
unknown → `None`. `set_motion_budget(left, top, right, bottom)`; `set_velocity(vx, vy)`. Default budget `(0,0,0,0)`. Too-small budget: amplitude motions scale down; rotations refused (`False`).
### 7.2 Amendment F
**T0 is the default and the only supported budget.** T1 (10,70,10,0) and T2 (30,110,30,10) are **experimental**, unvalidated until tested inside the real Nox widget.

---------------------------------------------------------------------------------------------------------------------

## 8. Package compatibility — verified vs assumed

### 8.1 Amendment G
Single module: `character.json` + `character.py` + declared assets (`assets/preview.png`). Manifest fields unchanged; only values change per version.
`version` must be `major.minor` ([1.0 doc]) so the conformance release is `"0.3"`.

### 8.2 What is VERIFIED, and against what
| # | Claim | Verified against | How to reproduce |
|---|---|---|---|
| V1 | 0.3 imports and runs when the API module lacks `CompletionReason`, and uses only what it overrides itself | a **stub module in the harness**, not a real 1.0 host | `test_import_without_api_11_completion_reason` |
| V2 | 0.3 behaves per §1–§5 | the **mock** `character_api` | `python -m unittest discover -s tests` (60 tests) |
| V3 | 0.3 passes a **local approximation** of the package-spec rules; static source audit allows only `logging, math, random, enum, PyQt6, noxapp.character_api` | `harness/check_package.py` (our code, not the official validator) | `python check_package.py ../releases/nox-prime-0.3.zip` |
| V4 | 0.1 and 0.2 are byte-identical to their deliveries | SHA-256 | `sha256sum -c releases/CHECKSUMS.sha256` |
| V5 | 0.3 renders pixel-identical to 0.2 (7 states + expression/event frame, deterministic ticks) | harness render | recorded in `CONFORMANCE_REPORT.md` |

### 8.3 What is ASSUMED — **unverified until run against the official implementation**
| # | Claim | Needed to verify |
|---|---|---|
| **U1** | **A 1.1 package (`api_version "1.1"`) is accepted and loadable by a 1.0 host.** [1.0 doc says the validator "checks major compatibility"; it has **never been run** against this package.] | official `validate_package` on `nox-prime-0.3.zip` with host `CHARACTER_API_VERSION = "1.0"` |
| U2 | the official validator accepts `nox-prime-0.1.zip` and `0.3` at all (manifest, assets, entry point) | same |
| U3 | `CharacterEvent` field **names**, defaults and order | official `noxapp.character_api` |
| U4 | `AnimationPriority` is int-convertible with the documented order | official module |
| U5 | `Character.__init__` needs no arguments; a 1.0 base class tolerates extra public methods | official module |
| U6 | the official adapter calls `tick`/`paint`/callbacks on the GUI thread only | official adapter |
| U7 | `noxapp.character_api.CompletionReason` etc. are implemented as in §1.3.1 | official module |
| U8 | behaviour inside the real Nox widget (window, hit-testing, DPI changes) | real widget |

**Statement of record:** *the claim "1.1 package works on a 1.0 host" is NOT verified* (only V1, the package's own import behaviour). If U1 fails or the
reviewers prefer not to rely on it, rebuild with a 1.0 declaration — one manifest value, behaviour unchanged because a 1.0 host never calls 1.1 methods:
`python build_package.py --api-version 1.0` (script provided; no such build is shipped).

### 8.4 Would still require API 2.0
Making a 1.1 method abstract/required; changing 200×210 or bottom-anchoring; requiring a non-zero default budget; changing `on_complete`'s arguments or
timing for the three unchanged endings; changing `tick/paint` time semantics; renaming/removing canonical names or capability IDs; changing `play()`'s return
semantics or making `set_state` cancel events `>= STATE`; any manifest/package-structure change. Changing D1 is a **1.1** decision (nothing shipped depends on it
except the 0.1/0.2 shutdown behaviour).

---------------------------------------------------------------------------------------------------------------------

## 9. For the official API owner — minimum to run the package against the real contract
1. `CompletionReason` enum; optional `CharacterEvent.on_end` (§1.3.1). 2. Base-class defaults for `cancel`, `set_speech_level`, `capabilities`, `set_motion_budget`,
`motion_bounds`, `set_velocity`, `set_theme`, `set_accessory` (checklist CM-08…CM-15). 3. Decide **D1**. 4. Confirm U1–U7; run
`harness/conformance/check_api_symbols.py --path <repo> --zip …` and the test suite with `harness/api_binding.py` pointed at the real field names.
5. Host adapter: call `capabilities()` once after `attach`; urgent protocol for critical transitions (§1.4); feed speech only while `talking`; T0 viewport.

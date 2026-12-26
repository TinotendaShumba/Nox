# Character Integration Guide

## Current Nox architecture

Nox is a PyQt6 Widgets application. `main.py` creates `QApplication` and the `Nox` widget. `widget.py` owns the frameless, always-on-top window, its state fields, and a 16 ms `QTimer` that calls `tick()`. `paint.py` implements `paintEvent()` and composes the character with speech bubble, badges, particles, focus indicators, and other overlays. `sprites.py` renders generated SVG strings from `art_svg.py` and `art_v2.py` into cached `QPixmap`s with `QSvgRenderer`.

There is no animation framework dependency. Animation is hand-authored in Python paint routines and updated from Qt timers. `widget.py`, `behaviour.py`, `conversation.py`, and `listening.py` mutate presentation-related fields and call `set_state()`.

Semantic state currently includes `idle`, `listening`, `thinking`, `talking`, and `happy`; other overlapping fields include `speaking`, `listening`, `transcribing`, `sleep_phase`, `waving`, `ann_phase`, `smoke_phase`, dance and motion values. `paint.py` derives eyes, mouth, ears, arms, and effects from these flags. Speech signals change thinking/talking/idle; listening code changes listening/thinking; behaviour handles wave, sleep, happy, and movement reactions.

Assets are generated SVG source in Python rather than standalone image files. Themes recolour SVG layer strings before rasterization. PyQt6 and its QtSvg module are already application dependencies. Introducing a separate animation engine is not required by this boundary.

## Package acceptance and import safety

Use `validate_package(path, check_dependencies=True)` from `noxapp.character_package` for a local folder or ZIP. It inspects manifest, paths, asset references, API major, dependency imports, executable payloads, and package size. It does not extract a ZIP, import the package entry point, or execute package code.

This validator is a preflight check, not a sandbox and not an installer. Do not load Python from an incoming archive merely because the validator returns valid. A later reviewed import workflow must show a dry-run report, stage assets/code safely, ask for explicit installation approval, atomically switch the selected package, and retain the previous known-good package for rollback. Dependency installation must remain a separate explicit user action.

## Future adapter mapping

The eventual Nox adapter should translate existing fields/events at one seam:

| Current Nox signal/state | Character API call |
|---|---|
| `idle` / `sleep_phase == 2` | `set_state("idle")` / `set_state("sleep")` |
| listening / transcribing | `set_state("listening")` |
| brain busy | `set_state("thinking")` |
| speech starts / finishes | `set_state("talking")` then listening or idle |
| transient wave/happy/confused/celebration triggers | `play(CharacterEvent(name, priority=...))` when supported; persistent happy/confused mood uses `set_state()` |
| Qt timer | `tick(monotonic_seconds)` then `update()` |
| `paintEvent` character region | `paint(painter, viewport, monotonic_seconds)` |

The adapter must continue painting Nox’s bubble and application overlays. The package owns only the character presentation region. Existing user-facing commands and semantic states should map to API events without changing command routing.

After `attach()`, an API 1.1 adapter may query `capabilities()` once and cache the result. For an API 1.0 character with no method, treat the result as an empty capability set. Call optional API 1.1 methods only when both the host contract and character capability support them. The `callback` field receives the event name; `on_end` receives a `CompletionReason`. Never infer that a 1.0 host supports `on_end`, `cancel()`, or speech-level input from a same-major validator result.

## Instructions for independent character development

1. Implement against `noxapp.character_api` API major 1 and the package specification.
2. Keep all drawing and animation state inside the package; accept only the narrow `CharacterHost` callbacks.
3. Do not import or access `Nox`, `pc_glue`, `actions`, `sysctl`, plugins, permission modules, memory, or conversation services.
4. Include a harmless standalone harness and mock host so the package can be exercised without Nox, a microphone, Ollama, or desktop access.
5. Return `False` for unsupported event/expression names and document supported names, loop defaults, priorities, and assets.
6. Make `shutdown()` idempotent and stop every owned timer/callback/resource.
7. Deliver the package as a ZIP with `character.json` at archive root. Do not include installers, scripts, binaries, or dependency installation instructions that execute automatically.

In-process Python is not a hostile-code sandbox. Only trusted packages should eventually be enabled. Process isolation is a separate future project.


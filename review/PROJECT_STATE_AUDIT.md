# Nox Project State Audit

Repository: D:\DEV\Nox  
Scan timestamp: 2026-12-22 20:58:11 China Standard Time (UTC+0800)

## Evidence convention

Verified means observed in current source, tests, docs, ZIP contents or filesystem. Reported means supplied by project history, not reproduced. Assessment means engineering interpretation.

## Current application state

Verified: nox.py delegates to noxapp.main.main(). Main creates QApplication, constructs PermissionRuntime, creates and shows Nox, runs Qt's event loop and closes runtime at shutdown/return. Runtime construction is before UI presentation.

The character is intended as a frameless, translucent, always-on-top Qt desktop widget. noxapp/widget.py composes the current paint/sprite renderer and a roughly 16 ms animation timer. Prior launch investigation kept the process running and reached voice preparation, but available visual capture did not confirm the character was visible. A conventional titled-window inventory is not a sufficient failure criterion. Historical v1.7 visibility is developer-reported, not independently reproduced in this scan.

Character API 1.1 and static package validation exist, but active startup does not load external packages or construct a production host adapter. Nox Prime 0.3 under review/claude-nox-prime-0.3 is not integrated. Validator compatibility does not approve runtime activation.

Permission infrastructure is a tested scaffold, not a system-wide boundary. Runtime freezes an empty production handler registry; no production dispatcher.submit use was found in application modules. Commands and feature flows still call legacy handlers directly.

## Architecture relationships

~~~mermaid
sequenceDiagram
 participant E as nox.py
 participant M as noxapp.main
 participant Q as QApplication
 participant R as PermissionRuntime
 participant W as Nox
 E->>M: main()
 M->>Q: construct
 M->>R: bootstrap
 M->>W: construct and show
 M->>Q: event loop
 Q-->>M: exit
 M->>R: close
~~~

~~~mermaid
flowchart LR
 Typed[Typed chat] --> C[Conversation]
 Mic[Push to talk] --> V[Listening / voice_in]
 V --> C
 C --> Cmd[Commands]
 Cmd --> Brain[Brain / AI glue]
 Brain --> Ollama[Local Ollama]
 Cmd --> Direct[Legacy PC and feature handlers]
 Direct --> Effect[File / system / process effects]
 Brain --> Reply
 Direct --> Reply
 Reply --> TTS[Speech output]
~~~

~~~mermaid
flowchart LR
 Widget[Qt widget] --> Paint[paint.py]
 Widget --> Sprites[sprites.py]
 Widget --> Timer[animation timer]
 API[Character API 1.1] -. contract .-> Adapter[future host adapter]
 Validator[package validator] -. static preflight .-> Adapter
 Adapter -. absent from active startup .-> Widget
~~~

~~~mermaid
flowchart LR
 Production[Production commands] --> Legacy[Direct handlers today]
 Runtime[PermissionRuntime] --> Registry[Frozen empty registry]
 Runtime --> Policy
 Runtime --> Confirm[ConfirmationManager]
 Runtime --> Audit[ActionLogger]
 Runtime --> Dispatcher[Fake-handler scaffold]
 Dispatcher --> Registry
 Dispatcher --> Policy
 Dispatcher --> Confirm
 Dispatcher --> Audit
 Production -. future migration .-> Dispatcher
~~~

## Verified subsystem findings

- Typed chat and recognized speech converge on conversation/command handling. conversation.py may invoke Reply.action directly.
- brain/ai_glue/llm support local Ollama; response generation itself is distinct from action authorization.
- voice_in.py uses microphone/recognition dependencies. Wake is disabled in current config. speech.py can prepare/fetch Piper voice resources in background.
- Earlier launch output reported DNS/network, Piper and fallback voice errors while the app process continued. This indicates that voice setup path was nonfatal then; it does not prove all features survived.
- Current voices directory contains en_GB-jenny_dioco-medium.onnx (63,201,294 bytes) and en_GB-jenny_dioco-medium.onnx.json (4,895 bytes), timestamps after earlier launch. Startup auto-fetch is plausible but provenance is unconfirmed. These files were not altered or removed. Existing launch startup did fetch/prepare resources despite the earlier no-download constraint; this is disclosed.
- commands, pc_glue, actions, system, fileops, sysctl, winctl, dev, routines and chains include direct execution. PowerShell -Command remains a script interpreter even if launched with argv and shell=False.
- Plugins are disabled by current widget configuration. If enabled, modules are dynamically imported in-process; host operations are exposed and no hostile-code sandbox exists.
- actionlog.py is separate from permissions/logging.py. Root config/memory/state JSON and other persistence are user data.
- Permission documentation has conflicting cross-process audit coordination wording while runtime acquires OS audit ownership.

## Test state

Last full suite in this task context: python -m unittest discover -s tests -v; Ran 196 tests in 8.413s; OK. Totals: 196 passed, 0 failed, 0 skipped. ResourceWarnings were emitted for unclosed reads in noxapp/study.py and noxapp/usage_log.py. Tests do not prove real GUI rendering, microphone/TTS/Ollama operation or complete production permission mediation.

## Important file map

| Path | Responsibility | Status / coordination |
|---|---|---|
| nox.py; noxapp/main.py | Entry/composition root; Qt/runtime startup and close. | Active; coordinate lifecycle. |
| noxapp/widget.py | Main overlay, tray, timers and mixins. | Active; shared character boundary. |
| noxapp/paint.py; sprites.py | Active legacy renderer. | Fallback; coordinate Claude. |
| noxapp/character_api.py | Official API 1.1 contract. | Codex-owned contract; no adapter. |
| noxapp/character_package.py | Static package validator. | Not activation approval. |
| noxapp/conversation.py; commands.py; pc_glue.py | Chat/reply and legacy command routing. | Active; permission migration. |
| noxapp/brain.py; ai_glue.py; llm.py | AI and Ollama. | Active/optional. |
| noxapp/listening.py; voice_in.py; wake.py; speech.py | Audio, recognition and TTS. | Hardware/network-dependent. |
| noxapp/actions.py; system.py; fileops.py; sysctl.py; winctl.py; dev.py | Feature, file, system and process actions. | Active direct routes; migrate. |
| noxapp/routines.py; chains.py; chain.py | Composite operations. | Active; child auth required. |
| noxapp/plugins.py; plugins/ | Dynamic plugin loader/API. | Disabled; in-process, not sandboxed. |
| noxapp/permissions/runtime.py | Permission dependency and audit ownership construction. | Bootstrap scaffold. |
| noxapp/permissions/models.py; registry.py; policy.py | Source/request, registry and decisions. | Foundation; no production handlers. |
| noxapp/permissions/confirmation.py | Prompt and plan lifecycle. | Concurrency-sensitive. |
| noxapp/permissions/logging.py | Structured permission audit. | Separate from legacy logger. |
| noxapp/permissions/dispatcher.py | Authorization and fake handler scaffold. | Not system-wide boundary. |
| noxapp/config.py; nox_config.json | Config defaults/persistence. | User config; preserve data. |
| noxapp/memory.py; nox_memory.json; nox_state.json | Memory and state. | User data. |
| noxapp/actionlog.py | Legacy action logging. | Separate from permission audit. |
| docs/NOX_CHARACTER_API.md; CHARACTER_PACKAGE_SPEC.md; CHARACTER_INTEGRATION_GUIDE.md | Official character contract. | Codex-owned; coordinate Claude. |
| docs/PERMISSION_*.md | Permission architecture. | Align source/docs. |
| tests/ | unittest tests and fake handlers. | Active; not live-route proof. |
| review/claude-nox-prime-0.3/ | External package and docs. | Review only, not integrated. |

## Directory purposes and ownership

| Directory | Purpose | Status / owner |
|---|---|---|
| . | Entry, README, config/state and log. | Active/user data; core. |
| .codex/environments/ | Local environment TOML. | Tooling; no runtime import found. |
| docs/ | Character and permission documents. | Codex contracts; shared review. |
| noxapp/ | Qt app, renderer, AI, audio, actions, persistence. | Active core; renderer shared. |
| noxapp/hub/ | Hub UI/search/widgets. | Active optional. |
| noxapp/permissions/ | Permission system. | Scaffold; migration incomplete. |
| noxapp/player/ | Player UI and backends. | Active optional. |
| plugins/ | Example plugin and notes. | Optional, disabled; no sandbox. |
| review/ | Audit and external package artifacts. | Review workflow. |
| review/claude-nox-prime-0.3/ | Prime ZIPs/docs. | Review-only; Claude package/Codex contract. |
| tests/ | unittest modules. | Active. |
| voices/ | Piper model/metadata. | Runtime resources; not changed. |

## Ownership and next actions

Explicit ownership: Codex handles core, permissions and official character API/validator/integration. Claude handles character implementation/visuals within agreed API. Shadow performs independent review. Coordinate widget, renderer, adapter and callback lifecycle. Before permission migration, provide trusted root request creation and handler registration before freeze; route every consequential action through dispatcher with no direct fallback. Before character activation, implement host GUI-thread delivery and runtime capability checks. Production context closure/audit ownership must be explicit at composition root.

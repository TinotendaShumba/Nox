# Nox Repository Tree and File Map

Repository: D:\DEV\Nox  
Scan timestamp: 2026-12-22 20:58:11 China Standard Time (UTC+0800)  
Tree policy: exact accessible names, including hidden/config files. Generated/cache/build paths and voice payload are listed separately.

## Complete visible tree

~~~text
Nox/
├── .codex/
│   └── environments/
│       └── environment.toml
├── docs/
│   ├── CHARACTER_INTEGRATION_GUIDE.md
│   ├── CHARACTER_PACKAGE_SPEC.md
│   ├── NOX_CHARACTER_API.md
│   ├── PERMISSION_ACTION_DISPATCHER_PROPOSAL.md
│   ├── PERMISSION_AUDIT_LOG.md
│   ├── PERMISSION_CONFIRMATION_LIFECYCLE.md
│   └── PERMISSION_RUNTIME_BOOTSTRAP.md
├── noxapp/
│   ├── hub/
│   │   ├── __init__.py
│   │   ├── panel.py
│   │   ├── search.py
│   │   ├── style.py
│   │   └── widgets.py
│   ├── permissions/
│   │   ├── __init__.py
│   │   ├── confirmation.py
│   │   ├── dispatcher.py
│   │   ├── logging.py
│   │   ├── models.py
│   │   ├── policy.py
│   │   ├── registry.py
│   │   └── runtime.py
│   ├── player/
│   │   ├── __init__.py
│   │   ├── backends.py
│   │   ├── style.py
│   │   ├── widgets.py
│   │   └── window.py
│   ├── __init__.py
│   ├── __main__.py
│   ├── actionlog.py
│   ├── actions.py
│   ├── ai_glue.py
│   ├── ai_phrases.py
│   ├── art_svg.py
│   ├── art_v2.py
│   ├── behaviour.py
│   ├── brain.py
│   ├── briefing.py
│   ├── chain.py
│   ├── chains.py
│   ├── character_api.py
│   ├── character_package.py
│   ├── chat.py
│   ├── commands.py
│   ├── config.py
│   ├── constants.py
│   ├── conversation.py
│   ├── dev.py
│   ├── diagnostics.py
│   ├── download_ui.py
│   ├── downloads.py
│   ├── favourites.py
│   ├── fileops.py
│   ├── files.py
│   ├── folders.py
│   ├── hanzi.py
│   ├── heard_ui.py
│   ├── helpers_glue.py
│   ├── hub_glue.py
│   ├── listening.py
│   ├── llm.py
│   ├── main.py
│   ├── memory.py
│   ├── paint.py
│   ├── parsing.py
│   ├── pc_glue.py
│   ├── pc_phrases.py
│   ├── phrases.py
│   ├── player_glue.py
│   ├── player_phrases.py
│   ├── playqueue.py
│   ├── plugins.py
│   ├── relay.py
│   ├── resultcard.py
│   ├── resume.py
│   ├── routines.py
│   ├── shell.py
│   ├── speech.py
│   ├── sprites.py
│   ├── streams.py
│   ├── study.py
│   ├── study_data.py
│   ├── study_glue.py
│   ├── sysctl.py
│   ├── system.py
│   ├── theme.py
│   ├── thumbcache.py
│   ├── typer.py
│   ├── usage_log.py
│   ├── util.py
│   ├── v15_phrases.py
│   ├── voice_in.py
│   ├── wake.py
│   ├── widget.py
│   ├── winctl.py
│   └── worker.py
├── plugins/
│   ├── example_dice.py
│   └── README.txt
├── review/
│   ├── claude-nox-prime-0.3/
│   │   ├── ANIMATION_REFERENCE.md
│   │   ├── API_CONFORMANCE_CHECKLIST.md
│   │   ├── API_NOTES.md
│   │   ├── CONFORMANCE_REPORT.md
│   │   ├── nox-character-devkit-conformance.zip
│   │   └── nox-prime-0.3.zip
│   ├── PROJECT_STATE_AUDIT.md
│   └── PROJECT_TREE.md
├── tests/
│   ├── test_action_dispatcher.py
│   ├── test_character_api.py
│   ├── test_character_package.py
│   ├── test_command_parsing.py
│   ├── test_confirmation_manager.py
│   ├── test_confirmations.py
│   ├── test_gallery_chains.py
│   ├── test_permission_logging.py
│   ├── test_permission_models.py
│   ├── test_permission_registry_policy.py
│   ├── test_permission_runtime.py
│   ├── test_persistence.py
│   ├── test_plugins.py
│   └── test_process_launch_safety.py
├── nox.py
├── nox_config.json
├── nox_errors.log
├── nox_memory.json
├── nox_state.json
└── README.md
~~~

## Exclusions

- .git/ — Git metadata.
- __pycache__/ — four Python bytecode cache directories.
- .venv/, venv/, build/, dist/, .pytest_cache/, .mypy_cache/, .ruff_cache/, node_modules/ — absent at scan.
- voices/ — excluded runtime payload: en_GB-jenny_dioco-medium.onnx (63,201,294 bytes), en_GB-jenny_dioco-medium.onnx.json (4,895 bytes). Not modified/removed; creation timestamps follow prior launch and provenance is unconfirmed.

## Statistics

Generated directories and voice payload excluded. Audit documents included.

- Visible/source files: 125 (excluding 2 voice assets); accessible total including voice assets: 127.
- Visible tree directories: 12, including root; accessible total including four __pycache__ directories and voices/: 17.
- Python files: 103
- Test files: 14
- Markdown files: 14
- Extension counts: .json=3, .log=1, .md=14, .py=103, .toml=1, .txt=1, .zip=2

Largest Python files by prior line scan:

| Lines | File |
|---:|---|
| 1230 | tests/test_action_dispatcher.py |
| 894 | noxapp/permissions/dispatcher.py |
| 778 | noxapp/hub/panel.py |
| 688 | noxapp/permissions/logging.py |
| 677 | noxapp/player/window.py |
| 642 | noxapp/paint.py |
| 590 | noxapp/widget.py |
| 580 | noxapp/permissions/confirmation.py |
| 561 | noxapp/pc_glue.py |
| 467 | noxapp/commands.py |
| 449 | noxapp/system.py |
| 409 | noxapp/art_v2.py |
| 401 | noxapp/actions.py |
| 393 | noxapp/behaviour.py |
| 391 | tests/test_confirmation_manager.py |
| 380 | tests/test_permission_logging.py |
| 340 | noxapp/hub/widgets.py |
| 338 | noxapp/permissions/models.py |
| 335 | noxapp/chains.py |
| 303 | noxapp/download_ui.py |

Line counts are prior scan values; regenerate before using for sizing.

## Directory descriptions

| Directory | Purpose/content | State and owner |
|---|---|---|
| . | Entry point, README, JSON config/state, log. | Active + user state; core. |
| .codex/environments/ | Environment TOML. | Tooling; no app import found. |
| docs/ | Official Character and permission documentation. | Codex-owned contracts, shared review. |
| noxapp/ | Main Qt app, renderer, AI, audio, actions and persistence. | Active core; renderer shared with Claude. |
| noxapp/hub/ | Hub widgets, search and style. | Active optional UI. |
| noxapp/permissions/ | Models, registry, policy, confirmation, logger, dispatcher/runtime. | Scaffold; production migration incomplete. |
| noxapp/player/ | Player windows, widgets and backends. | Active optional subsystem. |
| plugins/ | Example extension and notes. | Disabled optional code; not sandboxed. |
| review/ | Audit docs and incoming deliverables. | Review workspace. |
| review/claude-nox-prime-0.3/ | External package ZIPs and docs. | Review-only, not integrated. |
| tests/ | unittest modules. | Active. |
| voices/ | Piper assets. | Runtime files; excluded. |

## Important file map

| Path | Role and dependencies/callers | Status / safe-change guidance |
|---|---|---|
| nox.py | Calls noxapp.main.main(). | Active entry; coordinate startup changes. |
| noxapp/main.py | QApplication, PermissionRuntime, Nox, event loop/close. | Composition root; high coordination. |
| noxapp/widget.py | Overlay, tray, timer and mixins. | Shared character/runtime boundary. |
| noxapp/paint.py; sprites.py | Current visual implementation. | Active fallback; coordinate Claude. |
| noxapp/character_api.py | API 1.1 contract. | Codex-owned; contract coordination. |
| noxapp/character_package.py | Static manifest/version/assets validation. | Not activation. |
| noxapp/conversation.py | Chat and direct reply action callback. | Active; permission integration issue. |
| noxapp/commands.py; pc_glue.py | Text/voice command routing. | Active legacy route. |
| noxapp/brain.py; ai_glue.py; llm.py | AI orchestration/local Ollama. | Active/optional. |
| noxapp/listening.py; voice_in.py; wake.py; speech.py | Input, ASR, wake and TTS. | Device/network-sensitive. |
| noxapp/actions.py; system.py; fileops.py; sysctl.py; winctl.py; dev.py | PC, file, process and system operations. | Direct action routes; permission migration required. |
| noxapp/routines.py; chains.py; chain.py | Composite execution. | Child authorization required. |
| noxapp/plugins.py; plugins/ | Dynamic import and host API. | Disabled; no hostile-code isolation. |
| noxapp/permissions/runtime.py | Permission construction and audit ownership. | Bootstrap scaffold. |
| noxapp/permissions/models.py; registry.py; policy.py | Identity/request, registered action and policy. | Foundation; coordinate all changes. |
| noxapp/permissions/confirmation.py | Confirmations, plans and cancellation. | Concurrency-sensitive. |
| noxapp/permissions/logging.py | Structured audit. | Distinct from actionlog. |
| noxapp/permissions/dispatcher.py | Final-gate fake-handler scaffold. | Not global boundary. |
| noxapp/config.py; nox_config.json | Config read/default/save. | User config; preserve. |
| noxapp/memory.py; nox_memory.json; nox_state.json | Memory and state. | User data. |
| noxapp/actionlog.py | Legacy action log. | Separate subsystem. |
| docs/NOX_CHARACTER_API.md; CHARACTER_PACKAGE_SPEC.md; CHARACTER_INTEGRATION_GUIDE.md | Character contract/package workflow. | Codex-owned; coordinate Claude. |
| docs/PERMISSION_*.md | Permission architecture/lifecycle. | Align docs with code. |
| tests/ | Unit/fake-handler tests. | Active; not proof of live mediation. |
| review/claude-nox-prime-0.3/ | External source ZIPs and reports. | Review-only, not integrated. |
| README.md | Project/setup instructions. | Verify against actual bootstrap. |

## Relationship diagrams

### Startup and shutdown

~~~mermaid
flowchart TD
 E[nox.py] --> M[noxapp.main]
 M --> Q[QApplication]
 M --> R[PermissionRuntime]
 R --> A[Authority, registry, policy]
 R --> C[ConfirmationManager]
 R --> L[ActionLogger]
 R --> D[Dispatcher]
 M --> W[Nox widget]
 W --> UI[Show and Qt event loop]
 UI --> Stop[Shutdown hooks]
 Stop --> R
~~~

### Input and action execution

~~~mermaid
flowchart LR
 User[Chat or voice] --> Cmd[Conversation and commands]
 Cmd --> Direct[Legacy direct handlers today]
 Direct --> FX[PC, files and processes]
 Cmd -. future migration .-> D[Permission dispatcher]
 D --> H[Registered handler]
 H --> FX
~~~

### Character presentation

~~~mermaid
flowchart LR
 Widget[Qt widget] --> Paint[paint.py]
 Widget --> Sprites[sprites.py]
 Widget --> Timer[Qt animation timer]
 API[API 1.1] -. contract .-> Adapter[Future host adapter]
 Validator[Static validator] -. preflight .-> Adapter
 Adapter -. not on active startup path .-> Widget
~~~

## Agent coordination

Codex owns core architecture, permissions and official character interface. Claude owns character package internals/visuals within API. Shadow reviews independently. Coordinate widget, paint/sprites, adapter and callback lifecycle. Permission migration is blocked on trusted root request creation and handler registration before freeze. Character activation is blocked on a real host adapter and runtime feature checks. Audit log ownership and context closure need composition-root enforcement.

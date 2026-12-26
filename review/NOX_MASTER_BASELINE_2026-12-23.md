# Nox Master Baseline — 2026-12-23

**Scan timestamp:** 2026-12-23 13:33 UTC (environment clock).  
**Repository:** `D:\DEV\Nox`  
**Purpose:** Fresh source-grounded engineering baseline.  
**Scope:** Read-only audit plus the two new review documents. No application source, test, configuration, user-data, accepted contract, or previous deliverable was intentionally modified. The requested full test run may refresh generated `__pycache__` bytecode. The directory is not a Git worktree, so Git status/history cannot be used to confirm repository changes.

## 1. Executive summary

Nox is a working PyQt6 desktop companion by user observation, with a frameless, always-on-top widget, generated-SVG character renderer, chat/conversation pipeline, optional speech recognition and TTS, feature modules, and a broad legacy command/action system. The user has manually confirmed that `python nox.py` launches successfully and that Character display and voice resource preparation work. This report did not relaunch the application or exercise live desktop actions.

The permission subsystem is a substantial, tested runtime and fake-handler scaffold. It has trusted source/context models, policy and action registry, two-phase confirmation, the dispatcher, structured audit logger, one bounded serial Qt worker, shutdown/drain handling, and audit-path ownership. **The production handler registry is frozen empty, and production UI/voice requests do not submit to the dispatcher.** Current command execution still reaches direct legacy callbacks. Therefore Nox does not have complete production action mediation, and the permission scaffold is not a system-wide security boundary.

The API 1.1 character contract and non-executing ZIP validator exist. The active UI still uses `PaintMixin` and `Sprites`; no character-package adapter loads Nox Prime. The bundled Prime 0.3 ZIP passes static package preflight, but `runtime_features_verified=False`; this is not runtime activation or independent host integration proof.

Current full suite: `python -m unittest discover -s tests -v` — **229 passed, 0 failed, 0 skipped** in **22.043 seconds**. The run emitted `ResourceWarning`s from unclosed file reads in `noxapp/study.py:32` and `noxapp/usage_log.py:14`. Tests prove many local invariants, but do not exercise the full live GUI/voice/Ollama application or establish complete mediation.

## 2. Repository inventory

### 2.1 Counts

The fresh filesystem scan found **146 non-generated files** in **12 non-root directories**. The count includes hidden `.codex` metadata, the four ZIP archives, runtime state/config files, review artifacts and the bundled voice model. It excludes generated `__pycache__` directories and `.pyc` files.

| Type | Count | Notes |
|---|---:|---|
| Python (`.py`) | 105 | 88 under `noxapp`, 15 tests, `nox.py`, and one plugin example. |
| Markdown (`.md`) | 29 | Seven official docs plus review and Prime package notes. |
| JSON (`.json`) | 4 | Configuration and user state/memory plus Prime manifest is inside ZIP, not counted separately. |
| ZIP (`.zip`) | 4 | Two Prime deliverables and two Stage 5.2-I review/correction bundles. |
| ONNX (`.onnx`) | 1 | Bundled Jenny voice model. |
| TOML (`.toml`) | 1 | `.codex/environments/environment.toml`. |
| TXT (`.txt`) | 1 | Plugin README. |
| LOG (`.log`) | 1 | `nox_errors.log`. |

There are 15 test files. The scan saw 94 generated `.pyc` files under `__pycache__`; these are runtime/test artifacts, not source inventory. No `requirements.txt`, `pyproject.toml`, setup file, or lockfile was found. `README.md` and inline optional-dependency messages document some dependencies.

Largest current Python files by line count (fresh `Get-Content` counts):

| Lines | File |
|---:|---|
| 1,088 | `tests/test_action_dispatcher.py` |
| 823 | `noxapp/permissions/dispatcher.py` |
| 712 | `noxapp/hub/panel.py` |
| 640 | `noxapp/permissions/logging.py` |
| 638 | `tests/test_permission_qt_dispatch.py` |
| 599 | `noxapp/player/window.py` |
| 593 | `noxapp/paint.py` |
| 543 | `noxapp/widget.py` |
| 539 | `noxapp/permissions/qt_dispatch.py` |
| 511 | `noxapp/permissions/confirmation.py` |
| 490 | `noxapp/pc_glue.py` |
| 426 | `noxapp/commands.py` |
| 425 | `tests/test_permission_runtime.py` |
| 397 | `noxapp/system.py` |
| 354 | `noxapp/actions.py` |

### 2.2 Directory map

| Directory | Contents and status |
|---|---|
| `.codex/environments` | Environment metadata; tooling-owned, not runtime behavior. |
| `docs` | Seven current official character and permission contracts/guides. |
| `noxapp` | Active application package; UI, commands, voice, character renderer, feature glue, persistence helpers and permission subsystem. |
| `noxapp/hub` | Active image/video result hub, widgets, search and styling. |
| `noxapp/player` | Active media player window, backends, widgets and style. |
| `noxapp/permissions` | Active permission foundation, logger, dispatcher and Qt dispatch runtime. Production action mediation remains absent. |
| `plugins` | Example plugin and instructions. Runtime plugin loading is currently explicitly disabled by widget setup (`widget.py:272-274`). |
| `review` | Historical audits, architecture plans, acceptance evidence, implementation reports, current sequencing report and archived bundles. Some documents/bundles are stale or conflict; see §8. |
| `review/claude-nox-prime-0.3` | Claude Prime 0.3 documentation and deliverable ZIPs. Not imported by production. |
| `tests` | 15 `unittest` modules, temporary fixtures and mock/fake permission compositions. |
| `voices` | Bundled Piper model and JSON metadata. |
| `__pycache__` subdirectories | Generated Python bytecode, excluded from the source count. |

### 2.4 Complete source/test file map

The following is the current non-generated Python map (105 files), grouped by directory and purpose. The review/doc/asset files are listed in the directory and count inventory above; `rg --files --hidden` confirmed the current four ZIPs and hidden environment TOML are included.

- Root: `nox.py`.
- `noxapp/`: `__init__.py`, `__main__.py`, `actionlog.py`, `actions.py`, `ai_glue.py`, `ai_phrases.py`, `art_svg.py`, `art_v2.py`, `behaviour.py`, `brain.py`, `briefing.py`, `chain.py`, `chains.py`, `character_api.py`, `character_package.py`, `chat.py`, `commands.py`, `config.py`, `constants.py`, `conversation.py`, `dev.py`, `diagnostics.py`, `download_ui.py`, `downloads.py`, `favourites.py`, `fileops.py`, `files.py`, `folders.py`, `hanzi.py`, `heard_ui.py`, `helpers_glue.py`, `hub_glue.py`, `listening.py`, `llm.py`, `main.py`, `memory.py`, `paint.py`, `parsing.py`, `pc_glue.py`, `pc_phrases.py`, `phrases.py`, `player_glue.py`, `player_phrases.py`, `playqueue.py`, `plugins.py`, `relay.py`, `resultcard.py`, `resume.py`, `routines.py`, `shell.py`, `speech.py`, `sprites.py`, `streams.py`, `study_data.py`, `study_glue.py`, `study.py`, `sysctl.py`, `system.py`, `theme.py`, `thumbcache.py`, `typer.py`, `usage_log.py`, `util.py`, `v15_phrases.py`, `voice_in.py`, `wake.py`, `widget.py`, `winctl.py`, `worker.py`.
- `noxapp/hub/`: `__init__.py`, `panel.py`, `search.py`, `style.py`, `widgets.py`.
- `noxapp/player/`: `__init__.py`, `backends.py`, `style.py`, `widgets.py`, `window.py`.
- `noxapp/permissions/`: `__init__.py`, `confirmation.py`, `dispatcher.py`, `logging.py`, `models.py`, `policy.py`, `qt_dispatch.py`, `registry.py`, `runtime.py`.
- `plugins/`: `example_dice.py`.
- `tests/`: `test_action_dispatcher.py`, `test_character_api.py`, `test_character_package.py`, `test_command_parsing.py`, `test_confirmation_manager.py`, `test_confirmations.py`, `test_gallery_chains.py`, `test_permission_logging.py`, `test_permission_models.py`, `test_permission_qt_dispatch.py`, `test_permission_registry_policy.py`, `test_permission_runtime.py`, `test_persistence.py`, `test_plugins.py`, `test_process_launch_safety.py`.

Other current files: root `README.md`, `nox_config.json`, `nox_errors.log`, `nox_memory.json`, `nox_state.json`; `.codex/environments/environment.toml`; `docs/CHARACTER_INTEGRATION_GUIDE.md`, `CHARACTER_PACKAGE_SPEC.md`, `NOX_CHARACTER_API.md`, `PERMISSION_ACTION_DISPATCHER_PROPOSAL.md`, `PERMISSION_AUDIT_LOG.md`, `PERMISSION_CONFIRMATION_LIFECYCLE.md`, `PERMISSION_RUNTIME_BOOTSTRAP.md`; `plugins/README.txt`; `voices/en_GB-jenny_dioco-medium.onnx` and `.onnx.json`.

Current review inventory: `CHARACTER_SPEECH_LIFECYCLE_IMPLEMENTATION_PLAN.md`, `CHARACTER_SPEECH_LIFECYCLE_REMEDIATION_PLAN.md`, `CHARACTER_TRACK_A_CODEX_AUDIT.md`, `CHARACTER_TRACK_A_PLAN.md`, `IMPLEMENTATION_BOUNDARY_RECONCILIATION.md`, `PROJECT_STATE_AUDIT.md`, `PROJECT_TREE.md`, `SPEECH_BACKEND_FEASIBILITY.md`, `STAGE_5_1_ACCEPTANCE_REVIEW.md`, `STAGE_5_1_DOC_RECONCILIATION.md`, `STAGE_5_2_ARCHITECTURE_PLAN.md`, `STAGE_5_2_GATE_1_IMPLEMENTATION_PLAN.md`, `STAGE_5_2_GATE_CONTRACT.md`, `STAGE_5_2_GATE_DEPENDENCY_PROPOSAL.md`, `STAGE_5_2_GATE_SEQUENCING_RECONCILIATION.md`, `STAGE_5_2_I_CORRECTION_REPORT.md`, `STAGE_5_2_I_IMPLEMENTATION_PLAN.md`, `STAGE_5_2_I_CORRECTION_BUNDLE.zip`, `STAGE_5_2_I_REVIEW_BUNDLE.zip`. `review/claude-nox-prime-0.3/` contains `ANIMATION_REFERENCE.md`, `API_CONFORMANCE_CHECKLIST.md`, `API_NOTES.md`, `CONFORMANCE_REPORT.md`, `nox-character-devkit-conformance.zip`, and `nox-prime-0.3.zip`.

### 2.3 Entry points and environment

- `nox.py` is the documented launch wrapper; `noxapp/__main__.py` is the package entry point, and `noxapp/main.py` constructs `QApplication`, the shutdown gate, `PermissionRuntime`, and `Nox`.
- Current observed environment: Windows; Python **3.12.10**; PyQt6 **6.12.1**. No pytest installation was detected; the test suite uses `unittest`.
- No dependency installation or live app launch was performed for this audit. The user’s successful `python nox.py` observation is retained as user-observed, not independently repeated evidence.

## 3. Subsystem implementation truth

Status labels distinguish presence in source, automated coverage, independent review, incompleteness and blockers. Test passage is not treated as architectural acceptance.

| Subsystem | Implemented in current source | Automated tests | Independent review / acceptance evidence | Current truth and risks |
|---|---|---|---|---|
| Startup, shell and shutdown | `noxapp/main.py` owns `ApplicationShutdownGate`; runtime starts before `Nox`; quit requests are gated; `quitOnLastWindowClosed(False)`. | `tests/test_permission_runtime.py` covers startup failures, quit event routing and worker close. | Stage 5.1 review is **ACCEPT WITH CONDITIONS**. Stage 5.2-I acceptance is stated in the current product checkpoint, but current archived evidence is not itself an acceptance decision (see §4). | Working shutdown coordination for the permission worker; complete speech/character shutdown participation is not implemented. User reports the live app launches. |
| Permissions: models, authority, policy, registry | `models.py`, `registry.py`, `policy.py`: immutable request/source/context identity, schema validation, policy levels and version checks. | `test_permission_models.py`, `test_permission_registry_policy.py`, dispatcher tests. | Stage 5.1 accepted with conditions; Stage 4 underwent repeated independent review and targeted remediation. | Good supported-API foundation, not hostile in-process sandbox. `build_default_registry()` contains action definitions, but production handler registry is empty. |
| Confirmation and dispatcher | `confirmation.py`, `dispatcher.py`: single-use authorization, confirmation lifecycle, final execution gate, nested child authorization and plan dispatch. | `test_confirmation_manager.py`, `test_action_dispatcher.py`, `test_confirmations.py`. | Prior adversarial findings were addressed in code/tests; no current source artifact proves a final Stage 4 system-wide approval. | Scaffold can execute test handlers when directly composed. `PermissionRuntime` does not expose supported raw dispatcher access. Dispatcher is not connected to production action handlers. |
| Qt dispatch infrastructure and runtime | `qt_dispatch.py`, `runtime.py`: bounded FIFO serial worker, admission accounting, task-scoped leases, startup arbitration, drain, queued result/finish delivery, logger close after native join. | `test_permission_qt_dispatch.py`, `test_permission_runtime.py`. | User-provided checkpoint says Stage 5.2-I passed independent review. The current review note says it is evidence, not an acceptance decision; correction report also says not accepted. No later acceptance artifact was found. | Current source implements the worker scaffold and Stage 5.2-I correction paths. Production remains empty; no gateway/session/controller exists. Acceptance status needs an in-repository review record or Shadow confirmation. |
| Structured audit | `permissions/logging.py` provides schema-bound events, request correlation, redaction, retention, atomic replacement and corruption reporting. Runtime acquires OS audit-path ownership in `runtime.py`. | `test_permission_logging.py`, runtime ownership tests including subprocess lock checks. | Stage 3 was previously reported complete; later audit corrections are tested. | Strong local audit mechanics. Same resolved lock-path ownership is enforced through runtime; standalone logger use is not cross-process locked. Filesystem aliases/tampering and OS ambiguous unlock remain limitations. Separate legacy `actionlog.py` still exists. |
| Application command/conversation | `conversation.py`, `commands.py`, parsing and feature glue use `Reply` objects with callbacks; `run_reply()` invokes `reply.action()`. | Command parsing, gallery chain, persistence, process launch tests. | Not migrated under Stage 5.2. | Active legacy path is a broad direct execution route outside the permission dispatcher. This is a high-severity architecture gap before claiming complete authorization. |
| Character renderer | `widget.py` inherits `PaintMixin`; `Sprites` renders generated SVG from `art_svg.py`, while paint/state behavior lives in `paint.py`, `behaviour.py`, `widget.py`. | No renderer/real-widget animation integration suite was found; Character API tests use a mock character. | Character Track A plan received an independent audit verdict **STOP** due barge-in and rendering/test concerns. | Existing renderer is active and should be preserved until an adapter is implemented and reviewed. Character API methods are not called by the live renderer. |
| Character API and package validation | `character_api.py` defines API 1.1 types and abstract interface; `character_package.py` performs non-executing directory/ZIP validation. | `test_character_api.py`, `test_character_package.py`. | API contract closure and oversized-version hardening exist in docs/source/tests. No production host adapter review/acceptance artifact found. | Contract and preflight are implemented; runtime callback delivery, capability enforcement and package activation are not. API version defaults on base class; docs correctly say inherited default is not proof of implementation support. |
| Nox Prime 0.3 | ZIP and source/docs exist under `review/claude-nox-prime-0.3`. | Package validator can statically preflight it; developer harness tests are inside the devkit ZIP, not the Nox test suite. | Prior compatibility review was conditional and not approved for integration. Current ZIP source has confirmed callback/D1 contract mismatches despite its self-report. | Static validation performed during this audit: `valid=True`, `compatible=True`, `minor_compatible=True`, exact API 1.1, `runtime_features_verified=False`. No production import or integration. It is **not API 1.1 runtime compatible as delivered**. |
| Speech/TTS | `speech.py`: per-utterance daemon threads, Piper synthesis, sync `winsound`/`afplay`/`aplay`, optional pyttsx3 fallback; `conversation.py` uses callbacks and min-end smoothing. | No deterministic speech lifecycle/backend cancellation test module found. | Speech lifecycle and backend feasibility plans exist; no implementation or independent acceptance. | Known barge-in/stale callback defect: no utterance IDs; `Speaker.stop()` only attempts Windows purge; non-Windows stop is no-op; unsupported stop is not represented. Current thread-per-utterance risks stale state and overlapping operations. |
| Listening/transcription | `listening.py`, `voice_in.py`, `wake.py`: sounddevice/numpy capture, faster-whisper transcription, wake path and UI feedback. | No live microphone tests; unit suite covers command behavior, not recorder/backend integration. | Plans only for speech lifecycle. | Optional dependencies; no audio or microphone in tests. PTT and automatic transcription share `Transcriber.heard`; wake has a distinct signal. |
| Plugins | `plugins.py`: imports plugin `.py` in-process and passes `PluginAPI(host,...)`; `PluginAPI.host` is unrestricted. | `test_plugins.py` uses harmless fixtures; explicit disabled-host path tested. | No system-wide permission integration review. | Widget currently sets `plugins_enabled=False` before `load_plugins()`. If enabled later, plugins are not sandboxed and receive broad host access. No plugin should be described as protected by dispatcher. |
| Persistence/configuration | Root `nox_config.json`, `nox_state.json`, `nox_memory.json`; `memory.py`, `favourites.py`, `resume.py`, `study.py`, `usage_log.py` and related data modules. | `test_persistence.py` uses temp dirs. | No dedicated current security review. | Existing state/config files are present and were not modified. `study.py:32` and `usage_log.py:14` produce unclosed-read warnings. Config can contain app/project settings; project pilot contract appropriately rejects mutable configuration as a trust root for external paths. |
| PC/process/file/system actions | Modules including `pc_glue.py`, `actions.py`, `fileops.py`, `sysctl.py`, `winctl.py`, `system.py`, `dev.py`. Some shell launches were hardened earlier; `dev.open_in_code` uses argument-separated `Popen(shell=False)`. | `test_process_launch_safety.py` mocks subprocess calls. | No production migration authorized. | Direct calls remain through command callbacks, timers, chains, routines and app-launch features. Tests of helper safety do not establish authorization mediation. |

## 4. Permission milestones and acceptance history

### Verified current source state

- `PermissionRuntime.__init__()` acquires audit ownership, constructs `SourceAuthority`, source objects, registry, policy, confirmation manager and logger, then creates and freezes an empty handler registry before dispatcher and coordinator construction (`noxapp/permissions/runtime.py:212-243`).
- Runtime wiring validation requires the handler registry frozen and its `action_ids` empty (`runtime.py:291-305`). Its supported API is lifecycle/status/close, not public dispatcher or handler-map access (`runtime.py:200-205`).
- `main.py` constructs the default runtime without a pilot profile and passes it to `Nox`; Nox still stores the runtime object (`main.py:100-115`, `widget.py:65-69`). There is no `InteractionGateway`, `NoxInteractionController`, `capture_event`, or production ingress signal connection in the source search.
- The Qt coordinator has typed task records and calls dispatcher submission from its worker (`qt_dispatch.py:317-320`). The runtime production registry remains empty, so this is infrastructure, not a live action route.
- `commands.py`/`conversation.py` still execute callbacks. Project-open goes through `Commands.handle()` → `parse_pc()` → `host.do_pc()` → `pc_glue._pc_project()` → `dev.open_in_code()`. Other actions likewise remain on direct feature paths.

### Review history, evidence strength

| Work | Current evidence | Baseline statement |
|---|---|---|
| Stage 5.1 runtime bootstrap | `review/STAGE_5_1_ACCEPTANCE_REVIEW.md` explicitly records **ACCEPT WITH CONDITIONS**. | Independently accepted for bootstrap-only purpose, with no production handler/request route. |
| Stage 4 permission scaffold | Multiple independent audits and targeted remediation reports are present in conversation history and reports; current tests include prior findings. | The scaffold has meaningful adversarial coverage. It is not a live system-wide boundary. This workspace has no standalone final approval artifact for every later targeted correction. |
| Stage 5.2-I infrastructure | User-provided current checkpoint says accepted. Archived `STAGE_5_2_I_REVIEW_BUNDLE.zip` note says its material is evidence, “not an acceptance decision.” `STAGE_5_2_I_CORRECTION_REPORT.md:3` says it is complete for independent review and “not accepted.” Both archive notes predate the current checkpoint. | Treat as **product-owner-reported accepted**, but independent acceptance is not independently verifiable from the current repository artifacts. Ask Shadow to attach/record the final acceptance disposition. |
| Character API/package prep | Source/docs/tests exist; Prime compatibility report and earlier reviews are in `review/claude-nox-prime-0.3`. | Static contract/preflight present. No production adapter. Prime 0.3 not approved for integration. |
| Character Track A | `review/CHARACTER_TRACK_A_CODEX_AUDIT.md` says **STOP**; implementation and speech lifecycle plans remain plans. | Do not start visuals/hooks until the Core speech ownership defect and render contract questions are resolved/implemented and reviewed. |
| Gate 1 sequence | `review/STAGE_5_2_GATE_SEQUENCING_RECONCILIATION.md` documents test-only Stage A then Gates 2/3 then Stage B migration and Stage C activation. | Analysis only; current accepted Gate contract still places real signal wiring in Gate 1. Formal amendment is unresolved. |

## 5. Gate 1–3 sequencing checkpoint

The current recommended sequence in the sequencing reconciliation is technically sound if the contract is amended before implementation:

1. **Stage A:** Gate 1 infrastructure with test-only ingress adapters; production remains `BOOTSTRAP_EMPTY`, no action submissions, and current legacy behavior unchanged.
2. **Gates 2 and 3:** Finish and independently review confirmation UI and the full task/cancellation/shutdown lifecycle using fakes, before any production signal can create confirmation-bearing work.
3. **Stage B:** Project action cutover as one change: profile factory/handler, structured intent, trusted real signal wiring, confirmation path, target resolution/revalidation, and complete removal of the direct legacy project-opening callback. Keep the profile inactive in normal startup. Project phrases then show a controlled unavailable result under `BOOTSTRAP_EMPTY`; they never fall back.
4. **Stage C:** Separate approval to explicitly select `PROJECT_OPEN_PILOT` at the composition root.

### Remaining contract contradictions

- Gate contract §4.1/§4.2 requires composition-owned real signal wiring and capture as Gate 1, while the authorization/Stage 5.2-I production boundary defers production submissions and action migration. `STAGE_5_2_GATE_SEQUENCING_RECONCILIATION.md` recommends separating test-only Gate 1 from Stage B signal cutover. The contract itself has not been amended.
- Gate contract §6 shutdown wording still conflicts with Shadow-approved Stage 5.2-I FIFO drain. `IMPLEMENTATION_BOUNDARY_RECONCILIATION.md:144` says reconcile before Gate 3; do so before Gate 3 implementation.
- Stage 5.2-I bundle/report status language conflicts with the product-owner checkpoint that says independent acceptance occurred; obtain an authoritative recorded disposition.
- `STAGE_5_2_I_CORRECTION_REPORT.md:9` states `STAGE_5_2_I_ARCHITECTURE_PLAN.md` was absent. It is absent under that exact name, while `review/STAGE_5_2_ARCHITECTURE_PLAN.md` is present. This looks like a naming/evidence discrepancy, not source behavior.
- `review/PROJECT_STATE_AUDIT.md`, `PROJECT_TREE.md`, and archived review bundles predate recent Stage 5.2-I additions and cannot serve as current inventories without reconciliation. Historical bundles should be retained as artifacts, not treated as live source snapshots.

The full dependency map, fallback rule, contracts, risks, acceptance criteria and requested Shadow decisions are in [NOX_EXECUTION_ROADMAP.md](/D:/DEV/Nox/review/NOX_EXECUTION_ROADMAP.md).

## 6. Character and Prime findings

The active character is not an external package. `Nox` inherits `PaintMixin` (`widget.py:57-58`), creates `Sprites` (`widget.py:92`), and `paint.py` draws the sprite; `Sprites` renders embedded/generated SVG from `art_svg.py`. The API module itself says the current renderer remains active and that it defines an interface for later adapters (`character_api.py:1-5`). A source search found no import or use of `Character`, `validate_package`, or `create_character` from production Nox modules beyond the validator’s API-version import.

`character_api.py` declares API 1.1, `CompletionReason`, the one-string legacy callback, `on_end`, and default optional methods/capabilities. The docs state that lifecycle callback guarantees are contract requirements, not implemented by the abstract API alone; no host adapter currently delivers them. `character_package.py` validates package paths, manifest, assets, optional dependencies and API metadata without importing the entry point. Current validator result for `review/claude-nox-prime-0.3/nox-prime-0.3.zip` was:

```text
valid=True, compatible=True, minor_compatible=True,
api_version_relation="exact", runtime_features_verified=False
```

The manifest declares API 1.1 and `character.py:create_character`; the ZIP contains one preview asset. This proves static acceptance under the validator only. The package has not been imported by Nox, the official runtime capability set has not been checked by a host adapter, and no import/activation/rollback system exists. **Direct source inspection found a confirmed contract incompatibility:** bundled `character.py` defines `ON_COMPLETE_REASONS` to include `CANCELLED` and `SHUTDOWN` (`character.py:138-139` inside the ZIP), while official D1 requires the legacy callback only for `COMPLETED`/`INTERRUPTED`; its `_finish()` invokes `cb()` with zero arguments (`character.py:606-629`) while official API requires `callback(event.name)` exactly once for those two reasons. Thus validator `compatible=True` is not runtime compatibility. Prime's own report calls D1 open, but its current code has selected behavior that contradicts the official contract. Do not integrate this archive as-is; preserve it and require a separately versioned corrected package plus official-host tests.

The Character Track A plan remains unimplemented. The independent Track A audit's **STOP** finding is still supported by current Core source: `start_listening()` calls `Speaker.stop()` and clears speech queue but does not invalidate the utterance or reset speaking/envelope/deadline (`listening.py:47-76`); `Speaker.started/finished` have no utterance identity (`speech.py:108-111`); `Speaker.speak()` creates a daemon thread per utterance (`speech.py:139-140`); and `_speech_done()` is un-tokened (`conversation.py:59-68`). This can let stale speech callbacks mutate current state and leaves physical cancellation untrustworthy off Windows. The speech plans provide a proposed staged correction but no source implementation exists.

## 7. Test and runtime baseline

### Full run

- **Command:** `python -m unittest discover -s tests -v`
- **Result:** 229 passed, 0 failed, 0 skipped.
- **Duration:** 22.043 seconds.
- **Warnings:** `ResourceWarning` for unclosed reads at `noxapp/study.py:32` and `noxapp/usage_log.py:14` (observed once for each in this run).
- **Environment:** Windows, Python 3.12.10, PyQt6 6.12.1; tests use standard-library `unittest`. No dependency was installed.

The suite consists of 15 test files, including permission model/policy/confirmation/dispatcher/logger/runtime/Qt worker tests, character API/package tests, parser/gallery tests, persistence, plugins and mocked process-launch checks. There are no automated actual-widget visual tests, no test using live Ollama, no physical audio playback/capture tests, and no Gate 1 gateway/session tests because ingress is not implemented.

### Coverage limits

- Many permission race tests use barriers/events and fake handlers, which are valuable but do not prove production wiring or system-wide complete mediation.
- Character API tests instantiate a mock implementation; they do not test a concrete Nox host adapter or package import lifecycle.
- Package validator tests prove non-executing preflight and version logic, not runtime package safety.
- Plugin tests use harmless fixtures; in-process arbitrary Python remains privileged and unsandboxed.
- Audio, microphone, downloads, Ollama and conventional desktop effects are not required by the suite.
- No configured static analysis command or project dependency lock was found. `pytest` was not installed; no pytest run was attempted.

## 8. Prioritized findings

### Critical / release-blocking before permission claims

1. **Production routes bypass dispatcher.** `Reply.action()` direct execution remains widespread; production registry is empty. Avoid claims that current Nox actions are protected. Before pilot activation, route the specific project action exclusively through dispatcher and remove its legacy fallback.
2. **Gate 1 sequencing contract unresolved.** Real signal capture cannot be safely wired beside the legacy callback. Amend contract before Stage A authorization; retain current behavior until a reviewed no-duplicate cutover.

### High

3. **Speech interruption ownership is defective.** Old worker callbacks can survive stop/interruption; no operation IDs; no safe physical stop on macOS/Linux; no global playback serialization guarantee. Implement the reviewed Core token/backend plan before exposing INTERRUPTED Character visuals or claiming robust barge-in.
4. **Plugin boundary is not a sandbox.** `PluginAPI.host` exposes the Nox object (`plugins.py:28-32`) and Python plugins import/execute in-process. It is disabled in widget construction now, but enabling it exposes broad host capability. Dispatcher integration would need capability API and separate process-isolation work for hostile code.

### Medium

5. **Stage 5.2-I acceptance record mismatch.** Current product checkpoint says accepted; available archive note says evidence only and correction report says not accepted. Preserve code; reconcile status evidence with Shadow.
6. **Resource warnings:** unclosed reads in study and usage log. Tests pass but warnings indicate cleanup debt.
7. **Character API is not integrated.** Contract and static validator are present, but callback ownership, GUI-thread delivery, shutdown, runtime capability checking and package rollback belong to an unimplemented host adapter/import workflow.
8. **Documentation drift:** old plans, current contract and sequence proposal differ; archived bundles contain prior test counts and snapshots. Mark superseded docs or add a status index only under a later documentation task; do not delete evidence.

### Low / operational

9. There is no Git worktree at this path, dependency manifest, release packaging automation, or captured current live-launch transcript. This impairs reproducibility/review; it does not invalidate the observed tests.

## 9. Agent ownership transition

The current project-owner instruction names this agent as sole engineering implementation agent across Core, Character, voice, permission, plugins, persistence and release. No engineering ownership split with Claude is assumed going forward. Shadow remains independent architecture reviewer/acceptance authority; user retains product approval and stage authorization. Historical Claude-authored Prime and Character plan artifacts remain evidence and are not deleted or presumed accepted.

## 10. Exact checkpoint

- Current workspace path: `D:\DEV\Nox`; Git reports this is not a repository/worktree.
- Full test baseline run in this audit: 229/0/0, with the two ResourceWarning sites above.
- Production: `PermissionRuntime()` default, frozen empty production handler registry, no production gateway, no production dispatcher action submission, no pilot activation.
- Commands: legacy conversation/Reply callbacks remain active, including direct project-open path.
- Character: current PaintMixin/Sprites renderer remains active; API 1.1 and package validator are preparatory only; Prime 0.3 ZIP statically validates but is not integrated.
- Speech: current TTS/listening implementation remains active; interruption lifecycle remediation is a plan, not implementation.
- Stage 5.2: Stage 5.2-I code is present. User reports independent acceptance, but repository evidence artifact needs reconciliation. Gate 1 is not implemented. The sequencing report recommends test-only Gate 1 infrastructure, later Gate 2/3 completion, Stage B action cutover with inactive profile, Stage C separate activation.
- No source/test/config/user-data edits were made by this audit. Only the two new review documents were written.

## Evidence and assumptions

All source claims above were checked against current files and current tests. User-observed successful launch/voice preparation is explicitly identified as user observation. Acceptance claims are separated into repository evidence vs. the product-owner checkpoint. Historical reports and ZIP bundles are treated as records of earlier states, not proof of present source or current test outcome.

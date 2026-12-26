# Nox Stage 5.2: Production Permission Integration Architecture Plan

Repository: D:\DEV\Nox  
Plan: read-only architecture and migration proposal

## 1. Executive recommendation

Recommend a gated first migration of the exact effect “open a resolved named project in VS Code,” action ID project.open_code. Do not describe this as complete mediation for Nox; other actions and generic app launches remain direct.

The project action has one direct first-party project-opening call site, clear path data and a simple process-start handler. Recommend YELLOW for Stage 5.2 even though the current registry says GREEN: opening a workspace can cause VS Code to load extensions, tasks or workspace configuration. Confirm the resolved project directory. This does not control behavior internal to VS Code.

Stage 5.2 is blocked until a supported trusted root-request interface, handler composition before freeze, confirmation UI adapter, and tracked shutdown/task lifecycle are available. Stage 5.1 default must remain empty/fail closed.

Evidence labels below: Verified = current source; Recommendation = proposed design; Unresolved = needs implementation or product decision.

## 2. Current composition and ingress

Verified:
- noxapp/main.py:27-33 constructs QApplication, PermissionRuntime, then Nox(permission_runtime=runtime); lines 48-58 show/run the loop and close runtime.
- runtime.py:154-176 constructs source authority and sources, registry, policy, confirmations, logger, empty frozen handler registry, then dispatcher. Lines 198-212 validate wiring and require an empty frozen registry.
- widget.py:64-68 accepts and stores runtime; lines 230-237 connect text, confirmation and transcription signals. It has no request factory.
- Typed input enters conversation.py:105-119. Transcribed speech enters listening.py:143-152 and wake text enters wake.py:206-212, both converging on on_chat_submit.
- Runtime exposes dispatcher/status/closed, but no supported method to create trusted root requests/contexts. runtime.py:161-163 stores issuers/sources in private fields. Tests use those fields directly, not a production ingress service.
- No application production dispatcher.submit call site was found outside permissions. Existing action execution remains direct.

Recommendation: an application-owned interaction gateway returns a narrowly scoped session bound to a source and opaque context. It exposes submit(action_id, params), accept/reject(handle), cancel and close only. Do not give normal UI components or plugins SourceAuthority, handler mappings, a free source selector or raw dispatcher. Trusted source is assigned by the ingress adapter from signal origin, never from dictated text. Use a context per interaction tree; retain during prompt/dispatch and close after terminal completion, cancellation, replacement or shutdown. A confirmation uses the same original request/context.

## 3. First action and caller inventory

Current action definition: permissions/registry.py:202-203 defines project.open_code as GREEN with a non-empty text path and sources pc. The pc source set excludes ui. Before typed/voice migration, review both the risk level and source/schema coverage.

Verified direct chain:
1. pc_phrases.py:146-150 accepts open/start/work on/show <name> project/repo/repository, optionally in VS Code/code; and open/edit my/the <name> in VS Code/code/Visual Studio Code. It returns PC intent project.
2. commands.py:204-206 wraps parse_pc as a Reply callback to host.do_pc.
3. conversation.py:137-147 invokes Reply.action directly.
4. pc_glue.py:30-40 maps PC intent to _pc_project; lines 331-348 resolve the name and call dev.open_in_code.
5. dev.py:14-38 builds configured/discovered project list; :45-61 fuzzy-resolves name; :82-87 uses Popen([exe, str(path)], shell=False). Popen success means process creation was requested, not that VS Code finished loading.
A search found one first-party call to dev.open_in_code (pc_glue.py:343); tests call the helper under mocks. User speech and wake routes converge on the same parser route, not separate handlers.

| Caller | Current route | Stage 5.2 disposition |
|---|---|---|
| Typed project phrases/aliases | pc_phrases -> commands -> Reply.action -> do_pc/project -> dev.open_in_code | Convert to structured intent and gateway; remove this direct callback route. |
| Push-to-talk voice | listening.py:143-152 -> same on_chat_submit with voice=True | Same action/target, trusted voice source. |
| Wake utterance | wake.py:206-212 -> same on_chat_submit with voice=True | Same action/target, trusted voice source. |
| Open VS Code app alias | commands.py:83-94 and :430-456 -> ActionsMixin.launch; aliases in nox_config.json:26 | Opens editor without a selected project. Adjacent app.open effect, not this specific action. Leave explicitly unprotected; do not claim all Code launches are protected. If product defines this as the same effect, migrate or block it too. |
| Routines | routines.py:34-38 includes study mode -> generic “open vs code”; pc_glue.py:419-428 starts routine; :462-477 schedules steps | Generic app launch, not project path. Routines stay unintegrated. |
| Gallery chains / AI intent | commands.py:215-221 -> run_chain; chains.py:248-256 launches app; chain.py:254-285 allows launch intent | Generic app launch only, no project path. Remains unprotected. |
| Plugins | widget.py:271-273 disables. If enabled, plugins.py:28-45 gives PluginAPI full host; :81-89 runs in-process handlers. | No current trigger while disabled. If enabled, can reach host methods/import helpers; not sandboxed. Keep disabled. |
| Timers/workers | No first-party timer/worker call to open_in_code found; routines use timer callbacks for generic steps. | No project-open caller found. External/in-process plugin code cannot be ruled out. |
| Direct helper imports | Only first-party call found is pc_glue.py:343. | Remove application direct call; the registered handler is the only supported caller. Module privacy is not a sandbox. |

## 4. Handler, policy and validation

Recommendation:
- Stable ID project.open_code.
- Bind a canonical absolute project directory to the request fingerprint. Resolve spoken names using existing dev.find_project at ingress; pass the resolved target, not fuzzy user text.
- Require target directory to exist and match the current configured/discovered project set both when preparing the request and immediately before launch. Do not accept arbitrary paths from UI/plugin parameters.
- Add ui as an allowed trusted source while retaining voice. Current source set is pc and excludes ui.
- Use YELLOW and show project plus resolved location. Existing GREEN needs an explicit review, not silent reuse.
- Register a single handler before freeze, fail startup if selected action has no valid handler or registry ID. Keep argv launch with shell=False. Do not run git, terminal, workspace edits or other compound operations.
- Report missing executable/process errors as handler failure. Do not interpret Popen return as proof VS Code is ready.
- VS Code may independently execute workspace features; permission confirmation is not a sandbox for those effects.

## 5. UI confirmation and no-fallback behavior

Current UI is not dispatcher-compatible: chat.py:78-101 emits Yes/No booleans; conversation.py:121-127 stores Reply closure and :149-166 executes it on Yes or expires it after 20 seconds. This is not authorization.

For migrated YELLOW work, a Qt presenter stores the opaque DispatchPrompt handle and original request/session, displays prompt.text, and routes Yes to gateway accept and No to reject. Dispatcher/manager expiry is authoritative; a UI timer only hides/cleans the prompt. Duplicate/stale clicks show a controlled status and cannot retry. A new command or chat close rejects/cancels the pending handle and closes its context. App shutdown stops ingress and dispatcher shutdown cancels prompts.

For project.open_code, structured ActionIntent replaces Reply.action. If request construction, dispatcher, audit, prompt, handler or execution fails, show failure; never call the legacy _pc_project/dev.open_in_code fallback. Other unintegrated Reply.action routes may temporarily remain, but this action must not use them.

## 6. Concurrency and shutdown

Dispatcher handlers execute synchronously on the caller thread and no general async task drain exists (dispatcher.py:676-790; shutdown :461-510). Runtime close shuts dispatcher, logger and lock but does not join arbitrary workers. A handler already RUNNING is not rolled back.

Audit persistence is synchronous, so invoking the dispatcher on Qt’s UI thread can stall the UI. Recommendation: use a runtime-owned, bounded Qt dispatch worker/session coordinator and marshal prompt/results through Qt signals. Track active dispatch calls. Shutdown order: stop ingress, cancel pending prompts/contexts, let active handler/audit completion finish, then close logger and release audit ownership. Do not put an untracked QThread around dispatch. If choosing synchronous UI-thread dispatch instead, measure fsync latency and document the responsiveness limit first.

Authorization is single-use per request, but two independently submitted duplicate requests can each be authorized. Prevent duplicate UI/accept clicks at the gateway. A request already past RUNNING cannot be rolled back; cancellation cannot promise to terminate the launched process.

## 7. Audit lifecycle

For YELLOW request: requested -> confirmation_requested -> confirmation_accepted (or rejected/expired/cancelled) -> execution_ready (durable before final gate) -> RUNNING and handler call -> execution_started persisted after handler returns/fails using handler-entry timestamp -> execution_finished. Required pre-execution audit failure prevents invocation. Post-execution audit failure is reported separately and must not trigger handler retry. Process termination during handler can prevent execution_started persistence.

Invalid/forged source/context, bad params, stale or expired prompt, denied policy, absent handler and audit failure must not invoke the handler. This root action has no child authorization. If later embedded in routine/chain, it must be independently authorized as a child and included in an exact plan.

## 8. Migration sequence and test gates

1. Confirm exact effect scope and whether generic Code launch is separate.
2. Add runtime-owned source-bound interaction sessions and trusted UI/voice ingress; add fake integration tests before production handler.
3. Add bounded dispatch task ownership, prompt bridging and shutdown drain. Test cancel, close, expiry and worker completion.
4. Revise project.open_code schema/source/risk; add exact-project handler and register before freeze; fail closed if missing.
5. Replace all project phrase aliases with structured intent. Remove _pc_project direct call for this effect; no fallback.
6. Independently review source references and run complete test suite before enabling action.

Required tests:
- UI gets ui source; voice/wake get voice; text cannot choose source; forged identities/contexts denied.
- Context creation, prompt retention, terminal close, cancellation, chat close, new-command replacement and application shutdown cleanup.
- Parameterized phrase/alias tests for all parser forms; typed/voice produce same exact action/target.
- Unknown/fuzzy project and path outside project roots never invoke fake handler.
- Current YELLOW classification cannot be lowered by caller; exact prompt describes resolved target.
- Accept once runs handler once; rejection, expiry, stale payload, double click, changed request and canceled context run zero times.
- Audit failure injected at requested, accepted and execution_ready prevents handler; post-execution audit failure does not retry.
- Handler registration duplicate/missing/unknown and post-freeze replacement.
- Concurrent accept/submit behavior and shutdown while queued/running; worker is drained before logger closes.
- Patch direct legacy helper and assert it is not called by project command route; test generic open-VS-Code route is clearly separate or explicitly blocked.
- Existing process-launch tests continue proving argv separation and shell=False.
- Routine, chain and plugin remain outside boundary; tests must not falsely label them protected.

Existing tests/test_process_launch_safety.py cover mocked launch argument separation, not dispatcher integration or command no-fallback. Existing permission tests use fake handlers and do not prove production caller convergence.

## 9. Likely implementation files (not changed by this plan)

- noxapp/permissions/runtime.py: additive handler profile/session ownership; preserve empty default.
- New noxapp/permissions/ingress.py: narrow interaction session/gateway.
- New noxapp/permissions/handlers.py: project handler.
- noxapp/permissions/registry.py: action source/schema/YELLOW policy.
- noxapp/commands.py, pc_phrases.py, conversation.py: structured intent and route.
- noxapp/pc_glue.py, dev.py: remove direct project route; retain safe launch primitive for handler.
- noxapp/widget.py, chat.py: UI/voice source, prompt handle presentation and results.
- listening.py/wake.py only if existing voice-origin marker is insufficient.
- Tests and directly relevant command/permission docs.

## 10. Files to leave untouched

- Character API/renderer/assets and Claude deliverable: noxapp/character_api.py, character_package.py, paint.py, sprites.py, visual assets, docs/NOX_CHARACTER_API.md, CHARACTER_PACKAGE_SPEC.md, CHARACTER_INTEGRATION_GUIDE.md and review/claude-nox-prime-0.3/.
- User config/data: nox_config.json, nox_memory.json, nox_state.json and runtime data. Read configuration; do not rewrite it for migration.
- Unrelated action families: file/system/window controls, other process operations, routines, gallery chains, undo, timers and media. Their routes remain outside this pilot.
- Plugin architecture: keep plugins disabled; do not claim plugin security.
- Permission logger storage/schema and unrelated model/confirmation behavior unless a verified blocker requires separately approved scope.

## 11. Risks, unresolved questions and recommendation

- Decide whether app.open of VS Code is separate from project.open_code. The exact project action pilot does not protect generic launches, routine/chain launches or plugin paths.
- VS Code may load workspace behavior after process launch; Nox controls only its own request.
- Current registry says GREEN and excludes ui; revise both deliberately.
- Runtime has no root request service and no handler registration before freeze.
- Sync audit I/O may stall Qt; worker task ownership and shutdown drain are prerequisites if dispatch is offloaded.
- External/hostile Python in-process cannot be excluded through private fields or a capability wrapper.
- The handler’s success result is process-start accepted, not visual readiness.

Proceed only after Gates 1-3 (trusted ingress, handler registration and confirmation/task lifecycle) are implemented and reviewed. Stage 5.1 default remains empty/fail-closed; Stage 5.2 adds an explicit selected handler profile with no legacy execution fallback. This is not a claim that current production actions are protected.

This is a plan only. No source, tests, configuration, UI or runtime behavior was changed.
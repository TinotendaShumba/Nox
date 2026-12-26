# Stage 5.1 Independent Acceptance Review

Repository: D:\DEV\Nox  
Mode: read-only source and test review  
Review timestamp: 2026-12-22 local time

## Executive verdict

**ACCEPT WITH CONDITIONS.**

The bootstrap is sound for the narrow Stage 5.1 purpose: main constructs PermissionRuntime before Nox; runtime acquires audit-path ownership, constructs the permission dependency graph, validates dependency identity, freezes an intentionally empty handler registry, and fails startup on invalid audit history or construction. Runtime close is idempotent and stops dispatcher admission before logger and lock cleanup.

This is not production action mediation. There is no supported UI/voice root-request/context factory; production handler registration is absent and the registry is frozen empty; no production application module calls dispatcher.submit. Existing command/reply and feature actions remain on legacy paths. These are intentional Stage 5.1 deferrals but are blockers before the Stage 5.2 first production action migration.

A documentation discrepancy also needs correction: the older Stage 4 confirmation lifecycle document claims cross-process coordination is unimplemented and startup does not enforce ownership, but current Stage 5.1 runtime does acquire an OS lock at startup. Clarify that the runtime enforces ownership while ActionLogger by itself does not.

## Scope reviewed

Source: noxapp/permissions/runtime.py, dispatcher.py, models.py, registry.py, policy.py, confirmation.py, logging.py, noxapp/main.py, widget.py, conversation.py, commands.py and actionlog.py.

Tests: tests/test_permission_runtime.py, test_action_dispatcher.py, test_confirmation_manager.py and test_permission_logging.py.

Docs: docs/PERMISSION_RUNTIME_BOOTSTRAP.md, PERMISSION_AUDIT_LOG.md and PERMISSION_CONFIRMATION_LIFECYCLE.md.

No application launch, PC action, plugin invocation, or source edit was performed.

## Construction and lifecycle evidence

- noxapp/main.py:27-33 creates QApplication, PermissionRuntime, then Nox(permission_runtime=runtime). main.py:48-58 connects aboutToQuit to one-shot close, shows Nox, runs the event loop, and closes from finally as a second safety path.
- noxapp/widget.py:64-68 requires an initialized, open PermissionRuntime and stores it.
- noxapp/permissions/runtime.py:154-176 constructs in order: audit ownership; SourceAuthority and six source objects; default ActionRegistry; PermissionPolicy; ConfirmationManager; ActionLogger and health validation; empty ActionHandlerRegistry and freeze; ActionDispatcher; wiring validation.
- runtime.py:198-212 checks object types and identity: policy.registry is runtime registry; policy.authority is runtime authority; confirmation manager uses runtime policy; handler registry is frozen and has no action IDs.
- dispatcher.py:218-246 independently checks dependency identity, handler freeze, and registered IDs; copies a MappingProxyType handler snapshot, discards the registry's mutable mapping, and binds logger metadata to the authority and known action IDs.
- runtime.py:177-196 cleans dispatcher/logger/ownership after construction failure and re-raises. main.py:31-38 aborts before constructing Nox or entering the event loop if runtime/Nox construction fails.
- runtime.py:228-248 closes under a lock, calls dispatcher shutdown, closes logger admission, and releases audit ownership in finally. The cached close result makes repeat close calls idempotent. runtime.py:214-218 rejects runtime.dispatcher access after close.
- dispatcher.py:461-510 marks dispatcher closed, clears prompt publication state and cancels/retires tracked contexts. An already RUNNING handler is not rolled back or awaited; there are no production handlers or async task draining in this bootstrap.

### Trusted identity and root request creation

SourceAuthority issues source identities at models.py:130-171. It recognizes issued object identity, issuer identity and original source name. Opaque contexts are issued/recognized at models.py:173-220. ActionRequest validates basic shape, freezes params and fingerprints action, params, source name, context and parent fields at models.py:250-298.

Runtime stores source objects privately in _sources at runtime.py:161-163. Its supported public surface exposes dispatcher, status and closed, not an issuer/request factory. There is no supported API for the UI or voice ingress to create a root context and ActionRequest. The widget gets the runtime object (widget.py:64-68), but no factory. tests/test_permission_runtime.py:128-135 reaches into runtime._sources and runtime._authority to make its request. That test demonstrates private test access, not a supported production ingress route. Python private attributes are not a sandbox.

### Dispatcher and authorization

dispatcher.py:254-302 checks dispatcher state, ActionRequest type, dependency identity, parent correlation, authority-issued source/context, then calls policy.decide and records the request. registry.py:101-115 validates source authorization, action membership and parameter schema. dispatcher.py:309-312 returns handler_unavailable when a known action lacks a handler. In this runtime all actions lack handlers.

YELLOW acceptance and one-use authorization are handled at confirmation.py:332-366. Reservation checks occur at 368-398. Final start_execution performs locked cancellation, expiry, fingerprint and decision/version checks before RUNNING at 400-427. Rejection and context cancellation paths are at 453-495. Dispatcher child submission constructs a child with parent-bound source/context and re-enters _submit at dispatcher.py:262-267; child policy and final gate are independent.

ActionHandlerRegistry.register/freeze/snapshot behavior is at dispatcher.py:91-108. The dispatcher captures its immutable snapshot at 229-246. The supported registry API rejects registration after freeze. The guarantee does not protect against hostile same-process Python introspection.

### Audit ownership

runtime.py:34-39 resolves the requested audit path and derives a sibling .lock path. acquire() at runtime.py:45-88 uses a process-local guard and nonblocking OS locking: msvcrt.locking on Windows, fcntl.flock on POSIX. release() at runtime.py:90-117 unlocks/closes and clears its in-process key. Runtime acquires before logger construction and releases after logger close.

tests/test_permission_runtime.py:48-67 starts a separate Python process to prove that same-path lock acquisition is denied while an owner holds it, then succeeds after release. Lines 69-96 test OS lock release after owner-process termination. This supports interprocess exclusion for the same resolved lock path. It does not establish protection against every path alias, hostile lock-file replacement, filesystem permission compromise or log tampering. A directly constructed ActionLogger does not acquire the runtime lock.

## Security-property matrix

| Property | Result | Evidence / qualification |
|---|---|---|
| Untrusted callers cannot manufacture trusted request identities | PASS for supported dispatcher API; ingress unavailable | SourceAuthority verifies issued identity (models.py:157-171); dispatcher verifies source/context (dispatcher.py:289-295). No supported UI/voice root factory. Same-process hostile Python is out of scope. |
| Requests cannot bypass policy evaluation | PASS for supported dispatcher submission | submit routes through _submit; identity and parent checks precede policy.decide (dispatcher.py:254-302). This does not cover legacy production paths. |
| Unregistered actions are rejected | PASS | Registry validates IDs (registry.py:101-115); no handler returns handler_unavailable (dispatcher.py:309-312). Runtime registers zero handlers. |
| Handler registration cannot change after freeze | PASS for supported API | Freeze snapshots and register refuses frozen state (dispatcher.py:91-108); dispatcher captures immutable snapshot (229-246). Not a same-process hostile-code sandbox. |
| Confirmation cannot be bypassed through alternate dispatcher entry points | PASS for supported dispatcher API | Manager consumes tokens and gates execution (confirmation.py:332-427); handler resolver is not a supported API. Legacy confirmation UI is unrelated. |
| Rejected or expired requests do not execute | PASS in fake-handler scaffold | Manager terminal transitions and final gate (confirmation.py:332-427, 453-490); tests verify no fake handler call. |
| Child actions cannot inherit authorization without validation | PASS in scaffold | Child request is parent-bound and re-enters _submit (dispatcher.py:262-267), then policy/gate. Production routines/chains do not use this path. |
| Audit records are generated consistently | PARTIAL | Dispatcher records validated requests and requires pre-execution audit success (dispatcher.py:296-308 and execution path; logging.py:187 onward). Invalid preflight requests and legacy action routes are not a complete audit history; legacy actionlog.py is separate. |
| Audit ownership is safe across processes | PASS for same resolved path; bounded | OS lock and child-process tests (runtime.py:45-88; test_permission_runtime.py:48-67). Logger alone, aliases and hostile filesystem changes are outside guarantee. |
| Shutdown prevents further dispatch | PASS after close; PARTIAL for in-flight requests | Post-close submissions are denied (runtime.py:228-248; dispatcher.py:461-510; runtime test lines 159-171). Already-admitted work is not drained/awaited; no production handler exists. |
| Exceptions cannot leave state inconsistent | PASS for covered bootstrap failures; PARTIAL beyond scope | Constructor cleanup and close attempt all resources (runtime.py:177-196, 228-248); tests inject wiring, corrupt-log and logger-close errors. No production handler/task lifecycle is registered. |

## Test execution

Command: python -m unittest discover -s tests -v  
Result: Ran 196 tests in 13.954s — OK.  
Totals: 196 passed, 0 failed, 0 skipped.

Runtime tests that exercise real runtime/lock code:

- test_permission_runtime.py:20-46: same-process lock exclusion, release/reacquire, stale lock file.
- Lines 48-67: separate process contention and reacquisition.
- Lines 69-96: process termination releases lock.
- Lines 107-138: actual temporary-path runtime construction, frozen empty registry, dependency identity, missing-handler denial. The request portion uses private runtime fields.
- Lines 140-157: invalid/miswired construction fails and releases ownership.
- Lines 159-181: idempotent close, post-close denial, cleanup failure reporting.
- Lines 183-189: corrupt audit history fails startup and releases lock.
- Lines 218 onward: mocked QApplication/runtime/Nox startup order and failure handling.

The runtime tests use temporary audit paths and some inspect private fields. The main tests use fake signals/app and mocks; they do not demonstrate real Qt lifecycle. Cross-process tests exercise AuditPathOwnership directly rather than two full runtimes. Dispatcher and confirmation tests have fake handlers and race/failure injection, but they do not prove production routes use the dispatcher. There is no test of UI/voice root request creation or application-owned context closure because those interfaces do not exist.

## Known discrepancies and deferred functionality

1. docs/PERMISSION_CONFIRMATION_LIFECYCLE.md:40 says cross-process coordination is not implemented; line 54 says startup enforcement is absent. Current runtime.py:45-88 implements the OS lock and main.py:32 constructs runtime before Nox. The statements are stale. docs/PERMISSION_AUDIT_LOG.md:17 correctly says the logger itself is not cross-process coordinated; line 31 correctly distinguishes runtime ownership.
2. Empty production handler registry is intentional Stage 5.1 scope. It prevents effects through this dispatcher but means a production action cannot be migrated until handlers can be registered before freeze.
3. No supported trusted root-request/context factory exists for UI or voice. Tests bypass this missing surface through runtime private fields.
4. No production dispatcher.submit call sites exist outside permissions. conversation.py:137-147 invokes Reply.action directly; commands.py:394-396 returns a direct host.run_system callback. Startup injection into widget does not route these through the dispatcher.
5. noxapp/actionlog.py is legacy logging, not connected to the permission logger. Direct legacy routes do not receive permission lifecycle records.
6. Confirmation guarantees apply only to ActionDispatcher requests. Voice text reaches ordinary command handling; routines/chains and direct actions retain legacy behavior. Plugins are disabled in production config, but if enabled their legacy in-process host path is not protected by dispatcher authorization.

## Conditions before Stage 5.2

1. Add a supported root ingress service owned by the runtime/composition root. It should issue source/context-bound requests without exposing SourceAuthority or handler maps.
2. Add trusted handler composition before freeze, validate required handler IDs, and fail startup when the selected action migration lacks a handler.
3. For the first migrated action, route every matching alias/caller through dispatcher and remove any direct fallback for that action. Cover typed, voice, timer and nested paths that can invoke it.
4. Define prompt UI accept/reject/expiry/cancel behavior against dispatcher handles and ensure context closure at interaction completion.
5. Correct stale cross-process statements and explain the distinction between runtime lock ownership and logger-local coordination.
6. Add integration tests using public root ingress and a fake registered handler, including no direct-path execution, and a real composition-root shutdown/context cleanup test.
7. Define/test concurrent shutdown and asynchronous work draining before registering background action handlers.

## Acceptance boundary

This recommendation accepts only bootstrap construction, fail-closed startup, empty frozen handler state, dependency identity, same-path OS audit ownership, and idempotent cleanup. It does not accept production action mediation, UI/voice request ingress, handler availability, plugin sandboxing or asynchronous shutdown safety.

No source files were modified. This review document is the only file created for this task.
